"""A close through a trendline (rule version ``v1``).

For a falling line: the second swing high is lower than an earlier one at least ``min_sep`` and at most ``max_span``
bars back (the nearest earlier swing high for which the rest holds); the line through the two falls at least
``min_slope_atr`` ATR per bar (ATR at the second swing high); no close between the two swing points is above it.
Confirmation is the first close, within ``trigger_window`` bars after the second swing high, above the line by at
least ``break_atr`` ATR: bullish. A close back below the line within ``hold_window`` bars of the break fails it.
A rising line under swing lows is the exact mirror, bearish. One line is reported per break: the one whose second
swing point comes first. A flat line is a level; see ``breakout_retest``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import TRENDLINE_BREAK_V1, DetectorSpec
from tradingagents.market.models import Candle


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = TRENDLINE_BREAK_V1) -> list[PatternEvent]:
    """Every trendline break in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1, min_sep=1)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    events: list[PatternEvent] = []
    for sign in (1, -1):
        v = chart.view(sign)
        pivots = pivot_highs(v.hi, int(p["pivot_window"]))
        seen: set[int] = set()
        for j in pivots:
            a = chart.yardstick(j)
            if a is None:
                continue
            found = _line(v, [x for x in pivots if x < j], j, a, p)
            if found is None:
                continue
            q, slope = found

            def line(m: int, q: int = q, slope: float = slope) -> float:
                return v.hi[q] + slope * (m - q)

            event = _break(spec, chart, v, q, j, slope, a, line, p, seen)
            if event is not None:
                events.append(event)
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _line(v, earlier: list[int], j: int, a: float, p: dict) -> tuple[int, float] | None:
    """The nearest earlier swing high that makes a falling line to ``j`` with no close above it."""
    for q in reversed(earlier):
        if j - q > p["max_span"]:
            return None
        if j - q < p["min_sep"] or v.hi[q] <= v.hi[j]:
            continue
        slope = (v.hi[j] - v.hi[q]) / (j - q)
        if -slope < p["min_slope_atr"] * a:
            continue
        if all(v.cl[m] <= v.hi[q] + slope * (m - q) for m in range(q + 1, j + 1)):
            return q, slope
    return None


def _break(spec, chart: Chart, v, q: int, j: int, slope: float, a: float, line, p: dict,
           seen: set[int]) -> PatternEvent | None:
    for t in range(j + 1, min(len(chart), j + int(p["trigger_window"]) + 1)):
        atr_t = chart.yardstick(t)
        if atr_t is None or v.cl[t] <= line(t) + p["break_atr"] * atr_t:
            continue
        if t in seen:
            return None
        settled = settle(chart, t, j + int(p["pivot_window"]), int(p["hold_window"]), lambda m: v.cl[m] < line(m))
        if settled is None:
            return None
        seen.add(t)
        confirm, failed = settled
        level = v.real(line(t))
        margin = (v.cl[t] - line(t)) / atr_t
        side = "falling line over swing highs" if v.sign == 1 else "rising line under swing lows"
        evidence = {
            "points": [{"start": iso(chart.bars[x].start), "price": v.real(v.hi[x])} for x in (q, j)],
            "slope_atr": v.sign * slope / a, "bars_between": j - q,
            "breakout_bar": {"start": iso(chart.bars[t].start), "close": chart.bars[t].close, "atr": atr_t,
                             "margin_atr": margin},
            "summary": f"{side}, broken by {margin:.2f} ATR"}
        rule = f"a close back through the line within {int(p['hold_window'])} bars of the break"
        return make_event(spec, chart, "trendline_break", "bullish" if v.sign == 1 else "bearish", j, confirm,
                          failed, level, level, rule, evidence)
    return None
