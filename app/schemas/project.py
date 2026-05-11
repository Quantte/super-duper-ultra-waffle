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
