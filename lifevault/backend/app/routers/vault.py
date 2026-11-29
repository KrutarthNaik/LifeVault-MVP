from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..models import User, VaultKeyEnvelope

router = APIRouter(prefix="/vault", tags=["End-to-end encryption"])


@router.post("/key-envelope")
def save_key_envelope(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    envelope = str(payload.get("envelope", "")).strip()
    salt = str(payload.get("salt", "")).strip()
    if len(envelope) < 32 or len(salt) < 16:
        raise HTTPException(status_code=422, detail="Envelope and salt must be supplied")
    device_id = payload.get("device_id")
    record = VaultKeyEnvelope(
        owner_id=user.id,
        device_id=device_id,
        envelope=envelope,
        salt=salt,
        algorithm=str(payload.get("algorithm", "AES-256-GCM+PBKDF2")),
        version=int(payload.get("version", 1)),
        key_fingerprint=str(payload.get("key_fingerprint", "")).strip() or None,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return {"id": record.id, "algorithm": record.algorithm, "version": record.version, "created_at": record.created_at}


@router.get("/key-envelope")
def list_key_envelopes(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    records = list(db.scalars(
        select(VaultKeyEnvelope)
        .where(VaultKeyEnvelope.owner_id == user.id)
        .order_by(VaultKeyEnvelope.created_at.desc())
    ))
    return [{
        "id": record.id,
        "device_id": record.device_id,
        "envelope": record.envelope,
        "salt": record.salt,
        "algorithm": record.algorithm,
        "version": record.version,
        "key_fingerprint": record.key_fingerprint,
        "created_at": record.created_at,
    } for record in records]


@router.post("/key-rotation")
def rotate_key(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    old = list(db.scalars(select(VaultKeyEnvelope).where(VaultKeyEnvelope.owner_id == user.id)))
    for record in old:
        db.delete(record)
    return save_key_envelope(payload, db, user)
