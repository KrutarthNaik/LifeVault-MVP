from datetime import datetime, timezone
import hashlib
from io import BytesIO
import re
from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user, get_backup_user
from ..models import (
    BackupItem,
    BackupRetentionPolicy,
    BackupSnapshot,
    BackupSnapshotItem,
    Device,
    FileVersion,
    User,
)
from ..storage import get_storage
from ..security import decrypt_at_rest

router = APIRouter(prefix="/backups", tags=["Backup snapshots and history"])
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def normalize_logical_path(value: str) -> str:
    raw = str(value or "").replace("\\", "/").strip()
    if not raw or "\x00" in raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise HTTPException(status_code=422, detail="File path must be a non-empty relative path")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise HTTPException(status_code=422, detail="File path contains an unsafe parent component")
    normalized = "/".join(parts)
    if len(normalized) > 1000:
        raise HTTPException(status_code=422, detail="File path is too long")
    return normalized


def _mtime(value) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(float(value) / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise HTTPException(status_code=422, detail="mtime_ms must be a valid millisecond timestamp") from exc


def _latest_version(db: Session, owner_id: int, logical_path: str) -> FileVersion | None:
    return db.scalar(
        select(FileVersion)
        .where(FileVersion.owner_id == owner_id, FileVersion.logical_path == logical_path)
        .order_by(FileVersion.version_number.desc())
        .limit(1)
    )


def _version_json(version: FileVersion) -> dict:
    backup = version.backup_item_id
    return {
        "id": version.id,
        "logical_path": version.logical_path,
        "original_filename": version.original_filename,
        "version_number": version.version_number,
        "backup_id": backup,
        "content_type": version.backup_item.content_type if version.backup_item else "application/octet-stream",
        "client_encrypted": version.backup_item.client_encrypted if version.backup_item else False,
        "sha256": version.sha256,
        "size_bytes": version.size_bytes,
        "source_modified_at": version.source_modified_at,
        "is_deleted": version.is_deleted,
        "expired": version.expired_at is not None or (not version.is_deleted and backup is None),
        "created_at": version.created_at,
    }


def _snapshot_item_json(item: BackupSnapshotItem) -> dict:
    version = None
    if item.version_id:
        version = item.version_id
    return {
        "id": item.id,
        "logical_path": item.logical_path,
        "original_filename": item.original_filename,
        "action": item.action,
        "status": item.status,
        "version_id": version,
        "sha256": item.sha256,
        "size_bytes": item.size_bytes,
        "source_modified_at": item.source_modified_at,
        "failure_reason": item.failure_reason,
    }


def snapshot_upload_entry(
    db: Session,
    user: User,
    entry_id: int | None,
    digest: str,
    source_size_bytes: int | None,
) -> BackupSnapshotItem | None:
    if entry_id is None:
        return None
    entry = db.scalar(
        select(BackupSnapshotItem)
        .join(BackupSnapshot, BackupSnapshot.id == BackupSnapshotItem.snapshot_id)
        .where(BackupSnapshotItem.id == entry_id, BackupSnapshot.owner_id == user.id)
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Snapshot item not found")
    snapshot = db.get(BackupSnapshot, entry.snapshot_id)
    if snapshot.status != "in_progress":
        raise HTTPException(status_code=409, detail="Snapshot is no longer accepting uploads")
    if digest != entry.sha256 or source_size_bytes != entry.size_bytes:
        raise HTTPException(status_code=409, detail="Uploaded file does not match the snapshot manifest")
    if entry.status == "uploaded" and entry.version_id:
        return entry
    if entry.status not in {"pending", "failed"}:
        raise HTTPException(status_code=409, detail="Snapshot item is not waiting for an upload")
    return entry


def attach_file_version(db: Session, entry: BackupSnapshotItem, backup: BackupItem) -> FileVersion:
    if entry.status == "uploaded" and entry.version_id:
        return db.get(FileVersion, entry.version_id)
    latest = _latest_version(db, db.get(BackupSnapshot, entry.snapshot_id).owner_id, entry.logical_path)
    version = FileVersion(
        owner_id=db.get(BackupSnapshot, entry.snapshot_id).owner_id,
        logical_path=entry.logical_path,
        original_filename=entry.original_filename,
        version_number=(latest.version_number + 1) if latest else 1,
        backup_item_id=backup.id,
        sha256=entry.sha256,
        size_bytes=entry.size_bytes,
        source_modified_at=entry.source_modified_at,
    )
    backup.history_managed = True
    db.add(version)
    db.flush()
    entry.version_id = version.id
    entry.status = "uploaded"
    entry.failure_reason = None
    return version


def apply_retention(db: Session, owner_id: int) -> list[str]:
    policy = db.scalar(select(BackupRetentionPolicy).where(BackupRetentionPolicy.owner_id == owner_id))
    if not policy:
        return []
    if policy.max_snapshots > 0:
        snapshots = list(db.scalars(
            select(BackupSnapshot)
            .where(BackupSnapshot.owner_id == owner_id, BackupSnapshot.status == "completed")
            .order_by(BackupSnapshot.created_at.desc())
        ))
        for snapshot in snapshots[policy.max_snapshots:]:
            db.delete(snapshot)
        db.flush()
    if policy.max_versions_per_file <= 0:
        return []
    paths = list(db.scalars(select(FileVersion.logical_path).where(FileVersion.owner_id == owner_id).distinct()))
    storage_keys_to_delete: list[tuple[int, str]] = []
    for path in paths:
        versions = list(db.scalars(
            select(FileVersion)
            .where(FileVersion.owner_id == owner_id, FileVersion.logical_path == path)
            .order_by(FileVersion.version_number.desc())
        ))
        active_versions = [version for version in versions if version.expired_at is None]
        for version in active_versions[policy.max_versions_per_file:]:
            db.execute(
                BackupSnapshotItem.__table__.update()
                .where(BackupSnapshotItem.version_id == version.id)
                .values(version_id=None, status="expired")
            )
            backup_id = version.backup_item_id
            version.expired_at = datetime.now(timezone.utc)
            version.backup_item_id = None
            if backup_id:
                db.flush()
                referenced = db.scalar(select(func.count(FileVersion.id)).where(FileVersion.backup_item_id == backup_id)) or 0
                backup = db.get(BackupItem, backup_id)
                if not referenced and backup and backup.history_managed:
                    storage_keys_to_delete.append((backup.id, backup.storage_key))
                    db.delete(backup)
    db.flush()
    return [storage_key for _, storage_key in storage_keys_to_delete]


@router.post("/snapshots")
def create_snapshot(payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_backup_user)):
    manifest = payload.get("files")
    if not isinstance(manifest, list) or len(manifest) > 10000:
        raise HTTPException(status_code=422, detail="files must be a list containing at most 10000 entries")
    device_id = payload.get("device_id")
    if device_id is not None and not db.scalar(select(Device.id).where(Device.id == device_id, Device.owner_id == user.id)):
        raise HTTPException(status_code=404, detail="Device not found")
    normalized_entries = []
    paths: set[str] = set()
    for raw in manifest:
        if not isinstance(raw, dict):
            raise HTTPException(status_code=422, detail="Every manifest entry must be an object")
        logical_path = normalize_logical_path(raw.get("logical_path", raw.get("filename", "")))
        if logical_path in paths:
            raise HTTPException(status_code=422, detail=f"Duplicate path in manifest: {logical_path}")
        paths.add(logical_path)
        digest = str(raw.get("sha256", "")).lower()
        size_bytes = raw.get("size_bytes")
        if not _SHA256.fullmatch(digest) or isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes < 0:
            raise HTTPException(status_code=422, detail=f"Invalid hash or size for {logical_path}")
        filename = PurePosixPath(logical_path).name[:255] or "untitled"
        normalized_entries.append((logical_path, filename, digest, size_bytes, _mtime(raw.get("mtime_ms"))))

    snapshot = BackupSnapshot(
        owner_id=user.id,
        device_id=device_id,
        label=str(payload.get("label", "File backup"))[:200] or "File backup",
        status="in_progress",
        item_count=len(normalized_entries),
    )
    db.add(snapshot)
    db.flush()
    result = []
    for logical_path, filename, digest, size_bytes, modified_at in normalized_entries:
        current = _latest_version(db, user.id, logical_path)
        if current and not current.is_deleted and current.expired_at is None and current.sha256 == digest and current.size_bytes == size_bytes and current.backup_item_id:
            action, item_status, version_id = "unchanged", "unchanged", current.id
        else:
            action = "modified" if current and not current.is_deleted else "new"
            item_status, version_id = "pending", None
        item = BackupSnapshotItem(
            snapshot_id=snapshot.id,
            logical_path=logical_path,
            original_filename=filename,
            action=action,
            status=item_status,
            version_id=version_id,
            sha256=digest,
            size_bytes=size_bytes,
            source_modified_at=modified_at,
        )
        db.add(item)
        db.flush()
        result.append(_snapshot_item_json(item))
    db.commit()
    db.refresh(snapshot)
    return {"snapshot_id": snapshot.id, "status": snapshot.status, "items": result}


@router.get("/snapshots")
def list_snapshots(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    snapshots = db.scalars(
        select(BackupSnapshot).where(BackupSnapshot.owner_id == user.id).order_by(BackupSnapshot.created_at.desc())
    )
    return [{"id": s.id, "label": s.label, "status": s.status, "item_count": s.item_count, "created_at": s.created_at, "completed_at": s.completed_at} for s in snapshots]


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    snapshot = db.scalar(select(BackupSnapshot).where(BackupSnapshot.id == snapshot_id, BackupSnapshot.owner_id == user.id))
    if not snapshot:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    items = db.scalars(select(BackupSnapshotItem).where(BackupSnapshotItem.snapshot_id == snapshot.id).order_by(BackupSnapshotItem.logical_path))
    return {"id": snapshot.id, "label": snapshot.label, "status": snapshot.status, "created_at": snapshot.created_at, "completed_at": snapshot.completed_at, "items": [_snapshot_item_json(i) for i in items]}


@router.post("/snapshots/{snapshot_id}/items/{item_id}/failed")
def mark_snapshot_item_failed(snapshot_id: int, item_id: int, payload: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_backup_user)):
    item = db.scalar(
        select(BackupSnapshotItem)
        .join(BackupSnapshot, BackupSnapshot.id == BackupSnapshotItem.snapshot_id)
        .where(BackupSnapshot.id == snapshot_id, BackupSnapshot.owner_id == user.id, BackupSnapshotItem.id == item_id)
    )
    if not item or item.status not in {"pending", "failed"}:
        raise HTTPException(status_code=404, detail="Pending snapshot item not found")
    item.status = "failed"
    item.failure_reason = str(payload.get("reason", "Upload failed"))[:1000]
    db.commit()
    return {"id": item.id, "status": item.status, "failure_reason": item.failure_reason}


@router.post("/snapshots/{snapshot_id}/complete")
def complete_snapshot(snapshot_id: int, db: Session = Depends(get_db), user: User = Depends(get_backup_user)):
    snapshot = db.scalar(select(BackupSnapshot).where(BackupSnapshot.id == snapshot_id, BackupSnapshot.owner_id == user.id))
    if not snapshot:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    items = list(db.scalars(select(BackupSnapshotItem).where(BackupSnapshotItem.snapshot_id == snapshot.id)))
    unfinished = [item for item in items if item.status in {"pending", "failed"}]
    if unfinished:
        snapshot.status = "partial" if any(item.status == "uploaded" for item in items) else "failed"
        db.commit()
        raise HTTPException(status_code=409, detail={"message": "Snapshot contains failed or unfinished files", "pending": sum(i.status == "pending" for i in items), "failed": sum(i.status == "failed" for i in items)})
    snapshot.status = "completed"
    snapshot.completed_at = datetime.now(timezone.utc)
    db.commit()
    storage_keys = apply_retention(db, user.id)
    db.commit()
    for storage_key in storage_keys:
        get_storage().delete(storage_key)
    return {"snapshot_id": snapshot.id, "status": snapshot.status, "item_count": len(items), "completed_at": snapshot.completed_at}


@router.get("/files/current")
def list_current_files(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    paths = list(db.scalars(select(FileVersion.logical_path).where(FileVersion.owner_id == user.id).distinct()))
    result = []
    for path in paths:
        version = _latest_version(db, user.id, path)
        if version and not version.is_deleted and version.expired_at is None and version.backup_item_id:
            result.append(_version_json(version))
    return sorted(result, key=lambda item: item["logical_path"].lower())


@router.get("/files/history")
def file_history(logical_path: str = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    path = normalize_logical_path(logical_path)
    versions = db.scalars(
        select(FileVersion).where(FileVersion.owner_id == user.id, FileVersion.logical_path == path).order_by(FileVersion.version_number.desc())
    )
    return [_version_json(version) for version in versions]


@router.get("/versions/{version_id}/download")
def download_file_version(version_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    version = db.scalar(select(FileVersion).where(FileVersion.id == version_id, FileVersion.owner_id == user.id))
    if not version:
        raise HTTPException(status_code=404, detail="File version not found")
    if version.is_deleted or version.expired_at or not version.backup_item_id or not version.backup_item:
        raise HTTPException(status_code=410, detail="This file version is deleted or expired")
    item = version.backup_item
    storage = get_storage()
    if not storage.exists(item.storage_key):
        raise HTTPException(status_code=410, detail="The stored file is missing")
    try:
        data = decrypt_at_rest(storage.get(item.storage_key), PurePosixPath(item.storage_key).stem.encode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to decrypt this backup") from exc
    if not item.client_encrypted and hashlib.sha256(data).hexdigest() != item.sha256:
        raise HTTPException(status_code=500, detail="Integrity check failed: file checksum does not match")
    encoded_name = quote(version.original_filename, safe="")
    return StreamingResponse(BytesIO(data), media_type=item.content_type, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"})


@router.post("/versions/{version_id}/restore")
def restore_file_version(version_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    source = db.scalar(select(FileVersion).where(FileVersion.id == version_id, FileVersion.owner_id == user.id))
    if not source:
        raise HTTPException(status_code=404, detail="File version not found")
    if source.is_deleted or source.expired_at or not source.backup_item_id or not source.backup_item:
        raise HTTPException(status_code=410, detail="This file version is deleted or expired")
    snapshot = BackupSnapshot(owner_id=user.id, label=f"Restore version {source.version_number}: {source.original_filename}", status="completed", item_count=1, completed_at=datetime.now(timezone.utc))
    db.add(snapshot)
    db.flush()
    latest = _latest_version(db, user.id, source.logical_path)
    restored = FileVersion(owner_id=user.id, logical_path=source.logical_path, original_filename=source.original_filename,
        version_number=(latest.version_number + 1) if latest else 1, backup_item_id=source.backup_item_id,
        sha256=source.sha256, size_bytes=source.size_bytes, source_modified_at=source.source_modified_at)
    db.add(restored)
    db.flush()
    db.add(BackupSnapshotItem(snapshot_id=snapshot.id, logical_path=restored.logical_path, original_filename=restored.original_filename,
        action="restored", status="uploaded", version_id=restored.id, sha256=restored.sha256, size_bytes=restored.size_bytes,
        source_modified_at=restored.source_modified_at))
    db.commit()
    return {"snapshot_id": snapshot.id, "version": _version_json(restored)}


@router.post("/files/delete")
def tombstone_file(payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    path = normalize_logical_path(payload.get("logical_path", ""))
    current = _latest_version(db, user.id, path)
    if not current or current.is_deleted:
        raise HTTPException(status_code=404, detail="Current file not found")
    snapshot = BackupSnapshot(owner_id=user.id, label=f"Delete {PurePosixPath(path).name}", status="completed", item_count=1, completed_at=datetime.now(timezone.utc))
    db.add(snapshot)
    db.flush()
    tombstone = FileVersion(
        owner_id=user.id,
        logical_path=path,
        original_filename=current.original_filename,
        version_number=current.version_number + 1,
        backup_item_id=None,
        sha256=current.sha256,
        size_bytes=current.size_bytes,
        is_deleted=True,
    )
    db.add(tombstone)
    db.flush()
    db.add(BackupSnapshotItem(snapshot_id=snapshot.id, logical_path=path, original_filename=current.original_filename, action="deleted", status="deleted", version_id=tombstone.id, sha256=current.sha256, size_bytes=current.size_bytes))
    db.commit()
    return {"snapshot_id": snapshot.id, "version": _version_json(tombstone)}


@router.get("/retention")
def get_retention(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    policy = db.scalar(select(BackupRetentionPolicy).where(BackupRetentionPolicy.owner_id == user.id))
    return {"max_versions_per_file": policy.max_versions_per_file if policy else 0, "max_snapshots": policy.max_snapshots if policy else 0, "unlimited_when_zero": True}


@router.put("/retention")
def set_retention(payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    def bounded(name: str) -> int:
        value = payload.get(name, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 10000:
            raise HTTPException(status_code=422, detail=f"{name} must be between 0 and 10000 (0 means unlimited)")
        return value
    versions = bounded("max_versions_per_file")
    snapshots = bounded("max_snapshots")
    policy = db.scalar(select(BackupRetentionPolicy).where(BackupRetentionPolicy.owner_id == user.id))
    if not policy:
        policy = BackupRetentionPolicy(owner_id=user.id)
        db.add(policy)
    policy.max_versions_per_file = versions
    policy.max_snapshots = snapshots
    db.commit()
    storage_keys = apply_retention(db, user.id)
    db.commit()
    for storage_key in storage_keys:
        get_storage().delete(storage_key)
    return {"max_versions_per_file": versions, "max_snapshots": snapshots, "unlimited_when_zero": True}
