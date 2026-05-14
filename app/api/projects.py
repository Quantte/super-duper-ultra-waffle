from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import desc, select

from app.api.deps import CurrentUser, DbSession
from app.core.security import create_plain_token, hash_token, utcnow
from app.models.audit import AuditEvent
from app.models.environment import Environment
from app.models.project import Project, ProjectInvitation, ProjectMember, ProjectRepo, ProjectRole
from app.models.required_secret import RequiredSecret
from app.models.user import User
from app.schemas.project import (
    AuditEventResponse,
    EnvironmentCreate,
    EnvironmentResponse,
    InvitationCreate,
    InvitationCreated,
    InvitationResponse,
    MemberRemove,
    MemberResponse,
    MemberUpsert,
    ProjectCreate,
    ProjectResponse,
    RepoCreate,
    RepoResponse,
    RequiredSecretResponse,
    RequiredSecretUpsert,
)
from app.services.audit import record_audit
from app.services.mail import send_project_invitation
from app.services.rbac import ADMIN_ROLES, get_project_by_slug, require_role

router = APIRouter()


def _project_response(project: Project, role: ProjectRole) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        name=project.name,
        slug=project.slug,
        description=project.description,
        role=role,
        created_at=project.created_at,
    )


def _repo_response(repo: ProjectRepo) -> RepoResponse:
    return RepoResponse(id=repo.id, name=repo.name, slug=repo.slug, created_at=repo.created_at)


def _environment_response(environment: Environment) -> EnvironmentResponse:
    return EnvironmentResponse(
        id=environment.id,
        name=environment.name,
        slug=environment.slug,
        repo_slug=environment.repo.slug if environment.repo else None,
        created_at=environment.created_at,
    )


def _repo_or_404(db: DbSession, project: Project, repo_slug: str) -> ProjectRepo:
    repo = db.scalar(
        select(ProjectRepo).where(
            ProjectRepo.project_id == project.id, ProjectRepo.slug == repo_slug
        )
    )
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    return repo


def _default_repo(db: DbSession, project: Project) -> ProjectRepo:
    repo = db.scalar(
        select(ProjectRepo)
        .where(ProjectRepo.project_id == project.id, ProjectRepo.slug == "default")
        .limit(1)
    )
    if repo is None:
        repo = db.scalar(
            select(ProjectRepo)
            .where(ProjectRepo.project_id == project.id)
            .order_by(ProjectRepo.created_at.asc())
            .limit(1)
        )
    if repo is None:
        repo = ProjectRepo(project_id=project.id, name="Default", slug="default")
        db.add(repo)
        db.flush()
    for environment in db.scalars(
        select(Environment).where(
            Environment.project_id == project.id, Environment.repo_id.is_(None)
        )
    ):
        environment.repo_id = repo.id
    db.flush()
    return repo


def _aware_now_for(value):
    return datetime.now(UTC) if value.tzinfo is not None else utcnow()


@router.post("/invitations/{invite_token}/accept", response_model=ProjectResponse)
def accept_invitation(
    invite_token: str,
    db: DbSession,
    current_user: CurrentUser,
) -> ProjectResponse:
    invite = db.scalar(
        select(ProjectInvitation).where(ProjectInvitation.token_hash == hash_token(invite_token))
    )
    if invite is None or invite.revoked_at is not None or invite.accepted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found")
    if invite.expires_at <= _aware_now_for(invite.expires_at):
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Invitation expired")
    if invite.email != current_user.email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invitation belongs to another email",
        )

    membership = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == invite.project_id,
            ProjectMember.user_id == current_user.id,
        )
    )
    if membership is None:
        membership = ProjectMember(
            project_id=invite.project_id,
            user_id=current_user.id,
            role=invite.role,
        )
        db.add(membership)
    else:
        membership.role = invite.role

    invite.accepted_at = utcnow()
    record_audit(
        db,
        invite.project,
        current_user,
        "invitation.accept",
        "member",
        current_user.email,
        invite.role.value,
    )
    db.commit()
    db.refresh(invite.project)
    return _project_response(invite.project, membership.role)


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate, db: DbSession, current_user: CurrentUser
) -> ProjectResponse:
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
    db.add(ProjectRepo(project_id=project.id, name="Default", slug="default"))
    db.add(ProjectMember(project_id=project.id, user_id=current_user.id, role=ProjectRole.owner))
    record_audit(db, project, current_user, "project.create", "project", project.slug)
    db.commit()
    db.refresh(project)
    return _project_response(project, ProjectRole.owner)


