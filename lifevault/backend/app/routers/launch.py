import hashlib
import json
import base64
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update, or_
from sqlalchemy.orm import Session
from io import BytesIO

from ..config import settings
from ..database import get_db
from ..dependencies import get_current_user, get_desktop_agent
from ..models import (
    BackupItem,
    BackupLocation,
    DesktopMigrationSchedule,
    DesktopBackupAgent,
    MigrationItem,
    MigrationSession,
    RecoveryDrill,
    User,
)
from ..security import decrypt_at_rest
from ..report_signing import sign_payload, trusted_public_key
from ..report_signing import canonical_json
from ..storage import get_storage

router = APIRouter(prefix="/launch", tags=["Launch recovery assurance"])


def _latest_location(db: Session, owner_id: int, location: str) -> BackupLocation | None:
    return db.scalar(
        select(BackupLocation)
        .where(BackupLocation.owner_id == owner_id, BackupLocation.location == location)
        .order_by(BackupLocation.recorded_at.desc())
        .limit(1)
    )


def _record_location(db: Session, owner_id: int, location: str, status: str, detail: str) -> None:
    db.add(BackupLocation(owner_id=owner_id, location=location, status=status, detail=detail))
    db.commit()


@router.get("/status")
def launch_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = list(db.scalars(select(BackupItem).where(BackupItem.owner_id == user.id)))
    verified = 0
    failed_items = []
    for item in items:
        storage = get_storage()
        valid = False
        reason = "stored file is missing"
        if storage.exists(item.storage_key):
            try:
                plaintext = decrypt_at_rest(storage.get(item.storage_key), Path(item.storage_key).stem.encode("utf-8"))
                if item.client_encrypted:
                    continue
                valid = item.client_encrypted or hashlib.sha256(plaintext).hexdigest() == item.sha256
                reason = None if valid else "checksum mismatch"
            except Exception:
                reason = "unable to decrypt"
        if valid:
            verified += 1
        else:
            failed_items.append({"backup_id": item.id, "filename": item.original_filename, "reason": reason})

    cloud = {
        "name": "Cloud vault",
        "present": bool(items),
        "verified": bool(items) and verified == len(items),
        "detail": f"{verified} of {len(items)} files verified" if items else "No backups uploaded",
    }
    local = _latest_location(db, user.id, "local")
    local_status = {
        "name": "Local encrypted copy",
        "present": bool(local and local.status == "verified"),
        "verified": bool(local and local.status == "verified"),
        "detail": local.detail if local else "No local encrypted export has been verified",
    }
    kit = _latest_location(db, user.id, "recovery_kit")
    kit_status = {
        "name": "Offline recovery kit",
        "present": bool(kit and kit.status == "verified"),
        "verified": bool(kit and kit.status == "verified"),
        "detail": kit.detail if kit else "Recovery kit has not been saved and confirmed",
    }

    components = []
    score = 0
    if items:
        content_score = round((verified / len(items)) * 40)
        score += content_score
        components.append({"name": "Verified backup contents", "score": content_score, "maximum": 40})
    else:
        components.append({"name": "Verified backup contents", "score": 0, "maximum": 40})
    if cloud["verified"]:
        score += 30
    components.append({"name": "Cloud copy", "score": 30 if cloud["verified"] else 0, "maximum": 30})
    if local_status["verified"]:
        score += 15
    components.append({"name": "Local copy", "score": 15 if local_status["verified"] else 0, "maximum": 15})
    if kit_status["verified"]:
        score += 15
    components.append({"name": "Offline recovery kit", "score": 15 if kit_status["verified"] else 0, "maximum": 15})

    if score >= 85:
        status_name = "Ready"
    elif score >= 45:
        status_name = "Partial"
    else:
        status_name = "At risk"

    reasons = []
    if not items:
        reasons.append("Upload at least one important file")
    if failed_items:
        reasons.append(f"{len(failed_items)} backup item(s) need re-verification")
    if not local_status["verified"]:
        reasons.append("Download and verify a local encrypted backup")
    if not kit_status["verified"]:
        reasons.append("Create and confirm an offline recovery kit")
    return {
        "score": score,
        "status": status_name,
        "locations": [cloud, local_status, kit_status],
        "components": components,
        "failed_items": failed_items,
        "reasons": reasons,
        "calculated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/local-export-confirm")
