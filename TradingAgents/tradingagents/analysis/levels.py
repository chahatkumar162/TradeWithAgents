"""Swing highs and lows, the levels price has turned at, with when each could first have been known.

A swing high is a bar whose high is strictly above the highs of the ``window`` bars before it and not
below the highs of the ``window`` bars after it; a swing low mirrors that with lows. Equal highs
after the pivot are allowed and equal ones before are not, so a flat top gives one pivot, its first bar.
The level is the bar's extreme (its wick), not its close.

Causality is the point of this module. A pivot depends on ``window`` bars that come after it, so it can
only be known when the bar ``window`` places later is final: ``confirmed_at`` is that bar's close time,
and a level must never be used for a decision made before it. Pivots never disappear when bars are
appended, since they rest on bars that no longer change. A level is ``broken`` by the first later bar
whose *close* is beyond it (above a swing high, below a swing low); ``broken_at`` is that bar's close
time. A wick through a level does not break it. Rule version ``v1``.
"""

from __future__ import annotations

import heapq
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from tradingagents.market.models import Candle

RULE_VERSION = "v1"
DEFAULT_WINDOWS = (3, 8)


@dataclass(frozen=True)
class SwingLevel:
    kind: str  # "high" (a resistance candidate) or "low" (a support candidate)
    window: int
    pivot_start: datetime  # the start of the bar that made the extreme
    price: float
    confirmed_at: datetime  # when the bar ``window`` places later closed: the earliest this level was knowable
    broken_at: datetime | None = None
    rule_version: str = RULE_VERSION


def find_swings(bars: Sequence[Candle], window: int, bar_end: Callable[[Candle], datetime]) -> list[SwingLevel]:
    """Every confirmed swing high and low in ``bars`` (complete bars of one instrument, oldest first)."""
    if window < 1:
        raise ValueError(f"window must be at least 1, got {window}")
    n = len(bars)
    found: list[tuple[int, str, int]] = []  # (index of the bar that confirms it, kind, pivot index)
    for i in range(window, n - window):
        left, right = bars[i - window:i], bars[i + 1:i + window + 1]
        if all(b.high < bars[i].high for b in left) and all(b.high <= bars[i].high for b in right):
            found.append((i + window, "high", i))
        if all(b.low > bars[i].low for b in left) and all(b.low >= bars[i].low for b in right):
            found.append((i + window, "low", i))
    found.sort()

    broken: dict[int, datetime] = {}  # position in ``found`` -> when it was broken
    resistance: list[tuple[float, int]] = []  # min-heap by price: the lowest unbroken swing high first
    support: list[tuple[float, int]] = []  # min-heap by negated price: the highest unbroken swing low first
    cursor = 0
    for j, bar in enumerate(bars):
        while resistance and resistance[0][0] < bar.close:
            broken[heapq.heappop(resistance)[1]] = bar_end(bar)
        while support and -support[0][0] > bar.close:
            broken[heapq.heappop(support)[1]] = bar_end(bar)
        while cursor < len(found) and found[cursor][0] == j:
            _, kind, i = found[cursor]
            if kind == "high":
                heapq.heappush(resistance, (bars[i].high, cursor))
            else:
                heapq.heappush(support, (-bars[i].low, cursor))
            cursor += 1

    return sorted(
        (SwingLevel(kind, window, bars[i].start, bars[i].high if kind == "high" else bars[i].low,
                    bar_end(bars[confirm]), broken.get(position))
         for position, (confirm, kind, i) in enumerate(found)),
        key=lambda level: (level.pivot_start, level.kind),
    )


def active_as_of(levels: Sequence[SwingLevel], as_of: datetime) -> list[SwingLevel]:
    """The levels known by ``as_of`` that had not been broken by then."""
    return [lv for lv in levels if lv.confirmed_at <= as_of and (lv.broken_at is None or lv.broken_at > as_of)]


def nearest(active: Sequence[SwingLevel], price: float) -> tuple[SwingLevel | None, SwingLevel | None]:
    """The closest active level at or below ``price`` (support) and the closest above it (resistance).

    Which side a level is on follows from price, not from its kind: a broken swing high that price
    has risen through is simply not active, and an unbroken one is always still above.
    """
    below = [lv for lv in active if lv.price <= price]
    above = [lv for lv in active if lv.price > price]
    return (max(below, key=lambda lv: (lv.price, lv.window), default=None),
            min(above, key=lambda lv: (lv.price, -lv.window), default=None))