@router.get("", response_model=list[ProjectResponse])
def list_projects(db: DbSession, current_user: CurrentUser) -> list[ProjectResponse]:
    rows = db.execute(
        select(Project, ProjectMember)
        .join(ProjectMember)
        .where(ProjectMember.user_id == current_user.id)
        .order_by(Project.created_at.desc())
    ).all()
    return [_project_response(project, membership.role) for project, membership in rows]


@router.delete("/{project_slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_slug: str, db: DbSession, current_user: CurrentUser) -> None:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, {ProjectRole.owner})
    record_audit(db, project, current_user, "project.delete", "project", project.slug)
    db.delete(project)
    db.commit()


@router.post(
    "/{project_slug}/repos",
    response_model=RepoResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_repo(
    project_slug: str,
    payload: RepoCreate,
    db: DbSession,
    current_user: CurrentUser,
) -> RepoResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    existing = db.scalar(
        select(ProjectRepo).where(
            ProjectRepo.project_id == project.id, ProjectRepo.slug == payload.slug
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Repository already exists"
        )
    repo = ProjectRepo(project_id=project.id, name=payload.name, slug=payload.slug)
    db.add(repo)
    record_audit(db, project, current_user, "repo.create", "repo", payload.slug)
    db.commit()
    db.refresh(repo)
    return _repo_response(repo)


@router.get("/{project_slug}/repos", response_model=list[RepoResponse])
def list_repos(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[RepoResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, set(ProjectRole))
    repos = list(
        db.scalars(
            select(ProjectRepo)
            .where(ProjectRepo.project_id == project.id)
            .order_by(ProjectRepo.created_at.asc())
        )
    )
    if not repos:
        repos = [_default_repo(db, project)]
        db.commit()
        db.refresh(repos[0])
    return [_repo_response(repo) for repo in repos]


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
) -> EnvironmentResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    repo = _default_repo(db, project)

    existing = db.scalar(
        select(Environment).where(
            Environment.project_id == project.id,
            Environment.repo_id == repo.id,
            Environment.slug == payload.slug,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Environment already exists"
        )

    environment = Environment(
        project_id=project.id, repo_id=repo.id, name=payload.name, slug=payload.slug
    )
    db.add(environment)
    record_audit(db, project, current_user, "environment.create", "environment", payload.slug)
    db.commit()
    db.refresh(environment)
    return _environment_response(environment)


@router.post(
    "/{project_slug}/repos/{repo_slug}/environments",
    response_model=EnvironmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_repo_environment(
    project_slug: str,
    repo_slug: str,
    payload: EnvironmentCreate,
    db: DbSession,
    current_user: CurrentUser,
) -> EnvironmentResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    repo = _repo_or_404(db, project, repo_slug)
    existing = db.scalar(
        select(Environment).where(
            Environment.project_id == project.id,
            Environment.repo_id == repo.id,
            Environment.slug == payload.slug,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Environment already exists"
        )

    environment = Environment(
        project_id=project.id, repo_id=repo.id, name=payload.name, slug=payload.slug
    )
    db.add(environment)
    record_audit(
        db,
        project,
        current_user,
        "environment.create",
        "environment",
        f"{repo.slug}/{payload.slug}",
    )
    db.commit()
    db.refresh(environment)
    return _environment_response(environment)


@router.delete("/{project_slug}/environments/{env_slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_environment(
    project_slug: str,
    env_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    repo = _default_repo(db, project)
    environment = db.scalar(
        select(Environment).where(
            Environment.project_id == project.id,
            Environment.repo_id == repo.id,
            Environment.slug == env_slug,
        )
    )
    if environment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environment not found")
    record_audit(db, project, current_user, "environment.delete", "environment", environment.slug)
    db.delete(environment)
    db.commit()


@router.delete(
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_repo_environment(
    project_slug: str,
    repo_slug: str,
    env_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    repo = _repo_or_404(db, project, repo_slug)
    environment = db.scalar(
        select(Environment).where(
            Environment.project_id == project.id,
            Environment.repo_id == repo.id,
            Environment.slug == env_slug,
        )
    )
    if environment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environment not found")
    record_audit(
        db,
        project,
        current_user,
        "environment.delete",
        "environment",
        f"{repo.slug}/{environment.slug}",
    )
    db.delete(environment)
    db.commit()


@router.get("/{project_slug}/environments", response_model=list[EnvironmentResponse])
def list_environments(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[EnvironmentResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, set(ProjectRole))
    environments = list(
        db.scalars(
            select(Environment)
            .where(Environment.project_id == project.id)
            .order_by(Environment.created_at.asc())
        )
    )
    return [_environment_response(environment) for environment in environments]


@router.get(
    "/{project_slug}/repos/{repo_slug}/environments",
    response_model=list[EnvironmentResponse],
)
def list_repo_environments(
    project_slug: str,
    repo_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[EnvironmentResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, set(ProjectRole))
    repo = _repo_or_404(db, project, repo_slug)
    environments = list(
        db.scalars(
            select(Environment)
            .where(Environment.project_id == project.id, Environment.repo_id == repo.id)
            .order_by(Environment.created_at.asc())
        )
    )
    return [_environment_response(environment) for environment in environments]


@router.put("/{project_slug}/members", response_model=MemberResponse)
def upsert_member(
    project_slug: str,
    payload: MemberUpsert,
    db: DbSession,
    current_user: CurrentUser,
) -> MemberResponse:
    project = get_project_by_slug(db, project_slug)
    current_membership = require_role(db, project, current_user, ADMIN_ROLES)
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
        action = "member.add"
    else:
        if membership.role == ProjectRole.owner and current_membership.role != ProjectRole.owner:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Admins cannot change owners"
            )
        membership.role = payload.role
        action = "member.update"

    record_audit(db, project, current_user, action, "member", target.email, payload.role.value)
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


@router.get("/{project_slug}/invitations", response_model=list[InvitationResponse])
def list_invitations(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[ProjectInvitation]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    return list(
        db.scalars(
            select(ProjectInvitation)
            .where(ProjectInvitation.project_id == project.id)
            .order_by(desc(ProjectInvitation.created_at))
        )
    )


@router.post(
    "/{project_slug}/invitations",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    project_slug: str,
    payload: InvitationCreate,
    db: DbSession,
    current_user: CurrentUser,
) -> InvitationCreated:
    project = get_project_by_slug(db, project_slug)
    current_membership = require_role(db, project, current_user, ADMIN_ROLES)
    if payload.role == ProjectRole.owner and current_membership.role != ProjectRole.owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admins cannot invite owners"
        )
    email = payload.email.lower()

    existing_user = db.scalar(select(User).where(User.email == email))
    if existing_user is not None:
        existing_member = db.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == existing_user.id,
            )
        )
        if existing_member is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="User is already a project member",
            )

    old_pending = list(
        db.scalars(
            select(ProjectInvitation).where(
                ProjectInvitation.project_id == project.id,
                ProjectInvitation.email == email,
                ProjectInvitation.accepted_at.is_(None),
                ProjectInvitation.revoked_at.is_(None),
            )
        )
    )
    for invite in old_pending:
        invite.revoked_at = utcnow()

    plain_token = create_plain_token()
    invite = ProjectInvitation(
        project_id=project.id,
        email=email,
        role=payload.role,
        token_hash=hash_token(plain_token),
        created_by_id=current_user.id,
        expires_at=utcnow() + timedelta(days=7),
    )
    db.add(invite)
    record_audit(
        db, project, current_user, "invitation.create", "member", email, payload.role.value
    )
    send_project_invitation(email, project.name, current_user.email, plain_token)
    db.commit()
    db.refresh(invite)
    return InvitationCreated(
        id=invite.id,
        email=invite.email,
        role=invite.role,
        token=plain_token,
        expires_at=invite.expires_at,
    )


@router.delete("/{project_slug}/invitations/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(
    project_slug: str,
    invite_id: str,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    invite = db.scalar(
        select(ProjectInvitation).where(
            ProjectInvitation.project_id == project.id,
            ProjectInvitation.id == invite_id,
        )
    )
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found")
    invite.revoked_at = utcnow()
    record_audit(db, project, current_user, "invitation.revoke", "member", invite.email)
    db.commit()


@router.delete("/{project_slug}/members", response_model=MemberRemove)
def remove_member(
    project_slug: str,
    payload: MemberRemove,
    db: DbSession,
    current_user: CurrentUser,
) -> MemberRemove:
    project = get_project_by_slug(db, project_slug)
    current_membership = require_role(db, project, current_user, ADMIN_ROLES)

    membership = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == payload.user_id,
        )
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    if membership.role == ProjectRole.owner and current_membership.role != ProjectRole.owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admins cannot remove owners"
        )
    record_audit(db, project, current_user, "member.remove", "member", payload.email)
    db.delete(membership)
    db.commit()
    return MemberRemove(user_id=payload.user_id, email=payload.email)


@router.get("/{project_slug}/required-secrets", response_model=list[RequiredSecretResponse])
def list_required_secrets(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[RequiredSecret]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, set(ProjectRole))
    return list(
        db.scalars(
            select(RequiredSecret)
            .where(RequiredSecret.project_id == project.id)
            .order_by(RequiredSecret.key.asc())
        )
    )


@router.put("/{project_slug}/required-secrets", response_model=RequiredSecretResponse)
def upsert_required_secret(
    project_slug: str,
    payload: RequiredSecretUpsert,
    db: DbSession,
    current_user: CurrentUser,
) -> RequiredSecret:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    required = db.scalar(
        select(RequiredSecret).where(
            RequiredSecret.project_id == project.id,
            RequiredSecret.key == payload.key,
        )
    )
    if required is None:
        required = RequiredSecret(
            project_id=project.id, key=payload.key, description=payload.description
        )
        db.add(required)
        action = "required_secret.create"
    else:
        required.description = payload.description
        action = "required_secret.update"
    record_audit(db, project, current_user, action, "required_secret", payload.key)
    db.commit()
    db.refresh(required)
    return required


@router.delete("/{project_slug}/required-secrets/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_required_secret(
    project_slug: str,
    key: str,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    required = db.scalar(
        select(RequiredSecret).where(
            RequiredSecret.project_id == project.id,
            RequiredSecret.key == key,
        )
    )
    if required is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Required key not found")
    record_audit(db, project, current_user, "required_secret.delete", "required_secret", key)
    db.delete(required)
    db.commit()


@router.get("/{project_slug}/audit", response_model=list[AuditEventResponse])
def list_audit_events(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[AuditEventResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, ADMIN_ROLES)
    rows = db.execute(
        select(AuditEvent, User)
        .join(User, User.id == AuditEvent.actor_id, isouter=True)
        .where(AuditEvent.project_id == project.id)
        .order_by(desc(AuditEvent.created_at))
        .limit(200)
    ).all()
    return [
        AuditEventResponse(
            id=event.id,
            actor_email=user.email if user else None,
            action=event.action,
            target_type=event.target_type,
            target=event.target,
            detail=event.detail,
            created_at=event.created_at,
        )
        for event, user in rows
    ]
