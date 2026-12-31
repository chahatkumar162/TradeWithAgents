"""Compute and store the technical snapshot of one instrument in one timeframe."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg

from tradingagents.analysis.technical import INTRADAY, compute_indicators, vwap_status
from tradingagents.market.calendar import MarketCalendar
from tradingagents.market.models import Instrument, Interval
from tradingagents.market.series import load_bars
from tradingagents.store.indicators import upsert_indicators


@dataclass(frozen=True)
class SnapshotResult:
    timeframe: Interval
    base: Interval | None
    bars: int
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: str = ""  # why nothing was computed
    vwap_note: str = ""  # why VWAP was left out, when it was


def snapshot(conn: psycopg.Connection, source: str, instrument: Instrument, timeframe: Interval, *,
             calendar: MarketCalendar, now: datetime) -> SnapshotResult:
    """Compute every indicator over all stored complete bars of ``timeframe`` and store the values.

    The whole stored history is used each time, because the recursive indicators start at its first bar;
    storing is idempotent, so a second run changes nothing unless the data or the rules did.
    """
    timeframe = Interval(timeframe)
    if timeframe == Interval.MAX:
        return SnapshotResult(timeframe, None, 0, skipped="max is a single bar, so no indicator is defined")
    found, base = load_bars(conn, source, instrument, timeframe, calendar=calendar, now=now)
    if not found:
        return SnapshotResult(timeframe, base, 0, skipped=f"no stored {base} candles from {source}")
    bars = [b.candle for b in found]
    with_vwap, why = vwap_status(instrument, timeframe, bars)
    values = compute_indicators(bars, with_vwap=with_vwap)
    inserted, updated, unchanged = upsert_indicators(
        conn, source, instrument.exchange_segment, instrument.security_id, timeframe, values)
    note = why if not with_vwap and timeframe in INTRADAY else ""
    return SnapshotResult(timeframe, base, len(bars), inserted, updated, unchanged, vwap_note=note)
