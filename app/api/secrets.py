from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DbSession
from app.core.security import decrypt_secret
from app.models.environment import Environment
from app.models.secret import Secret, SecretCommit, SecretRevision, SecretRevisionAction
from app.models.user import User
from app.schemas.secret import (
    CommitResponse,
    SecretBulkWrite,
    SecretResponse,
    SecretRevisionResponse,
    SecretWrite,
)
from app.services.rbac import (
    READ_SECRET_ROLES,
    WRITE_SECRET_ROLES,
    get_project_by_slug,
    require_role,
)
from app.services.secrets import (
    delete_secret,
    latest_revision,
    secret_value,
    write_many_secrets,
    write_secret,
)

router = APIRouter()


def _environment_or_404(db: DbSession, project_id: str, env_slug: str) -> Environment:
    environment = db.scalar(
        select(Environment).where(
            Environment.project_id == project_id, Environment.slug == env_slug
        )
    )
    if environment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environment not found")
    return environment


def _secret_or_404(db: DbSession, environment_id: str, key: str) -> Secret:
    secret = db.scalar(
        select(Secret).where(
            Secret.environment_id == environment_id,
            Secret.key == key,
            Secret.deleted_at.is_(None),
        )
    )
    if secret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Secret not found")
    return secret


@router.put(
    "/{project_slug}/environments/{env_slug}/secrets",
    response_model=SecretResponse,
    status_code=status.HTTP_201_CREATED,
)
def upsert_secret(
    project_slug: str,
    env_slug: str,
    payload: SecretWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> SecretResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug)

    secret = write_secret(
        db, environment, current_user, payload.key, payload.value, payload.message
    )
    db.commit()
    db.refresh(secret)
    value, version = secret_value(db, secret)
    return SecretResponse(
        key=secret.key, value=value, version=version, updated_at=secret.updated_at
    )


@router.get("/{project_slug}/environments/{env_slug}/secrets", response_model=list[SecretResponse])
def list_secrets(
    project_slug: str,
    env_slug: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[SecretResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug)

    secrets = db.scalars(
        select(Secret)
        .where(Secret.environment_id == environment.id, Secret.deleted_at.is_(None))
        .options(selectinload(Secret.revisions))
        .order_by(Secret.key.asc())
    )
    response: list[SecretResponse] = []
    for secret in secrets:
        value, version = secret_value(db, secret)
        response.append(
            SecretResponse(
                key=secret.key, value=value, version=version, updated_at=secret.updated_at
            )
        )
    return response


@router.put(
    "/{project_slug}/environments/{env_slug}/secrets/bulk",
    response_model=list[SecretResponse],
    status_code=status.HTTP_201_CREATED,
)
def bulk_upsert_secrets(
    project_slug: str,
    env_slug: str,
    payload: SecretBulkWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> list[SecretResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug)

    values = {secret.key: secret.value for secret in payload.secrets}
    changed = write_many_secrets(db, environment, current_user, values, payload.message)
    db.commit()

    response: list[SecretResponse] = []
    for secret in changed:
        db.refresh(secret)
        value, version = secret_value(db, secret)
        response.append(
            SecretResponse(
                key=secret.key,
                value=value,
                version=version,
                updated_at=secret.updated_at,
            )
        )
    return response


@router.get(
    "/{project_slug}/environments/{env_slug}/secrets/{key}/history",
    response_model=list[SecretRevisionResponse],
)
def secret_history(
    project_slug: str,
    env_slug: str,
    key: str,
    db: DbSession,
    current_user: CurrentUser,
) -> list[SecretRevisionResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug)
    secret = db.scalar(
        select(Secret).where(Secret.environment_id == environment.id, Secret.key == key)
    )
    if secret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Secret not found")

    rows = db.execute(
        select(SecretRevision, SecretCommit, User)
        .join(SecretCommit, SecretCommit.id == SecretRevision.commit_id)
        .join(User, User.id == SecretRevision.actor_id)
        .where(SecretRevision.secret_id == secret.id)
        .order_by(desc(SecretRevision.version))
    ).all()
    return [
        SecretRevisionResponse(
            version=revision.version,
            action=revision.action,
            value=decrypt_secret(revision.encrypted_value)
            if revision.action is not SecretRevisionAction.delete and revision.encrypted_value
            else None,
            actor_email=user.email,
            commit_id=commit.id,
            message=commit.message,
            created_at=revision.created_at,
        )
        for revision, commit, user in rows
    ]


@router.delete("/{project_slug}/environments/{env_slug}/secrets/{key}", status_code=204)
def remove_secret(
    project_slug: str,
    env_slug: str,
    key: str,
    db: DbSession,
    current_user: CurrentUser,
    message: str | None = Query(default=None, max_length=240),
) -> Response:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug)
    secret = _secret_or_404(db, environment.id, key)
    latest = latest_revision(db, secret)
    if latest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Secret not found")

    delete_secret(db, secret, current_user, message)
    db.commit()
    return Response(status_code=204)


@router.get("/{project_slug}/commits", response_model=list[CommitResponse])
def list_commits(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
    env: str | None = None,
) -> list[CommitResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    statement = (
        select(SecretCommit, Environment, User)
        .join(Environment, Environment.id == SecretCommit.environment_id)
        .join(User, User.id == SecretCommit.actor_id)
        .where(SecretCommit.project_id == project.id)
        .order_by(desc(SecretCommit.created_at))
    )
    if env is not None:
        statement = statement.where(Environment.slug == env)

    rows = db.execute(statement).all()
    responses: list[CommitResponse] = []
    for commit, environment, user in rows:
        changed_keys = list(
            db.scalars(
                select(Secret.key)
                .join(SecretRevision, SecretRevision.secret_id == Secret.id)
                .where(SecretRevision.commit_id == commit.id)
                .order_by(Secret.key.asc())
            )
        )
        responses.append(
            CommitResponse(
                id=commit.id,
                environment=environment.slug,
                actor_email=user.email,
                message=commit.message,
                created_at=commit.created_at,
                changed_keys=changed_keys,
            )
        )
    return responses
