from datetime import datetime, timedelta, timezone
import base64
import jwt
import secrets
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .config import settings

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError):
        return False


def create_access_token(user_id: int, security_version: int = 1) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "security_version": security_version,
        "jti": secrets.token_urlsafe(18),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_mfa_pending_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "mfa_pending": True,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_mfa_pending_token(token: str) -> int:
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("mfa_pending") is not True:
        raise ValueError("MFA pending token required")
    return int(payload["sub"])


def decode_access_token(token: str) -> int:
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("mfa_pending") is True:
        raise jwt.InvalidTokenError("MFA verification is required")
    return int(payload["sub"])


def decode_access_token_claims(token: str) -> dict:
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("mfa_pending") is True:
        raise jwt.InvalidTokenError("MFA verification is required")
    return payload


def _encryption_key() -> bytes:
    if not settings.storage_encryption_key:
        raise RuntimeError("STORAGE_ENCRYPTION_KEY is not configured. See backend/.env.example.")
    try:
        key = base64.b64decode(settings.storage_encryption_key, validate=True)
    except Exception as exc:
        raise RuntimeError("STORAGE_ENCRYPTION_KEY must be valid base64.") from exc
    if len(key) != 32:
        raise RuntimeError("STORAGE_ENCRYPTION_KEY must decode to exactly 32 bytes.")
    return key


def encrypt_at_rest(plaintext: bytes, associated_data: bytes) -> bytes:
    nonce = __import__("secrets").token_bytes(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(nonce, plaintext, associated_data)
    return b"LV1" + nonce + ciphertext


def decrypt_at_rest(blob: bytes, associated_data: bytes) -> bytes:
    if len(blob) < 31 or blob[:3] != b"LV1":
        raise ValueError("Stored file has an invalid LifeVault encrypted-file header.")
    return AESGCM(_encryption_key()).decrypt(blob[3:15], blob[15:], associated_data)
