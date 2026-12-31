"""Find and store the pattern events of one instrument in one timeframe."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

import psycopg

from tradingagents.analysis.patterns.library import current_specs, run
from tradingagents.analysis.patterns.registry import DetectorSpec
from tradingagents.market.calendar import MarketCalendar
from tradingagents.market.models import Instrument, Interval
from tradingagents.market.series import bar_end, load_bars
from tradingagents.store.patterns import sync_events


@dataclass(frozen=True)
class PatternResult:
    timeframe: Interval
    base: Interval | None
    bars: int
    events: int = 0
    active: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped: str = ""
    by_detector: dict[str, tuple[int, int]] = field(default_factory=dict)  # name -> (events, not failed)


def pattern_snapshot(conn: psycopg.Connection, source: str, instrument: Instrument, timeframe: Interval, *,
                     calendar: MarketCalendar, now: datetime,
                     specs: Sequence[DetectorSpec] | None = None) -> PatternResult:
    """Run the detectors (default: the newest version of each) over all stored complete bars of ``timeframe``
    and store what they find.

    Stored events are made equal to what the candles give now; nothing is changed when no candles are read.
    """
    timeframe = Interval(timeframe)
    if timeframe == Interval.MAX:
        return PatternResult(timeframe, None, 0, skipped="max is a single bar, so it has no patterns")
    found, base = load_bars(conn, source, instrument, timeframe, calendar=calendar, now=now)
    if not found:
        return PatternResult(timeframe, base, 0, skipped=f"no stored {base} candles from {source}")
    bars = [b.candle for b in found]
    ends = lambda c: bar_end(c, timeframe, calendar)  # noqa: E731
    totals = [0] * 5  # events, active, inserted, updated, unchanged
    removed = 0
    by_detector: dict[str, tuple[int, int]] = {}
    for spec in specs if specs is not None else current_specs():
        events = run(spec, bars, ends)
        inserted, updated, unchanged, gone = sync_events(conn, source, instrument.exchange_segment,
                                                         instrument.security_id, timeframe, spec, events)
        holding = sum(1 for e in events if e.invalidated_at is None)
        by_detector[spec.name] = (len(events), holding)
        for k, n in enumerate((len(events), holding, inserted, updated, unchanged)):
            totals[k] += n
        removed += gone
    return PatternResult(timeframe, base, len(bars), *totals, removed, by_detector=by_detector)