def confirm_local_export(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = list(db.scalars(select(BackupItem).where(BackupItem.owner_id == user.id)))
    if not items:
        raise HTTPException(status_code=409, detail="Create at least one cloud backup before confirming a local copy")
    detail = f"{len(items)} encrypted backup item(s) downloaded at {datetime.now(timezone.utc).isoformat()}"
    _record_location(db, user.id, "local", "verified", detail)
    return {"location": "local", "status": "verified", "detail": detail}


@router.post("/recovery-kit-confirm")
def confirm_recovery_kit(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    detail = f"Offline recovery kit confirmed at {datetime.now(timezone.utc).isoformat()}"
    _record_location(db, user.id, "recovery_kit", "verified", detail)
    return {"location": "recovery_kit", "status": "verified", "detail": detail}


@router.post("/drills/start")
def start_recovery_drill(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    drill = RecoveryDrill(owner_id=user.id, status="started", current_step=1)
    db.add(drill)
    db.commit()
    db.refresh(drill)
    return {
        "id": drill.id,
        "status": drill.status,
        "current_step": 1,
        "steps": [
            {"step": 1, "title": "Open recovery mode", "instruction": "Use a new browser or device and sign in with the LifeVault account."},
            {"step": 2, "title": "Verify your identity", "instruction": "Confirm the account password or emergency recovery code."},
            {"step": 3, "title": "Choose test files", "instruction": "Select a few non-sensitive backups to restore."},
            {"step": 4, "title": "Restore and verify", "instruction": "Download each test file and compare its checksum or open it successfully."},
            {"step": 5, "title": "Record the drill", "instruction": "Complete the drill to issue a dated recovery certificate."},
        ],
    }


@router.post("/drills/{drill_id}/complete")
def complete_recovery_drill(
    drill_id: int,
    payload: dict = Body(default={}),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    drill = db.scalar(select(RecoveryDrill).where(
        RecoveryDrill.id == drill_id,
        RecoveryDrill.owner_id == user.id,
    ))
    if not drill:
        raise HTTPException(status_code=404, detail="Recovery drill not found")
    backup_ids = payload.get("backup_ids")
    if not isinstance(backup_ids, list) or not backup_ids:
        raise HTTPException(status_code=422, detail="backup_ids must contain at least one backup")
    verified_items = []
    for backup_id in backup_ids:
        if isinstance(backup_id, bool):
            continue
        try:
            backup_id = int(backup_id)
        except (TypeError, ValueError):
            continue
        item = db.scalar(select(BackupItem).where(
            BackupItem.id == backup_id,
            BackupItem.owner_id == user.id,
        ))
        if not item:
            continue
        storage = get_storage()
        try:
            plaintext = decrypt_at_rest(storage.get(item.storage_key), Path(item.storage_key).stem.encode("utf-8"))
            if hashlib.sha256(plaintext).hexdigest() == item.sha256:
                verified_items.append(item.id)
        except Exception:
            continue
    if not verified_items:
        raise HTTPException(status_code=409, detail="No selected backup could be decrypted and checksum-verified")
    tested_items = len(verified_items)
    completed_at = datetime.now(timezone.utc)
    certificate = {
        "certificate": f"LV-DRILL-{drill_id}-{completed_at.strftime('%Y%m%d%H%M%S')}",
        "account_email": user.email,
        "completed_at": completed_at.isoformat(),
        "tested_items": tested_items,
        "original_device_available": False,
        "result": "passed" if tested_items > 0 else "incomplete",
        "limitations": "This drill validates selected files and account recovery; it does not test unavailable platform-private data.",
    }
    drill.status = "completed" if tested_items > 0 else "incomplete"
    drill.current_step = 5
    drill.tested_items = tested_items
    drill.completed_at = completed_at
    drill.certificate = json.dumps(certificate)
    db.commit()
    return {"drill_id": drill.id, "status": drill.status, "certificate": certificate}


@router.get("/migration-report/{session_id}")
def migration_report(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = db.scalar(select(MigrationSession).where(
        MigrationSession.id == session_id, MigrationSession.owner_id == user.id))
    if not session:
        raise HTTPException(status_code=404, detail="Migration session not found")
    items = list(db.scalars(select(MigrationItem).where(
        MigrationItem.owner_id == user.id, MigrationItem.session_id == session.id).order_by(MigrationItem.id)))
    if session.status == "completed" and (not items or any(
        item.status != "restored" or not item.sha256 or item.result_sha256 != item.sha256 for item in items
    )):
        session.status = "legacy_unverified"
        session.completed_at = None
        db.commit()
    counts = {name: sum(item.status == name for item in items)
        for name in ("restored", "exported", "failed", "unsupported", "pending")}
    verified_items = [{"id": item.id, "backup_id": item.backup_id, "filename": item.original_name,
        "category": item.category, "sha256": item.sha256, "result_sha256": item.result_sha256,
        "status": item.status, "operation": item.operation, "destination_path": item.destination_path,
        "reason": item.reason}
        for item in items if item.sha256 and item.result_sha256 == item.sha256 and item.status in {"exported", "restored"}]
    verified_ids = {item["id"] for item in verified_items}
    unverified_items = [{"id": item.id, "filename": item.original_name, "status": item.status,
        "reason": item.reason or "The destination operation has not been verified."}
        for item in items if item.id not in verified_ids]
    payload = {
        "report_type": "LifeVault restore and migration report",
        "version": "2",
        "session_id": session.id,
        "account": user.email,
        "source_platform": session.source_platform,
        "destination_platform": session.destination_platform,
        "status": session.status,
        "started_at": session.started_at.isoformat(),
        "completed_at": session.completed_at.isoformat() if session.completed_at else None,
        "item_counts": counts,
        "steps": [
            {"step": 1, "name": "Source selection", "status": "completed" if items else "not_started", "items": len(items)},
            {"step": 2, "name": "Download and integrity verification", "status": "completed" if len(verified_items) == len(items) and items else "incomplete", "verified_items": len(verified_items)},
            {"step": 3, "name": "Destination export", "status": "completed" if counts["exported"] + counts["restored"] == len(items) and items else "partial" if counts["exported"] or counts["restored"] else "not_started", "exported": counts["exported"] + counts["restored"]},
            {"step": 4, "name": "Destination write or import", "status": "completed" if counts["restored"] == len(items) and items else "awaiting_user" if counts["exported"] else "incomplete", "confirmed": counts["restored"]},
            {"step": 5, "name": "Migration completion", "status": "completed" if session.status == "completed" else "not_completed"},
        ],
        "verified_items": verified_items,
        "unverified_items": unverified_items,
        "remaining_user_steps": [
            "Exported files must be placed in the selected destination and explicitly confirmed.",
            "VCF contacts and ICS calendars must be imported and confirmed in the destination contacts/calendar application.",
        ] if counts["exported"] else [],
        "limitations": [
            "LifeVault cannot confirm native contacts/calendar import from a browser; exported VCF/ICS files require user import confirmation.",
            "System settings and app-private data require platform-native APIs and are not restored by this workflow.",
            "Old session records without checksum-verified per-item outcomes are reported as legacy_unverified.",
        ],
    }
    signed = sign_payload(payload)
    content = json.dumps(signed, indent=2).encode("utf-8")
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''lifevault-migration-report-{session.id}.json"}
    return StreamingResponse(BytesIO(content), media_type="application/json", headers=headers)


@router.post("/migration-report/verify")
def verify_migration_report(payload: dict = Body(...)):
    try:
        public_key = trusted_public_key()
        signature = base64.b64decode(payload["signature"], validate=True)
        public_key.verify(signature, canonical_json(payload["payload"]))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid LifeVault report signature") from exc
    return {"verified": True, "signature_algorithm": "Ed25519"}


def _schedule_json(schedule: DesktopMigrationSchedule) -> dict:
    agent = schedule.agent
    online = bool(agent and agent.enabled and agent.last_seen_at and (datetime.now(timezone.utc) - (agent.last_seen_at.replace(tzinfo=timezone.utc) if agent.last_seen_at.tzinfo is None else agent.last_seen_at)).total_seconds() < 600)
    return {"id": schedule.id, "session_id": schedule.session_id, "agent_id": schedule.agent_id,
        "agent_name": agent.name if agent else None, "agent_online": online, "platform": schedule.platform,
        "folder_path": schedule.folder_path, "interval_hours": schedule.interval_hours,
        "exclusions": json.loads(schedule.exclusions or "[]"), "enabled": schedule.enabled,
        "run_status": schedule.run_status, "last_error": schedule.last_error,
        "last_files_scanned": schedule.last_files_scanned, "last_files_uploaded": schedule.last_files_uploaded,
        "last_files_unchanged": schedule.last_files_unchanged, "next_run_at": schedule.next_run_at,
        "last_run_at": schedule.last_run_at}


@router.post("/desktop-agents/enroll")
def enroll_desktop_agent(payload: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    platform = str(payload.get("platform", "")).lower().strip()
    if platform not in {"windows", "macos"}:
        raise HTTPException(status_code=422, detail="Desktop agent platform must be Windows or macOS")
    credential = secrets.token_urlsafe(48)
    agent = DesktopBackupAgent(owner_id=user.id, name=str(payload.get("name", "LifeVault desktop")).strip()[:120] or "LifeVault desktop",
        platform=platform, credential_hash=hashlib.sha256(credential.encode("utf-8")).hexdigest(), enabled=True)
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return {"id": agent.id, "name": agent.name, "platform": agent.platform, "agent_token": credential,
        "install_command": f"python -m app.desktop_agent install --agent-id {agent.id} --platform {agent.platform} --api-url <API_BASE_URL>"}


@router.get("/desktop-agents")
def list_desktop_agents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agents = db.scalars(select(DesktopBackupAgent).where(DesktopBackupAgent.owner_id == user.id).order_by(DesktopBackupAgent.created_at.desc()))
    return [{"id": a.id, "name": a.name, "platform": a.platform, "enabled": a.enabled, "last_seen_at": a.last_seen_at,
        "online": bool(a.enabled and a.last_seen_at and (datetime.now(timezone.utc) - (a.last_seen_at.replace(tzinfo=timezone.utc) if a.last_seen_at.tzinfo is None else a.last_seen_at)).total_seconds() < 600)} for a in agents]


@router.delete("/desktop-agents/{agent_id}")
def revoke_desktop_agent(agent_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = db.scalar(select(DesktopBackupAgent).where(DesktopBackupAgent.id == agent_id, DesktopBackupAgent.owner_id == user.id))
    if not agent:
        raise HTTPException(status_code=404, detail="Desktop agent not found")
    agent.enabled = False
    db.execute(update(DesktopMigrationSchedule).where(DesktopMigrationSchedule.agent_id == agent.id).values(enabled=False, run_status="paused", lease_until=None))
    db.commit()
    return {"id": agent.id, "enabled": False}


@router.post("/desktop-agent/revoke")
def revoke_own_desktop_agent(db: Session = Depends(get_db), agent: DesktopBackupAgent = Depends(get_desktop_agent)):
    agent.enabled = False
    db.execute(update(DesktopMigrationSchedule).where(DesktopMigrationSchedule.agent_id == agent.id).values(enabled=False, run_status="paused", lease_until=None))
    db.commit()
    return {"id": agent.id, "enabled": False}


@router.post("/desktop-migration/schedules")
def create_desktop_migration_schedule(payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    platform = str(payload.get("platform", "")).strip().lower()
    if platform not in {"windows", "macos"}:
        raise HTTPException(status_code=422, detail="Desktop platform must be Windows or macOS")
    agent = db.scalar(select(DesktopBackupAgent).where(DesktopBackupAgent.id == payload.get("agent_id"), DesktopBackupAgent.owner_id == user.id, DesktopBackupAgent.enabled.is_(True)))
    if not agent or agent.platform != platform:
        raise HTTPException(status_code=422, detail="Choose an enrolled, enabled agent for this platform")
    folder_path = str(payload.get("folder_path", "")).strip()
    if not folder_path:
        raise HTTPException(status_code=422, detail="folder_path is required")
    interval_hours = int(payload.get("interval_hours", 24))
    if interval_hours < 1 or interval_hours > 720:
        raise HTTPException(status_code=422, detail="interval_hours must be between 1 and 720")
    exclusions = payload.get("exclusions", [])
    if not isinstance(exclusions, list) or len(exclusions) > 500 or any(not isinstance(x, str) or len(x) > 300 for x in exclusions):
        raise HTTPException(status_code=422, detail="exclusions must be a list of at most 500 glob patterns")
    session = None
    if payload.get("session_id"):
        session = db.scalar(select(MigrationSession).where(MigrationSession.id == int(payload["session_id"]), MigrationSession.owner_id == user.id))
        if not session:
            raise HTTPException(status_code=404, detail="Migration session not found")
    else:
        session = MigrationSession(owner_id=user.id, source_platform=platform, destination_platform=platform)
        db.add(session)
        db.flush()
    now = datetime.now(timezone.utc)
    schedule = DesktopMigrationSchedule(owner_id=user.id, session_id=session.id, agent_id=agent.id,
        platform=platform, folder_path=folder_path, interval_hours=interval_hours, exclusions=json.dumps(exclusions),
        enabled=True, run_status="waiting", next_run_at=now)
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return _schedule_json(schedule)


@router.get("/desktop-migration/schedules")
def list_desktop_migration_schedules(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    schedules = db.scalars(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.owner_id == user.id, DesktopMigrationSchedule.run_status != "deleted").order_by(DesktopMigrationSchedule.next_run_at.asc()))
    return [_schedule_json(schedule) for schedule in schedules]


@router.post("/desktop-migration/schedules/{schedule_id}/pause")
@router.post("/desktop-migration/schedules/{schedule_id}/disable")
def pause_desktop_migration_schedule(schedule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    schedule = db.scalar(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.id == schedule_id, DesktopMigrationSchedule.owner_id == user.id))
    if not schedule:
        raise HTTPException(status_code=404, detail="Desktop backup schedule not found")
    if schedule.run_status == "deleted":
        raise HTTPException(status_code=404, detail="Desktop backup schedule not found")
    schedule.enabled = False
    schedule.run_status = "paused"
    schedule.lease_until = None
    db.commit()
    return _schedule_json(schedule)


@router.post("/desktop-migration/schedules/{schedule_id}/resume")
def resume_desktop_migration_schedule(schedule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    schedule = db.scalar(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.id == schedule_id, DesktopMigrationSchedule.owner_id == user.id))
    if not schedule:
        raise HTTPException(status_code=404, detail="Desktop backup schedule not found")
    if schedule.run_status == "deleted":
        raise HTTPException(status_code=404, detail="Desktop backup schedule not found")
    schedule.enabled = True
    schedule.run_status = "waiting"
    schedule.next_run_at = datetime.now(timezone.utc)
    db.commit()
    return _schedule_json(schedule)


@router.delete("/desktop-migration/schedules/{schedule_id}")
def delete_desktop_migration_schedule(schedule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    schedule = db.scalar(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.id == schedule_id, DesktopMigrationSchedule.owner_id == user.id))
    if not schedule:
        raise HTTPException(status_code=404, detail="Desktop backup schedule not found")
    schedule.enabled = False
    schedule.run_status = "deleted"
    schedule.lease_until = None
    db.commit()
    return {"id": schedule_id, "deleted": True}


@router.get("/desktop-agent/schedules")
def agent_schedules(db: Session = Depends(get_db), agent: DesktopBackupAgent = Depends(get_desktop_agent)):
    agent.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    schedules = db.scalars(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.agent_id == agent.id, DesktopMigrationSchedule.enabled.is_(True)).order_by(DesktopMigrationSchedule.next_run_at.asc()))
    return [_schedule_json(schedule) for schedule in schedules]


@router.post("/desktop-agent/schedules/{schedule_id}/claim")
def claim_agent_schedule(schedule_id: int, db: Session = Depends(get_db), agent: DesktopBackupAgent = Depends(get_desktop_agent)):
    schedule = db.scalar(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.id == schedule_id, DesktopMigrationSchedule.agent_id == agent.id))
    if not schedule or not schedule.enabled:
        raise HTTPException(status_code=404, detail="Enabled schedule not found")
    now = datetime.now(timezone.utc)
    due = schedule.next_run_at.replace(tzinfo=timezone.utc) if schedule.next_run_at.tzinfo is None else schedule.next_run_at
    lease = schedule.lease_until.replace(tzinfo=timezone.utc) if schedule.lease_until and schedule.lease_until.tzinfo is None else schedule.lease_until
    if due > now or (schedule.run_status == "running" and lease and lease > now):
        raise HTTPException(status_code=409, detail="Schedule is not due or is already running")
    claimed = db.execute(update(DesktopMigrationSchedule).where(
        DesktopMigrationSchedule.id == schedule_id,
        DesktopMigrationSchedule.agent_id == agent.id,
        DesktopMigrationSchedule.enabled.is_(True),
        DesktopMigrationSchedule.next_run_at <= now,
        or_(DesktopMigrationSchedule.run_status != "running", DesktopMigrationSchedule.lease_until.is_(None), DesktopMigrationSchedule.lease_until <= now),
    ).values(run_status="running", lease_until=now + timedelta(hours=2)).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Schedule is not due or another agent run claimed it")
    agent.last_seen_at = now
    db.commit()
    db.refresh(schedule)
    return _schedule_json(schedule)


@router.post("/desktop-agent/schedules/{schedule_id}/result")
def complete_agent_schedule(schedule_id: int, payload: dict = Body(...), db: Session = Depends(get_db), agent: DesktopBackupAgent = Depends(get_desktop_agent)):
    schedule = db.scalar(select(DesktopMigrationSchedule).where(DesktopMigrationSchedule.id == schedule_id, DesktopMigrationSchedule.agent_id == agent.id))
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")
    result = str(payload.get("status", "failed"))
    if result not in {"succeeded", "partial", "failed"}:
        raise HTTPException(status_code=422, detail="status must be succeeded, partial, or failed")
    schedule.last_run_at = datetime.now(timezone.utc)
    schedule.next_run_at = schedule.last_run_at + timedelta(hours=schedule.interval_hours)
    if schedule.run_status != "deleted":
        schedule.run_status = result if schedule.enabled else "paused"
    schedule.last_error = str(payload.get("error", ""))[:2000] or None
    schedule.last_files_scanned = max(0, int(payload.get("files_scanned", 0)))
    schedule.last_files_uploaded = max(0, int(payload.get("files_uploaded", 0)))
    schedule.last_files_unchanged = max(0, int(payload.get("files_unchanged", 0)))
    schedule.lease_until = None
    agent.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(schedule)
    return _schedule_json(schedule)


@router.post("/desktop-agent/schedules/{schedule_id}/heartbeat")
def heartbeat_agent_schedule(schedule_id: int, db: Session = Depends(get_db), agent: DesktopBackupAgent = Depends(get_desktop_agent)):
    schedule = db.scalar(select(DesktopMigrationSchedule).where(
        DesktopMigrationSchedule.id == schedule_id,
        DesktopMigrationSchedule.agent_id == agent.id,
        DesktopMigrationSchedule.run_status == "running",
    ))
    if not schedule:
        raise HTTPException(status_code=409, detail="Schedule run is no longer active")
    now = datetime.now(timezone.utc)
    schedule.lease_until = now + timedelta(hours=2)
    agent.last_seen_at = now
    db.commit()
    return {"id": schedule.id, "lease_until": schedule.lease_until}
