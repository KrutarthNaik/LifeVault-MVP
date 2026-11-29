import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..models import BackupItem, MigrationItem, MigrationSession, User

router = APIRouter(prefix="/backups", tags=["Restore and migration"])
ALLOWED_CATEGORIES = {"photos", "videos", "documents", "audio", "contacts", "calendar", "other"}
ALLOWED_PLATFORMS = {"vault", "android", "ios", "windows", "macos", "ipados"}


def item_json(item: MigrationItem) -> dict:
    return {"id": item.id, "backup_id": item.backup_id, "category": item.category,
        "original_name": item.original_name, "sha256": item.sha256,
        "result_sha256": item.result_sha256, "status": item.status,
        "operation": item.operation, "destination_path": item.destination_path,
        "reason": item.reason, "created_at": item.created_at}


def owned_session(db: Session, session_id: int, user: User) -> MigrationSession:
    session = db.scalar(select(MigrationSession).where(MigrationSession.id == session_id, MigrationSession.owner_id == user.id))
    if not session:
        raise HTTPException(status_code=404, detail="Migration session not found")
    return session


def refresh_status(db: Session, session: MigrationSession) -> None:
    items = list(db.scalars(select(MigrationItem).where(MigrationItem.session_id == session.id, MigrationItem.owner_id == session.owner_id)))
    statuses = [item.status for item in items]
    if items and all(status == "restored" for status in statuses):
        session.status = "completed"
        session.current_step = 5
        session.completed_at = datetime.now(timezone.utc)
    elif any(status == "pending" for status in statuses):
        session.status = "in_progress"
        session.current_step = 3 if any(status in {"exported", "restored"} for status in statuses) else 1
        session.completed_at = None
    elif any(status == "failed" for status in statuses):
        session.status = "partial" if any(status in {"exported", "restored"} for status in statuses) else "failed"
        session.completed_at = None
    elif any(status == "exported" for status in statuses):
        session.status = "awaiting_import"
        session.current_step = 4
        session.completed_at = None
    elif any(status == "unsupported" for status in statuses):
        session.status = "partial"
        session.completed_at = None
    else:
        session.status = "preparing"
        session.completed_at = None


def session_json(db: Session, session: MigrationSession) -> dict:
    items = db.scalars(select(MigrationItem).where(MigrationItem.session_id == session.id, MigrationItem.owner_id == session.owner_id).order_by(MigrationItem.id))
    return {"id": session.id, "source_platform": session.source_platform,
        "destination_platform": session.destination_platform, "status": session.status,
        "current_step": session.current_step, "started_at": session.started_at,
        "completed_at": session.completed_at, "items": [item_json(item) for item in items]}


