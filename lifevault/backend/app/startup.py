from .config import settings
from .storage import get_storage


def validate_production_configuration() -> None:
    if settings.environment.lower() != "production":
        return
    errors = []
    if settings.jwt_secret.startswith("development-only") or len(settings.jwt_secret) < 32:
        errors.append("JWT_SECRET must be a strong secret of at least 32 characters")
    if not settings.storage_encryption_key:
        errors.append("STORAGE_ENCRYPTION_KEY is required")
    if settings.storage_backend.lower() != "s3":
        errors.append("STORAGE_BACKEND must be s3 in production")
    if not settings.aws_s3_bucket:
        errors.append("AWS_S3_BUCKET is required")
    if settings.database_url.startswith("sqlite"):
        errors.append("DATABASE_URL must use PostgreSQL in production")
    if not settings.report_signing_public_key:
        errors.append("REPORT_SIGNING_PUBLIC_KEY is required")
    if not settings.report_signing_private_key:
        errors.append("REPORT_SIGNING_PRIVATE_KEY is required")
    if errors:
        raise RuntimeError("Invalid production configuration: " + "; ".join(errors))


def validate_storage_startup() -> None:
    adapter = get_storage()
    if hasattr(adapter, "client") and hasattr(adapter, "bucket"):
        adapter.client.head_bucket(Bucket=adapter.bucket)
