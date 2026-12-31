from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InstrumentProviderMapping(Base):
    __tablename__ = "instrument_provider_mappings"

    __table_args__ = (
        UniqueConstraint(
            "provider",
            "provider_instrument_token",
            name="uq_provider_instrument_token",
        ),
        Index(
            "ix_provider_mapping_instrument_id",
            "instrument_id",
        ),
        Index(
            "ix_provider_mapping_symbol",
            "provider",
            "provider_symbol",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"),
        nullable=False,
    )

    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    provider_instrument_token: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    provider_exchange: Mapped[str] = mapped_column(
        String(30), nullable=False
    )
    provider_segment: Mapped[str] = mapped_column(
        String(30), nullable=False
    )
    provider_symbol: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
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
