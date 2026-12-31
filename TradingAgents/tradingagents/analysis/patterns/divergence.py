"""RSI and MACD divergence between consecutive swing points (rule version ``v1``).

Swing points are the pivots of ``analysis/levels.py`` with ``pivot_window`` bars each side. Take a swing high and
the swing high before it, ``min_sep`` to ``max_span`` bars apart. The indicator is read at the pivot bars (RSI
with ``rsi_period``; the MACD line is EMA(``macd_fast``) minus EMA(``macd_slow``) of the close).

* Regular bearish divergence: the later high is higher by at least ``min_move_atr`` ATR (ATR at the later pivot) but
  the indicator is lower by at least ``min_rsi_diff`` points (RSI) or ``min_macd_diff_atr`` ATR (MACD).
* Hidden bearish divergence: the later high is lower by at least ``min_move_atr`` ATR and the indicator is higher by
  the same margins.
* Swing lows mirror both: regular bullish (lower low, higher indicator) and hidden bullish (higher low, lower indicator).

``confirmed_at`` is the close of the bar ``pivot_window`` places after the later pivot, the moment that pivot was
known. A close beyond the later swing point (above a high, below a low) within ``hold_window`` bars after that fails
it. Pattern names are ``rsi_divergence``, ``rsi_hidden_divergence``, ``macd_divergence`` and ``macd_hidden_divergence``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis import indicators
from tradingagents.analysis.patterns.common import Chart, check_params, iso, make_event, pivot_highs, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import DIVERGENCE_V1, DetectorSpec
from tradingagents.market.models import Candle


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = DIVERGENCE_V1) -> list[PatternEvent]:
    """Every divergence in ``bars`` (oldest first)."""
    p = spec.params
    check_params(p, pivot_window=1, min_sep=1)
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    closes = [b.close for b in bars]
    fast, slow = indicators.ema(closes, int(p["macd_fast"])), indicators.ema(closes, int(p["macd_slow"]))
    series = {
        "rsi": (indicators.rsi(closes, int(p["rsi_period"])), lambda a: p["min_rsi_diff"]),
        "macd": ([f - s if f is not None and s is not None else None for f, s in zip(fast, slow, strict=True)],
                 lambda a: p["min_macd_diff_atr"] * a),
    }
    events: list[PatternEvent] = []
    for sign in (1, -1):
        v = chart.view(sign)
        pivots = pivot_highs(v.hi, int(p["pivot_window"]))
        for q, j in zip(pivots, pivots[1:], strict=False):
            a = chart.yardstick(j)
            if a is None or not p["min_sep"] <= j - q <= p["max_span"]:
                continue
            move = v.hi[j] - v.hi[q]
            for name, (values, needed) in series.items():
                if values[q] is None or values[j] is None:
                    continue
                change = sign * (values[j] - values[q])
                if move >= p["min_move_atr"] * a and change <= -needed(a):
                    kind = "divergence"
                elif move <= -p["min_move_atr"] * a and change >= needed(a):
                    kind = "hidden_divergence"
                else:
                    continue
                events.append(_event(spec, chart, v, name, kind, q, j, values, move / a, p))
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _event(spec: DetectorSpec, chart: Chart, v, name: str, kind: str, q: int, j: int, values: list,
           move_atr: float, p: dict) -> PatternEvent:
    confirm = j + int(p["pivot_window"])
    extreme = v.hi[j]
    _, failed = settle(chart, confirm, confirm, int(p["hold_window"]), lambda m: v.cl[m] > extreme)  # type: ignore[misc]
    level = v.real(extreme)
    word = "high" if v.sign == 1 else "low"
    evidence = {
        "points": [{"start": iso(chart.bars[x].start), "price": v.real(v.hi[x]), "indicator": values[x]}
                   for x in (q, j)],
        "indicator": name, "price_move_atr": v.sign * move_atr,
        "summary": f"{name.upper()} {values[q]:.2f} -> {values[j]:.2f} between swing {word}s "
                   f"{v.real(v.hi[q]):.2f} -> {level:.2f}"}
    rule = f"a close beyond the second swing {word} within {int(p['hold_window'])} bars of its confirmation"
    return make_event(spec, chart, f"{name}_{kind}", "bearish" if v.sign == 1 else "bullish", j, confirm, failed,
                      level, level, rule, evidence)
