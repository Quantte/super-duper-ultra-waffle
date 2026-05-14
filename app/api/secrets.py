from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DbSession
from app.core.security import decrypt_secret
from app.models.environment import Environment
from app.models.project import Project, ProjectRepo
from app.models.required_secret import RequiredSecret
from app.models.secret import Secret, SecretCommit, SecretRevision, SecretRevisionAction
from app.models.user import User
from app.schemas.secret import (
    CommitChangeResponse,
    CommitDetailResponse,
    CommitResponse,
    EnvironmentCompareResponse,
    EnvironmentCompareRow,
    EnvironmentSyncRequest,
    ImportPreviewResponse,
    ImportPreviewRow,
    SecretBulkWrite,
    SecretImportPreview,
    SecretResponse,
    SecretRevisionResponse,
    SecretWrite,
)
from app.services.audit import record_audit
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
    write_secret_changes,
)

router = APIRouter()


def _short_commit_id(commit_id: str) -> str:
    return commit_id.replace("-", "")[:8]


def _revision_value(revision: SecretRevision | None) -> str | None:
    if (
        revision is None
        or revision.action is SecretRevisionAction.delete
        or revision.encrypted_value is None
    ):
        return None
    return decrypt_secret(revision.encrypted_value)


def _previous_revision(db: DbSession, revision: SecretRevision) -> SecretRevision | None:
    return db.scalar(
        select(SecretRevision)
        .where(
            SecretRevision.secret_id == revision.secret_id,
            SecretRevision.version < revision.version,
        )
        .order_by(desc(SecretRevision.version))
        .limit(1)
    )


def _commit_changes(db: DbSession, commit: SecretCommit) -> list[CommitChangeResponse]:
    rows = db.execute(
        select(SecretRevision, Secret)
        .join(Secret, Secret.id == SecretRevision.secret_id)
        .where(SecretRevision.commit_id == commit.id)
        .order_by(Secret.key.asc())
    ).all()
    changes: list[CommitChangeResponse] = []
    for revision, secret in rows:
        previous = _previous_revision(db, revision)
        changes.append(
            CommitChangeResponse(
                key=secret.key,
                action=revision.action,
                version=revision.version,
                before_value=_revision_value(previous),
                after_value=_revision_value(revision),
            )
        )
    return changes


def _commit_response(
    db: DbSession, commit: SecretCommit, environment: Environment, user: User
) -> CommitResponse:
    changed_keys = [change.key for change in _commit_changes(db, commit)]
    return CommitResponse(
        id=commit.id,
        short_id=_short_commit_id(commit.id),
        environment=environment.slug,
        actor_email=user.email,
        message=commit.message,
        created_at=commit.created_at,
        changed_keys=changed_keys,
    )


def _environment_or_404(
    db: DbSession, project_id: str, env_slug: str, repo_slug: str | None = None
) -> Environment:
    statement = select(Environment).where(
        Environment.project_id == project_id, Environment.slug == env_slug
    )
    if repo_slug is not None:
        statement = statement.join(ProjectRepo, ProjectRepo.id == Environment.repo_id).where(
            ProjectRepo.slug == repo_slug
        )
    environment = db.scalar(statement.order_by(Environment.created_at.asc()).limit(1))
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


def _active_secret_values(db: DbSession, environment: Environment) -> dict[str, str]:
    rows = db.scalars(
        select(Secret)
        .where(Secret.environment_id == environment.id, Secret.deleted_at.is_(None))
        .options(selectinload(Secret.revisions))
        .order_by(Secret.key.asc())
    )
    values: dict[str, str] = {}
    for secret in rows:
        values[secret.key] = secret_value(db, secret)[0]
    return values


def _required_keys(db: DbSession, project: Project) -> set[str]:
    return set(
        db.scalars(select(RequiredSecret.key).where(RequiredSecret.project_id == project.id))
    )


@router.put(
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}/secrets",
    response_model=SecretResponse,
    status_code=status.HTTP_201_CREATED,
)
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
    repo_slug: str | None = None,
) -> SecretResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug, repo_slug)

    secret = write_secret(
        db, environment, current_user, payload.key, payload.value, payload.message
    )
    record_audit(
        db, project, current_user, "secret.upsert", "secret", payload.key, environment.slug
    )
    db.commit()
    db.refresh(secret)
    value, version = secret_value(db, secret)
    return SecretResponse(
        key=secret.key, value=value, version=version, updated_at=secret.updated_at
    )


