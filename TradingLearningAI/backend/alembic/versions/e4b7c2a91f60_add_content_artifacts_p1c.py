"""Add transcript artifacts and timestamped segments for P1-C.

Revision ID: e4b7c2a91f60
Revises: c82f14a9d631
Create Date: 2026-11-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e4b7c2a91f60"
down_revision: str | None = "c82f14a9d631"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("learning_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "ingestion_job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ingestion_jobs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "ingestion_attempt_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ingestion_job_attempts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("artifact_type", sa.String(30), nullable=False),
        sa.Column("storage_mode", sa.String(20), nullable=False),
        sa.Column("storage_uri", sa.String(500), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("language", sa.String(35)),
        sa.Column("parser_name", sa.String(80), nullable=False),
        sa.Column("parser_version", sa.String(40), nullable=False),
        sa.Column("validation_status", sa.String(20), nullable=False),
        sa.Column("retention_status", sa.String(30), nullable=False),
        sa.Column(
            "policy_decision_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("source_policy_decisions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column(
            "artifact_metadata",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "artifact_type IN ('TRANSCRIPT')",
            name="ck_content_artifacts_type",
        ),
        sa.CheckConstraint(
            "storage_mode IN ('FILE')",
            name="ck_content_artifacts_storage_mode",
        ),
        sa.CheckConstraint(
            "validation_status IN ('VALID', 'PARTIAL')",
            name="ck_content_artifacts_validation_status",
        ),
        sa.CheckConstraint(
            "retention_status IN ('ACTIVE', 'RESTRICTED', 'DELETE_PENDING', "
            "'DELETED', 'EXPIRED')",
            name="ck_content_artifacts_retention_status",
        ),
        sa.CheckConstraint("byte_size > 0", name="ck_content_artifacts_byte_size"),
        sa.CheckConstraint(
            "policy_version >= 1",
            name="ck_content_artifacts_policy_version",
        ),
        sa.UniqueConstraint("storage_uri", name="uq_content_artifacts_storage_uri"),
    )
    op.create_index(
        "ix_content_artifacts_source_created",
        "content_artifacts",
        ["source_id", "created_at"],
    )
    op.create_index(
        "ix_content_artifacts_job", "content_artifacts", ["ingestion_job_id"]
    )

    op.create_table(
        "content_segments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "artifact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("content_artifacts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.BigInteger(), nullable=False),
        sa.Column("end_ms", sa.BigInteger(), nullable=False),
        sa.Column("text_excerpt", sa.Text()),
        sa.Column("language", sa.String(35)),
        sa.Column(
            "segment_metadata",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "segment_index >= 0", name="ck_content_segments_index"
        ),
        sa.CheckConstraint(
            "start_ms >= 0 AND end_ms > start_ms",
            name="ck_content_segments_timestamps",
        ),
        sa.UniqueConstraint(
            "artifact_id", "segment_index",
            name="uq_content_segments_artifact_index",
        ),
    )
    op.create_index(
        "ix_content_segments_artifact_time",
        "content_segments",
        ["artifact_id", "start_ms"],
    )


def downgrade() -> None:
    op.drop_index("ix_content_segments_artifact_time", table_name="content_segments")
    op.drop_table("content_segments")
    op.drop_index("ix_content_artifacts_job", table_name="content_artifacts")
    op.drop_index(
        "ix_content_artifacts_source_created", table_name="content_artifacts"
    )
    op.drop_table("content_artifacts")
