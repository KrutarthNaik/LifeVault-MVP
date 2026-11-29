import hashlib
from pathlib import Path

import httpx
import pytest

from app.desktop_agent.runner import DesktopBackupRunner, _is_due, scan_folder
from app.desktop_agent import __main__ as desktop_agent_cli


def test_scan_hashes_files_and_respects_glob_exclusions(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "keep.txt").write_text("first", encoding="utf-8")
    (tmp_path / "sub" / "skip.tmp").write_text("ignore", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "pkg.js").write_text("ignore", encoding="utf-8")
    first = scan_folder(tmp_path, ["*.tmp", "node_modules/**"])
    assert [f["logical_path"] for f in first] == ["sub/keep.txt"]
    assert first[0]["sha256"] == hashlib.sha256(b"first").hexdigest()
    (tmp_path / "sub" / "keep.txt").write_text("second", encoding="utf-8")
    second = scan_folder(tmp_path, ["*.tmp", "node_modules/**"])
    assert second[0]["sha256"] != first[0]["sha256"]


def test_schedule_due_check_handles_utc_and_paused_jobs():
    assert _is_due({"enabled": True, "next_run_at": "2020-01-01T00:00:00+00:00"}, __import__("datetime").datetime.now(__import__("datetime").timezone.utc))
    assert not _is_due({"enabled": False, "next_run_at": "2020-01-01T00:00:00+00:00"}, __import__("datetime").datetime.now(__import__("datetime").timezone.utc))


class FakeResponse:
    def __init__(self, payload=None, status=200):
        self.payload = payload or {}
        self.status_code = status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "http://lifevault.test")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("failed", request=request, response=response)


class FakeApi:
    def __init__(self, folder, failures=2):
        self.folder = folder
        self.failures = failures
        self.upload_attempts = 0
        self.calls = []

    def request(self, method, url, **kwargs):
        path = url.removeprefix("http://lifevault.test/api/v1")
        self.calls.append((method, path))
        if path.endswith("/claim"):
            return FakeResponse({"id": 1, "folder_path": str(self.folder), "exclusions": []})
        if path == "/backups/snapshots":
            manifest = kwargs["json"]["files"]
            return FakeResponse({"snapshot_id": 9, "items": [
                {"id": index + 1, "logical_path": item["logical_path"], "status": "pending", "action": "new"}
                for index, item in enumerate(manifest)
            ]})
        return FakeResponse({"status": "ok"})

    def post(self, url, **kwargs):
        if url.endswith("/backups"):
            self.upload_attempts += 1
            if self.upload_attempts <= self.failures:
                return FakeResponse(status=503)
        return FakeResponse({"ok": True})


def test_job_retries_upload_and_reports_real_counts(tmp_path):
    (tmp_path / "report.txt").write_text("payload", encoding="utf-8")
    client = FakeApi(tmp_path, failures=2)
    runner = DesktopBackupRunner("http://lifevault.test/api/v1", "test-agent", client=client, retries=3, retry_delay=0)
    result = runner.run_schedule({"id": 1})
    assert result == {"status": "succeeded", "files_scanned": 1, "files_uploaded": 1, "files_unchanged": 0, "error": ""}
    assert client.upload_attempts == 3
    assert ("POST", "/backups/snapshots/9/complete") in client.calls
    assert ("POST", "/launch/desktop-agent/schedules/1/result") in client.calls


def test_job_marks_upload_failure_and_reports_partial_status(tmp_path):
    (tmp_path / "report.txt").write_text("payload", encoding="utf-8")
    client = FakeApi(tmp_path, failures=10)
    runner = DesktopBackupRunner("http://lifevault.test/api/v1", "test-agent", client=client, retries=3, retry_delay=0)
    result = runner.run_schedule({"id": 1})
    assert result["status"] == "failed"
    assert result["files_uploaded"] == 0
    assert client.upload_attempts == 3
    assert any(path.endswith("/items/1/failed") for _, path in client.calls)
    assert any(path.endswith("/result") for _, path in client.calls)


def test_windows_install_registers_real_task_scheduler_job(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(desktop_agent_cli.sys, "platform", "win32")
    monkeypatch.setattr(desktop_agent_cli.subprocess, "run", lambda args, **kwargs: calls.append(args))
    desktop_agent_cli._register_os_job(tmp_path, {"backend_dir": str(tmp_path / "backend"), "python": r"C:\Python\python.exe"})
    assert calls and calls[0][:7] == ["schtasks.exe", "/Create", "/SC", "MINUTE", "/MO", "5", "/TN"]
    launcher = (tmp_path / "run-agent.cmd").read_text(encoding="utf-8")
    assert "app.desktop_agent run-due" in launcher