@router.get(
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}/secrets",
    response_model=list[SecretResponse],
)
@router.get("/{project_slug}/environments/{env_slug}/secrets", response_model=list[SecretResponse])
def list_secrets(
    project_slug: str,
    env_slug: str,
    db: DbSession,
    current_user: CurrentUser,
    repo_slug: str | None = None,
) -> list[SecretResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug, repo_slug)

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
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}/secrets/bulk",
    response_model=list[SecretResponse],
    status_code=status.HTTP_201_CREATED,
)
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
    repo_slug: str | None = None,
) -> list[SecretResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug, repo_slug)

    values = {secret.key: secret.value for secret in payload.secrets}
    changed = write_many_secrets(db, environment, current_user, values, payload.message)
    record_audit(
        db,
        project,
        current_user,
        "secret.bulk_upsert",
        "environment",
        environment.slug,
        f"{len(changed)} changed",
    )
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


@router.post(
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}/secrets/import-preview",
    response_model=ImportPreviewResponse,
)
@router.post(
    "/{project_slug}/environments/{env_slug}/secrets/import-preview",
    response_model=ImportPreviewResponse,
)
def preview_secret_import(
    project_slug: str,
    env_slug: str,
    payload: SecretImportPreview,
    db: DbSession,
    current_user: CurrentUser,
    repo_slug: str | None = None,
) -> ImportPreviewResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug, repo_slug)
    current = _active_secret_values(db, environment)
    rows: list[ImportPreviewRow] = []
    for secret in payload.secrets:
        current_value = current.get(secret.key)
        if current_value is None:
            status_value = "new"
        elif current_value == secret.value:
            status_value = "unchanged"
        else:
            status_value = "changed"
        rows.append(
            ImportPreviewRow(
                key=secret.key,
                status=status_value,
                current_value=current_value,
                next_value=secret.value,
            )
        )
    return ImportPreviewResponse(
        rows=rows,
        new_count=sum(row.status == "new" for row in rows),
        changed_count=sum(row.status == "changed" for row in rows),
        unchanged_count=sum(row.status == "unchanged" for row in rows),
    )


@router.get(
    "/{project_slug}/repos/{repo_slug}/environments/{source_env}/compare/{target_env}",
    response_model=EnvironmentCompareResponse,
)
@router.get(
    "/{project_slug}/environments/{source_env}/compare/{target_env}",
    response_model=EnvironmentCompareResponse,
)
def compare_environments(
    project_slug: str,
    source_env: str,
    target_env: str,
    db: DbSession,
    current_user: CurrentUser,
    repo_slug: str | None = None,
) -> EnvironmentCompareResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    source = _environment_or_404(db, project.id, source_env, repo_slug)
    target = _environment_or_404(db, project.id, target_env, repo_slug)
    source_values = _active_secret_values(db, source)
    target_values = _active_secret_values(db, target)
    required = _required_keys(db, project)
    keys = sorted(set(source_values) | set(target_values) | required)
    rows: list[EnvironmentCompareRow] = []
    for key in keys:
        source_value = source_values.get(key)
        target_value = target_values.get(key)
        if source_value is None:
            status_value = "missing_source"
        elif target_value is None:
            status_value = "missing_target"
        elif source_value == target_value:
            status_value = "same"
        else:
            status_value = "different"
        rows.append(
            EnvironmentCompareRow(
                key=key,
                status=status_value,
                source_value=source_value,
                target_value=target_value,
                required=key in required,
            )
        )
    return EnvironmentCompareResponse(
        source=source.slug,
        target=target.slug,
        rows=rows,
        missing_required_source=sorted(key for key in required if key not in source_values),
        missing_required_target=sorted(key for key in required if key not in target_values),
    )


@router.post(
    "/{project_slug}/repos/{repo_slug}/environments/{source_env}/sync/{target_env}",
    response_model=CommitResponse,
)
@router.post(
    "/{project_slug}/environments/{source_env}/sync/{target_env}",
    response_model=CommitResponse,
)
def sync_environment(
    project_slug: str,
    source_env: str,
    target_env: str,
    payload: EnvironmentSyncRequest,
    db: DbSession,
    current_user: CurrentUser,
    repo_slug: str | None = None,
) -> CommitResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    if source_env == target_env:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Source and target environments must be different",
        )

    source = _environment_or_404(db, project.id, source_env, repo_slug)
    target = _environment_or_404(db, project.id, target_env, repo_slug)
    source_values = _active_secret_values(db, source)
    target_values = _active_secret_values(db, target)

    values: dict[str, str] = {}
    for key, source_value in source_values.items():
        target_value = target_values.get(key)
        if payload.mode == "missing" and target_value is None:
            values[key] = source_value
        elif payload.mode == "changed" and target_value != source_value:
            values[key] = source_value
        elif payload.mode == "all":
            values[key] = source_value

    if not values:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing to sync")

    message = payload.message or f"sync {source.slug} to {target.slug}"
    changed = write_many_secrets(db, target, current_user, values, message)
    if not changed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing to sync")

    record_audit(
        db,
        project,
        current_user,
        "environment.sync",
        "environment",
        f"{source.slug}->{target.slug}",
        f"{len(changed)} changed",
    )
    db.commit()
    latest_commit = db.scalar(
        select(SecretCommit)
        .where(SecretCommit.environment_id == target.id)
        .order_by(desc(SecretCommit.created_at))
        .limit(1)
    )
    if latest_commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commit not found")
    return _commit_response(db, latest_commit, target, current_user)