@router.post("/migration-sessions")
def start_migration_session(payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    source = str(payload.get("source_platform", "vault")).strip().lower()
    destination = str(payload.get("destination_platform", "")).strip().lower()
    if source not in ALLOWED_PLATFORMS or destination not in ALLOWED_PLATFORMS:
        raise HTTPException(status_code=422, detail="Source/destination must be a supported LifeVault platform")
    backup_ids = payload.get("backup_ids", [])
    categories = payload.get("categories", [])
    if not isinstance(backup_ids, list) or not backup_ids or len(backup_ids) > 1000 or any(not isinstance(i, int) or isinstance(i, bool) for i in backup_ids):
        raise HTTPException(status_code=422, detail="Select one to 1000 backed-up file IDs")
    if not isinstance(categories, list) or any(category not in ALLOWED_CATEGORIES for category in categories):
        raise HTTPException(status_code=422, detail="categories contains an unsupported file category")
    if len(set(backup_ids)) != len(backup_ids):
        raise HTTPException(status_code=422, detail="backup_ids must be unique")
    backups = list(db.scalars(select(BackupItem).where(BackupItem.owner_id == user.id, BackupItem.id.in_(backup_ids)).order_by(BackupItem.id)))
    if len(backups) != len(backup_ids):
        raise HTTPException(status_code=404, detail="One or more selected backups were not found")
    if categories:
        backups = [backup for backup in backups if backup.category in categories]
    if not backups:
        raise HTTPException(status_code=422, detail="No selected files match the chosen categories")
    session = MigrationSession(owner_id=user.id, source_platform=source, destination_platform=destination, status="in_progress", current_step=1)
    db.add(session)
    db.flush()
    for backup in backups:
        db.add(MigrationItem(owner_id=user.id, session_id=session.id, source_platform=source,
            destination_platform=destination, category=backup.category, original_name=backup.original_filename,
            backup_id=backup.id, sha256=backup.sha256, status="pending"))
    db.commit()
    db.refresh(session)
    return session_json(db, session)


@router.get("/migration-sessions/{session_id}")
def get_migration_session(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return session_json(db, owned_session(db, session_id, user))


@router.post("/migration-sessions/{session_id}/items/{item_id}/result")
def record_migration_result(session_id: int, item_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = owned_session(db, session_id, user)
    item = db.scalar(select(MigrationItem).where(MigrationItem.id == item_id, MigrationItem.session_id == session.id, MigrationItem.owner_id == user.id))
    if not item:
        raise HTTPException(status_code=404, detail="Migration item not found")
    if item.status == "restored":
        raise HTTPException(status_code=409, detail="This item is already confirmed at the destination")
    status_name = str(payload.get("status", "")).lower()
    operation = str(payload.get("operation", "")).lower()
    if status_name not in {"exported", "restored", "failed", "unsupported"}:
        raise HTTPException(status_code=422, detail="status must be exported, restored, failed, or unsupported")
    if status_name in {"exported", "restored"}:
        digest = str(payload.get("sha256", "")).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or not item.sha256 or digest != item.sha256:
            raise HTTPException(status_code=409, detail="Restore checksum does not match the selected backup")
        if status_name == "exported" and operation != "verified_download":
            raise HTTPException(status_code=422, detail="Export requires operation=verified_download")
        if status_name == "restored" and operation not in {"file_written", "user_confirmed_import"}:
            raise HTTPException(status_code=422, detail="Restore requires a verified file write or explicit destination import confirmation")
        item.result_sha256 = digest
        item.reason = str(payload.get("reason", ""))[:1000] or (
            "Verified file export initiated; place or import it on the destination before confirming." if status_name == "exported"
            else "Destination write/import was confirmed by the restore client or user.")
    else:
        item.result_sha256 = None
        item.reason = str(payload.get("reason", "Operation failed or is unsupported"))[:1000]
    item.status = status_name
    item.operation = operation or None
    item.destination_path = str(payload.get("destination_path", ""))[:1000] or None
    refresh_status(db, session)
    db.commit()
    db.refresh(item)
    return {"item": item_json(item), "session_status": session.status}


@router.post("/migration-sessions/{session_id}/items")
def record_migration_item(session_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = owned_session(db, session_id, user)
    backup_id = payload.get("backup_id")
    backup = db.scalar(select(BackupItem).where(BackupItem.id == backup_id, BackupItem.owner_id == user.id)) if isinstance(backup_id, int) else None
    if not backup:
        raise HTTPException(status_code=422, detail="A valid owned backup_id is required")
    item = MigrationItem(owner_id=user.id, session_id=session.id, source_platform=session.source_platform,
        destination_platform=session.destination_platform, category=backup.category, original_name=backup.original_filename,
        backup_id=backup.id, sha256=backup.sha256, status="pending")
    db.add(item)
    refresh_status(db, session)
    db.commit()
    db.refresh(item)
    return item_json(item)


@router.post("/migration-sessions/{session_id}/complete")
def complete_migration_session(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = owned_session(db, session_id, user)
    refresh_status(db, session)
    db.commit()
    if session.status != "completed":
        counts = dict(db.execute(select(MigrationItem.status, func.count(MigrationItem.id)).where(
            MigrationItem.owner_id == user.id, MigrationItem.session_id == session.id).group_by(MigrationItem.status)).all())
        raise HTTPException(status_code=409, detail={"message": "Migration cannot complete until every selected file is restored at the destination", "status": session.status, "items": counts})
    return {"id": session.id, "status": session.status, "completed_at": session.completed_at}


@router.get("/migration-sessions/{session_id}/summary")
def migration_item_summary(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = owned_session(db, session_id, user)
    rows = db.execute(select(MigrationItem.status, func.count(MigrationItem.id)).where(
        MigrationItem.owner_id == user.id, MigrationItem.session_id == session.id).group_by(MigrationItem.status)).all()
    by_status = {name: count for name, count in rows}
    return {"session_id": session.id, "source_platform": session.source_platform, "destination_platform": session.destination_platform,
        "status": session.status, "total_items": sum(by_status.values()), "restored": by_status.get("restored", 0),
        "exported": by_status.get("exported", 0), "failed": by_status.get("failed", 0),
        "unsupported": by_status.get("unsupported", 0), "pending": by_status.get("pending", 0)}
