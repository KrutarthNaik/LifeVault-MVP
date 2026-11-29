from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..database import get_db
from ..dependencies import get_current_user
from ..models import Device, User
from ..schemas import DeviceCreate, DeviceRead

router = APIRouter(prefix="/devices", tags=["Devices"])


@router.post("", response_model=DeviceRead, status_code=201)
def create_device(payload: DeviceCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    device = None
    if payload.device_identifier:
        device = db.scalar(select(Device).where(
            Device.owner_id == user.id,
            Device.device_identifier == payload.device_identifier,
        ))
    if device:
        device.name = payload.name.strip()
        device.platform = payload.platform.lower()
        device.last_seen_at = datetime.now(timezone.utc)
    else:
        device = Device(
            owner_id=user.id,
            name=payload.name.strip(),
            platform=payload.platform.lower(),
            device_identifier=payload.device_identifier,
            last_seen_at=datetime.now(timezone.utc),
        )
        db.add(device)
    db.commit()
    db.refresh(device)
    return device


@router.get("", response_model=list[DeviceRead])
def list_devices(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return list(db.scalars(select(Device).where(Device.owner_id == user.id).order_by(Device.created_at.desc())))


@router.delete("/{device_id}", status_code=204)
def delete_device(device_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    device = db.scalar(select(Device).where(Device.id == device_id, Device.owner_id == user.id))
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    # Backup records are retained; their device_id becomes NULL.
    db.delete(device)
    db.commit()
