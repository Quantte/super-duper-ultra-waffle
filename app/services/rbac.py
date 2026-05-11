from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.project import Project, ProjectMember, ProjectRole
from app.models.user import User

ROLE_RANK = {
    ProjectRole.guest: 10,
    ProjectRole.viewer: 20,
    ProjectRole.developer: 30,
    ProjectRole.admin: 40,
    ProjectRole.owner: 50,
}

READ_SECRET_ROLES = {
    ProjectRole.owner,
    ProjectRole.admin,
    ProjectRole.developer,
    ProjectRole.viewer,
}
WRITE_SECRET_ROLES = {ProjectRole.owner, ProjectRole.admin, ProjectRole.developer}
ADMIN_ROLES = {ProjectRole.owner, ProjectRole.admin}


def get_project_by_slug(db: Session, slug: str) -> Project:
    project = db.scalar(select(Project).where(Project.slug == slug))
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def get_membership(db: Session, project: Project, user: User) -> ProjectMember:
    membership = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user.id,
        )
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a project member")
    return membership


def require_role(
    db: Session, project: Project, user: User, allowed: set[ProjectRole]
) -> ProjectMember:
    membership = get_membership(db, project, user)
    if membership.role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient project role"
        )
    return membership
