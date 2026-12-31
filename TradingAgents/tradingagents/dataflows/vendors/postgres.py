"""Prices, indicators and the verified snapshot from candles stored in Postgres.

Serves the Market Analyst from ``market.candle`` (filled by ``candles-backfill``)
instead of a live download. A TradingAgents symbol is matched to a stored
instrument: ``^NSEI``/``NIFTY`` to the Nifty index, ``TCS.NS`` to TCS on NSE,
``TCS.BO`` to TCS on BSE, a bare name to the index or stock of that name (NSE
first). Daily candles are read from the first source in ``candle_sources``
that has recent rows; nothing after the analysis date is ever read.

Stored prices are as traded, not adjusted for splits or dividends.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd
import psycopg

from tradingagents.dataflows.config import get_config
from tradingagents.dataflows.errors import (
    NoMarketDataError,
    VendorNotConfiguredError,
    VendorUnavailableError,
)
from tradingagents.dataflows.vendors.yahoo.market import get_stock_stats_indicators_window
from tradingagents.dataflows.vendors.yahoo.ohlcv import MAX_OHLCV_STALE_DAYS
from tradingagents.dataflows.vendors.yahoo.provider import INDEX_TICKERS
from tradingagents.dataflows.vendors.yahoo.snapshot import build_verified_market_snapshot
from tradingagents.market.calendar import IST
from tradingagents.market.models import Instrument, Interval
from tradingagents.store import db
from tradingagents.store.candles import read_candles
from tradingagents.store.instruments import find_underlying

VENDOR = "postgres"
HISTORY_YEARS = 5
_SUFFIX_SEGMENT = {".NS": "NSE_EQ", ".BO": "BSE_EQ"}
_INDEX_BY_TICKER = {ticker: name for name, ticker in INDEX_TICKERS.items()}
_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]


def instrument_query(symbol: str) -> tuple[str, str | None]:
    """The (name, exchange segment or None) to look up for a TradingAgents symbol."""
    s = symbol.strip().upper()
    if s in _INDEX_BY_TICKER:
        return _INDEX_BY_TICKER[s], "IDX_I"
    for suffix, segment in _SUFFIX_SEGMENT.items():
        if s.endswith(suffix) and len(s) > len(suffix):
            return s[: -len(suffix)], segment
    return s, None


def candle_sources() -> list[str]:
    raw = get_config().get("candle_sources") or "dhan,yfinance"
    return [s.strip() for s in str(raw).split(",") if s.strip()]


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), IST)


def _frame(candles) -> pd.DataFrame:
    rows = [(pd.Timestamp(c.start.astimezone(IST).date()), c.open, c.high, c.low, c.close, c.volume)
            for c in candles]
    return pd.DataFrame(rows, columns=_COLUMNS)


def _connect():
    try:
        return db.connect()
    except db.DatabaseNotConfiguredError as exc:
        raise VendorNotConfiguredError(str(exc)) from None
    except psycopg.OperationalError as exc:
        raise VendorUnavailableError(f"database unreachable: {db.scrub(str(exc))}") from None


def _resolve(conn, symbol: str) -> Instrument:
    name, segment = instrument_query(symbol)
    try:
        matches = find_underlying(conn, name, segment)
    except psycopg.errors.UndefinedTable:
        raise VendorNotConfiguredError("the database has no tables yet; run `tradingagents db-migrate`") from None
    if not matches:
        where = f" on {segment}" if segment else ""
        raise NoMarketDataError(symbol, name, f"no stored instrument named {name}{where}; "
                                "run `tradingagents db-load-instruments`")
    return matches[0]


def read_daily(symbol: str, first: date, last: date) -> pd.DataFrame:
    """Stored daily candles for ``symbol`` from ``first`` to ``last``, both inclusive.

    Takes the first configured source whose newest row in range is at most
    ``MAX_OHLCV_STALE_DAYS`` before ``last``. Raises ``NoMarketDataError`` when
    no source has such rows.
    """
    stale: str | None = None
    try:
        with _connect() as conn:
            inst = _resolve(conn, symbol)
            label = f"{inst.exchange_segment} {inst.symbol}"
            for source in candle_sources():
                candles = read_candles(conn, source, inst.exchange_segment, inst.security_id,
                                       Interval.D1, _midnight(first), _midnight(last + timedelta(days=1)))
                if not candles:
                    continue
                frame = _frame(candles)
                newest = frame["Date"].iloc[-1].date()
                if (last - newest).days > MAX_OHLCV_STALE_DAYS:
                    stale = stale or (f"newest stored {source} row is {newest}, "
                                      f"{(last - newest).days} days before {last} (stale)")
                    continue
                frame.attrs["source"] = source
                frame.attrs["instrument"] = label
                return frame
    except psycopg.OperationalError as exc:
        raise VendorUnavailableError(f"database query failed: {db.scrub(str(exc))}") from None
    raise NoMarketDataError(symbol, label, stale or (
        f"no stored daily candles from {', '.join(candle_sources())} between {first} and {last}; "
        "run `tradingagents candles-backfill`"))


def load_stored_ohlcv(symbol: str, as_of_date: str, fill_gaps: bool = True) -> pd.DataFrame:
    """Daily OHLCV up to and including ``as_of_date``, shaped like Yahoo's ``load_ohlcv``.

    Stored candles have no empty cells, so ``fill_gaps`` changes nothing; it is
    accepted so this can stand in for ``load_ohlcv``.
    """
    as_of = pd.to_datetime(as_of_date).date()
    return read_daily(symbol, as_of - timedelta(days=366 * HISTORY_YEARS), as_of)


def get_stock_data(symbol: str, start_date: str, end_date: str) -> str:
    """Stored daily OHLCV as CSV, in the same layout as the yfinance vendor."""
    first = datetime.strptime(start_date, "%Y-%m-%d").date()
    last = datetime.strptime(end_date, "%Y-%m-%d").date()
    frame = read_daily(symbol, first, last)
    out = frame.set_index("Date")
    for col in ("Open", "High", "Low", "Close"):
        out[col] = out[col].round(2)
    header = (f"# Stock data for {symbol.upper()} ({frame.attrs['instrument']}, stored {frame.attrs['source']} "
              f"candles, prices as traded) from {start_date} to {end_date}\n"
              f"# Total records: {len(out)}\n\n")
    return header + out.to_csv()


def get_indicators(symbol: str, indicator: str, as_of_date: str, look_back_days: int) -> str:
    return get_stock_stats_indicators_window(symbol, indicator, as_of_date, look_back_days,
                                             loader=load_stored_ohlcv)


def get_verified_market_snapshot(symbol: str, as_of_date: str, look_back_days: int = 30) -> str:
    return build_verified_market_snapshot(symbol, as_of_date, look_back_days, loader=load_stored_ohlcv)
