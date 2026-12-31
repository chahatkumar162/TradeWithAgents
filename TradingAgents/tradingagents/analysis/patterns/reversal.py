"""Double and triple tops and bottoms, head and shoulders and its inverse (rule version ``v1``).

Written once for tops on a chart that can be turned upside down (``common.View``), so each bottom pattern is the
exact mirror of its top. Swing points are the pivots of ``analysis/levels.py`` with ``pivot_window`` bars each side.
Tolerances are in ATR at the last pivot. For tops (bottoms in brackets):

* double top: two swing highs [lows] within ``tol_atr`` of each other, at least ``min_sep`` bars apart and not more
  than ``max_span`` bars from first to last, with no higher bar between them; the neckline is the lowest low
  [highest high] between them and lies at least ``depth_atr`` below [above] the lower top [higher bottom]. The
  nearest earlier swing point that fits is used.
* triple top: three such tops, all within ``tol_atr`` of the last one; the neckline is the lower of the two
  troughs and both troughs are at least ``depth_atr`` deep.
* head and shoulders: the head is the highest swing high in the ``max_span`` bars before the right shoulder, at
  least ``head_atr`` above both shoulders; the left shoulder is the highest swing high before the head; the
  shoulders are within ``shoulder_tol_atr`` of each other; no bar between left shoulder and right shoulder is above
  the head. The neckline is the line through the lowest lows between left shoulder and head and between head and
  right shoulder; no close from the second trough to the right shoulder is below it.

Confirmation: the first close, within ``trigger_window`` bars after the last swing point, that is below the
neckline by at least ``break_atr`` ATR [above, for bottoms]. A close above the top (the head, for head and
shoulders) first cancels the pattern. A close back through the neckline within ``hold_window`` bars of the
break fails it. The measured target is the pattern's height projected from the neckline.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, View, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import REVERSALS_V1, DetectorSpec
from tradingagents.market.models import Candle

NAMES = {1: ("double_top", "triple_top", "head_and_shoulders", "bearish"),
         -1: ("double_bottom", "triple_bottom", "inverse_head_and_shoulders", "bullish")}


@dataclass(frozen=True)
class _Shape:
    pattern: str
    pivots: list[int]
    neckline: Callable[[int], float]  # in view prices
    kill: float  # a close above this cancels the pattern
    height: float  # from the top to the neckline, in view prices
    extra: dict


def _argmin_lo(v: View, start: int, stop: int) -> int:
    return min(range(start, stop), key=lambda m: (v.lo[m], -m))


def _equal_peak_before(v: View, pivots: list[int], j: int, level: float, tol: float, min_sep: int) -> int | None:
    """The nearest swing high before ``j``, at least ``min_sep`` bars back, within ``tol`` of ``level``;
    None if a clearly higher one comes first."""
    for q in reversed([x for x in pivots if x < j]):
        if j - q < min_sep:
            continue
        if abs(v.hi[q] - level) <= tol:
            return q
        if v.hi[q] > level + tol:
            return None
    return None


def _double(c: Chart, v: View, pivots: list[int], j: int, a: float, p: dict) -> _Shape | None:
    tol = p["tol_atr"] * a
    q = _equal_peak_before(v, pivots, j, v.hi[j], tol, int(p["min_sep"]))
    if q is None or j - q > p["max_span"]:
        return None
    top = max(v.hi[q], v.hi[j])
    if max(v.hi[q:j + 1]) > top + tol:
        return None
    k = _argmin_lo(v, q + 1, j)
    neck = v.lo[k]
    if min(v.hi[q], v.hi[j]) - neck < p["depth_atr"] * a:
        return None
    return _Shape("double", [q, j], lambda m: neck, top + tol, top - neck, {"trough": k})


def _triple(c: Chart, v: View, pivots: list[int], j: int, a: float, p: dict) -> _Shape | None:
    tol = p["tol_atr"] * a
    q2 = _equal_peak_before(v, pivots, j, v.hi[j], tol, int(p["min_sep"]))
    if q2 is None:
        return None
    q1 = _equal_peak_before(v, pivots, q2, v.hi[j], tol, int(p["min_sep"]))
    if q1 is None or j - q1 > p["max_span"]:
        return None
    tops = (v.hi[q1], v.hi[q2], v.hi[j])
    top = max(tops)
    if max(v.hi[q1:j + 1]) > top + tol:
        return None
    k1, k2 = _argmin_lo(v, q1 + 1, q2), _argmin_lo(v, q2 + 1, j)
    if min(tops) - max(v.lo[k1], v.lo[k2]) < p["depth_atr"] * a:
        return None
    neck = min(v.lo[k1], v.lo[k2])
    return _Shape("triple", [q1, q2, j], lambda m: neck, top + tol, top - neck, {"troughs": [k1, k2]})


def _head_and_shoulders(c: Chart, v: View, pivots: list[int], j: int, a: float, p: dict) -> _Shape | None:
    sep, span = int(p["min_sep"]), int(p["max_span"])
    heads = [x for x in pivots if j - span <= x <= j - sep]
    if not heads:
        return None
    h = max(heads, key=lambda x: (v.hi[x], x))
    shoulders = [x for x in pivots if h - span <= x <= h - sep]
    if not shoulders:
        return None
    ls = max(shoulders, key=lambda x: (v.hi[x], x))
    clear = p["head_atr"] * a
    if v.hi[h] - v.hi[ls] < clear or v.hi[h] - v.hi[j] < clear or abs(v.hi[ls] - v.hi[j]) > p["shoulder_tol_atr"] * a:
        return None
    if max(v.hi[ls:j + 1]) > v.hi[h]:
        return None
    k1, k2 = _argmin_lo(v, ls + 1, h), _argmin_lo(v, h + 1, j)
    if v.hi[h] - max(v.lo[k1], v.lo[k2]) < p["depth_atr"] * a or min(v.hi[ls], v.hi[j]) <= max(v.lo[k1], v.lo[k2]):
        return None

    def neckline(m: int) -> float:
        return v.lo[k1] + (v.lo[k2] - v.lo[k1]) * (m - k1) / (k2 - k1)

    if any(v.cl[m] < neckline(m) for m in range(k2, j + 1)):
        return None
    return _Shape("head_and_shoulders", [ls, h, j], neckline, v.hi[h], v.hi[h] - neckline(h),
                  {"troughs": [k1, k2]})


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = REVERSALS_V1) -> list[PatternEvent]:
    """Every double or triple top or bottom and head and shoulders in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1, min_sep=1)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    events: list[PatternEvent] = []
    for sign in (1, -1):
        v = chart.view(sign)
        pivots = pivot_highs(v.hi, int(p["pivot_window"]))
        seen: set[tuple[str, int]] = set()
        for j in pivots:
            a = chart.yardstick(j)
            if a is None:
                continue
            for finder in (_double, _triple, _head_and_shoulders):
                shape = finder(chart, v, pivots, j, a, p)
                if shape is not None:
                    event = _confirm(spec, chart, v, shape, j, p, seen)
                    if event is not None:
                        events.append(event)
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _confirm(spec: DetectorSpec, chart: Chart, v: View, shape: _Shape, j: int, p: dict,
             seen: set[tuple[str, int]]) -> PatternEvent | None:
    double, triple, hs, direction = NAMES[v.sign]
    pattern = {"double": double, "triple": triple, "head_and_shoulders": hs}[shape.pattern]
    trigger = None
    for t in range(j + 1, min(len(chart), j + int(p["trigger_window"]) + 1)):
        if v.cl[t] > shape.kill:
            return None
        atr_t = chart.yardstick(t)
        if atr_t is not None and v.cl[t] < shape.neckline(t) - p["break_atr"] * atr_t:
            trigger = t
            break
    if trigger is None or (pattern, trigger) in seen:
        return None
    settled = settle(chart, trigger, j + int(p["pivot_window"]), int(p["hold_window"]),
                     lambda m: v.cl[m] > shape.neckline(m))
    if settled is None:
        return None
    confirm, failed = settled
    seen.add((pattern, trigger))
    a_t = chart.yardstick(trigger)
    line = v.real(shape.neckline(trigger))
    points = [{"start": iso(chart.bars[i].start), "price": v.real(v.hi[i])} for i in shape.pivots]
    troughs = [{"start": iso(chart.bars[i].start), "price": v.real(v.lo[i])} for i in
               ([shape.extra["trough"]] if "trough" in shape.extra else shape.extra["troughs"])]
    evidence = {
        "pivots": points, "troughs": troughs, "neckline": line,
        "breakout_bar": {"start": iso(chart.bars[trigger].start), "close": chart.bars[trigger].close,
                         "atr": a_t, "margin_atr": (shape.neckline(trigger) - v.cl[trigger]) / a_t},
        "height": shape.height, "target": v.real(shape.neckline(trigger) - shape.height),
        "summary": f"neckline {line:.2f}, target {v.real(shape.neckline(trigger) - shape.height):.2f}"}
    rule = f"a close back through the neckline within {int(p['hold_window'])} bars of the break"
    return make_event(spec, chart, pattern, direction, j, confirm, failed, line, line, rule, evidence)
