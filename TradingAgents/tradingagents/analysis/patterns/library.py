"""Which function runs which detector: the one place that ties a registered name to its code."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from tradingagents.analysis.patterns import (
    breakout_retest,
    candles,
    cups,
    divergence,
    flags,
    harmonics,
    reversals,
    trendline,
    triangles,
)
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import DETECTORS, DetectorSpec, current
from tradingagents.market.models import Candle

RUNNERS: dict[str, Callable[..., list[PatternEvent]]] = {
    "breakout_retest": breakout_retest.detect,
    "candlesticks": candles.detect,
    "reversals": reversals.detect,
    "triangles": triangles.detect,
    "trendline_break": trendline.detect,
    "flags": flags.detect,
    "divergence": divergence.detect,
    "cup_handle": cups.detect,
    "harmonics": harmonics.detect,
}


def run(spec: DetectorSpec, bars: Sequence[Candle], bar_end: Callable[[Candle], datetime]) -> list[PatternEvent]:
    """Events of one detector version over ``bars`` (complete bars of one instrument, oldest first)."""
    return RUNNERS[spec.name](bars, bar_end, spec)


def current_specs() -> list[DetectorSpec]:
    """The newest registered version of every detector."""
    return [current(name) for name in sorted({n for n, _ in DETECTORS})]
