"""Harmonic patterns: Gartley, bat, butterfly and crab (rule version ``v1``).

Five alternating swing points X, A, B, C, D (pivots with ``pivot_window`` bars each side, no other pivot between
them), D the last. Bearish case, D a swing high (the mirror, D a swing low, is bullish): X high, A low, B high, C low.
With XA = X - A, AB = B - A, BC = B - C, CD = D - C and AD = D - A, the legs must each be at least ``min_leg_atr``
ATR (ATR at D), X to D at most ``max_span`` bars, and the ratios must fit, each within ``tol`` of its target or range:

=========  ==========  ==========  ============  =======
pattern    AB / XA     BC / AB     CD / BC       AD / XA
=========  ==========  ==========  ============  =======
gartley    0.618       0.382-0.886 1.13-1.618    0.786
bat        0.382-0.5   0.382-0.886 1.618-2.618   0.886
butterfly  0.786       0.382-0.886 1.618-2.24    1.272
crab       0.382-0.618 0.382-0.886 2.24-3.618    1.618
=========  ==========  ==========  ============  =======

It marks where a reversal is possible, not a confirmed one: ``confirmed_at`` is the close of the bar ``pivot_window``
places after D, when D was known. A close beyond D (above for bearish) within ``hold_window`` bars after that
fails it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import HARMONICS_V1, DetectorSpec
from tradingagents.market.models import Candle

# name: (AB/XA, BC/AB, CD/BC, AD/XA), each a (low, high) range; an exact target has low == high
RATIOS = {
    "gartley": ((0.618, 0.618), (0.382, 0.886), (1.13, 1.618), (0.786, 0.786)),
    "bat": ((0.382, 0.5), (0.382, 0.886), (1.618, 2.618), (0.886, 0.886)),
    "butterfly": ((0.786, 0.786), (0.382, 0.886), (1.618, 2.24), (1.272, 1.272)),
    "crab": ((0.382, 0.618), (0.382, 0.886), (2.24, 3.618), (1.618, 1.618)),
}


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = HARMONICS_V1) -> list[PatternEvent]:
    """Every harmonic pattern in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    w = int(p["pivot_window"])
    up, down = chart.view(1), chart.view(-1)
    swings = sorted([(i, "H") for i in pivot_highs(up.hi, w)] + [(i, "L") for i in pivot_highs(down.hi, w)])
    events: list[PatternEvent] = []
    for n in range(4, len(swings)):
        (x, kx), (a_i, ka), (b, kb), (c, kc), (d, kd) = swings[n - 4:n + 1]
        if (kx, ka, kb, kc, kd) not in (("H", "L", "H", "L", "H"), ("L", "H", "L", "H", "L")):
            continue
        if d - x > p["max_span"] or len({x, a_i, b, c, d}) < 5:
            continue
        v = up if kd == "H" else down  # D is a swing high of the view
        events.extend(_match(spec, chart, v, (x, a_i, b, c, d), p))
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _within(value: float, low: float, high: float, tol: float) -> bool:
    return low - tol <= value <= high + tol


def _match(spec: DetectorSpec, chart: Chart, v, pts: tuple[int, int, int, int, int], p: dict) -> list[PatternEvent]:
    x, a_i, b, c, d = pts
    atr = chart.yardstick(d)
    if atr is None:
        return []
    px, pa, pb, pc, pd = v.hi[x], v.lo[a_i], v.hi[b], v.lo[c], v.hi[d]
    xa, ab, bc, cd, ad = px - pa, pb - pa, pb - pc, pd - pc, pd - pa
    if min(xa, ab, bc, cd) < p["min_leg_atr"] * atr or xa <= 0:
        return []
    ratios = (ab / xa, bc / ab, cd / bc, ad / xa)
    confirm = d + int(p["pivot_window"])
    out = []
    for name, ranges in RATIOS.items():
        if not all(_within(r, lo, hi, p["tol"]) for r, (lo, hi) in zip(ratios, ranges, strict=True)):
            continue
        extreme = pd
        failed = settle(chart, confirm, confirm, int(p["hold_window"]), lambda m: v.cl[m] > extreme)[1]  # type: ignore[index]
        level = v.real(extreme)
        word = "high" if v.sign == 1 else "low"
        evidence = {
            "points": {k: {"start": iso(chart.bars[i].start), "price": v.real(val)}
                       for k, i, val in zip("XABCD", pts, (px, pa, pb, pc, pd), strict=True)},
            "ratios": {"AB/XA": ratios[0], "BC/AB": ratios[1], "CD/BC": ratios[2], "AD/XA": ratios[3]},
            "summary": f"{name} ending at {level:.2f}; AB/XA {ratios[0]:.3f}, AD/XA {ratios[3]:.3f}"}
        rule = f"a close beyond the swing {word} at D within {int(p['hold_window'])} bars of its confirmation"
        out.append(make_event(spec, chart, name, "bearish" if v.sign == 1 else "bullish", d, confirm, failed, level,
                              level, rule, evidence))
    return out
