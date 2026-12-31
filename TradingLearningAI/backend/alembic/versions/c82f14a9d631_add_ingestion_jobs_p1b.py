"""Add durable ingestion jobs and attempts for P1-B.

Revision ID: c82f14a9d631
Revises: a71c9e2f4b10
Create Date: 2026-11-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c82f14a9d631"
down_revision: str | None = "a71c9e2f4b10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("learning_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("job_type", sa.String(30), nullable=False),
        sa.Column("adapter_name", sa.String(80), nullable=False),
        sa.Column("adapter_version", sa.String(40), nullable=False),
        sa.Column(
            "policy_decision_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("source_policy_decisions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="QUEUED"),
        sa.Column("idempotency_scope", sa.String(100), nullable=False),
        sa.Column("idempotency_key_hash", sa.String(64), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True)),
        sa.Column("locked_by", sa.String(120)),
        sa.Column("active_attempt_id", postgresql.UUID(as_uuid=True)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(80)),
        sa.Column("error_summary", sa.String(500)),
        sa.Column("correlation_id", sa.String(100)),
        sa.Column(
            "request_options",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result_summary",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            (
                "job_type IN ('METADATA_ONLY', 'CONTENT_IMPORT', "
                "'TRANSCRIPT_IMPORT', 'DOCUMENT_PARSE')"
            ),
            name="ck_ingestion_jobs_type",
        ),
        sa.CheckConstraint(
            (
                "status IN ('QUEUED', 'RUNNING', 'RETRYABLE_FAILURE', "
                "'WAITING_APPROVAL', 'COMPLETED', 'PARTIAL', 'FAILED', "
                "'CANCELLED', 'BLOCKED_RIGHTS', 'UNAVAILABLE')"
            ),
            name="ck_ingestion_jobs_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_ingestion_jobs_attempt_count"
        ),
        sa.CheckConstraint(
            "max_attempts BETWEEN 1 AND 5", name="ck_ingestion_jobs_max_attempts"
        ),
        sa.CheckConstraint(
            "attempt_count <= max_attempts", name="ck_ingestion_jobs_attempt_bounds"
        ),
        sa.CheckConstraint(
            "policy_version >= 1", name="ck_ingestion_jobs_policy_version"
        ),
        sa.UniqueConstraint(
            "idempotency_scope",
            "idempotency_key_hash",
            name="uq_ingestion_jobs_idempotency",
        ),
    )
    op.create_index(
        "ix_ingestion_jobs_queue",
        "ingestion_jobs",
        ["status", "next_retry_at", "requested_at"],
    )
    op.create_index(
        "ix_ingestion_jobs_source_requested",
        "ingestion_jobs",
        ["source_id", "requested_at"],
    )
    op.create_index(
        "ix_ingestion_jobs_policy", "ingestion_jobs", ["policy_decision_id"]
    )

    op.create_table(
        "ingestion_job_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ingestion_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(120), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="CLAIMED"),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(80)),
        sa.Column("error_summary", sa.String(500)),
        sa.Column("retryable", sa.Boolean()),
        sa.Column("retry_decision", sa.String(80)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            (
                "status IN ('CLAIMED', 'RUNNING', 'SUCCEEDED', "
                "'RETRYABLE_FAILURE', 'NON_RETRYABLE_FAILURE', "
                "'ABANDONED', 'BLOCKED_RIGHTS', 'CANCELLED')"
            ),
            name="ck_ingestion_attempt_status",
        ),
        sa.CheckConstraint("attempt_number >= 1", name="ck_ingestion_attempt_number"),
        sa.UniqueConstraint(
            "job_id", "attempt_number", name="uq_ingestion_attempt_number"
        ),
    )
    op.create_index(
        "ix_ingestion_attempts_job_created",
        "ingestion_job_attempts",
        ["job_id", "created_at"],
    )
    op.create_foreign_key(
        "fk_ingestion_jobs_active_attempt",
        "ingestion_jobs",
        "ingestion_job_attempts",
        ["active_attempt_id"],
        ["id"],
        ondelete="SET NULL",
        use_alter=True,
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_ingestion_jobs_active_attempt", "ingestion_jobs", type_="foreignkey"
    )
    op.drop_index(
        "ix_ingestion_attempts_job_created", table_name="ingestion_job_attempts"
    )
    op.drop_table("ingestion_job_attempts")
    op.drop_index("ix_ingestion_jobs_policy", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_source_requested", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_queue", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
