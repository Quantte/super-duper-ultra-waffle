from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.project import Project
from app.models.user import User


def record_audit(
    db: Session,
    project: Project,
    actor: User | None,
    action: str,
    target_type: str,
    target: str,
    detail: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        project_id=project.id,
        actor_id=actor.id if actor else None,
        action=action,
        target_type=target_type,
        target=target,
        detail=detail,
    )
    db.add(event)
    return event
