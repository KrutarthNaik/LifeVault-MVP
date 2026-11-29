import base64
import atexit
import os
import secrets
import pyotp
import hashlib
import json
from pathlib import Path
import tempfile
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Configure secrets before importing app modules.
os.environ["STORAGE_ENCRYPTION_KEY"] = base64.b64encode(secrets.token_bytes(32)).decode()
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-unit-tests"
_TEST_STORAGE = tempfile.TemporaryDirectory(prefix="lifevault-backend-tests-")
atexit.register(_TEST_STORAGE.cleanup)
os.environ["STORAGE_DIR"] = _TEST_STORAGE.name

from app.main import app
from app.database import Base, get_db


def _auth_headers():
    registered = client.post("/api/v1/auth/register", json={
        "email": f"history-{secrets.token_hex(5)}@example.com",
        "password": "A-long-test-password-123",
    })
    return {"Authorization": f"Bearer {registered.json()['access_token']}"}


def test_login_rate_limit_returns_retry_after(monkeypatch):
    from app.config import settings
    from app.rate_limit import rate_limiter

    rate_limiter.reset()
    monkeypatch.setattr(settings, "rate_limit_login_requests", 1)
    try:
        first = client.post("/api/v1/auth/login", json={
            "email": "rate-limit-missing@example.com",
            "password": "not-the-password",
        })
        blocked = client.post("/api/v1/auth/login", json={
            "email": "rate-limit-missing@example.com",
            "password": "not-the-password",
        })
        assert first.status_code == 401
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
        assert blocked.json()["detail"] == "Too many requests. Please try again later."
    finally:
        rate_limiter.reset()


