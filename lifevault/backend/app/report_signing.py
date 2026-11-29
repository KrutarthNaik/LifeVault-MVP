import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .config import settings


def _private_key() -> Ed25519PrivateKey:
    configured = settings.report_signing_private_key.strip()
    if configured:
        return serialization.load_pem_private_key(configured.encode(), password=None)
    key_path = Path(settings.storage_dir).resolve() / ".lifevault-report-signing-key.pem"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        return serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    key = Ed25519PrivateKey.generate()
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    key_path.chmod(0o600)
    return key


def canonical_json(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_payload(payload: dict) -> dict:
    key = _private_key()
    signature = key.sign(canonical_json(payload))
    public_key = key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    return {
        "payload": payload,
        "signature_algorithm": "Ed25519",
        "signature": base64.b64encode(signature).decode(),
        "public_key": base64.b64encode(public_key).decode(),
    }


def trusted_public_key() -> Ed25519PublicKey:
    configured = settings.report_signing_public_key.strip()
    if configured:
        if configured.startswith("-----BEGIN"):
            return serialization.load_pem_public_key(configured.encode())
        return Ed25519PublicKey.from_public_bytes(base64.b64decode(configured, validate=True))
    private_key = _private_key()
    return private_key.public_key()