@router.get(
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}/secrets/{key}/history",
    response_model=list[SecretRevisionResponse],
)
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
    repo_slug: str | None = None,
) -> list[SecretRevisionResponse]:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug, repo_slug)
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


@router.delete(
    "/{project_slug}/repos/{repo_slug}/environments/{env_slug}/secrets/{key}",
    status_code=204,
)
@router.delete("/{project_slug}/environments/{env_slug}/secrets/{key}", status_code=204)
def remove_secret(
    project_slug: str,
    env_slug: str,
    key: str,
    db: DbSession,
    current_user: CurrentUser,
    message: str | None = Query(default=None, max_length=240),
    repo_slug: str | None = None,
) -> Response:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    environment = _environment_or_404(db, project.id, env_slug, repo_slug)
    secret = _secret_or_404(db, environment.id, key)
    latest = latest_revision(db, secret)
    if latest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Secret not found")

    delete_secret(db, secret, current_user, message)
    record_audit(db, project, current_user, "secret.delete", "secret", key, environment.slug)
    db.commit()
    return Response(status_code=204)


@router.get("/{project_slug}/commits", response_model=list[CommitResponse])
def list_commits(
    project_slug: str,
    db: DbSession,
    current_user: CurrentUser,
    env: str | None = None,
    repo: str | None = None,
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
    if repo is not None:
        statement = statement.join(ProjectRepo, ProjectRepo.id == Environment.repo_id).where(
            ProjectRepo.slug == repo
        )

    rows = db.execute(statement).all()
    return [_commit_response(db, commit, environment, user) for commit, environment, user in rows]


@router.get("/{project_slug}/commits/{commit_id}", response_model=CommitDetailResponse)
def get_commit(
    project_slug: str,
    commit_id: str,
    db: DbSession,
    current_user: CurrentUser,
) -> CommitDetailResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, READ_SECRET_ROLES)
    row = db.execute(
        select(SecretCommit, Environment, User)
        .join(Environment, Environment.id == SecretCommit.environment_id)
        .join(User, User.id == SecretCommit.actor_id)
        .where(SecretCommit.project_id == project.id, SecretCommit.id == commit_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commit not found")

    commit, environment, user = row
    base = _commit_response(db, commit, environment, user)
    return CommitDetailResponse(**base.model_dump(), changes=_commit_changes(db, commit))


@router.post("/{project_slug}/commits/{commit_id}/revert", response_model=CommitResponse)
def revert_commit(
    project_slug: str,
    commit_id: str,
    db: DbSession,
    current_user: CurrentUser,
) -> CommitResponse:
    project = get_project_by_slug(db, project_slug)
    require_role(db, project, current_user, WRITE_SECRET_ROLES)
    row = db.execute(
        select(SecretCommit, Environment)
        .join(Environment, Environment.id == SecretCommit.environment_id)
        .where(SecretCommit.project_id == project.id, SecretCommit.id == commit_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commit not found")

    commit, environment = row
    changes = {change.key: change.before_value for change in _commit_changes(db, commit)}
    if not changes:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Commit has no changes")

    changed = write_secret_changes(
        db,
        environment,
        current_user,
        changes,
        f"revert {_short_commit_id(commit.id)} {commit.message}",
    )
    record_audit(
        db,
        project,
        current_user,
        "commit.revert",
        "commit",
        _short_commit_id(commit.id),
        commit.message,
    )
    db.commit()
    if not changed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing to revert")

    latest_commit = db.scalar(
        select(SecretCommit)
        .where(SecretCommit.environment_id == environment.id)
        .order_by(desc(SecretCommit.created_at))
        .limit(1)
    )
    if latest_commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commit not found")
    return _commit_response(db, latest_commit, environment, current_user)
