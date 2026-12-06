from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base

__all__ = ["Project", "ProjectMember", "ProjectText", "Recording", "RecordingStatus"]


class RecordingStatus(str, PyEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(autoincrement=True, primary_key=True, init=False)
    name: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    # BCP 47 code of the texts (e.g. "nah"), so browsers and screen readers
    # don't read them as Spanish
    language: Mapped[str | None] = mapped_column(String(35), default=None)
    # How recorders reach the coordinator: an email, a phone number or a link
    contact: Mapped[str | None] = mapped_column(String(200), default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), init=False
    )


class ProjectMember(Base):
    """A user (records) or reviewer (reviews) in a project; what they do there
    follows from their global role."""

    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    id: Mapped[int] = mapped_column(autoincrement=True, primary_key=True, init=False)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # When a recorder confirmed being 18+ and agreed to take part; they can't
    # record in the project until then.
    consented_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )


class ProjectText(Base):
    __tablename__ = "project_texts"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    id: Mapped[int] = mapped_column(autoincrement=True, primary_key=True, init=False)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # From the CSV, or <file name>_<n> / <date>_<n>; stable id for exports
    key: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column()


class Recording(Base):
    """One recording per (text, user); re-recording a rejected one replaces it."""

    __tablename__ = "recordings"
    __table_args__ = (UniqueConstraint("text_id", "user_id"),)

    id: Mapped[int] = mapped_column(autoincrement=True, primary_key=True, init=False)
    text_id: Mapped[int] = mapped_column(
        ForeignKey("project_texts.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # Relative to RECORDINGS_DIR_PATH
    path: Mapped[str] = mapped_column(String(500))
    mime: Mapped[str] = mapped_column(String(100))
    # What the recorder actually said: their corrected/interpreted version of
    # the prompt, which may differ from ProjectText.content
    transcription: Mapped[str | None] = mapped_column(Text, default=None)
    status: Mapped[RecordingStatus] = mapped_column(
        Enum(RecordingStatus, native_enum=False),
        default=RecordingStatus.pending,
        index=True,
    )
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), default=None
    )
    review_comment: Mapped[str | None] = mapped_column(Text, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), init=False
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        init=False,
    )
