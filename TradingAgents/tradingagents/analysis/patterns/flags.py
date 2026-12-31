"""Flags and pennants (rule version ``v1``): a sharp move, a short pause, a close beyond the move's end.

Bullish case (bearish is the exact mirror on the upside-down chart):

* The pole ends at a swing high ``e`` (``pivot_window`` bars each side). It starts at the lowest low in the
  ``pole_max`` bars before ``e``; its height is the swing high minus that low, and must be at least ``pole_atr`` ATR
  (ATR at ``e``).
* The pause is the bars after ``e`` up to the breakout bar: at least ``flag_min`` and at most ``flag_max`` bars,
  none with a low more than ``retrace_max`` of the pole below the pole's end, and a total range of at most
  ``flag_height_max`` of the pole. It is a pennant when the range of its later half is at most ``converge`` of the
  range of its earlier half (the pause narrows), a flag otherwise.
* Confirmation is the first close above the pole's end by at least ``break_atr`` ATR. Any earlier close above the
  pole's end (too early, or marginal) cancels the pattern, as does leaving the limits above.
* A close back below the pole's end within ``hold_window`` bars of the break fails it. The measured target is the
  pole's height added to the pole's end. One pattern is reported per break: the one whose pole ends first.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import FLAGS_V1, DetectorSpec
from tradingagents.market.models import Candle


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = FLAGS_V1) -> list[PatternEvent]:
    """Every flag and pennant break in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1, flag_min=p["pivot_window"], pole_max=2)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    events: list[PatternEvent] = []
    for sign in (1, -1):
        v = chart.view(sign)
        seen: set[int] = set()
        for e in pivot_highs(v.hi, int(p["pivot_window"])):
            event = _from_pole(spec, chart, v, e, p, seen)
            if event is not None:
                events.append(event)
    return sorted(events, key=lambda ev: (ev.confirmed_at, ev.pattern))


def _from_pole(spec: DetectorSpec, chart: Chart, v, e: int, p: dict, seen: set[int]) -> PatternEvent | None:
    a = chart.yardstick(e)
    if a is None or e < 2:
        return None
    s = min(range(max(0, e - int(p["pole_max"])), e), key=lambda m: (v.lo[m], -m))
    pole = v.hi[e] - v.lo[s]
    if pole < p["pole_atr"] * a:
        return None
    end = v.hi[e]
    for t in range(e + 1, min(len(chart), e + int(p["flag_max"]) + 2)):
        pause = t - e - 1
        if v.lo[t] < end - p["retrace_max"] * pole:
            return None
        if v.cl[t] > end:
            atr_t = chart.yardstick(t)
            if pause < p["flag_min"] or atr_t is None or v.cl[t] <= end + p["break_atr"] * atr_t:
                return None
            return _confirm(spec, chart, v, e, s, t, pole, atr_t, p, seen)
    return None


def _confirm(spec: DetectorSpec, chart: Chart, v, e: int, s: int, t: int, pole: float, atr_t: float, p: dict,
             seen: set[int]) -> PatternEvent | None:
    end = v.hi[e]
    pause = list(range(e + 1, t))
    top, bottom = max(v.hi[m] for m in pause), min(v.lo[m] for m in pause)
    if top - bottom > p["flag_height_max"] * pole or t in seen:
        return None
    half = len(pause) // 2
    early = max(v.hi[m] for m in pause[:half]) - min(v.lo[m] for m in pause[:half])
    late = max(v.hi[m] for m in pause[half:]) - min(v.lo[m] for m in pause[half:])
    pattern = "pennant" if late <= p["converge"] * early else "flag"
    settled = settle(chart, t, e + int(p["pivot_window"]), int(p["hold_window"]), lambda m: v.cl[m] < end)
    if settled is None:
        return None
    seen.add(t)
    confirm, failed = settled
    level = v.real(end)
    evidence = {
        "pole": {"start": iso(chart.bars[s].start), "end": iso(chart.bars[e].start), "from": v.real(v.lo[s]),
                 "to": level, "height_atr": pole / chart.atr[e]},  # type: ignore[operator]
        "pause_bars": len(pause), "retrace": (end - bottom) / pole,
        "breakout_bar": {"start": iso(chart.bars[t].start), "close": chart.bars[t].close, "atr": atr_t,
                         "margin_atr": (v.cl[t] - end) / atr_t},
        "target": v.real(end + pole),
        "summary": f"{len(pause)}-bar {pattern} after a {pole / chart.atr[e]:.1f} ATR move; "  # type: ignore[operator]
                   f"target {v.real(end + pole):.2f}"}
    rule = f"a close back through the pole's end within {int(p['hold_window'])} bars of the break"
    return make_event(spec, chart, pattern, "bullish" if v.sign == 1 else "bearish", e, confirm, failed, level, level,
                      rule, evidence)
