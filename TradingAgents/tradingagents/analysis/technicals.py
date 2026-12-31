"""The technical snapshot of one bar series: which indicators, with which parameters, and for whom.

``compute_indicators`` is pure: complete bars in, one ``IndicatorValue`` per bar and
indicator that is defined, out. Values appear only where the formula is defined (an EMA
of 200 starts at the 200th bar), so nothing is padded or guessed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from tradingagents.analysis import indicators
from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle, Instrument, Interval

RULE_VERSION = "v1"
EMA_PERIODS = (20, 50, 200)
RSI_PERIOD = 14
ATR_PERIOD = 14
INTRADAY = (Interval.M1, Interval.M5, Interval.M15, Interval.M25, Interval.M60)
NAMES = (*(f"ema_{n}" for n in EMA_PERIODS), f"rsi_{RSI_PERIOD}", f"atr_{ATR_PERIOD}", "vwap")


@dataclass(frozen=True)
class IndicatorValue:
    start: datetime  # the bar's start
    name: str
    value: float
    bars_used: int
    rule_version: str = RULE_VERSION


def vwap_status(instrument: Instrument, timeframe: Interval, bars: Sequence[Candle]) -> tuple[bool, str]:
    """Whether VWAP means something here, and if not, why. An index has no traded volume, whatever a source reports."""
    if timeframe not in INTRADAY:
        return False, "VWAP is a session measure, so only intraday timeframes have it"
    if instrument.instrument == "INDEX" or instrument.exchange_segment == "IDX_I":
        return False, "an index has no traded volume"
    if not any(bar.volume > 0 for bar in bars):
        return False, "these bars carry no traded volume"
    return True, ""


def compute_indicators(bars: Sequence[Candle], *, with_vwap: bool) -> list[IndicatorValue]:
    """Every defined indicator value for ``bars`` (complete bars of one instrument, oldest first)."""
    closes = [b.close for b in bars]
    series: dict[str, list[float | None]] = {f"ema_{n}": indicators.ema(closes, n) for n in EMA_PERIODS}
    series[f"rsi_{RSI_PERIOD}"] = indicators.rsi(closes, RSI_PERIOD)
    series[f"atr_{ATR_PERIOD}"] = indicators.atr([b.high for b in bars], [b.low for b in bars], closes, ATR_PERIOD)
    in_session: list[int] = []
    if with_vwap:
        series["vwap"] = indicators.session_vwap(bars)
        day, count = None, 0
        for bar in bars:
            bar_day = bar.start.astimezone(IST).date()
            count = count + 1 if bar_day == day else 1
            day = bar_day
            in_session.append(count)
    out = []
    for i, bar in enumerate(bars):
        for name in NAMES:
            value = series.get(name, [None] * len(bars))[i]
            if value is not None and math.isfinite(value):
                out.append(IndicatorValue(bar.start, name, value, in_session[i] if name == "vwap" else i + 1))
    return out
