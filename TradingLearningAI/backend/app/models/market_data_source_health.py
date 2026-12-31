from datetime import datetime

from sqlalchemy import (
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
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


HEALTH_STATUSES = ("HEALTHY", "DEGRADED", "DOWN", "UNKNOWN")


class MarketDataSourceHealth(Base):
    __tablename__ = "market_data_source_health"

    __table_args__ = (
        UniqueConstraint(
            "source_id",
            name="uq_market_data_source_health_source",
        ),
        CheckConstraint(
            "health_status IN ('HEALTHY', 'DEGRADED', 'DOWN', 'UNKNOWN')",
            name="ck_market_data_source_health_status",
        ),
        CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_market_data_source_health_failures",
        ),
        CheckConstraint(
            "response_latency_ms IS NULL OR response_latency_ms >= 0",
            name="ck_market_data_source_health_latency",
        ),
        Index("ix_market_data_source_health_status", "health_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    source_id: Mapped[int] = mapped_column(
        ForeignKey("market_data_sources.id", ondelete="CASCADE"),
        nullable=False,
    )

    health_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="UNKNOWN",
        server_default="UNKNOWN",
    )

    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_failure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    response_latency_ms: Mapped[int | None] = mapped_column(Integer)

    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    last_error: Mapped[str | None] = mapped_column(Text)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class MarketDataSourceHealthLog(Base):
    __tablename__ = "market_data_source_health_logs"

    __table_args__ = (
        CheckConstraint(
            "health_status IN ('HEALTHY', 'DEGRADED', 'DOWN', 'UNKNOWN')",
            name="ck_market_data_source_health_logs_status",
        ),
        CheckConstraint(
            "response_latency_ms IS NULL OR response_latency_ms >= 0",
            name="ck_market_data_source_health_logs_latency",
        ),
        CheckConstraint(
            "http_status_code IS NULL OR "
            "http_status_code BETWEEN 100 AND 599",
            name="ck_market_data_source_health_logs_http_status",
        ),
        Index(
            "ix_market_data_source_health_logs_source_checked",
            "source_id",
            "checked_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    source_id: Mapped[int] = mapped_column(
        ForeignKey("market_data_sources.id", ondelete="CASCADE"),
        nullable=False,
    )

    health_status: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    response_latency_ms: Mapped[int | None] = mapped_column(Integer)
    http_status_code: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
