from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import mimetypes
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx


def host_platform() -> str:
    if platform.system() == "Windows":
        return "windows"
    if platform.system() == "Darwin":
        return "macos"
    raise RuntimeError("LifeVault desktop backup agent supports Windows and macOS only")


def _excluded(relative_path: str, is_dir: bool, patterns: list[str]) -> bool:
    path = relative_path.replace("\\", "/").strip("/")
    for raw in patterns:
        pattern = raw.replace("\\", "/").strip("/")
        if not pattern:
            continue
        candidates = (path, path + "/") if is_dir else (path,)
        if any(fnmatch.fnmatchcase(candidate.casefold(), pattern.casefold()) for candidate in candidates):
            return True
        if pattern.endswith("/**") and path.casefold().startswith(pattern[:-3].rstrip("/").casefold() + "/"):
            return True
    return False


def scan_folder(folder_path: str | Path, exclusions: list[str] | None = None, progress: Callable[[], None] | None = None) -> list[dict[str, Any]]:
    root = Path(folder_path).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"Backup path is not a directory: {root}")
    patterns = exclusions or []
    result: list[dict[str, Any]] = []
    def fail_walk(error: OSError) -> None:
        raise error

    for current, dirs, files in os.walk(root, topdown=True, followlinks=False, onerror=fail_walk):
        current_path = Path(current)
        dirs[:] = sorted(d for d in dirs if not (current_path / d).is_symlink() and not _excluded((current_path / d).relative_to(root).as_posix(), True, patterns))
        for name in sorted(files):
            file_path = current_path / name
            if file_path.is_symlink():
                continue
            relative = file_path.relative_to(root).as_posix()
            if _excluded(relative, False, patterns):
                continue
            before = file_path.stat()
            digest = hashlib.sha256()
            with file_path.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
                    if progress:
                        progress()
            after = file_path.stat()
            if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
                raise RuntimeError(f"File changed while it was being scanned: {relative}")
            result.append({
                "logical_path": relative,
                "sha256": digest.hexdigest(),
                "size_bytes": after.st_size,
                "mtime_ms": int(after.st_mtime_ns / 1_000_000),
                "local_path": str(file_path),
            })
    return result


def _is_due(schedule: dict[str, Any], now: datetime) -> bool:
    value = schedule.get("next_run_at")
    if not value or not schedule.get("enabled"):
        return False
    due = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due <= now