def _snapshot(headers, path, data, mtime=1730000000000):
    response = client.post("/api/v1/backups/snapshots", headers=headers, json={
        "files": [{"logical_path": path, "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data), "mtime_ms": mtime}],
    })
    assert response.status_code == 200, response.text
    return response.json()


def _upload_manifest_item(headers, snapshot, data, filename="file.txt"):
    entry = snapshot["items"][0]
    return client.post("/api/v1/backups", headers=headers,
        data={"category": "documents", "snapshot_item_id": str(entry["id"]), "source_size_bytes": str(len(data))},
        files={"file": (filename, data, "text/plain")})

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base.metadata.create_all(bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


def test_contact_and_calendar_backup_download_restore():
    registered = client.post("/api/v1/auth/register", json={
        "email": f"formats-{secrets.token_hex(4)}@example.com",
        "password": "A-long-test-password-123",
    })
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    ics = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTAMP:20261201T120000Z\r\nDTSTART:20270102T120000Z\r\nSUMMARY:Sample event\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    vcf = b"BEGIN:VCARD\r\nVERSION:4.0\r\nFN:Sample Person\r\nEND:VCARD\r\n"

    for filename, category, data, content_type in [
        ("contacts.vcf", "contacts", vcf, "text/vcard"),
        ("events.ics", "calendar", ics, "text/calendar"),
    ]:
        uploaded = client.post("/api/v1/backups", headers=headers, data={"category": category}, files={"file": (filename, data, content_type)})
        assert uploaded.status_code == 201, uploaded.text
        restored = client.get(f"/api/v1/backups/{uploaded.json()['id']}/download", headers=headers)
        assert restored.status_code == 200
        assert restored.content == data
        assert uploaded.json()["category"] == category
        migration = client.post("/api/v1/backups/migration-sessions", headers=headers, json={
            "source_platform":"vault", "destination_platform":"ios", "backup_ids":[uploaded.json()["id"]], "categories":[category],
        })
        assert migration.status_code == 200
        restore_item = migration.json()["items"][0]
        result_url = f"/api/v1/backups/migration-sessions/{migration.json()['id']}/items/{restore_item['id']}/result"
        exported_item = client.post(result_url, headers=headers, json={"status":"exported", "operation":"verified_download", "sha256":restore_item["sha256"]})
        assert exported_item.status_code == 200 and exported_item.json()["session_status"] == "awaiting_import"
        imported_item = client.post(result_url, headers=headers, json={"status":"restored", "operation":"user_confirmed_import", "sha256":restore_item["sha256"]})
        assert imported_item.status_code == 200 and imported_item.json()["session_status"] == "completed"
        other = client.post("/api/v1/auth/register", json={
            "email": f"other-{secrets.token_hex(4)}@example.com",
            "password": "A-long-test-password-123",
        })
        other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
        unauthorized = client.get(f"/api/v1/backups/{uploaded.json()['id']}/download", headers=other_headers)
        assert unauthorized.status_code == 404



def test_register_upload_list_verify_download():
    email = f"test-{secrets.token_hex(4)}@example.com"
    response = client.post("/api/v1/auth/register", json={"email": email, "password": "A-long-test-password-123"})
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    recovery_code = response.json()["recovery_code"]
    assert recovery_code.startswith("LV-")
    headers = {"Authorization": f"Bearer {token}"}
    payload = b"lifevault test image bytes"
    upload = client.post(
        "/api/v1/backups",
        headers=headers,
        data={"category": "photos"},
        files={"file": ("sample.jpg", payload, "image/jpeg")},
    )
    assert upload.status_code == 201, upload.text
    backup_id = upload.json()["id"]
    assert client.get("/api/v1/backups", headers=headers).json()[0]["id"] == backup_id
    assert client.post(f"/api/v1/backups/{backup_id}/verify", headers=headers).json()["verified"] is True
    downloaded = client.get(f"/api/v1/backups/{backup_id}/download", headers=headers)
    assert downloaded.content == payload
    readiness = client.post("/api/v1/backups/readiness", headers=headers)
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "ready"
    assert readiness.json()["verified_items"] == 1
    migration = client.get("/api/v1/backups/migration-plan", headers=headers)
    assert migration.status_code == 200
    assert migration.json()["account_setup"] == "complete"
    exported = client.get("/api/v1/backups/export", headers=headers)
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/zip")
    encrypted_export = client.get("/api/v1/backups/encrypted-local-export", headers=headers)
    assert encrypted_export.status_code == 200
    assert encrypted_export.headers["content-type"].startswith("application/zip")
    migration = client.post("/api/v1/backups/migration-sessions", headers=headers, json={
        "source_platform": "Android", "destination_platform": "iOS",
        "backup_ids": [backup_id], "categories": ["photos"],
    })
    assert migration.status_code == 200
    assert migration.json()["items"][0]["status"] == "pending"


def test_device_upsert_and_password_recovery():
    email = f"recovery-{secrets.token_hex(4)}@example.com"
    password = "A-long-test-password-123"
    registered = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert registered.status_code == 201, registered.text
    token = registered.json()["access_token"]
    recovery_code = registered.json()["recovery_code"]
    headers = {"Authorization": f"Bearer {token}"}

    first = client.post("/api/v1/devices", headers=headers, json={
        "name": "My phone",
        "platform": "Android",
        "device_identifier": "stable-device-id",
    })
    assert first.status_code == 201
    second = client.post("/api/v1/devices", headers=headers, json={
        "name": "Renamed phone",
        "platform": "Android",
        "device_identifier": "stable-device-id",
    })
    assert second.status_code == 201
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["name"] == "Renamed phone"

    recovered = client.post("/api/v1/auth/recover", json={
        "email": email,
        "recovery_code": recovery_code,
        "new_password": "A-new-long-test-password-456",
    })
    assert recovered.status_code == 200, recovered.text
    new_recovery_code = recovered.json()["recovery_code"]
    assert new_recovery_code.startswith("LV-")
    assert new_recovery_code != recovery_code
    old_code_rejected = client.post("/api/v1/auth/recover", json={
        "email": email,
        "recovery_code": recovery_code,
        "new_password": "Another-test-password-789",
    })
    assert old_code_rejected.status_code == 401
    login = client.post("/api/v1/auth/login", json={
        "email": email,
        "password": "A-new-long-test-password-456",
    })
    assert login.status_code == 200


def test_launch_readiness_locations_drill_and_migration_report():
    email = f"launch-{secrets.token_hex(4)}@example.com"
    registered = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    token = registered.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    status = client.get("/api/v1/launch/status", headers=headers)
    assert status.status_code == 200
    assert status.json()["status"] == "At risk"
    assert len(status.json()["locations"]) == 3

    upload = client.post(
        "/api/v1/backups",
        headers=headers,
        data={"category": "documents"},
        files={"file": ("launch.txt", b"launch feature test", "text/plain")},
    )
    assert upload.status_code == 201
    local_confirmed = client.post("/api/v1/launch/local-export-confirm", headers=headers)
    assert local_confirmed.status_code == 200
    confirmed = client.post("/api/v1/launch/recovery-kit-confirm", headers=headers)
    assert confirmed.status_code == 200

    drill = client.post("/api/v1/launch/drills/start", headers=headers)
    assert drill.status_code == 200
    no_ids = client.post(
        f"/api/v1/launch/drills/{drill.json()['id']}/complete",
        headers=headers,
        json={"tested_items": 1},
    )
    assert no_ids.status_code == 422
    completed = client.post(
        f"/api/v1/launch/drills/{drill.json()['id']}/complete",
        headers=headers,
        json={"backup_ids": [upload.json()["id"]]},
    )
    assert completed.status_code == 200
    assert completed.json()["certificate"]["result"] == "passed"

    migration = client.post("/api/v1/backups/migration-sessions", headers=headers, json={
        "source_platform": "iOS", "destination_platform": "Windows",
        "backup_ids": [upload.json()["id"]],
    })
    assert migration.status_code == 200
    item = migration.json()["items"][0]
    exported = client.post(f"/api/v1/backups/migration-sessions/{migration.json()['id']}/items/{item['id']}/result", headers=headers,
        json={"status":"exported", "operation":"verified_download", "sha256":item["sha256"]})
    assert exported.status_code == 200
    report = client.get(
        f"/api/v1/launch/migration-report/{migration.json()['id']}",
        headers=headers,
    )
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("application/json")
    signed_report = report.json()
    verified = client.post("/api/v1/launch/migration-report/verify", json=signed_report)
    assert verified.status_code == 200
    assert verified.json()["verified"] is True
    signed_report["payload"]["account"] = "tampered@example.com"
    tampered = client.post("/api/v1/launch/migration-report/verify", json=signed_report)
    assert tampered.status_code == 400


def test_totp_login_is_required():
    email = f"mfa-{secrets.token_hex(4)}@example.com"
    password = "A-long-test-password-123"
    registered = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert registered.status_code == 201
    token = registered.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    setup = client.post("/api/v1/security/mfa/totp/setup", headers=headers)
    assert setup.status_code == 200
    code = pyotp.TOTP(setup.json()["secret"]).now()
    enabled = client.post("/api/v1/security/mfa/totp/enable", headers=headers, json={"code": code})
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True

    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 403
    detail = login.json()["detail"]
    assert detail["code"] == "mfa_required"
    verified = client.post("/api/v1/security/mfa/totp/login", json={
        "pending_token": detail["pending_token"],
        "code": pyotp.TOTP(setup.json()["secret"]).now(),
    })
    assert verified.status_code == 200
    assert verified.json()["access_token"]


def test_recovery_lock_and_client_encrypted_upload():
    email = f"hardening-{secrets.token_hex(4)}@example.com"
    registered = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    token = registered.json()["access_token"]
    recovery_code = registered.json()["recovery_code"]
    headers = {"Authorization": f"Bearer {token}"}

    ciphertext = b"client-encrypted-ciphertext"
    sha256 = hashlib.sha256(b"original plaintext").hexdigest()
    upload = client.post(
        "/api/v1/backups",
        headers=headers,
        data={"category": "documents", "client_encrypted": "true", "plaintext_sha256": sha256},
        files={"file": ("private.txt", ciphertext, "application/octet-stream")},
    )
    assert upload.status_code == 201
    assert upload.json()["client_encrypted"] is True

    for _ in range(5):
        rejected = client.post("/api/v1/auth/recover", json={
            "email": email,
            "recovery_code": "LV-WRONG-WRONG",
            "new_password": "Another-long-password-123",
        })
        assert rejected.status_code == 401
    locked = client.post("/api/v1/auth/recover", json={
        "email": email,
        "recovery_code": recovery_code,
        "new_password": "Another-long-password-123",
    })
    assert locked.status_code == 429


def test_resumable_client_encrypted_upload():
    email = f"resume-{secrets.token_hex(4)}@example.com"
    registered = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    plaintext = b"the original personal file"
    plaintext_sha256 = hashlib.sha256(plaintext).hexdigest()
    encrypted = b"encrypted-client-payload-" + plaintext

    session = client.post("/api/v1/backups/upload-sessions", headers=headers, json={
        "filename": "personal.txt",
        "category": "documents",
        "content_type": "application/octet-stream",
        "size_bytes": len(encrypted),
        "chunk_bytes": 65536,
        "client_encrypted": True,
        "plaintext_sha256": plaintext_sha256,
    })
    assert session.status_code == 200
    upload_id = session.json()["upload_id"]

    uploaded = client.put(
        f"/api/v1/backups/upload-sessions/{upload_id}/chunks/0",
        headers=headers,
        files={"file": ("chunk.bin", encrypted, "application/octet-stream")},
    )
    assert uploaded.status_code == 200
    status = client.get(f"/api/v1/backups/upload-sessions/{upload_id}", headers=headers)
    assert status.status_code == 200
    assert status.json()["received_chunks"] == [0]

    completed = client.post(
        f"/api/v1/backups/upload-sessions/{upload_id}/complete",
        headers=headers,
        json={"sha256": plaintext_sha256},
    )
    assert completed.status_code == 200
    assert completed.json()["client_encrypted"] is True


def test_incomplete_legacy_resumable_chunk_is_raw_then_wrapped_on_completion():
    from app.models import BackupItem, UploadSession
    from app.storage import get_storage

    email = f"legacy-chunk-{secrets.token_hex(4)}@example.com"
    registered = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    token = registered.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    plaintext = b"synthetic legacy plaintext chunk"

    session = client.post("/api/v1/backups/upload-sessions", headers=headers, json={
        "filename": "legacy.txt",
        "category": "documents",
        "content_type": "text/plain",
        "size_bytes": len(plaintext),
        "chunk_bytes": 65536,
    })
    assert session.status_code == 200
    upload_id = session.json()["upload_id"]
    uploaded = client.put(
        f"/api/v1/backups/upload-sessions/{upload_id}/chunks/0",
        headers=headers,
        files={"file": ("chunk.bin", plaintext, "application/octet-stream")},
    )
    assert uploaded.status_code == 200

    db = TestingSessionLocal()
    try:
        record = db.get(UploadSession, upload_id)
        assert record is not None
        temporary_key = f"{record.storage_key}/00000000"
    finally:
        db.close()
    storage = get_storage()
    assert storage.get(temporary_key) == plaintext

    completed = client.post(f"/api/v1/backups/upload-sessions/{upload_id}/complete", headers=headers, json={})
    assert completed.status_code == 200
    assert completed.json()["client_encrypted"] is False
    assert not storage.exists(temporary_key)
    db = TestingSessionLocal()
    try:
        backup = db.get(BackupItem, completed.json()["id"])
        assert backup is not None
        storage_key = backup.storage_key
    finally:
        db.close()
    stored_object = storage.get(storage_key)
    assert stored_object.startswith(b"LV1")
    restored = client.get(f"/api/v1/backups/{completed.json()['id']}/download", headers=headers)
    assert restored.status_code == 200
    assert restored.content == plaintext


def test_client_encrypted_vector_remains_opaque_through_server_storage_layer():
    vectors_path = Path(__file__).resolve().parents[2] / "test-vectors" / "encryption_vectors.json"
    vectors = json.loads(vectors_path.read_text(encoding="utf-8"))
    vector = vectors["file_aes_gcm"]
    ciphertext = bytes.fromhex(vector["framed_hex"])
    registered = client.post("/api/v1/auth/register", json={
        "email": f"opaque-vector-{secrets.token_hex(4)}@example.com",
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    uploaded = client.post(
        "/api/v1/backups",
        headers=headers,
        data={
            "category": "documents",
            "client_encrypted": "true",
            "plaintext_sha256": vector["plaintext_sha256"],
        },
        files={"file": ("synthetic.txt", ciphertext, "application/octet-stream")},
    )
    assert uploaded.status_code == 201
    downloaded = client.get(f"/api/v1/backups/{uploaded.json()['id']}/download", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content == ciphertext
    verified = client.post(f"/api/v1/backups/{uploaded.json()['id']}/verify", headers=headers)
    assert verified.status_code == 200
    assert verified.json()["verified"] is True


def test_pending_upload_listing_cancel_and_vault_envelope():
    email = f"queue-{secrets.token_hex(4)}@example.com"
    registered = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

    envelope = client.post("/api/v1/vault/key-envelope", headers=headers, json={
        "envelope": "c2FsdA==.ZW5jcnlwdGVkLWtleS1lbHZlbG9wZS1iYXNlNjQ",
        "salt": "c2FsdC1ieXRlcw==",
        "algorithm": "AES-256-GCM+PBKDF2",
        "version": 1,
        "key_fingerprint": hashlib.sha256(b"vault-key").hexdigest(),
    })
    assert envelope.status_code == 200
    envelopes = client.get("/api/v1/vault/key-envelope", headers=headers)
    assert envelopes.status_code == 200
    assert envelopes.json()[0]["key_fingerprint"] == hashlib.sha256(b"vault-key").hexdigest()

    session = client.post("/api/v1/backups/upload-sessions", headers=headers, json={
        "filename": "queued.txt",
        "category": "documents",
        "content_type": "application/octet-stream",
        "size_bytes": 100,
        "chunk_bytes": 65536,
    })
    assert session.status_code == 200
    upload_id = session.json()["upload_id"]
    pending = client.get("/api/v1/backups/upload-sessions", headers=headers)
    assert pending.status_code == 200
    assert any(item["upload_id"] == upload_id for item in pending.json())
    cancelled = client.delete(
        f"/api/v1/backups/upload-sessions/{upload_id}",
        headers=headers,
    )
    assert cancelled.status_code == 204


def test_restore_workflow_integrity_authorization_retry_and_reporting():
    registered = client.post("/api/v1/auth/register", json={"email": f"restore-{secrets.token_hex(4)}@example.com", "password": "A-long-test-password-123"})
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    data = b"contacts export bytes"
    uploaded = client.post("/api/v1/backups", headers=headers, data={"category":"contacts"}, files={"file":("contacts.vcf", data, "text/vcard")})
    assert uploaded.status_code == 201
    other = client.post("/api/v1/auth/register", json={"email": f"restore-other-{secrets.token_hex(4)}@example.com", "password": "A-long-test-password-123"})
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    session = client.post("/api/v1/backups/migration-sessions", headers=headers, json={"source_platform":"vault", "destination_platform":"ios", "backup_ids":[uploaded.json()["id"]], "categories":["contacts"]})
    assert session.status_code == 200
    sid = session.json()["id"]
    item = session.json()["items"][0]
    item_url = f"/api/v1/backups/migration-sessions/{sid}/items/{item['id']}/result"
    assert client.get(f"/api/v1/backups/migration-sessions/{sid}", headers=other_headers).status_code == 404
    assert client.post(item_url, headers=other_headers, json={"status":"restored","operation":"user_confirmed_import","sha256":item["sha256"]}).status_code == 404
    assert client.post(f"/api/v1/backups/migration-sessions/{sid}/complete", headers=headers).status_code == 409
    bad_digest = client.post(item_url, headers=headers, json={"status":"exported","operation":"verified_download","sha256":"0"*64})
    assert bad_digest.status_code == 409
    failed = client.post(item_url, headers=headers, json={"status":"failed","reason":"Temporary download failure"})
    assert failed.status_code == 200 and failed.json()["session_status"] == "failed"
    exported = client.post(item_url, headers=headers, json={"status":"exported","operation":"verified_download","sha256":item["sha256"]})
    assert exported.status_code == 200 and exported.json()["session_status"] == "awaiting_import"
    report = client.get(f"/api/v1/launch/migration-report/{sid}", headers=headers).json()["payload"]
    assert report["status"] == "awaiting_import"
    assert report["item_counts"]["exported"] == 1
    assert report["steps"][3]["status"] == "awaiting_user"
    assert client.post(f"/api/v1/backups/migration-sessions/{sid}/complete", headers=headers).status_code == 409
    restored = client.post(item_url, headers=headers, json={"status":"restored","operation":"user_confirmed_import","sha256":item["sha256"]})
    assert restored.status_code == 200 and restored.json()["session_status"] == "completed"
    assert client.post(f"/api/v1/backups/migration-sessions/{sid}/complete", headers=headers).status_code == 200
    final_report = client.get(f"/api/v1/launch/migration-report/{sid}", headers=headers).json()["payload"]
    assert final_report["status"] == "completed" and len(final_report["verified_items"]) == 1


def test_desktop_migration_schedule_and_signed_report():
    email = f"desktop-migration-{secrets.token_hex(4)}@example.com"
    registered = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "A-long-test-password-123",
    })
    assert registered.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    backup = client.post("/api/v1/backups", headers=headers, data={"category":"documents"}, files={"file":("desktop.txt", b"desktop", "text/plain")})
    assert backup.status_code == 201
    migration = client.post("/api/v1/backups/migration-sessions", headers=headers, json={
        "source_platform": "Windows", "destination_platform": "macOS", "backup_ids": [backup.json()["id"]],
    })
    assert migration.status_code == 200
    session_id = migration.json()["id"]

    enrolled = client.post("/api/v1/launch/desktop-agents/enroll", headers=headers, json={"name":"Unit test desktop","platform":"windows"})
    assert enrolled.status_code == 200, enrolled.text
    agent_headers = {"X-LifeVault-Agent": enrolled.json()["agent_token"]}

    schedule = client.post("/api/v1/launch/desktop-migration/schedules", headers=headers, json={
        "session_id": session_id,
        "agent_id": enrolled.json()["id"],
        "platform": "windows",
        "folder_path": "C:/Users/test/Documents",
        "interval_hours": 24,
        "exclusions": ["*.tmp", "node_modules/**"],
    })
    assert schedule.status_code == 200
    assert schedule.json()["enabled"] is True
    assert schedule.json()["exclusions"] == ["*.tmp", "node_modules/**"]

    schedules = client.get("/api/v1/launch/desktop-migration/schedules", headers=headers)
    assert schedules.status_code == 200
    assert schedules.json()[0]["session_id"] == session_id

    schedule_id = schedule.json()["id"]
    due = client.get("/api/v1/launch/desktop-agent/schedules", headers=agent_headers)
    assert due.status_code == 200 and due.json()[0]["id"] == schedule_id
    claimed = client.post(f"/api/v1/launch/desktop-agent/schedules/{schedule_id}/claim", headers=agent_headers)
    assert claimed.status_code == 200 and claimed.json()["run_status"] == "running"
    assert client.post(f"/api/v1/launch/desktop-agent/schedules/{schedule_id}/claim", headers=agent_headers).status_code == 409
    result = client.post(f"/api/v1/launch/desktop-agent/schedules/{schedule_id}/result", headers=agent_headers,
                         json={"status":"succeeded","files_scanned":4,"files_uploaded":2,"files_unchanged":2})
    assert result.status_code == 200 and result.json()["run_status"] == "succeeded"
    assert result.json()["last_files_uploaded"] == 2
    desktop_data = b"local desktop payload"
    desktop_snapshot = client.post("/api/v1/backups/snapshots", headers=agent_headers, json={"files":[{
        "logical_path":"desktop/data.txt", "sha256":hashlib.sha256(desktop_data).hexdigest(),
        "size_bytes":len(desktop_data), "mtime_ms":1730000000000,
    }]})
    assert desktop_snapshot.status_code == 200, desktop_snapshot.text
    desktop_item = desktop_snapshot.json()["items"][0]
    desktop_upload = client.post("/api/v1/backups", headers=agent_headers,
        data={"category":"documents","snapshot_item_id":str(desktop_item["id"]),"source_size_bytes":str(len(desktop_data))},
        files={"file":("data.txt",desktop_data,"text/plain")})
    assert desktop_upload.status_code == 201, desktop_upload.text
    assert client.post(f"/api/v1/backups/snapshots/{desktop_snapshot.json()['snapshot_id']}/complete", headers=agent_headers).status_code == 200
    assert client.get("/api/v1/backups/summary", headers=agent_headers).status_code == 401
    assert client.post(f"/api/v1/launch/desktop-migration/schedules/{schedule_id}/pause", headers=headers).json()["enabled"] is False
    assert client.post(f"/api/v1/launch/desktop-migration/schedules/{schedule_id}/resume", headers=headers).json()["enabled"] is True
    assert client.delete(f"/api/v1/launch/desktop-migration/schedules/{schedule_id}", headers=headers).json()["deleted"] is True

    report = client.get(
        f"/api/v1/launch/migration-report/{session_id}",
        headers=headers,
    )
    assert report.status_code == 200
    signed_report = report.json()
    assert "item_counts" in signed_report["payload"]
    verified = client.post(
        "/api/v1/launch/migration-report/verify",
        json=signed_report,
    )
    assert verified.status_code == 200
    assert verified.json()["verified"] is True


def test_snapshot_change_detection_version_history_and_restore():
    headers = _auth_headers()
    original = b"first content"
    first = _snapshot(headers, "docs/note.txt", original)
    assert first["items"][0]["action"] == "new"
    uploaded = _upload_manifest_item(headers, first, original, "note.txt")
    assert uploaded.status_code == 201, uploaded.text
    complete = client.post(f"/api/v1/backups/snapshots/{first['snapshot_id']}/complete", headers=headers)
    assert complete.status_code == 200, complete.text

    same = _snapshot(headers, "docs/note.txt", original, mtime=1735000000000)
    assert same["items"][0]["action"] == "unchanged"
    assert client.post(f"/api/v1/backups/snapshots/{same['snapshot_id']}/complete", headers=headers).status_code == 200
    assert len(client.get("/api/v1/backups/files/history", headers=headers, params={"logical_path":"docs/note.txt"}).json()) == 1

    changed = b"modified content"
    second = _snapshot(headers, "docs/note.txt", changed)
    assert second["items"][0]["action"] == "modified"
    saved = _upload_manifest_item(headers, second, changed, "note.txt")
    assert saved.status_code == 201, saved.text
    assert client.post(f"/api/v1/backups/snapshots/{second['snapshot_id']}/complete", headers=headers).status_code == 200
    history = client.get("/api/v1/backups/files/history", headers=headers, params={"logical_path":"docs/note.txt"})
    assert history.status_code == 200
    assert [v["version_number"] for v in history.json()] == [2, 1]
    restored = client.get(f"/api/v1/backups/versions/{history.json()[1]['id']}/download", headers=headers)
    assert restored.status_code == 200 and restored.content == original
    rolled_back = client.post(f"/api/v1/backups/versions/{history.json()[1]['id']}/restore", headers=headers)
    assert rolled_back.status_code == 200, rolled_back.text
    current = client.get("/api/v1/backups/files/current", headers=headers).json()
    assert current[0]["version_number"] == 3 and current[0]["sha256"] == hashlib.sha256(original).hexdigest()
    other = _auth_headers()
    assert client.get(f"/api/v1/backups/versions/{history.json()[1]['id']}/download", headers=other).status_code == 404


def test_storage_failure_does_not_create_version_and_tombstone_retains_restore(monkeypatch):
    headers = _auth_headers()
    data = b"recoverable"
    snap = _snapshot(headers, "docs/old.txt", data)
    class UnavailableStorage:
        def put(self, key, value):
            raise OSError("storage unavailable")
    from app.routers import backups
    monkeypatch.setattr(backups, "get_storage", lambda: UnavailableStorage())
    failed_upload = _upload_manifest_item(headers, snap, data, "old.txt")
    assert failed_upload.status_code == 503
    failed = client.post(f"/api/v1/backups/snapshots/{snap['snapshot_id']}/items/{snap['items'][0]['id']}/failed", headers=headers, json={"reason":"storage unavailable"})
    assert failed.status_code == 200
    assert client.post(f"/api/v1/backups/snapshots/{snap['snapshot_id']}/complete", headers=headers).status_code == 409
    assert client.get("/api/v1/backups/files/history", headers=headers, params={"logical_path":"docs/old.txt"}).json() == []
    monkeypatch.undo()

    retry = _snapshot(headers, "docs/old.txt", data)
    assert _upload_manifest_item(headers, retry, data, "old.txt").status_code == 201
    assert client.post(f"/api/v1/backups/snapshots/{retry['snapshot_id']}/complete", headers=headers).status_code == 200
    old = client.get("/api/v1/backups/files/history", headers=headers, params={"logical_path":"docs/old.txt"}).json()[0]
    deleted = client.post("/api/v1/backups/files/delete", headers=headers, json={"logical_path":"docs/old.txt"})
    assert deleted.status_code == 200
    assert client.get("/api/v1/backups/files/current", headers=headers).json() == []
    assert client.get(f"/api/v1/backups/versions/{old['id']}/download", headers=headers).content == data


def test_version_retention_expires_old_version_safely():
    headers = _auth_headers()
    for content in (b"keep", b"replace"):
        snap = _snapshot(headers, "retained.txt", content)
        assert _upload_manifest_item(headers, snap, content).status_code == 201
        assert client.post(f"/api/v1/backups/snapshots/{snap['snapshot_id']}/complete", headers=headers).status_code == 200
    history = client.get("/api/v1/backups/files/history", headers=headers, params={"logical_path":"retained.txt"}).json()
    policy = client.put("/api/v1/backups/retention", headers=headers, json={"max_versions_per_file":1,"max_snapshots":0})
    assert policy.status_code == 200, policy.text
    after = client.get("/api/v1/backups/files/history", headers=headers, params={"logical_path":"retained.txt"}).json()
    assert [v["version_number"] for v in after] == [2, 1]
    assert after[1]["expired"] is True
    assert client.get(f"/api/v1/backups/versions/{history[1]['id']}/download", headers=headers).status_code == 410
