from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import MfaTotp, SecurityEvent, User
from datetime import datetime, timedelta, timezone
from ..schemas import (
    PasswordRecoveryRequest,
    PasswordRecoveryResponse,
    TokenResponse,
    UserCreate,
    UserRead,
)
from ..security import hash_password, verify_password, create_access_token, create_mfa_pending_token
from ..dependencies import get_current_user
import secrets

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _new_recovery_code() -> str:
    return "LV-" + "-".join(
        secrets.token_hex(4).upper()[i:i + 4]
        for i in range(0, 8, 4)
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    email = payload.email.lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    recovery_code = _new_recovery_code()
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        recovery_code_hash=hash_password(recovery_code),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return TokenResponse(
        access_token=create_access_token(user.id, user.security_version),
        user=UserRead.model_validate(user),
        recovery_code=recovery_code,
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: UserCreate, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    totp = db.scalar(select(MfaTotp).where(MfaTotp.owner_id == user.id, MfaTotp.enabled == True))
    if totp:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "mfa_required",
                "methods": ["totp"],
                "pending_token": create_mfa_pending_token(user.id),
            },
        )
    return TokenResponse(access_token=create_access_token(user.id, user.security_version), user=UserRead.model_validate(user))


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/recover", response_model=PasswordRecoveryResponse)
def recover_password(payload: PasswordRecoveryRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not user.recovery_code_hash:
        raise HTTPException(status_code=401, detail="Invalid account recovery details")
    now = datetime.now(timezone.utc)
    locked_until = user.recovery_locked_until
    if locked_until and locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    if locked_until and locked_until > now:
        db.add(SecurityEvent(owner_id=user.id, email=user.email, event_type="recovery_locked", success=False))
        db.commit()
        raise HTTPException(status_code=429, detail="Account recovery is temporarily locked")
    if not verify_password(payload.recovery_code.strip().upper(), user.recovery_code_hash):
        user.recovery_failed_attempts = (user.recovery_failed_attempts or 0) + 1
        if user.recovery_failed_attempts >= 5:
            user.recovery_locked_until = now + timedelta(minutes=30)
        db.add(SecurityEvent(owner_id=user.id, email=user.email, event_type="recovery_failed", success=False))
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid account recovery details")
    user.password_hash = hash_password(payload.new_password)
    recovery_code = _new_recovery_code()
    user.recovery_code_hash = hash_password(recovery_code)
    user.recovery_failed_attempts = 0
    user.recovery_locked_until = None
    user.security_version += 1
    db.add(SecurityEvent(owner_id=user.id, email=user.email, event_type="password_recovered", success=True))
    db.commit()
    db.refresh(user)
    return PasswordRecoveryResponse(
        access_token=create_access_token(user.id, user.security_version),
        user=UserRead.model_validate(user),
        recovery_code=recovery_code,
    )
