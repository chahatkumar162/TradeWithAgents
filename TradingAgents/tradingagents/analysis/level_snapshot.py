"""Find and store the swing levels of one instrument in one timeframe."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import psycopg

from tradingagents.analysis.levels import DEFAULT_WINDOWS, find_swings
from tradingagents.market.calendar import MarketCalendar
from tradingagents.market.models import Instrument, Interval
from tradingagents.market.series import bar_end, load_bars
from tradingagents.store.levels import sync_levels


@dataclass(frozen=True)
class WindowResult:
    window: int
    levels: int
    active: int
    inserted: int
    updated: int
    unchanged: int
    removed: int


@dataclass(frozen=True)
class LevelResult:
    timeframe: Interval
    base: Interval | None
    bars: int
    windows: list[WindowResult] = field(default_factory=list)
    skipped: str = ""


def level_snapshot(conn: psycopg.Connection, source: str, instrument: Instrument, timeframe: Interval, *,
                   calendar: MarketCalendar, now: datetime, windows: tuple[int, ...] = DEFAULT_WINDOWS) -> LevelResult:
    """Find the swing levels in all stored complete bars of ``timeframe`` for each window and store them.

    Stored levels are made equal to what the candles give now. Nothing is changed when no candles are read.
    """
    timeframe = Interval(timeframe)
    if timeframe == Interval.MAX:
        return LevelResult(timeframe, None, 0, skipped="max is a single bar, so it has no swings")
    found, base = load_bars(conn, source, instrument, timeframe, calendar=calendar, now=now)
    if not found:
        return LevelResult(timeframe, base, 0, skipped=f"no stored {base} candles from {source}")
    bars = [b.candle for b in found]
    results = []
    for window in windows:
        levels = find_swings(bars, window, lambda c: bar_end(c, timeframe, calendar))
        counts = sync_levels(conn, source, instrument.exchange_segment, instrument.security_id, timeframe,
                             window, levels)
        results.append(WindowResult(window, len(levels), sum(1 for lv in levels if lv.broken_at is None), *counts))
    return LevelResult(timeframe, base, len(bars), results)
