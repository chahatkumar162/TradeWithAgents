"""Add learning source registry and policy audit for P1-A.

Revision ID: a71c9e2f4b10
Revises: 5ddb440c52af
Create Date: 2026-11-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a71c9e2f4b10"
down_revision: str | None = "5ddb440c52af"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "learning_sources",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("source_type", sa.String(30), nullable=False),
        sa.Column("submitted_uri", sa.String(2048), nullable=False),
        sa.Column("canonical_uri", sa.String(2048), nullable=False),
        sa.Column("native_source_id", sa.String(255)),
        sa.Column("title", sa.String(500)),
        sa.Column("author_or_publisher", sa.String(300)),
        sa.Column("language", sa.String(35)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "source_status",
            sa.String(30),
            server_default="REVIEW_REQUIRED",
            nullable=False,
        ),
        sa.Column(
            "source_metadata",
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ("
            "'YOUTUBE_VIDEO', 'YOUTUBE_CHANNEL', 'PDF', 'ARTICLE', "
            "'WEBINAR', 'BOOK_REFERENCE', 'RESEARCH_PAPER', 'OTHER')",
            name="ck_learning_sources_type",
        ),
        sa.CheckConstraint(
            "source_status IN ("
            "'DISCOVERED', 'REVIEW_REQUIRED', 'APPROVED', 'REJECTED', "
            "'UNAVAILABLE', 'ARCHIVED')",
            name="ck_learning_sources_status",
        ),
        sa.UniqueConstraint(
            "source_type",
            "canonical_uri",
            name="uq_learning_source_identity",
        ),
    )
    op.create_index(
        "ix_learning_sources_type_status",
        "learning_sources",
        ["source_type", "source_status"],
    )
    op.create_index(
        "ix_learning_sources_discovered_at",
        "learning_sources",
        ["discovered_at"],
    )

    op.create_table(
        "source_policy_decisions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("learning_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("decision_status", sa.String(30), nullable=False),
        sa.Column(
            "fetch_metadata",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "download_content",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "transcribe",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "store_full_text",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "store_excerpt",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("embed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "use_for_training",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "redistribute",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("retention_until", sa.DateTime(timezone=True)),
        sa.Column("attribution_text", sa.Text()),
        sa.Column("basis_type", sa.String(30), nullable=False),
        sa.Column("basis_reference", sa.String(2048)),
        sa.Column("review_notes", sa.Text()),
        sa.Column("reviewed_by", sa.String(150), nullable=False),
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision_status IN ("
            "'ALLOWED', 'REFERENCE_ONLY', 'DENIED', 'REVIEW_REQUIRED', "
            "'EXPIRED', 'REVOKED')",
            name="ck_source_policy_decisions_status",
        ),
        sa.CheckConstraint(
            "basis_type IN ("
            "'USER_PROVIDED', 'LICENSE', 'PUBLIC_DOMAIN', 'OPEN_LICENSE', "
            "'WRITTEN_PERMISSION', 'TERMS_REVIEW', 'OTHER')",
            name="ck_source_policy_decisions_basis",
        ),
        sa.CheckConstraint(
            "policy_version >= 1",
            name="ck_source_policy_version_positive",
        ),
        sa.CheckConstraint(
            "NOT (store_full_text OR transcribe) OR download_content",
            name="ck_source_policy_content_requires_download",
        ),
        sa.CheckConstraint(
            "decision_status NOT IN "
            "('DENIED', 'REVIEW_REQUIRED', 'EXPIRED', 'REVOKED') OR "
            "NOT (fetch_metadata OR download_content OR transcribe OR "
            "store_full_text OR store_excerpt OR embed OR use_for_training "
            "OR redistribute)",
            name="ck_source_policy_nonpermitting_flags",
        ),
        sa.UniqueConstraint(
            "source_id",
            "policy_version",
            name="uq_source_policy_version",
        ),
    )
    op.create_index(
        "ix_source_policy_decisions_source_created",
        "source_policy_decisions",
        ["source_id", "created_at"],
    )

    op.create_table(
        "source_audit_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("actor_id", sa.String(150), nullable=False),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("object_type", sa.String(50), nullable=False),
        sa.Column("object_id", sa.String(100), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("correlation_id", sa.String(100)),
        sa.Column(
            "policy_decision_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("source_policy_decisions.id", ondelete="SET NULL"),
        ),
        sa.Column("policy_version", sa.Integer()),
        sa.Column(
            "event_metadata",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_source_audit_object_time",
        "source_audit_events",
        ["object_type", "object_id", "occurred_at"],
    )
    op.create_index(
        "ix_source_audit_correlation",
        "source_audit_events",
        ["correlation_id"],
    )

    # Enforce append-only policy and audit history at the database layer.
    op.execute(
        """
        CREATE FUNCTION reject_source_history_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION
                'source policy and audit history are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_source_policy_append_only
        BEFORE UPDATE OR DELETE ON source_policy_decisions
        FOR EACH ROW EXECUTE FUNCTION reject_source_history_mutation()
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_source_audit_append_only
        BEFORE UPDATE OR DELETE ON source_audit_events
        FOR EACH ROW EXECUTE FUNCTION reject_source_history_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS "
        "trg_source_audit_append_only ON source_audit_events"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS "
        "trg_source_policy_append_only ON source_policy_decisions"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_source_history_mutation()")
    op.drop_index(
        "ix_source_audit_correlation",
        table_name="source_audit_events",
    )
    op.drop_index(
        "ix_source_audit_object_time",
        table_name="source_audit_events",
    )
    op.drop_table("source_audit_events")
    op.drop_index(
        "ix_source_policy_decisions_source_created",
        table_name="source_policy_decisions",
    )
    op.drop_table("source_policy_decisions")
    op.drop_index(
        "ix_learning_sources_discovered_at",
        table_name="learning_sources",
    )
    op.drop_index(
        "ix_learning_sources_type_status",
        table_name="learning_sources",
    )
    op.drop_table("learning_sources")
