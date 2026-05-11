from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.environment import Environment
from app.models.project import Project, ProjectMember, ProjectRole
from app.models.user import User
from app.schemas.project import (
    EnvironmentCreate,
    EnvironmentResponse,
    MemberResponse,
    MemberUpsert,
    MemberRemove,
    ProjectCreate,
    ProjectResponse,
)
from app.services.rbac import ADMIN_ROLES, get_project_by_slug, require_role

router = APIRouter()


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: DbSession, current_user: CurrentUser) -> Project:
    existing = db.scalar(select(Project).where(Project.slug == payload.slug))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Project slug already exists"
        )

    project = Project(
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        created_by_id=current_user.id,
    )
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=current_user.id, role=ProjectRole.owner))
    db.commit()
    db.refresh(project)
    return project


@router.get("", response_model=list[ProjectResponse])
def list_projects(db: DbSession, current_user: CurrentUser) -> list[Project]:
    return list(
        db.scalars(
            select(Project)
            .join(ProjectMember)
            .where(ProjectMember.user_id == current_user.id)
            .order_by(Project.created_at.desc())
        )
    )


@router.post(
    "/{project_slug}/environments",
    response_model=EnvironmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_environment(
    project_slug: str,
    payload: EnvironmentCreate,
    db: DbSession,
    current_user: CurrentUser,
) -> Environment:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)

    existing = db.scalar(
        select(Environment).where(
            Environment.project_id == project.id, Environment.slug == payload.slug
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Environment already exists"
        )

    environment = Environment(project_id=project.id, name=payload.name, slug=payload.slug)
    db.add(environment)
    db.commit()
    db.refresh(environment)
    return environment


@router.get("/{project_slug}/environments", response_model=list[EnvironmentResponse])
def list_environments(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[Environment]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, set(ProjectRole))
    return list(
        db.scalars(
            select(Environment)
            .where(Environment.project_id == project.id)
            .order_by(Environment.created_at.asc())
        )
    )


@router.put("/{project_slug}/members", response_model=MemberResponse)
def upsert_member(
    project_slug: str,
    payload: MemberUpsert,
    db: DbSession,
    current_user: CurrentUser,
) -> MemberResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    target = db.scalar(select(User).where(User.email == payload.email.lower()))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    membership = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == target.id,
        )
    )
    if membership is None:
        membership = ProjectMember(project_id=project.id, user_id=target.id, role=payload.role)
        db.add(membership)
    else:
        membership.role = payload.role

    db.commit()
    return MemberResponse(user_id=target.id, email=target.email, role=membership.role)


@router.get("/{project_slug}/members", response_model=list[MemberResponse])
def list_members(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[MemberResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project.id)
        .order_by(User.email.asc())
    ).all()
    return [
        MemberResponse(user_id=user.id, email=user.email, role=membership.role)
        for membership, user in rows
    ]


@router.delete("/{project_slug}/members", response_model=MemberRemove)
def remove_member(
    project_slug: str,
    payload: MemberRemove,
    db: DbSession,
    current_user: CurrentUser,
) -> MemberRemove:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)

    membership = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == payload.user_id,
        )
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    db.delete(membership)
    db.commit()
    return MemberRemove(user_id=payload.user_id, email=payload.email)
