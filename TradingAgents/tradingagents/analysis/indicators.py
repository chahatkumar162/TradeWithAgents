"""Technical indicators as exact, documented formulas, with no library behind them.

Every function takes a whole series and returns a list of the same length, ``None``
where the indicator is not defined yet. The value at bar ``i`` is computed from bars
``0..i`` only, so appending bars never changes an earlier value (tests check this),
and a value never knows the future. The recursive ones (EMA, RSI, ATR) start from the
first bar they are given, so the same history gives the same numbers on any machine.

Conventions (rule version ``v1``; changing one needs a new version):

* EMA(n): seeded with the simple average of the first n closes, at bar n-1; then
  ``ema = alpha * close + (1 - alpha) * previous`` with ``alpha = 2 / (n + 1)``.
* RSI(n), Wilder: seeded with the average gain and loss over the first n changes, at
  bar n; then ``avg = (previous * (n - 1) + current) / n``. ``RSI = 100 - 100 / (1 + RS)``.
  With no losses it is 100, and with no movement at all it is 50.
* ATR(n), Wilder: the first true range is ``high - low``, later ones add the gaps to
  the previous close; seeded with the average of the first n true ranges, at bar n-1;
  then ``atr = (previous * (n - 1) + tr) / n``.
* VWAP: the volume-weighted average of each bar's typical price ``(high + low + close) / 3``
  since the session's first bar. It is a bar approximation, not a tick VWAP.
"""

from __future__ import annotations

from collections.abc import Sequence

from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle


def _need(period: int) -> None:
    if period < 1:
        raise ValueError(f"period must be at least 1, got {period}")


def ema(values: Sequence[float], period: int) -> list[float | None]:
    _need(period)
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1)
    previous = sum(values[:period]) / period
    out[period - 1] = previous
    for i in range(period, len(values)):
        previous = alpha * values[i] + (1.0 - alpha) * previous
        out[i] = previous
    return out


def _rsi_value(average_gain: float, average_loss: float) -> float:
    if average_loss == 0:
        return 100.0 if average_gain > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + average_gain / average_loss)


def rsi(closes: Sequence[float], period: int = 14) -> list[float | None]:
    _need(period)
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return out
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gain = sum(max(c, 0.0) for c in changes[:period]) / period
    loss = sum(max(-c, 0.0) for c in changes[:period]) / period
    out[period] = _rsi_value(gain, loss)
    for i in range(period, len(changes)):
        gain = (gain * (period - 1) + max(changes[i], 0.0)) / period
        loss = (loss * (period - 1) + max(-changes[i], 0.0)) / period
        out[i + 1] = _rsi_value(gain, loss)
    return out


def true_range(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> list[float]:
    out = []
    for i in range(len(highs)):
        spread = highs[i] - lows[i]
        out.append(spread if i == 0 else max(spread, abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    return out


def atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14) -> list[float | None]:
    _need(period)
    if not len(highs) == len(lows) == len(closes):
        raise ValueError("highs, lows and closes must be the same length")
    out: list[float | None] = [None] * len(highs)
    if len(highs) < period:
        return out
    ranges = true_range(highs, lows, closes)
    previous = sum(ranges[:period]) / period
    out[period - 1] = previous
    for i in range(period, len(ranges)):
        previous = (previous * (period - 1) + ranges[i]) / period
        out[i] = previous
    return out


def session_vwap(bars: Sequence[Candle]) -> list[float | None]:
    """VWAP restarting each India day; ``None`` until the session has traded volume."""
    out: list[float | None] = []
    day, price_volume, volume = None, 0.0, 0
    for bar in bars:
        bar_day = bar.start.astimezone(IST).date()
        if bar_day != day:
            day, price_volume, volume = bar_day, 0.0, 0
        price_volume += (bar.high + bar.low + bar.close) / 3.0 * bar.volume
        volume += bar.volume
        out.append(price_volume / volume if volume > 0 else None)
    return out
