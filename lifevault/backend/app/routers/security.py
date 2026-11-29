import base64
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import pyotp
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..dependencies import get_current_user
from ..models import MfaChallenge, MfaTotp, SecurityEvent, User
from ..security import (
    create_access_token,
    decode_mfa_pending_token,
    decrypt_at_rest,
    encrypt_at_rest,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/security", tags=["Security"])


def _encrypt_secret(secret: str) -> str:
    return base64.urlsafe_b64encode(encrypt_at_rest(secret.encode(), b"lifevault-mfa-totp")).decode()


def _decrypt_secret(value: str) -> str:
    blob = base64.urlsafe_b64decode(value)
    return decrypt_at_rest(blob, b"lifevault-mfa-totp").decode()


@router.post("/mfa/totp/login")
def totp_login(payload: dict, db: Session = Depends(get_db)):
    try:
        user_id = decode_mfa_pending_token(str(payload.get("pending_token", "")))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired MFA session") from exc
    user = db.get(User, user_id)
    record = db.scalar(select(MfaTotp).where(MfaTotp.owner_id == user_id, MfaTotp.enabled == True))
    if not user or not record:
        raise HTTPException(status_code=401, detail="MFA is not enabled")
    secret = _decrypt_secret(record.secret_encrypted)
    code = str(payload.get("code", "")).strip()
    if not pyotp.TOTP(secret).verify(code, valid_window=1):
        raise HTTPException(status_code=401, detail="Invalid authenticator code")
    return {"access_token": create_access_token(user.id, user.security_version), "token_type": "bearer", "user": {"id": user.id, "email": user.email}}


@router.post("/mfa/totp/setup")
def totp_setup(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = db.scalar(select(MfaTotp).where(MfaTotp.owner_id == user.id))
    secret = record_secret = None
    if record:
        secret = _decrypt_secret(record.secret_encrypted)
    else:
        secret = pyotp.random_base32()
        record = MfaTotp(owner_id=user.id, secret_encrypted=_encrypt_secret(secret), enabled=False)
        db.add(record)
        db.commit()
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="LifeVault")
    return {"secret": secret, "otpauth_uri": uri, "enabled": record.enabled}


@router.post("/mfa/totp/enable")
def totp_enable(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = db.scalar(select(MfaTotp).where(MfaTotp.owner_id == user.id))
    if not record:
        raise HTTPException(status_code=409, detail="Call MFA setup first")
    secret = _decrypt_secret(record.secret_encrypted)
    code = str(payload.get("code", "")).strip()
    if not pyotp.TOTP(secret).verify(code, valid_window=1):
        raise HTTPException(status_code=401, detail="Invalid authenticator code")
    record.enabled = True
    db.commit()
    return {"enabled": True}


@router.post("/mfa/totp/disable")
def totp_disable(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = db.scalar(select(MfaTotp).where(MfaTotp.owner_id == user.id))
    if not record:
        raise HTTPException(status_code=404, detail="TOTP MFA is not configured")
    secret = _decrypt_secret(record.secret_encrypted)
    code = str(payload.get("code", "")).strip()
    if not pyotp.TOTP(secret).verify(code, valid_window=1):
        raise HTTPException(status_code=401, detail="Invalid authenticator code")
    record.enabled = False
    db.commit()
    return {"enabled": False}


def _send_email_otp(email: str, code: str) -> None:
    if not settings.smtp_host:
        raise RuntimeError("SMTP_HOST is not configured")
    message = EmailMessage()
    message["Subject"] = "Your LifeVault verification code"
    message["From"] = settings.smtp_from
    message["To"] = email
    message.set_content(f"Your LifeVault verification code is {code}. It expires in 10 minutes.")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


@router.post("/mfa/email/challenge")
def email_challenge(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    code = f"{secrets.randbelow(1000000):06d}"
    challenge = MfaChallenge(
        id=secrets.token_urlsafe(24),
        owner_id=user.id,
        method="email",
        code_hash=hash_password(code),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db.add(challenge)
    db.commit()
    _send_email_otp(user.email, code)
    return {"challenge_id": challenge.id, "expires_in_seconds": 600}


@router.post("/mfa/email/verify")
def email_verify(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    challenge = db.get(MfaChallenge, str(payload.get("challenge_id", "")))
    if not challenge or challenge.owner_id != user.id or challenge.consumed:
        raise HTTPException(status_code=404, detail="Challenge not found")
    if challenge.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Challenge expired")
    code = str(payload.get("code", "")).strip()
    if not verify_password(code, challenge.code_hash):
        raise HTTPException(status_code=401, detail="Invalid verification code")
    challenge.consumed = True
    db.commit()
    return {"verified": True}


@router.post("/mfa/email/login-challenge")
def email_login_challenge(payload: dict, db: Session = Depends(get_db)):
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    code = f"{secrets.randbelow(1000000):06d}"
    challenge = MfaChallenge(
        id=secrets.token_urlsafe(24),
        owner_id=user.id,
        method="email_login",
        code_hash=hash_password(code),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db.add(challenge)
    db.commit()
    _send_email_otp(user.email, code)
    db.add(SecurityEvent(owner_id=user.id, email=user.email, event_type="email_mfa_challenge", success=True))
    db.commit()
    return {"challenge_id": challenge.id, "expires_in_seconds": 600}


@router.post("/mfa/email/login")
def email_login(payload: dict, db: Session = Depends(get_db)):
    challenge = db.get(MfaChallenge, str(payload.get("challenge_id", "")))
    code = str(payload.get("code", "")).strip()
    if not challenge or challenge.method != "email_login" or challenge.consumed:
        raise HTTPException(status_code=404, detail="Challenge not found")
    if challenge.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Challenge expired")
    if not verify_password(code, challenge.code_hash):
        db.add(SecurityEvent(owner_id=challenge.owner_id, event_type="email_mfa_failed", success=False))
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid verification code")
    challenge.consumed = True
    user = db.get(User, challenge.owner_id)
    db.add(SecurityEvent(owner_id=user.id, email=user.email, event_type="email_mfa_verified", success=True))
    db.commit()
    return {"access_token": create_access_token(user.id, user.security_version), "token_type": "bearer", "user": {"id": user.id, "email": user.email}}