class DesktopBackupRunner:
    def __init__(self, api_base: str, agent_token: str, *, client: Any | None = None,
                 retries: int = 3, retry_delay: float = 1.0, logger: logging.Logger | None = None):
        self.api_base = api_base.rstrip("/")
        self.token = agent_token
        self.client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0))
        self.retries = max(1, retries)
        self.retry_delay = retry_delay
        self.log = logger or logging.getLogger("lifevault.desktop_agent")
        self.headers = {"X-LifeVault-Agent": agent_token}

    def _request(self, method: str, path: str, **kwargs):
        response = self.client.request(method, f"{self.api_base}{path}", headers=self.headers, **kwargs)
        response.raise_for_status()
        return response

    def run_schedule(self, schedule: dict[str, Any]) -> dict[str, Any]:
        schedule_id = int(schedule["id"])
        claimed = self._request("POST", f"/launch/desktop-agent/schedules/{schedule_id}/claim").json()
        scanned = uploaded = unchanged = failed = 0
        errors: list[str] = []
        snapshot_id: int | None = None
        snapshot_items: list[dict[str, Any]] = []
        try:
            last_heartbeat = time.monotonic()
            def heartbeat(force: bool = False):
                nonlocal last_heartbeat
                if force or time.monotonic() - last_heartbeat >= 60:
                    self._request("POST", f"/launch/desktop-agent/schedules/{schedule_id}/heartbeat")
                    last_heartbeat = time.monotonic()
            heartbeat(force=True)
            files = scan_folder(claimed["folder_path"], claimed.get("exclusions", []), progress=heartbeat)
            scanned = len(files)
            manifest = [{k: f[k] for k in ("logical_path", "sha256", "size_bytes", "mtime_ms")} for f in files]
            snapshot = self._request("POST", "/backups/snapshots", json={"label": f"Desktop schedule {schedule_id}", "files": manifest}).json()
            snapshot_id = snapshot["snapshot_id"]
            snapshot_items = snapshot["items"]
            by_path = {f["logical_path"]: f for f in files}
            for item in snapshot_items:
                if item["status"] == "unchanged":
                    unchanged += 1
                    continue
                source = by_path[item["logical_path"]]
                heartbeat(force=True)
                success = False
                last_error = "upload failed"
                for attempt in range(self.retries):
                    try:
                        path = Path(source["local_path"])
                        with path.open("rb") as stream:
                            response = self.client.post(
                                f"{self.api_base}/backups",
                                headers=self.headers,
                                data={"category": _category(path), "snapshot_item_id": str(item["id"]), "source_size_bytes": str(source["size_bytes"])},
                                files={"file": (path.name, stream, mimetypes.guess_type(path.name)[0] or "application/octet-stream")},
                                timeout=httpx.Timeout(600.0, connect=20.0),
                            )
                        response.raise_for_status()
                        success = True
                        item["status"] = "uploaded"
                        uploaded += 1
                        break
                    except Exception as exc:
                        last_error = str(exc)
                        self.log.warning("Upload attempt %s/%s failed for %s: %s", attempt + 1, self.retries, source["logical_path"], exc)
                        if attempt + 1 < self.retries:
                            time.sleep(self.retry_delay * (2 ** attempt))
                if not success:
                    failed += 1
                    item["status"] = "failed"
                    errors.append(f"{source['logical_path']}: {last_error}")
                    try:
                        self._request("POST", f"/backups/snapshots/{snapshot_id}/items/{item['id']}/failed", json={"reason": last_error[:1000]})
                    except Exception as exc:
                        errors.append(f"Could not record failed upload: {exc}")
            try:
                self._request("POST", f"/backups/snapshots/{snapshot_id}/complete")
            except Exception as exc:
                if not errors:
                    errors.append(str(exc))
            result_status = "succeeded" if failed == 0 and not errors else ("partial" if uploaded or unchanged else "failed")
        except Exception as exc:
            errors.append(str(exc))
            if snapshot_id is not None:
                for item in snapshot_items:
                    if item.get("status") != "pending":
                        continue
                    try:
                        self._request("POST", f"/backups/snapshots/{snapshot_id}/items/{item['id']}/failed", json={"reason": str(exc)[:1000]})
                        item["status"] = "failed"
                        failed += 1
                    except Exception as mark_error:
                        errors.append(f"Could not record interrupted upload: {mark_error}")
                try:
                    self._request("POST", f"/backups/snapshots/{snapshot_id}/complete")
                except Exception:
                    pass
            result_status = "failed"
            self.log.exception("Desktop schedule %s failed", schedule_id)
        result = {"status": result_status, "files_scanned": scanned, "files_uploaded": uploaded,
                  "files_unchanged": unchanged, "error": "; ".join(errors)[:2000]}
        self._request("POST", f"/launch/desktop-agent/schedules/{schedule_id}/result", json=result)
        return result

    def run_due(self) -> list[dict[str, Any]]:
        schedules = self._request("GET", "/launch/desktop-agent/schedules").json()
        now = datetime.now(timezone.utc)
        current_platform = host_platform()
        results = []
        for schedule in schedules:
            if schedule.get("platform") != current_platform or not _is_due(schedule, now):
                continue
            try:
                results.append({"schedule_id": schedule["id"], **self.run_schedule(schedule)})
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 409:
                    continue
                self.log.exception("Could not claim schedule %s", schedule.get("id"))
                raise
        return results


def _category(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".tiff"}:
        return "photos"
    if suffix in {".mp4", ".mov", ".mkv", ".avi", ".webm"}:
        return "videos"
    if suffix in {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg"}:
        return "audio"
    if suffix == ".vcf":
        return "contacts"
    if suffix == ".ics":
        return "calendar"
    if suffix in {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls", ".xlsx", ".ppt", ".pptx"}:
        return "documents"
    return "other"
