from pathlib import Path
from uuid import uuid4
import hashlib
import mimetypes
from io import BytesIO
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile
from tempfile import SpooledTemporaryFile
from datetime import datetime, timezone
from threading import Lock
from sqlalchemy.exc import IntegrityError
import json
import re
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status, Body
from fastapi.responses import StreamingResponse
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..config import settings
from ..database import get_db
from ..dependencies import get_current_user, get_backup_user
from ..models import BackupItem, Device, FileVersion, MigrationItem, MigrationSession, UploadSession, User
from ..schemas import BackupRead
from ..security import encrypt_at_rest, decrypt_at_rest
from ..storage import get_storage
from .file_history import attach_file_version, snapshot_upload_entry

router = APIRouter(prefix="/backups", tags=["Backups"])
ALLOWED_CATEGORIES = {"photos", "videos", "documents", "audio", "contacts", "calendar", "other"}
_upload_lock = Lock()


def _storage_path(storage_key: str) -> Path:
    root = Path(settings.storage_dir).resolve()
    path = (root / storage_key).resolve()
    if root not in path.parents:
        raise ValueError("Invalid storage key")
    return path


@router.post("", response_model=BackupRead, status_code=status.HTTP_201_CREATED)
async def upload_backup(
    file: UploadFile = File(...),
    category: str = Form(...),
    device_id: int | None = Form(default=None),
    plaintext_sha256: str | None = Form(default=None),
    client_encrypted: bool = Form(default=False),
    snapshot_item_id: int | None = Form(default=None),
    source_size_bytes: int | None = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_backup_user),
):
    category = category.lower().strip()
    if category not in ALLOWED_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"category must be one of: {', '.join(sorted(ALLOWED_CATEGORIES))}")
    if device_id is not None:
        device = db.scalar(select(Device).where(Device.id == device_id, Device.owner_id == user.id))
        if not device:
            raise HTTPException(status_code=404, detail="Device not found")
        device.last_seen_at = datetime.now(timezone.utc)
    data = await file.read(settings.max_upload_bytes + 1)
    if not data:
        raise HTTPException(status_code=400, detail="The selected file is empty")
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds the {settings.max_upload_mb} MB upload limit")
    safe_name = Path(file.filename or "untitled").name.replace("\x00", "")[:255] or "untitled"
    item_id = uuid4().hex
    digest = plaintext_sha256.lower().strip() if client_encrypted and plaintext_sha256 else hashlib.sha256(data).hexdigest()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise HTTPException(status_code=422, detail="plaintext_sha256 must be a 64-character SHA-256")
    snapshot_entry = snapshot_upload_entry(db, user, snapshot_item_id, digest, source_size_bytes)
    if snapshot_entry and snapshot_entry.status == "uploaded" and snapshot_entry.version_id:
        version = db.get(FileVersion, snapshot_entry.version_id)
        backup = db.get(BackupItem, version.backup_item_id) if version and version.backup_item_id else None
        if backup:
            await file.close()
            return backup
    # A repeated upload of the same bytes for this account reuses its existing
    # backup record, including when a client retries after a lost response.
    existing = db.scalar(select(BackupItem).where(
        BackupItem.owner_id == user.id,
        BackupItem.sha256 == digest,
        BackupItem.size_bytes == len(data),
    ).limit(1))
    if existing:
        if snapshot_entry:
            attach_file_version(db, snapshot_entry, existing)
            db.commit()
            db.refresh(existing)
        await file.close()
        return existing
    with _upload_lock:
        existing = db.scalar(select(BackupItem).where(
            BackupItem.owner_id == user.id,
            BackupItem.sha256 == digest,
            BackupItem.size_bytes == len(data),
        ).limit(1))
        if existing:
            if snapshot_entry:
                attach_file_version(db, snapshot_entry, existing)
                db.commit()
                db.refresh(existing)
            await file.close()
            return existing
        used_bytes = db.scalar(select(func.coalesce(func.sum(BackupItem.size_bytes), 0)).where(BackupItem.owner_id == user.id)) or 0
        if used_bytes + len(data) > settings.user_storage_quota_bytes:
            await file.close()
            raise HTTPException(status_code=413, detail=f"This upload would exceed your {settings.user_storage_quota_mb} MB storage quota")
        storage_key = f"{user.id}/{item_id}.lvault"
        encrypted = encrypt_at_rest(data, item_id.encode("utf-8"))
        storage = get_storage()
        try:
            storage.put(storage_key, encrypted)
        except Exception as exc:
            db.rollback()
            await file.close()
            raise HTTPException(status_code=503, detail="Backup storage is unavailable; no file version was recorded") from exc
        content_type = file.content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        item = BackupItem(
            owner_id=user.id,
            device_id=device_id,
            original_filename=safe_name,
            category=category,
            content_type=content_type,
            size_bytes=len(data),
            sha256=digest,
            storage_key=storage_key,
            encrypted_at_rest=True,
            client_encrypted=client_encrypted,
        )
        try:
            db.add(item)
            db.flush()
            if snapshot_entry:
                attach_file_version(db, snapshot_entry, item)
            db.commit()
            db.refresh(item)
        except IntegrityError:
            get_storage().delete(storage_key)
            db.rollback()
            existing = db.scalar(select(BackupItem).where(
                BackupItem.owner_id == user.id,
                BackupItem.sha256 == digest,
                BackupItem.size_bytes == len(data),
            ).limit(1))
            if existing:
                await file.close()
                return existing
            raise
        except Exception:
            get_storage().delete(storage_key)
            db.rollback()
            raise
    await file.close()
    return item


