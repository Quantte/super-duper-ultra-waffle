from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, encrypt_secret, secret_fingerprint, utcnow
from app.models.environment import Environment
from app.models.secret import Secret, SecretCommit, SecretRevision, SecretRevisionAction
from app.models.user import User


def latest_revision(db: Session, secret: Secret) -> SecretRevision | None:
    return db.scalar(
        select(SecretRevision)
        .where(SecretRevision.secret_id == secret.id)
        .order_by(desc(SecretRevision.version))
        .limit(1)
    )


def secret_value(db: Session, secret: Secret) -> tuple[str, int]:
    revision = latest_revision(db, secret)
    if revision is None or revision.encrypted_value is None:
        raise ValueError("Secret has no readable value")
    return decrypt_secret(revision.encrypted_value), revision.version


def write_secret(
    db: Session,
    environment: Environment,
    actor: User,
    key: str,
    value: str,
    message: str | None = None,
) -> Secret:
    secret = db.scalar(
        select(Secret).where(Secret.environment_id == environment.id, Secret.key == key)
    )
    action = SecretRevisionAction.update
    if secret is None:
        secret = Secret(project_id=environment.project_id, environment_id=environment.id, key=key)
        db.add(secret)
        db.flush()
        action = SecretRevisionAction.create
    elif secret.deleted_at is not None:
        secret.deleted_at = None
        action = SecretRevisionAction.create

    current = latest_revision(db, secret)
    next_version = 1 if current is None else current.version + 1
    commit = SecretCommit(
        project_id=environment.project_id,
        environment_id=environment.id,
        actor_id=actor.id,
        message=message or f"{action.value} {key}",
    )
    db.add(commit)
    db.flush()
    db.add(
        SecretRevision(
            secret_id=secret.id,
            commit_id=commit.id,
            actor_id=actor.id,
            version=next_version,
            action=action,
            encrypted_value=encrypt_secret(value),
            value_fingerprint=secret_fingerprint(value),
        )
    )
    secret.updated_at = utcnow()
    return secret


def write_many_secrets(
    db: Session,
    environment: Environment,
    actor: User,
    secrets: dict[str, str],
    message: str | None = None,
) -> list[Secret]:
    commit = SecretCommit(
        project_id=environment.project_id,
        environment_id=environment.id,
        actor_id=actor.id,
        message=message or f"import {len(secrets)} secrets",
    )
    db.add(commit)
    db.flush()

    changed: list[Secret] = []
    for key, value in sorted(secrets.items()):
        secret = db.scalar(
            select(Secret).where(Secret.environment_id == environment.id, Secret.key == key)
        )
        action = SecretRevisionAction.update
        if secret is None:
            secret = Secret(
                project_id=environment.project_id, environment_id=environment.id, key=key
            )
            db.add(secret)
            db.flush()
            action = SecretRevisionAction.create
        elif secret.deleted_at is not None:
            secret.deleted_at = None
            action = SecretRevisionAction.create

        current = latest_revision(db, secret)
        next_version = 1 if current is None else current.version + 1
        db.add(
            SecretRevision(
                secret_id=secret.id,
                commit_id=commit.id,
                actor_id=actor.id,
                version=next_version,
                action=action,
                encrypted_value=encrypt_secret(value),
                value_fingerprint=secret_fingerprint(value),
            )
        )
        secret.updated_at = utcnow()
        changed.append(secret)

    return changed


def delete_secret(db: Session, secret: Secret, actor: User, message: str | None = None) -> None:
    current = latest_revision(db, secret)
    next_version = 1 if current is None else current.version + 1
    commit = SecretCommit(
        project_id=secret.project_id,
        environment_id=secret.environment_id,
        actor_id=actor.id,
        message=message or f"delete {secret.key}",
    )
    db.add(commit)
    db.flush()
    db.add(
        SecretRevision(
            secret_id=secret.id,
            commit_id=commit.id,
            actor_id=actor.id,
            version=next_version,
            action=SecretRevisionAction.delete,
            encrypted_value=None,
            value_fingerprint=None,
        )
    )
    secret.deleted_at = utcnow()
    secret.updated_at = utcnow()


def write_secret_changes(
    db: Session,
    environment: Environment,
    actor: User,
    changes: dict[str, str | None],
    message: str,
) -> list[Secret]:
    commit = SecretCommit(
        project_id=environment.project_id,
        environment_id=environment.id,
        actor_id=actor.id,
        message=message,
    )
    db.add(commit)
    db.flush()

    changed: list[Secret] = []
    for key, value in sorted(changes.items()):
        secret = db.scalar(
            select(Secret).where(Secret.environment_id == environment.id, Secret.key == key)
        )
        if secret is None:
            if value is None:
                continue
            secret = Secret(
                project_id=environment.project_id, environment_id=environment.id, key=key
            )
            db.add(secret)
            db.flush()

        current = latest_revision(db, secret)
        next_version = 1 if current is None else current.version + 1
        if value is None:
            action = SecretRevisionAction.delete
            encrypted_value = None
            value_fingerprint = None
            secret.deleted_at = utcnow()
        else:
            action = (
                SecretRevisionAction.create
                if current is None or secret.deleted_at is not None
                else SecretRevisionAction.update
            )
            encrypted_value = encrypt_secret(value)
            value_fingerprint = secret_fingerprint(value)
            secret.deleted_at = None

        db.add(
            SecretRevision(
                secret_id=secret.id,
                commit_id=commit.id,
                actor_id=actor.id,
                version=next_version,
                action=action,
                encrypted_value=encrypted_value,
                value_fingerprint=value_fingerprint,
            )
        )
        secret.updated_at = utcnow()
        changed.append(secret)

    return changed
