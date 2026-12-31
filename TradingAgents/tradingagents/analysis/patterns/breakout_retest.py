"""Breakout and retest of a swing level, on closed candles (rule version ``v1``).

Level: a swing high or low from ``analysis/levels.py`` (``level_window`` bars each side).

Breakout: the first bar to *close* beyond the level (the level's ``broken_at``), provided the close is
beyond it by at least ``break_atr`` times the ATR at that bar. A marginal first close beyond a level ends
that level's chance of an event; the detector does not wait for a later, stronger one. Event ``breakout``,
confirmed at the breakout bar's close.

Retest: within ``retest_window`` bars after the breakout, the first bar whose extreme comes within
``touch_atr`` times the ATR of the level (the low for a bullish breakout, the high for a bearish one, a
wick through the level counts) and that still *closes* on the breakout side. Event ``retest``, confirmed at that
bar's close. Only the first retest is reported.

Failure: a close back on the other side of the level, within ``hold_window`` bars of the breakout. It ends
the search for a retest and is recorded as ``invalidated_at`` on the events found so far, at the failing bar's
close. A close exactly at the level is not a failure. Failures after the window are not tracked.

Everything an event says is known by the close of the bar that confirms it (or, for ``invalidated_at``, the
bar that fails it): the ATR at a bar uses bars up to it, and the level was already confirmed.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from tradingagents.analysis import indicators
from tradingagents.analysis.levels import SwingLevel, find_swings
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import BREAKOUT_RETEST_V1, DetectorSpec
from tradingagents.market.models import Candle


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = BREAKOUT_RETEST_V1) -> list[PatternEvent]:
    """Every breakout and retest in ``bars`` (complete bars of one instrument, oldest first)."""
    p = spec.params
    if p["retest_window"] > p["hold_window"]:
        raise ValueError("retest_window cannot be longer than hold_window")
    levels = find_swings(bars, int(p["level_window"]), bar_end)
    atr = indicators.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], int(p["atr_period"]))
    at_end = {bar_end(b): i for i, b in enumerate(bars)}
    events: list[PatternEvent] = []
    for level in levels:
        if level.broken_at is not None:
            events.extend(_for_level(bars, atr, level, at_end[level.broken_at], spec, bar_end))
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _for_level(bars: Sequence[Candle], atr: list[float | None], level: SwingLevel, j: int, spec: DetectorSpec,
               bar_end: Callable[[Candle], datetime]) -> list[PatternEvent]:
    p = spec.params
    bullish = level.kind == "high"
    sign = 1 if bullish else -1
    price, yardstick = level.price, atr[j]
    if yardstick is None or yardstick <= 0:
        return []
    margin = sign * (bars[j].close - price)
    if margin < p["break_atr"] * yardstick:
        return []

    direction = "bullish" if bullish else "bearish"
    rule = f"a close back through the level within {int(p['hold_window'])} bars of the breakout"
    level_ref = {"kind": level.kind, "window": level.window, "pivot_start": _iso(level.pivot_start),
                 "price": price, "confirmed_at": _iso(level.confirmed_at)}
    breakout_ref = {"start": _iso(bars[j].start), "close": bars[j].close, "atr": yardstick,
                    "margin_atr": margin / yardstick}

    def event(pattern: str, confirmed_at: datetime, evidence: dict) -> PatternEvent:
        return PatternEvent(pattern, direction, spec.name, spec.version, level.pivot_start, confirmed_at, price,
                            price, rule, evidence)

    found = [event("breakout", level.broken_at, {"level": level_ref, "breakout_bar": breakout_ref})]
    failed_at = None
    for m in range(j + 1, min(len(bars), j + int(p["hold_window"]) + 1)):
        bar = bars[m]
        if sign * (bar.close - price) < 0:
            failed_at = bar_end(bar)
            break
        if len(found) == 1 and m <= j + int(p["retest_window"]) and atr[m] is not None:
            reach = (bar.low - price) if bullish else (price - bar.high)
            if reach <= p["touch_atr"] * atr[m]:
                found.append(event("retest", bar_end(bar), {
                    "level": level_ref, "breakout_bar": breakout_ref,
                    "retest_bar": {"start": _iso(bar.start), "extreme": bar.low if bullish else bar.high,
                                   "close": bar.close, "atr": atr[m], "reach_atr": reach / atr[m]}}))
    return [dataclasses.replace(e, invalidated_at=failed_at) for e in found]
