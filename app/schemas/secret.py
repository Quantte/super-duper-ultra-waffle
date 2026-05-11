from datetime import datetime

from pydantic import BaseModel, Field

from app.models.secret import SecretRevisionAction


class SecretWrite(BaseModel):
    key: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=180)
    value: str
    message: str | None = Field(default=None, max_length=240)


class SecretBulkWrite(BaseModel):
    secrets: list[SecretWrite] = Field(min_length=1, max_length=500)
    message: str | None = Field(default=None, max_length=240)


class SecretResponse(BaseModel):
    key: str
    value: str
    version: int
    updated_at: datetime


class SecretRevisionResponse(BaseModel):
    version: int
    action: SecretRevisionAction
    value: str | None
    actor_email: str
    commit_id: str
    message: str
    created_at: datetime


class CommitResponse(BaseModel):
    id: str
    environment: str
    actor_email: str
    message: str
    created_at: datetime
    changed_keys: list[str]
