from datetime import datetime

from pydantic import BaseModel, Field

from app.models.project import ProjectRole


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str = Field(
        min_length=1,
        max_length=120,
        pattern=r"^[a-z0-9](?:[a-z0-9-]{0,118}[a-z0-9])?$",
    )
    description: str | None = None


class ProjectResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: str | None
    role: ProjectRole
    created_at: datetime

    model_config = {"from_attributes": True}


class RepoCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$",
    )


class RepoResponse(BaseModel):
    id: str
    name: str
    slug: str
    created_at: datetime

    model_config = {"from_attributes": True}


class EnvironmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$",
    )


class EnvironmentResponse(BaseModel):
    id: str
    name: str
    slug: str
    repo_slug: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class MemberUpsert(BaseModel):
    email: str
    role: ProjectRole


class MemberResponse(BaseModel):
    user_id: str
    email: str
    role: ProjectRole


class MemberRemove(BaseModel):
    user_id: str
    email: str


class InvitationCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: ProjectRole


class InvitationCreated(BaseModel):
    id: str
    email: str
    role: ProjectRole
    token: str
    expires_at: datetime


class InvitationResponse(BaseModel):
    id: str
    email: str
    role: ProjectRole
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None

    model_config = {"from_attributes": True}


class RequiredSecretUpsert(BaseModel):
    key: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=180)
    description: str | None = Field(default=None, max_length=500)


class RequiredSecretResponse(BaseModel):
    id: str
    key: str
    description: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditEventResponse(BaseModel):
    id: str
    actor_email: str | None
    action: str
    target_type: str
    target: str
    detail: str | None
    created_at: datetime
