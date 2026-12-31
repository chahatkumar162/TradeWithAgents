"""Candlestick patterns and price gaps (rule version ``v1``), on closed candles.

Every pattern ends on the bar that completes it, so ``confirmed_at`` is that bar's close. "Large" and "small"
are measured in ATR taken *before* the pattern's first bar, so the pattern's own bars do not inflate their
yardstick. The prior trend is the close change over ``trend_lookback`` bars up to the bar before the first
bar of the pattern: down when it fell by at least ``trend_atr`` ATR, up when it rose by that much.

Patterns (bullish needs a prior down trend, bearish a prior up trend, unless noted):

* doji (neutral, any trend): body at most ``doji_body`` of the range, range at least ``min_range_atr`` ATR.
* hammer / hanging man: lower shadow at least ``shadow_ratio`` bodies and ``long_shadow`` of the range, upper
  shadow at most ``small_shadow`` of the range. Inverted hammer / shooting star: the same upside down.
* marubozu (no trend): body at least ``marubozu_body`` of the range and the range at least ``marubozu_atr`` ATR.
* engulfing: a bar of the opposite colour whose body covers the previous body and is larger than it.
* harami: a long previous body (``long_body_atr`` ATR) and a smaller current body inside it (a doji counts).
* piercing line / dark cloud cover: opens beyond the previous close and closes past the midpoint of the previous
  long body without passing its open.
* morning / evening star: a long bar, a small-bodied bar (at most ``small_body`` of the first body) that stays
  beyond the first bar's close, and a bar that closes past the midpoint of the first body.
* three white soldiers / three black crows: three bars of one colour, bodies of at least ``soldier_body_atr``
  ATR, each opening inside the previous body and closing beyond the previous close, with a far-end shadow of at
  most ``soldier_shadow`` of the body.
* tweezer bottom / top: two bars of opposite colour whose lows (highs) are within ``tweezer_tol_atr`` ATR.
* inside bar (neutral): high below and low above the previous bar's.
* gap up / gap down (no trend): the bar's low is above the previous high (high below the previous low) by at
  least ``gap_atr`` ATR.

A bullish pattern fails on a close below the lowest low of its bars within ``hold_window`` bars (a gap fails
on a close back into the gap); a bearish one on a close above the highest high. Neutral patterns do not fail.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import datetime

from tradingagents.analysis.patterns.common import Chart, bar_ref, make_event, settle
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import CANDLESTICKS_V1, DetectorSpec
from tradingagents.market.models import Candle

Match = tuple[str, str, int, float | None, str]  # pattern, direction, first bar, failure level, note


def _shape(b: Candle) -> tuple[float, float, float, float]:
    """(range, body, upper shadow, lower shadow)"""
    return (b.high - b.low, abs(b.close - b.open), b.high - max(b.open, b.close), min(b.open, b.close) - b.low)


class _Context:
    def __init__(self, chart: Chart, p: dict):
        self.chart, self.p, self.bars = chart, p, chart.bars

    def before(self, first: int) -> float | None:
        """The ATR at the bar before ``first``."""
        return self.chart.yardstick(first - 1) if first >= 1 else None

    def trend(self, first: int) -> str | None:
        lookback, a = int(self.p["trend_lookback"]), self.before(first)
        if a is None or first - 1 - lookback < 0:
            return None
        net = self.bars[first - 1].close - self.bars[first - 1 - lookback].close
        move = self.p["trend_atr"] * a
        return "down" if net <= -move else "up" if net >= move else "none"


def _single(c: _Context, i: int) -> Iterator[Match]:
    p, b = c.p, c.bars[i]
    a = c.before(i)
    if a is None:
        return
    rng, body, upper, lower = _shape(b)
    if rng < p["min_range_atr"] * a:
        return
    trend = c.trend(i)
    if body <= p["doji_body"] * rng:
        yield "doji", "neutral", i, None, ""
    if lower >= p["shadow_ratio"] * body and lower >= p["long_shadow"] * rng and upper <= p["small_shadow"] * rng:
        if trend == "down":
            yield "hammer", "bullish", i, None, f"after a fall; lower shadow {lower / a:.2f} ATR"
        elif trend == "up":
            yield "hanging_man", "bearish", i, None, f"after a rise; lower shadow {lower / a:.2f} ATR"
    if upper >= p["shadow_ratio"] * body and upper >= p["long_shadow"] * rng and lower <= p["small_shadow"] * rng:
        if trend == "down":
            yield "inverted_hammer", "bullish", i, None, f"after a fall; upper shadow {upper / a:.2f} ATR"
        elif trend == "up":
            yield "shooting_star", "bearish", i, None, f"after a rise; upper shadow {upper / a:.2f} ATR"
    if body >= p["marubozu_body"] * rng and rng >= p["marubozu_atr"] * a:
        yield "marubozu", "bullish" if b.close > b.open else "bearish", i, None, f"{rng / a:.2f} ATR bar"


def _double(c: _Context, i: int) -> Iterator[Match]:
    if i < 1:
        return
    p, prev, cur = c.p, c.bars[i - 1], c.bars[i]
    a = c.before(i - 1)
    if a is None:
        return
    trend = c.trend(i - 1)
    pb, cb = abs(prev.close - prev.open), abs(cur.close - cur.open)
    prev_long = pb >= p["long_body_atr"] * a
    prev_bear, prev_bull = prev.close < prev.open, prev.close > prev.open
    cur_bear, cur_bull = cur.close < cur.open, cur.close > cur.open
    mid = (prev.open + prev.close) / 2

    if trend == "down":
        if prev_bear and cur_bull and cur.open <= prev.close and cur.close >= prev.open and cb > pb \
                and (cur.open < prev.close or cur.close > prev.open):
            yield "engulfing", "bullish", i - 1, None, "bullish body covers the previous bearish body"
        if prev_bear and prev_long and not cur_bear and max(cur.open, cur.close) <= prev.open \
                and min(cur.open, cur.close) >= prev.close and cb < pb:
            yield "harami", "bullish", i - 1, None, "small body inside a long bearish one"
        if prev_bear and prev_long and cur_bull and cur.open < prev.close and mid < cur.close < prev.open:
            yield "piercing_line", "bullish", i - 1, None, "closes past the midpoint of the long bearish body"
        if prev_bear and cur_bull and abs(prev.low - cur.low) <= p["tweezer_tol_atr"] * a:
            yield "tweezer_bottom", "bullish", i - 1, None, "equal lows"
    elif trend == "up":
        if prev_bull and cur_bear and cur.open >= prev.close and cur.close <= prev.open and cb > pb \
                and (cur.open > prev.close or cur.close < prev.open):
            yield "engulfing", "bearish", i - 1, None, "bearish body covers the previous bullish body"
        if prev_bull and prev_long and not cur_bull and max(cur.open, cur.close) <= prev.close \
                and min(cur.open, cur.close) >= prev.open and cb < pb:
            yield "harami", "bearish", i - 1, None, "small body inside a long bullish one"
        if prev_bull and prev_long and cur_bear and cur.open > prev.close and prev.open < cur.close < mid:
            yield "dark_cloud_cover", "bearish", i - 1, None, "closes past the midpoint of the long bullish body"
        if prev_bull and cur_bear and abs(prev.high - cur.high) <= p["tweezer_tol_atr"] * a:
            yield "tweezer_top", "bearish", i - 1, None, "equal highs"

    a_gap = c.before(i)
    if a_gap is not None:
        if cur.low - prev.high >= p["gap_atr"] * a_gap:
            yield "gap_up", "bullish", i, prev.high, f"gap of {(cur.low - prev.high) / a_gap:.2f} ATR"
        if prev.low - cur.high >= p["gap_atr"] * a_gap:
            yield "gap_down", "bearish", i, prev.low, f"gap of {(prev.low - cur.high) / a_gap:.2f} ATR"
    if cur.high < prev.high and cur.low > prev.low:
        yield "inside_bar", "neutral", i, None, ""


def _triple(c: _Context, i: int) -> Iterator[Match]:
    if i < 2:
        return
    p = c.p
    x, y, z = c.bars[i - 2], c.bars[i - 1], c.bars[i]
    a = c.before(i - 2)
    if a is None:
        return
    trend = c.trend(i - 2)
    xb, yb = abs(x.close - x.open), abs(y.close - y.open)
    x_long = xb >= p["long_body_atr"] * a
    mid = (x.open + x.close) / 2
    if trend == "down":
        if x.close < x.open and x_long and yb <= p["small_body"] * xb and max(y.open, y.close) <= x.close \
                and z.close > z.open and z.close > mid:
            yield "morning_star", "bullish", i - 2, None, "long bearish bar, a pause, a bullish bar past its midpoint"
        if _marching(c, x, y, z, a, up=True):
            yield "three_white_soldiers", "bullish", i - 2, None, "three rising bullish bars"
    elif trend == "up":
        if x.close > x.open and x_long and yb <= p["small_body"] * xb and min(y.open, y.close) >= x.close \
                and z.close < z.open and z.close < mid:
            yield "evening_star", "bearish", i - 2, None, "long bullish bar, a pause, a bearish bar past its midpoint"
        if _marching(c, x, y, z, a, up=False):
            yield "three_black_crows", "bearish", i - 2, None, "three falling bearish bars"


def _marching(c: _Context, x: Candle, y: Candle, z: Candle, a: float, *, up: bool) -> bool:
    p, s = c.p, 1 if up else -1
    bars = (x, y, z)
    for k, b in enumerate(bars):
        body = s * (b.close - b.open)
        far = (b.high - b.close) if up else (b.close - b.low)
        if body < p["soldier_body_atr"] * a or far > p["soldier_shadow"] * body:
            return False
        if k and not (s * (b.close - bars[k - 1].close) > 0
                      and s * (b.open - bars[k - 1].open) >= 0 and s * (bars[k - 1].close - b.open) >= 0):
            return False
    return True


def detect(bars: Sequence[Candle], bar_end: Callable[[Candle], datetime],
           spec: DetectorSpec = CANDLESTICKS_V1) -> list[PatternEvent]:
    """Every candlestick pattern and gap in ``bars`` (complete bars of one instrument, oldest first)."""
    p = spec.params
    chart = Chart.of(bars, bar_end, int(p["atr_period"]))
    ctx = _Context(chart, p)
    events: list[PatternEvent] = []
    for i in range(len(bars)):
        for pattern, direction, first, level, note in (*_single(ctx, i), *_double(ctx, i), *_triple(ctx, i)):
            events.append(_event(spec, ctx, i, pattern, direction, first, level, note))
    return sorted(events, key=lambda e: (e.confirmed_at, e.pattern))


def _event(spec: DetectorSpec, c: _Context, i: int, pattern: str, direction: str, first: int,
           level: float | None, note: str) -> PatternEvent:
    chart, bars = c.chart, c.bars
    span = bars[first:i + 1]
    if direction == "neutral":
        level, rule, fails = bars[i].low, "none: an indecision pattern has no failure level", lambda m: False
    elif direction == "bullish":
        level = min(b.low for b in span) if level is None else level
        rule = (f"a close back into the gap within {int(c.p['hold_window'])} bars" if pattern.startswith("gap")
                else f"a close below the pattern's lowest low within {int(c.p['hold_window'])} bars")
        fails = lambda m: bars[m].close < level  # noqa: E731
    else:
        level = max(b.high for b in span) if level is None else level
        rule = (f"a close back into the gap within {int(c.p['hold_window'])} bars" if pattern.startswith("gap")
                else f"a close above the pattern's highest high within {int(c.p['hold_window'])} bars")
        fails = lambda m: bars[m].close > level  # noqa: E731
    failed = settle(chart, i, i, int(c.p["hold_window"]), fails)[1]  # type: ignore[index]  # one bar cannot fail before it is known
    a = c.before(first)
    trend = c.trend(first)
    evidence = {"bars": [bar_ref(chart, k) for k in range(first, i + 1)], "atr": a, "prior_trend": trend,
                "summary": note}
    return make_event(spec, chart, pattern, direction, i, i, failed, bars[i].close, level, rule, evidence)
