from pathlib import Path
from typing import Protocol

from .config import settings


class StorageAdapter(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


class LocalStorage:
    def __init__(self) -> None:
        self.root = Path(settings.storage_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("Invalid storage key")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        return path.read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()


class S3Storage:
    def __init__(self) -> None:
        import boto3

        if not settings.aws_s3_bucket:
            raise RuntimeError("AWS_S3_BUCKET is required when STORAGE_BACKEND=s3")
        kwargs = {"region_name": settings.aws_region or None}
        if settings.aws_access_key_id:
            kwargs.update(
                aws_access_key_id=settings.aws_access_key_id,
                aws_secret_access_key=settings.aws_secret_access_key,
            )
        if settings.aws_endpoint_url:
            kwargs["endpoint_url"] = settings.aws_endpoint_url
        self.bucket = settings.aws_s3_bucket
        self.client = boto3.client("s3", **kwargs)

    def put(self, key: str, data: bytes) -> None:
        kwargs = {
            "Bucket": self.bucket,
            "Key": key,
            "Body": data,
            "ServerSideEncryption": "aws:kms" if settings.aws_s3_kms_key_id else "AES256",
        }
        if settings.aws_s3_kms_key_id:
            kwargs["SSEKMSKeyId"] = settings.aws_s3_kms_key_id
        self.client.put_object(**kwargs)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False


def get_storage() -> StorageAdapter:
    if settings.storage_backend.lower() == "s3":
        return S3Storage()
    return LocalStorage()
