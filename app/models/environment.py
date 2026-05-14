import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utcnow
from app.db.base import Base


class Environment(Base):
    __tablename__ = "environments"
    __table_args__ = (UniqueConstraint("repo_id", "slug", name="uq_environment_repo_slug"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    repo_id: Mapped[str | None] = mapped_column(ForeignKey("project_repos.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    project = relationship("Project", back_populates="environments")
    repo = relationship("ProjectRepo", back_populates="environments")
    secrets = relationship("Secret", back_populates="environment", cascade="all, delete-orphan")
    commits = relationship(
        "SecretCommit", back_populates="environment", cascade="all, delete-orphan"
    )
