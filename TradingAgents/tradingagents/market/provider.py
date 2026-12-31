"""The narrow interface every market data provider implements.

Consumers depend on this, never on a vendor module, so replacing or adding a
provider touches one adapter. Live streaming is a separate interface (phase 9).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol, runtime_checkable

from tradingagents.dataflows.errors import VendorError
from tradingagents.market.models import Candle, ChainSnapshot, Instrument, Interval


class NotSupportedByProvider(VendorError, NotImplementedError):
    """The provider does not serve this kind of data or this instrument."""


@runtime_checkable
class MarketDataProvider(Protocol):
    name: str

    def instruments(self, day: date) -> list[Instrument]:
        """Every instrument the provider lists for ``day``."""

    def candles(self, instrument: Instrument, interval: Interval,
                start: datetime, end: datetime) -> list[Candle]:
        """Candles starting in ``[start, end)``, oldest first, one per start time."""

    def expiries(self, underlying: Instrument) -> list[date]:
        """Active option expiries for ``underlying``, earliest first."""

    def option_chain(self, underlying: Instrument, expiry: date) -> ChainSnapshot:
        """Every strike of ``underlying``'s options for ``expiry``, as of now."""
