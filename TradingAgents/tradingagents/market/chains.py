"""Take and store one option-chain snapshot."""

from __future__ import annotations

from datetime import date

import psycopg

from tradingagents.dataflows.errors import NoMarketDataError
from tradingagents.market.models import ChainSnapshot, Instrument
from tradingagents.market.provider import MarketDataProvider
from tradingagents.store.chains import insert_chain


def record_chain(conn: psycopg.Connection, provider: MarketDataProvider, underlying: Instrument,
                 today: date, expiry: date | None = None) -> tuple[ChainSnapshot, int | None]:
    """Fetch ``underlying``'s chain for ``expiry`` (default: the nearest expiry from ``today``) and store it.

    Returns the snapshot and its stored id, or ``None`` for the id if the same capture was already stored.
    """
    if expiry is None:
        upcoming = [e for e in provider.expiries(underlying) if e >= today]
        if not upcoming:
            raise NoMarketDataError(underlying.symbol, detail=f"no option expiry on or after {today}")
        expiry = upcoming[0]
    snapshot = provider.option_chain(underlying, expiry)
    return snapshot, insert_chain(conn, snapshot)
