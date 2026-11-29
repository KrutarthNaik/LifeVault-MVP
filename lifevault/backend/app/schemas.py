from datetime import datetime
from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


class UserRead(BaseModel):
    id: int
    email: EmailStr

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead
    recovery_code: str | None = None


class PasswordRecoveryRequest(BaseModel):
    email: EmailStr
    recovery_code: str = Field(min_length=10, max_length=100)
    new_password: str = Field(min_length=10, max_length=128)


class PasswordRecoveryResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead
    recovery_code: str


class DeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="unknown", max_length=40)
    device_identifier: str | None = Field(default=None, max_length=200)


class DeviceRead(BaseModel):
    id: int
    name: str
    platform: str
    device_identifier: str | None
    created_at: datetime
    last_seen_at: datetime

    model_config = {"from_attributes": True}


class BackupRead(BaseModel):
    id: int
    device_id: int | None
    original_filename: str
    category: str
    content_type: str
    size_bytes: int
    sha256: str
    encrypted_at_rest: bool
    client_encrypted: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}
