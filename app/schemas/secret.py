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


class SecretImportPreview(BaseModel):
    secrets: list[SecretWrite] = Field(min_length=1, max_length=500)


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
    short_id: str
    environment: str
    actor_email: str
    message: str
    created_at: datetime
    changed_keys: list[str]


class CommitChangeResponse(BaseModel):
    key: str
    action: SecretRevisionAction
    version: int
    before_value: str | None
    after_value: str | None


class CommitDetailResponse(CommitResponse):
    changes: list[CommitChangeResponse]


class ImportPreviewRow(BaseModel):
    key: str
    status: str
    current_value: str | None = None
    next_value: str


class ImportPreviewResponse(BaseModel):
    rows: list[ImportPreviewRow]
    new_count: int
    changed_count: int
    unchanged_count: int


class EnvironmentCompareRow(BaseModel):
    key: str
    status: str
    source_value: str | None = None
    target_value: str | None = None
    required: bool


class EnvironmentCompareResponse(BaseModel):
    source: str
    target: str
    rows: list[EnvironmentCompareRow]
    missing_required_source: list[str]
    missing_required_target: list[str]


class EnvironmentSyncRequest(BaseModel):
    mode: str = Field(default="changed", pattern=r"^(missing|changed|all)$")
    message: str | None = Field(default=None, max_length=240)
