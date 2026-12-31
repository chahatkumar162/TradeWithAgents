from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Instrument(Base):
    __tablename__ = "instruments"

    __table_args__ = (
        CheckConstraint(
            "instrument_type IN ('EQUITY', 'INDEX', 'FUTURE', 'OPTION')",
            name="ck_instruments_type",
        ),
        CheckConstraint(
            "option_type IS NULL OR option_type IN ('CE', 'PE')",
            name="ck_instruments_option_type",
        ),
        Index("ix_instruments_trading_symbol", "trading_symbol"),
        Index("ix_instruments_underlying_symbol", "underlying_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    instrument_key: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False
    )

    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    segment: Mapped[str] = mapped_column(String(30), nullable=False)
    instrument_type: Mapped[str] = mapped_column(String(20), nullable=False)

    trading_symbol: Mapped[str] = mapped_column(String(100), nullable=False)
    underlying_symbol: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str | None] = mapped_column(String(200))

    expiry_date: Mapped[date | None] = mapped_column(Date)
    strike_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    option_type: Mapped[str | None] = mapped_column(String(2))

    lot_size: Mapped[int | None] = mapped_column(Integer)
    tick_size: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))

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
