"""Rectangles, triangles, wedges and channels (rule version ``v1``): two trendlines through swing points.

Swing points are the pivots of ``analysis/levels.py`` with ``pivot_window`` bars each side. For each swing point
(the last pivot), the two most recent swing highs up to it define the upper line and the two most recent swing lows
the lower line, if all four lie within ``lookback`` bars and each pair is at least ``min_touch_sep`` bars apart.
The pattern holds when every close from the first of the four pivots to the last is inside the lines (give or take
``touch_tol_atr`` ATR), the lines are at least ``min_width_atr`` ATR apart at the last pivot, and the slopes
(ATR per bar at the last pivot; flat means at most ``flat_slope_atr``) fall into one of:

* rectangle: both lines flat.
* ascending triangle: flat upper line, rising lower line. Descending triangle: flat lower line, falling upper line.
* symmetrical triangle: falling upper line, rising lower line.
* rising wedge: both rising, the upper line more slowly. Falling wedge: both falling, the upper line faster.
* rising / falling channel: both lines move the same way at slopes within ``flat_slope_atr`` of each other.

Anything else (lines moving apart) is not reported. Confirmation is the first close, within ``trigger_window`` bars
after the last pivot, beyond a line by at least ``break_atr`` ATR: above the upper line is bullish, below the lower
line bearish. The lines meeting first cancels it. A close back inside within ``hold_window`` bars of the break fails
it. One pattern is reported per break: the one whose last pivot comes first.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import TRIANGLES_V1, DetectorSpec
from tradingagents.market.models import Candle


def _classify(nu: float, nl: float, flat: float) -> str | None:
    """The pattern for an upper and a lower slope (ATR per bar)."""
    flat_up, flat_low = abs(nu) <= flat, abs(nl) <= flat
    if flat_up and flat_low:
        return "rectangle"
    if flat_up and nl > flat:
        return "ascending_triangle"
    if flat_low and nu < -flat:
        return "descending_triangle"
    if nu < -flat and nl > flat:
        return "symmetrical_triangle"
    if nu > flat and nl > flat:
        return "rising_channel" if abs(nu - nl) <= flat else "rising_wedge" if nu < nl else None
    if nu < -flat and nl < -flat:
        return "falling_channel" if abs(nu - nl) <= flat else "falling_wedge" if nu < nl else None
    return None


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = TRIANGLES_V1) -> list[PatternEvent]:
    """Every rectangle, triangle, wedge and channel break in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1, min_touch_sep=1)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    w = int(p["pivot_window"])
    highs, lows = pivot_highs(chart.view(1).hi, w), pivot_highs(chart.view(-1).hi, w)
    events: list[PatternEvent] = []
    seen: set[tuple[str, int]] = set()
    for last in sorted(set(highs) | set(lows)):
        event = _at(spec, chart, [x for x in highs if x <= last], [x for x in lows if x <= last], last, p, seen)
        if event is not None:
            events.append(event)
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _at(spec: DetectorSpec, chart: Chart, hs: list[int], ls: list[int], last: int, p: dict,
        seen: set[tuple[str, int]]) -> PatternEvent | None:
    a = chart.yardstick(last)
    if a is None or len(hs) < 2 or len(ls) < 2:
        return None
    (h1, h2), (l1, l2) = hs[-2:], ls[-2:]
    sep = p["min_touch_sep"]
    start = min(h1, l1)
    if h2 - h1 < sep or l2 - l1 < sep or last - start > p["lookback"]:
        return None
    bars = chart.bars
    upper_slope = (bars[h2].high - bars[h1].high) / (h2 - h1)
    lower_slope = (bars[l2].low - bars[l1].low) / (l2 - l1)
    pattern = _classify(upper_slope / a, lower_slope / a, p["flat_slope_atr"])
    if pattern is None:
        return None

    def upper(m: int) -> float:
        return bars[h2].high + upper_slope * (m - h2)

    def lower(m: int) -> float:
        return bars[l2].low + lower_slope * (m - l2)

    tol = p["touch_tol_atr"] * a
    if any(not (lower(m) - tol <= bars[m].close <= upper(m) + tol) or upper(m) <= lower(m)
           for m in range(start, last + 1)):
        return None
    if upper(last) - lower(last) < p["min_width_atr"] * a:
        return None

    for t in range(last + 1, min(len(chart), last + int(p["trigger_window"]) + 1)):
        if upper(t) <= lower(t):
            return None
        atr_t = chart.yardstick(t)
        if atr_t is None:
            continue
        close = bars[t].close
        if close > upper(t) + p["break_atr"] * atr_t:
            side, line, direction = "upper", upper, "bullish"
        elif close < lower(t) - p["break_atr"] * atr_t:
            side, line, direction = "lower", lower, "bearish"
        else:
            continue
        if (direction, t) in seen:
            return None
        sign = 1 if side == "upper" else -1
        settled = settle(chart, t, last + int(p["pivot_window"]), int(p["hold_window"]),
                         lambda m: sign * (bars[m].close - line(m)) < 0)
        if settled is None:
            return None
        seen.add((direction, t))
        confirm, failed = settled
        margin = sign * (close - line(t)) / atr_t
        evidence = {
            "upper_line": [{"start": iso(bars[x].start), "price": bars[x].high} for x in (h1, h2)],
            "lower_line": [{"start": iso(bars[x].start), "price": bars[x].low} for x in (l1, l2)],
            "upper_slope_atr": upper_slope / a, "lower_slope_atr": lower_slope / a,
            "width_atr": (upper(last) - lower(last)) / a,
            "breakout_bar": {"start": iso(bars[t].start), "close": close, "atr": atr_t, "margin_atr": margin},
            "summary": f"{pattern.replace('_', ' ')}, {side} line broken by {margin:.2f} ATR"}
        rule = f"a close back inside the pattern within {int(p['hold_window'])} bars of the break"
        return make_event(spec, chart, pattern, direction, last, confirm, failed, line(t), line(t), rule, evidence)
    return None