@router.post("/upload-sessions")
def create_upload_session(payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session_id = uuid4().hex
    storage_key = f"{user.id}/uploads/{session_id}"
    filename = Path(str(payload.get("filename", "untitled")).strip()).name[:255] or "untitled"
    category = str(payload.get("category", "other")).lower()
    plaintext_sha256 = payload.get("plaintext_sha256")
    client_encrypted = bool(payload.get("client_encrypted", False))
    if plaintext_sha256 is not None:
        plaintext_sha256 = str(plaintext_sha256).lower().strip()
        if len(plaintext_sha256) != 64:
            raise HTTPException(status_code=422, detail="plaintext_sha256 must be a 64-character SHA-256")
    chunk_bytes = int(payload.get("chunk_bytes", 5 * 1024 * 1024))
    if chunk_bytes < 64 * 1024 or chunk_bytes > settings.max_upload_bytes:
        raise HTTPException(status_code=422, detail="Invalid chunk size")
    if category not in ALLOWED_CATEGORIES:
        raise HTTPException(status_code=422, detail="Unknown category")
    session = UploadSession(
        id=session_id,
        owner_id=user.id,
        original_filename=filename,
        category=category,
        content_type=str(payload.get("content_type", "application/octet-stream")),
        size_bytes=int(payload.get("size_bytes", 0)),
        storage_key=storage_key,
        plaintext_sha256=plaintext_sha256,
        client_encrypted=client_encrypted,
        chunk_bytes=chunk_bytes,
        status="started",
    )
    db.add(session)
    db.commit()
    return {"upload_id": session_id, "status": "started", "chunk_bytes": chunk_bytes}


@router.get("/upload-sessions/{upload_id}")
def get_upload_session(upload_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = db.get(UploadSession, upload_id)
    if not session or session.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Upload session not found")
    storage = get_storage()
    chunks = []
    index = 0
    while storage.exists(f"{session.storage_key}/{index:08d}"):
        chunks.append(index)
        index += 1
    return {
        "upload_id": session.id,
        "status": session.status,
        "filename": session.original_filename,
        "category": session.category,
        "received_chunks": chunks,
        "chunk_bytes": session.chunk_bytes,
        "size_bytes": session.size_bytes,
        "plaintext_sha256": session.plaintext_sha256,
        "client_encrypted": session.client_encrypted,
    }


@router.get("/upload-sessions")
def list_upload_sessions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sessions = list(db.scalars(
        select(UploadSession)
        .where(UploadSession.owner_id == user.id)
        .where(UploadSession.status != "completed")
        .order_by(UploadSession.updated_at.desc())
    ))
    storage = get_storage()
    result = []
    for session in sessions:
        chunks = []
        index = 0
        while storage.exists(f"{session.storage_key}/{index:08d}"):
            chunks.append(index)
            index += 1
        result.append({
            "upload_id": session.id,
            "status": session.status,
            "filename": session.original_filename,
            "category": session.category,
            "received_chunks": chunks,
            "chunk_bytes": session.chunk_bytes,
            "updated_at": session.updated_at,
        })
    return result


@router.delete("/upload-sessions/{upload_id}", status_code=204)
def cancel_upload_session(upload_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = db.get(UploadSession, upload_id)
    if not session or session.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Upload session not found")
    storage = get_storage()
    index = 0
    while storage.exists(f"{session.storage_key}/{index:08d}"):
        storage.delete(f"{session.storage_key}/{index:08d}")
        index += 1
    db.delete(session)
    db.commit()


@router.put("/upload-sessions/{upload_id}/chunks/{chunk_index}")
async def upload_chunk(
    upload_id: str,
    chunk_index: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    session = db.get(UploadSession, upload_id)
    if not session or session.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Upload session not found")
    if chunk_index < 0:
        raise HTTPException(status_code=422, detail="Chunk index must be non-negative")
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Chunk exceeds the configured upload limit")
    get_storage().put(f"{session.storage_key}/{chunk_index:08d}", data)
    session.status = "uploading"
    session.updated_at = datetime.now(timezone.utc)
    db.commit()
    await file.close()
    return {"upload_id": upload_id, "chunk_index": chunk_index, "bytes_received": len(data)}


@router.post("/upload-sessions/{upload_id}/complete", response_model=BackupRead)
def complete_upload_session(
    upload_id: str,
    payload: dict = Body(default={}),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    session = db.get(UploadSession, upload_id)
    if not session or session.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Upload session not found")
    storage = get_storage()
    chunks = []
    chunk_index = 0
    while storage.exists(f"{session.storage_key}/{chunk_index:08d}"):
        chunks.append(storage.get(f"{session.storage_key}/{chunk_index:08d}"))
        chunk_index += 1
    if not chunks:
        raise HTTPException(status_code=409, detail="No upload chunks received")
    data = b"".join(chunks)
    uploaded_digest = hashlib.sha256(data).hexdigest()
    digest = session.plaintext_sha256 if session.client_encrypted and session.plaintext_sha256 else uploaded_digest
    if payload.get("sha256") and str(payload["sha256"]).lower() != (session.plaintext_sha256 if session.client_encrypted and session.plaintext_sha256 else uploaded_digest):
        raise HTTPException(status_code=409, detail="Client checksum does not match uploaded chunks")
    snapshot_item_id = payload.get("snapshot_item_id")
    source_size_bytes = payload.get("source_size_bytes")
    if snapshot_item_id is not None and (isinstance(snapshot_item_id, bool) or not isinstance(snapshot_item_id, int)):
        raise HTTPException(status_code=422, detail="snapshot_item_id must be an integer")
    if source_size_bytes is not None and (isinstance(source_size_bytes, bool) or not isinstance(source_size_bytes, int)):
        raise HTTPException(status_code=422, detail="source_size_bytes must be an integer")
    snapshot_entry = snapshot_upload_entry(db, user, snapshot_item_id, digest, source_size_bytes)
    if snapshot_entry and snapshot_entry.status == "uploaded" and snapshot_entry.version_id:
        version = db.get(FileVersion, snapshot_entry.version_id)
        backup = db.get(BackupItem, version.backup_item_id) if version and version.backup_item_id else None
        if backup:
            session.status = "completed"
            db.commit()
            return backup
    used_bytes = db.scalar(select(func.coalesce(func.sum(BackupItem.size_bytes), 0)).where(BackupItem.owner_id == user.id)) or 0
    if used_bytes + len(data) > settings.user_storage_quota_bytes:
        raise HTTPException(status_code=413, detail="Storage quota exceeded")
    existing = db.scalar(select(BackupItem).where(
        BackupItem.owner_id == user.id,
        BackupItem.sha256 == digest,
        BackupItem.size_bytes == len(data),
    ).limit(1))
    if existing:
        if session.client_encrypted:
            existing.client_encrypted = True
        if snapshot_entry:
            attach_file_version(db, snapshot_entry, existing)
        session.sha256 = digest
        session.status = "completed"
        session.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(existing)
        return existing
    item_id = uuid4().hex
    storage_key = f"{user.id}/{item_id}.lvault"
    encrypted = encrypt_at_rest(data, item_id.encode("utf-8"))
    storage.put(storage_key, encrypted)
    item = BackupItem(
        owner_id=user.id,
        original_filename=session.original_filename,
        category=session.category,
        content_type=session.content_type,
        size_bytes=len(data),
        sha256=digest,
        storage_key=storage_key,
        encrypted_at_rest=True,
        client_encrypted=session.client_encrypted,
    )
    try:
        db.add(item)
        db.flush()
        if snapshot_entry:
            attach_file_version(db, snapshot_entry, item)
        session.sha256 = digest
        session.size_bytes = len(data)
        session.status = "completed"
        session.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(item)
    except Exception:
        db.rollback()
        get_storage().delete(storage_key)
        raise
    for index in range(chunk_index):
        storage.delete(f"{session.storage_key}/{index:08d}")
    return item


@router.get("", response_model=list[BackupRead])
def list_backups(category: str | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = select(BackupItem).where(BackupItem.owner_id == user.id)
    if category:
        if category.lower() not in ALLOWED_CATEGORIES:
            raise HTTPException(status_code=422, detail="Unknown category")
        query = query.where(BackupItem.category == category.lower())
    return list(db.scalars(query.order_by(BackupItem.created_at.desc())))


@router.get("/summary")
def backup_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.execute(
        select(BackupItem.category, func.count(BackupItem.id), func.coalesce(func.sum(BackupItem.size_bytes), 0))
        .where(BackupItem.owner_id == user.id).group_by(BackupItem.category)
    ).all()
    by_category = {category: {"count": count, "size_bytes": size} for category, count, size in rows}
    total_count = sum(v["count"] for v in by_category.values())
    total_bytes = sum(v["size_bytes"] for v in by_category.values())
    latest = db.scalar(select(func.max(BackupItem.created_at)).where(BackupItem.owner_id == user.id))
    return {"total_items": total_count, "total_bytes": total_bytes, "quota_bytes": settings.user_storage_quota_bytes, "remaining_bytes": max(settings.user_storage_quota_bytes - total_bytes, 0), "by_category": by_category, "latest_backup_at": latest}


def _verify_item(item: BackupItem) -> tuple[bool, str | None]:
    storage = get_storage()
    if not storage.exists(item.storage_key):
        return False, "stored file is missing"
    try:
        plaintext = decrypt_at_rest(storage.get(item.storage_key), Path(item.storage_key).stem.encode("utf-8"))
    except Exception:
        return False, "unable to decrypt with the current storage key"
    if item.client_encrypted:
        return True, None
    if not item.client_encrypted and hashlib.sha256(plaintext).hexdigest() != item.sha256:
        return False, "checksum mismatch"
    return True, None


@router.post("/readiness")
def recovery_readiness(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = list(db.scalars(select(BackupItem).where(BackupItem.owner_id == user.id)))
    checked = []
    verified = 0
    for item in items:
        valid, reason = _verify_item(item)
        item.verification_status = "verified" if valid else "failed"
        item.last_verified_at = datetime.now(timezone.utc)
        if valid:
            verified += 1
        checked.append({"backup_id": item.id, "filename": item.original_filename, "verified": valid, "reason": reason})
    db.commit()
    missing = len(items) - verified
    if not items:
        status_name = "empty"
    elif missing == 0:
        status_name = "ready"
    elif verified == 0:
        status_name = "not_ready"
    else:
        status_name = "partial"
    latest = db.scalar(select(func.max(BackupItem.created_at)).where(BackupItem.owner_id == user.id))
    return {
        "status": status_name,
        "total_items": len(items),
        "verified_items": verified,
        "failed_items": missing,
        "latest_backup_at": latest,
        "items": checked,
    }


@router.get("/migration-plan")
def migration_plan(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    device_count = db.scalar(select(func.count(Device.id)).where(Device.owner_id == user.id)) or 0
    return {
        "account_setup": "complete",
        "device_registration": "complete" if device_count else "recommended",
        "backup_inventory": "available",
        "platforms": [
            {"platform": "Android", "supported": True, "capabilities": ["selected files", "restore", "integrity verification"]},
            {"platform": "iOS", "supported": False, "capabilities": ["planned native permission adapter"]},
            {"platform": "Windows", "supported": False, "capabilities": ["planned desktop sync agent"]},
            {"platform": "macOS", "supported": False, "capabilities": ["planned desktop sync agent"]},
        ],
        "recommendation": "Start with Android or the web dashboard. iOS and desktop migration require platform-specific clients.",
    }


@router.get("/export")
def export_verified_backups(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = list(db.scalars(select(BackupItem).where(BackupItem.owner_id == user.id)))
    archive = SpooledTemporaryFile(max_size=16 * 1024 * 1024, mode="w+b")
    exported = 0
    with ZipFile(archive, "w", ZIP_DEFLATED) as zip_file:
        used_names: set[str] = set()
        for item in items:
            valid, _ = _verify_item(item)
            if not valid:
                continue
            storage = get_storage()
            plaintext = decrypt_at_rest(storage.get(item.storage_key), Path(item.storage_key).stem.encode("utf-8"))
            name = Path(item.original_filename).name or "untitled"
            base = name
            counter = 1
            while name.lower() in used_names:
                stem = Path(base).stem
                suffix = Path(base).suffix
                name = f"{stem}-{counter}{suffix}"
                counter += 1
            used_names.add(name.lower())
            zip_file.writestr(name, plaintext)
            exported += 1
    if exported == 0:
        archive.close()
        raise HTTPException(status_code=409, detail="No verified backups are available to export")
    archive.seek(0)
    headers = {"Content-Disposition": "attachment; filename*=UTF-8''lifevault-local-backup.zip"}
    return StreamingResponse(archive, media_type="application/zip", headers=headers)


@router.get("/encrypted-local-export")
def export_encrypted_local_backup(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = list(db.scalars(select(BackupItem).where(BackupItem.owner_id == user.id)))
    archive = SpooledTemporaryFile(max_size=16 * 1024 * 1024, mode="w+b")
    manifest_items = []
    with ZipFile(archive, "w", ZIP_DEFLATED) as zip_file:
        for item in items:
            storage = get_storage()
            if not storage.exists(item.storage_key):
                continue
            archive_name = f"encrypted/{item.id}-{Path(item.original_filename).name}.lvault"
            zip_file.writestr(archive_name, storage.get(item.storage_key))
            manifest_items.append({
                "backup_id": item.id,
                "filename": item.original_filename,
                "category": item.category,
                "size_bytes": item.size_bytes,
                "sha256": item.sha256,
                "encrypted_blob": archive_name,
                "encrypted_at_rest": True,
            })
    with ZipFile(archive, "a", ZIP_DEFLATED) as zip_file:
        zip_file.writestr("manifest.json", json.dumps({
            "format": "lifevault-encrypted-local-backup-v1",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "items": manifest_items,
        }, indent=2))
    if not manifest_items:
        archive.close()
        raise HTTPException(status_code=409, detail="No stored backups are available for a local encrypted export")
    archive.seek(0)
    headers = {"Content-Disposition": "attachment; filename*=UTF-8''lifevault-encrypted-local-backup.zip"}
    return StreamingResponse(archive, media_type="application/zip", headers=headers)


@router.get("/migration-sessions")
def list_migration_sessions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sessions = list(db.scalars(
        select(MigrationSession)
        .where(MigrationSession.owner_id == user.id)
        .order_by(MigrationSession.started_at.desc())
    ))
    return [
        {
            "id": session.id,
            "source_platform": session.source_platform,
            "destination_platform": session.destination_platform,
            "status": session.status,
            "current_step": session.current_step,
            "started_at": session.started_at,
            "completed_at": session.completed_at,
            "report": json.loads(session.report) if session.report else {},
        }
        for session in sessions
    ]


@router.get("/{backup_id}/download")
def download_backup(backup_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.scalar(select(BackupItem).where(BackupItem.id == backup_id, BackupItem.owner_id == user.id))
    if not item:
        raise HTTPException(status_code=404, detail="Backup not found")
    storage = get_storage()
    if not storage.exists(item.storage_key):
        raise HTTPException(status_code=410, detail="The stored file is missing")
    try:
        plaintext = decrypt_at_rest(storage.get(item.storage_key), Path(item.storage_key).stem.encode("utf-8"))
    except Exception:
        raise HTTPException(status_code=500, detail="Unable to decrypt this backup. Check the storage encryption key.")
    if not item.client_encrypted and hashlib.sha256(plaintext).hexdigest() != item.sha256:
        raise HTTPException(status_code=500, detail="Integrity check failed: file checksum does not match")
    encoded_name = quote(item.original_filename, safe="")
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"}
    return StreamingResponse(BytesIO(plaintext), media_type=item.content_type, headers=headers)


@router.post("/{backup_id}/verify")
def verify_backup(backup_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.scalar(select(BackupItem).where(BackupItem.id == backup_id, BackupItem.owner_id == user.id))
    if not item:
        raise HTTPException(status_code=404, detail="Backup not found")
    valid, reason = _verify_item(item)
    item.verification_status = "verified" if valid else "failed"
    item.last_verified_at = datetime.now(timezone.utc)
    db.commit()
    result = {"backup_id": backup_id, "verified": valid, "sha256": item.sha256}
    if reason:
        result["reason"] = reason
    return result


@router.delete("/{backup_id}", status_code=204)
def delete_backup(backup_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.scalar(select(BackupItem).where(BackupItem.id == backup_id, BackupItem.owner_id == user.id))
    if not item:
        raise HTTPException(status_code=404, detail="Backup not found")
    if item.history_managed:
        raise HTTPException(status_code=409, detail="This file is retained by snapshot history. Delete the current path instead to keep prior versions recoverable.")
    get_storage().delete(item.storage_key)
    db.delete(item)
    db.commit()
