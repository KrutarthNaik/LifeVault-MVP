from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "LifeVault API"
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./data/lifevault.db"
    storage_dir: str = "./storage"
    max_upload_mb: int = 100
    user_storage_quota_mb: int = 10240
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    jwt_secret: str = "development-only-change-this-secret-before-use"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7
    storage_encryption_key: str = ""
    storage_backend: str = "local"
    aws_region: str = ""
    aws_s3_bucket: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_endpoint_url: str = ""
    aws_s3_kms_key_id: str = ""
    report_signing_private_key: str = ""
    report_signing_public_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "LifeVault <noreply@lifevault.local>"
    trusted_proxy_ips: str = ""
    rate_limit_anonymous_requests: int = 120
    rate_limit_authenticated_requests: int = 300
    rate_limit_window_seconds: int = 60
    rate_limit_login_requests: int = 10
    rate_limit_login_window_seconds: int = 60
    rate_limit_registration_requests: int = 5
    rate_limit_registration_window_seconds: int = 3600
    rate_limit_recovery_requests: int = 5
    rate_limit_recovery_window_seconds: int = 3600
    rate_limit_mfa_requests: int = 10
    rate_limit_mfa_window_seconds: int = 300
    rate_limit_resource_requests: int = 30
    rate_limit_resource_window_seconds: int = 60
    rate_limit_max_entries: int = 50000

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def user_storage_quota_bytes(self) -> int:
        return self.user_storage_quota_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
