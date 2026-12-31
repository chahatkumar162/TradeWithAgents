"""Spot against futures for one underlying, read from stored candles."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import psycopg

from tradingagents.analysis import futures
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Instrument, Interval
from tradingagents.market.series import bar_end, load_bars
from tradingagents.store import instruments


@dataclass(frozen=True)
class FuturesView:
    symbol: str
    timeframe: Interval
    spot: Instrument | None = None
    near: Instrument | None = None
    following: Instrument | None = None
    basis: list[futures.BasisPoint] = field(default_factory=list)
    moves: list[futures.OiMove] = field(default_factory=list)
    trading_days_to_expiry: int | None = None
    skipped: str = ""


def futures_snapshot(conn: psycopg.Connection, symbol: str, timeframe: Interval, *, calendar: MarketCalendar,
                     now: datetime, spot_source: str = "dhan", future_source: str = "dhan",
                     segment: str | None = None, master_source: str = "dhan", z_window: int = 20, lookback: int = 1,
                     min_price_pct: float = 0.1, min_oi_pct: float = 0.5, roll_days: int = 3) -> FuturesView:
    """Basis and price/OI moves of the nearest future against its spot, from complete stored bars up to ``now``.

    ``spot_source`` and ``future_source`` name the candle sources; ``master_source`` the instrument master.
    """
    timeframe = Interval(timeframe)
    if timeframe == Interval.MAX:
        return FuturesView(symbol, timeframe, skipped="max is a single bar, so it has no series")
    today = now.astimezone(IST).date()
    spots = instruments.find_underlying(conn, symbol, segment, master_source)
    if not spots:
        return FuturesView(symbol, timeframe, skipped=f"no current instrument for {symbol!r}")
    chain = instruments.futures_chain(conn, symbol, today, master_source)
    if not chain:
        return FuturesView(symbol, timeframe, spots[0], skipped=f"no current future on {symbol!r}")
    near, following = chain[0], chain[1] if len(chain) > 1 else None

    spot_bars, base = load_bars(conn, spot_source, spots[0], timeframe, calendar=calendar, now=now)
    near_bars, _ = load_bars(conn, future_source, near, timeframe, calendar=calendar, now=now)
    if not spot_bars or not near_bars:
        missing = f"{spots[0].symbol} from {spot_source}" if not spot_bars else f"{near.symbol} from {future_source}"
        return FuturesView(symbol, timeframe, spots[0], near, following, skipped=f"no stored {base} candles of {missing}")
    next_bars = load_bars(conn, future_source, following, timeframe, calendar=calendar, now=now)[0] if following else []

    ends = lambda c: bar_end(c, timeframe, calendar)  # noqa: E731
    candles = [[b.candle for b in bars] for bars in (spot_bars, near_bars, next_bars)]
    basis = futures.basis_series(candles[0], candles[1], near.expiry, ends, z_window=z_window)
    moves = futures.oi_moves(candles[1], near.expiry, ends, next_bars=candles[2], lookback=lookback,
                             min_price_pct=min_price_pct, min_oi_pct=min_oi_pct, roll_days=roll_days)
    try:
        left = len(calendar.trading_days(near.exchange_segment, today + timedelta(days=1), near.expiry))
    except LookupError:
        left = None
    return FuturesView(symbol, timeframe, spots[0], near, following, basis, moves, left)
