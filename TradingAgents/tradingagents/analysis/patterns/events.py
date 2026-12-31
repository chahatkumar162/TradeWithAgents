"""What a detector emits: one fact about the chart, with when it became knowable and how it fails."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class PatternEvent:
    """A pattern seen in closed candles.

    ``confirmed_at`` is the close of the bar that completed the pattern: the earliest moment anything
    could act on it. ``evidence`` names the data the rule used (the level, the bars, the ATR), so a reader
    can check it without trusting the detector. ``invalidation_price`` and ``invalidation_rule`` say what
    would show the pattern failed; ``invalidated_at`` is the close of the bar that did, when it happened
    inside the tracking window the rule states.
    """
    pattern: str
    direction: str  # bullish or bearish
    detector: str
    detector_version: str
    anchor_start: datetime  # identifies the pattern: the start of the pivot bar of the level it is about
    confirmed_at: datetime
    price: float  # the level the pattern is about
    invalidation_price: float
    invalidation_rule: str
    evidence: dict = field(default_factory=dict)
    invalidated_at: datetime | None = None
