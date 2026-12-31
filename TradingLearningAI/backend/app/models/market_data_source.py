from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MarketDataSource(Base):
    __tablename__ = "market_data_sources"

    __table_args__ = (
        CheckConstraint(
            "provider_type IN "
            "('BROKER', 'EXCHANGE', 'DATA_VENDOR', 'NEWS')",
            name="ck_market_data_sources_provider_type",
        ),
        CheckConstraint(
            "priority >= 1",
            name="ck_market_data_sources_priority",
        ),
        Index(
            "ix_market_data_sources_enabled_priority",
            "is_enabled",
            "priority",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    provider_code: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False
    )

    display_name: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    provider_type: Mapped[str] = mapped_column(
        String(30), nullable=False
    )

    market: Mapped[str] = mapped_column(
        String(30), nullable=False
    )

    capabilities: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )

    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default="100"
    )

    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    base_url: Mapped[str | None] = mapped_column(
        String(500)
    )

    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
