"""Cup and handle, and its inverse (rule version ``v1``).

Bullish case (the inverse is the exact mirror on the upside-down chart):

* The rims are two swing highs (``pivot_window`` bars each side) between ``min_cup`` and ``max_cup`` bars apart and
  within ``rim_tol_atr`` ATR of each other (ATR at the right rim). The nearest earlier swing high that makes a valid
  cup is the left rim.
* The cup is the bars between them: no bar rises more than ``rim_tol_atr`` ATR above the higher rim; the lowest low is
  the bottom, at least ``depth_atr`` ATR below the lower rim and in the middle third of the cup in time; and at least
  ``roundness`` of the cup's closes are in its lower half (a V-shaped cup has half).
* The handle is the pause after the right rim: at least ``handle_min`` and at most ``handle_max`` bars, none with a low
  more than ``handle_depth`` of the cup's depth below the right rim.
* Confirmation is the first close above the higher rim by at least ``break_atr`` ATR after the handle. An earlier
  close above the rim (too early, or marginal) or leaving the limits above cancels it.
* A close back below the rim within ``hold_window`` bars of the break fails it. The measured target is the cup's depth
  added to the rim. One pattern is reported per break: the one whose right rim comes first.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, View, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import CUP_HANDLE_V1, DetectorSpec
from tradingagents.market.models import Candle


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = CUP_HANDLE_V1) -> list[PatternEvent]:
    """Every cup and handle break in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1, min_cup=3)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    events: list[PatternEvent] = []
    for sign in (1, -1):
        v = chart.view(sign)
        pivots = pivot_highs(v.hi, int(p["pivot_window"]))
        seen: set[int] = set()
        for r in pivots:
            a = chart.yardstick(r)
            cup = _cup(v, pivots, r, a, p) if a is not None else None
            if cup is not None:
                event = _break(spec, chart, v, cup, r, a, p, seen)
                if event is not None:
                    events.append(event)
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _cup(v: View, pivots: list[int], r: int, a: float, p: dict) -> tuple[int, int] | None:
    """(left rim, bottom) of the nearest valid cup ending at right rim ``r``."""
    tol = p["rim_tol_atr"] * a
    for l in reversed([x for x in pivots if x < r]):  # noqa: E741
        span = r - l
        if span > p["max_cup"]:
            return None
        if span < p["min_cup"] or abs(v.hi[l] - v.hi[r]) > tol:
            continue
        rim, low_rim = max(v.hi[l], v.hi[r]), min(v.hi[l], v.hi[r])
        if max(v.hi[l:r + 1]) > rim + tol:
            continue
        k = min(range(l + 1, r), key=lambda m: (v.lo[m], -m))
        depth = low_rim - v.lo[k]
        if depth < p["depth_atr"] * a or not (l + span / 3 <= k <= r - span / 3):
            continue
        lower = sum(1 for m in range(l, r + 1) if v.cl[m] <= v.lo[k] + depth / 2)
        if lower < p["roundness"] * (span + 1):
            continue
        return l, k
    return None


def _break(spec: DetectorSpec, chart: Chart, v: View, cup: tuple[int, int], r: int, a: float, p: dict,
           seen: set[int]) -> PatternEvent | None:
    l, k = cup  # noqa: E741
    rim = max(v.hi[l], v.hi[r])
    depth = min(v.hi[l], v.hi[r]) - v.lo[k]
    floor = v.hi[r] - p["handle_depth"] * depth
    for t in range(r + 1, min(len(chart), r + int(p["handle_max"]) + 2)):
        if v.lo[t] < floor:
            return None
        if v.cl[t] <= rim:
            continue
        atr_t = chart.yardstick(t)
        if t - r - 1 < p["handle_min"] or atr_t is None or v.cl[t] <= rim + p["break_atr"] * atr_t or t in seen:
            return None
        settled = settle(chart, t, r + int(p["pivot_window"]), int(p["hold_window"]), lambda m: v.cl[m] < rim)
        if settled is None:
            return None
        seen.add(t)
        confirm, failed = settled
        level = v.real(rim)
        evidence = {
            "left_rim": {"start": iso(chart.bars[l].start), "price": v.real(v.hi[l])},
            "bottom": {"start": iso(chart.bars[k].start), "price": v.real(v.lo[k])},
            "right_rim": {"start": iso(chart.bars[r].start), "price": v.real(v.hi[r])},
            "depth_atr": depth / a, "handle_bars": t - r - 1,
            "breakout_bar": {"start": iso(chart.bars[t].start), "close": chart.bars[t].close, "atr": atr_t,
                             "margin_atr": (v.cl[t] - rim) / atr_t},
            "target": v.real(rim + depth),
            "summary": f"{r - l}-bar cup, {depth / a:.1f} ATR deep, {t - r - 1}-bar handle; target {v.real(rim + depth):.2f}"}
        rule = f"a close back through the rim within {int(p['hold_window'])} bars of the break"
        name, direction = ("cup_and_handle", "bullish") if v.sign == 1 else ("inverted_cup_and_handle", "bearish")
        return make_event(spec, chart, name, direction, r, confirm, failed, level, level, rule, evidence)
    return None
