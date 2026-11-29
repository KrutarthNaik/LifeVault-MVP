from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
if settings.database_url.startswith("sqlite") and "///" in settings.database_url:
    db_path = settings.database_url.split("///", 1)[1]
    if db_path and db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(settings.database_url, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def ensure_sqlite_schema() -> None:
    if not settings.database_url.startswith("sqlite"):
        return
    with engine.begin() as connection:
        backup_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(backup_items)").all()
        }
        recovery_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(users)").all()
        }
        if "verification_status" in backup_columns:
            pass
        elif backup_columns:
            connection.exec_driver_sql(
                "ALTER TABLE backup_items ADD COLUMN verification_status VARCHAR(20) NOT NULL DEFAULT 'unverified'"
            )
        if "last_verified_at" in backup_columns:
            pass
        elif backup_columns:
            connection.exec_driver_sql(
                "ALTER TABLE backup_items ADD COLUMN last_verified_at DATETIME"
            )
        if "recovery_code_hash" not in recovery_columns and recovery_columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN recovery_code_hash VARCHAR(500)"
            )
        if "security_version" not in recovery_columns and recovery_columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN security_version INTEGER NOT NULL DEFAULT 1"
            )
        if "recovery_failed_attempts" not in recovery_columns and recovery_columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN recovery_failed_attempts INTEGER NOT NULL DEFAULT 0"
            )
        if "recovery_locked_until" not in recovery_columns and recovery_columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN recovery_locked_until DATETIME"
            )
        if "client_encrypted" not in backup_columns and backup_columns:
            connection.exec_driver_sql(
                "ALTER TABLE backup_items ADD COLUMN client_encrypted BOOLEAN NOT NULL DEFAULT 0"
            )
        if "history_managed" not in backup_columns and backup_columns:
            connection.exec_driver_sql(
                "ALTER TABLE backup_items ADD COLUMN history_managed BOOLEAN NOT NULL DEFAULT 0"
            )
        upload_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(upload_sessions)").all()
        }
        if "plaintext_sha256" not in upload_columns and upload_columns:
            connection.exec_driver_sql(
                "ALTER TABLE upload_sessions ADD COLUMN plaintext_sha256 VARCHAR(64)"
            )
        if "client_encrypted" not in upload_columns and upload_columns:
            connection.exec_driver_sql(
                "ALTER TABLE upload_sessions ADD COLUMN client_encrypted BOOLEAN NOT NULL DEFAULT 0"
            )
        if "chunk_bytes" not in upload_columns and upload_columns:
            connection.exec_driver_sql(
                "ALTER TABLE upload_sessions ADD COLUMN chunk_bytes INTEGER NOT NULL DEFAULT 5242880"
            )
        envelope_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(vault_key_envelopes)").all()
        }
        if "key_fingerprint" not in envelope_columns and envelope_columns:
            connection.exec_driver_sql(
                "ALTER TABLE vault_key_envelopes ADD COLUMN key_fingerprint VARCHAR(128)"
            )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
