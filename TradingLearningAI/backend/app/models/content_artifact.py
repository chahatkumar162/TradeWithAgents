from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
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


class ContentArtifact(Base):
    __tablename__ = "content_artifacts"
    __table_args__ = (
        CheckConstraint(
            "artifact_type IN ('TRANSCRIPT')",
            name="ck_content_artifacts_type",
        ),
        CheckConstraint(
            "storage_mode IN ('FILE')",
            name="ck_content_artifacts_storage_mode",
        ),
        CheckConstraint(
            "validation_status IN ('VALID', 'PARTIAL')",
            name="ck_content_artifacts_validation_status",
        ),
        CheckConstraint(
            "retention_status IN ('ACTIVE', 'RESTRICTED', 'DELETE_PENDING', "
            "'DELETED', 'EXPIRED')",
            name="ck_content_artifacts_retention_status",
        ),
        CheckConstraint("byte_size > 0", name="ck_content_artifacts_byte_size"),
        CheckConstraint(
            "policy_version >= 1",
            name="ck_content_artifacts_policy_version",
        ),
        UniqueConstraint("storage_uri", name="uq_content_artifacts_storage_uri"),
        Index("ix_content_artifacts_source_created", "source_id", "created_at"),
        Index("ix_content_artifacts_job", "ingestion_job_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("learning_sources.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ingestion_job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ingestion_jobs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ingestion_attempt_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ingestion_job_attempts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    artifact_type: Mapped[str] = mapped_column(String(30), nullable=False)
    storage_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    language: Mapped[str | None] = mapped_column(String(35))
    parser_name: Mapped[str] = mapped_column(String(80), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(40), nullable=False)
    validation_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="VALID"
    )
    retention_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="ACTIVE"
    )
    policy_decision_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_policy_decisions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ContentSegment(Base):
    __tablename__ = "content_segments"
    __table_args__ = (
        CheckConstraint("segment_index >= 0", name="ck_content_segments_index"),
        CheckConstraint(
            "start_ms >= 0 AND end_ms > start_ms",
            name="ck_content_segments_timestamps",
        ),
        UniqueConstraint(
            "artifact_id", "segment_index", name="uq_content_segments_artifact_index"
        ),
        Index("ix_content_segments_artifact_time", "artifact_id", "start_ms"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    artifact_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("content_artifacts.id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    text_excerpt: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(35))
    segment_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
