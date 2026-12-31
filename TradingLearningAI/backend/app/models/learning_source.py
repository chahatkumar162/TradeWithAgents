from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LearningSource(Base):
    __tablename__ = "learning_sources"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('YOUTUBE_VIDEO', 'YOUTUBE_CHANNEL', 'PDF', 'ARTICLE', "
            "'WEBINAR', 'BOOK_REFERENCE', 'RESEARCH_PAPER', 'OTHER')",
            name="ck_learning_sources_type",
        ),
        CheckConstraint(
            "source_status IN ('DISCOVERED', 'REVIEW_REQUIRED', 'APPROVED', "
            "'REJECTED', 'UNAVAILABLE', 'ARCHIVED')",
            name="ck_learning_sources_status",
        ),
        UniqueConstraint(
            "source_type", "canonical_uri", name="uq_learning_source_identity"
        ),
        Index("ix_learning_sources_type_status", "source_type", "source_status"),
        Index("ix_learning_sources_discovered_at", "discovered_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    submitted_uri: Mapped[str] = mapped_column(String(2048), nullable=False)
    canonical_uri: Mapped[str] = mapped_column(String(2048), nullable=False)
    native_source_id: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(500))
    author_or_publisher: Mapped[str | None] = mapped_column(String(300))
    language: Mapped[str | None] = mapped_column(String(35))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    source_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="REVIEW_REQUIRED",
        server_default="REVIEW_REQUIRED",
    )
    source_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SourcePolicyDecision(Base):
    __tablename__ = "source_policy_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision_status IN ('ALLOWED', 'REFERENCE_ONLY', 'DENIED', "
            "'REVIEW_REQUIRED', 'EXPIRED', 'REVOKED')",
            name="ck_source_policy_decisions_status",
        ),
        CheckConstraint(
            "basis_type IN ('USER_PROVIDED', 'LICENSE', 'PUBLIC_DOMAIN', "
            "'OPEN_LICENSE', 'WRITTEN_PERMISSION', 'TERMS_REVIEW', 'OTHER')",
            name="ck_source_policy_decisions_basis",
        ),
        CheckConstraint(
            "policy_version >= 1", name="ck_source_policy_version_positive"
        ),
        UniqueConstraint(
            "source_id", "policy_version", name="uq_source_policy_version"
        ),
        Index("ix_source_policy_decisions_source_created", "source_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("learning_sources.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    decision_status: Mapped[str] = mapped_column(String(30), nullable=False)
    fetch_metadata: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    download_content: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    transcribe: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    store_full_text: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    store_excerpt: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    embed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    use_for_training: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    redistribute: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attribution_text: Mapped[str | None] = mapped_column(Text)
    basis_type: Mapped[str] = mapped_column(String(30), nullable=False)
    basis_reference: Mapped[str | None] = mapped_column(String(2048))
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str] = mapped_column(String(150), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SourceAuditEvent(Base):
    __tablename__ = "source_audit_events"
    __table_args__ = (
        Index("ix_source_audit_object_time", "object_type", "object_id", "occurred_at"),
        Index("ix_source_audit_correlation", "correlation_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    actor_id: Mapped[str] = mapped_column(String(150), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    object_type: Mapped[str] = mapped_column(String(50), nullable=False)
    object_id: Mapped[str] = mapped_column(String(100), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    correlation_id: Mapped[str | None] = mapped_column(String(100))
    policy_decision_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_policy_decisions.id", ondelete="SET NULL"),
    )
    policy_version: Mapped[int | None] = mapped_column(Integer)
    event_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
