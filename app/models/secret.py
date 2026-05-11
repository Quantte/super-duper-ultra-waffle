import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utcnow
from app.db.base import Base


class SecretRevisionAction(str, enum.Enum):
    create = "create"
    update = "update"
    delete = "delete"


class SecretCommit(Base):
    __tablename__ = "secret_commits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(
        ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    message: Mapped[str] = mapped_column(String(240), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    project = relationship("Project", back_populates="commits")
    environment = relationship("Environment", back_populates="commits")
    actor = relationship("User")
    revisions = relationship(
        "SecretRevision", back_populates="commit", cascade="all, delete-orphan"
    )


class Secret(Base):
    __tablename__ = "secrets"
    __table_args__ = (UniqueConstraint("environment_id", "key", name="uq_secret_environment_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[str] = mapped_column(
        ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(180), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    environment = relationship("Environment", back_populates="secrets")
    revisions = relationship(
        "SecretRevision",
        back_populates="secret",
        cascade="all, delete-orphan",
        order_by="SecretRevision.version.desc()",
    )


class SecretRevision(Base):
    __tablename__ = "secret_revisions"
    __table_args__ = (UniqueConstraint("secret_id", "version", name="uq_secret_revision_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    secret_id: Mapped[str] = mapped_column(
        ForeignKey("secrets.id", ondelete="CASCADE"), nullable=False
    )
    commit_id: Mapped[str] = mapped_column(
        ForeignKey("secret_commits.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[SecretRevisionAction] = mapped_column(Enum(SecretRevisionAction), nullable=False)
    encrypted_value: Mapped[str | None] = mapped_column(Text)
    value_fingerprint: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    secret = relationship("Secret", back_populates="revisions")
    commit = relationship("SecretCommit", back_populates="revisions")
    actor = relationship("User")
