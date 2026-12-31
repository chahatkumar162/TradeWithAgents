"""What every detector shares: the bars with their ATR, a view that can flip the chart, and how an event is settled.

Causality rules, the same for every detector (tests cut series at many points to check them):

* A swing pivot rests on ``pivot_window`` bars after it, so it is known only from the close of the bar
  ``pivot_window`` places later (its *confirming bar*).
* A pattern is built from pivots up to its last one and from raw bars after that. ``confirmed_at`` is the close
  of the later of the trigger bar and the confirming bar of the last pivot: the earliest moment it was knowable.
* If the pattern failed before it could be known, it is not reported at all. A later failure inside the
  tracking window is recorded as ``invalidated_at``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from tradingagents.analysis import indicators
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import DetectorSpec
from tradingagents.market.models import Candle


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


@dataclass(frozen=True)
class View:
    """The bars as one side sees them. With ``sign`` -1 the chart is turned upside down (prices negated,
    highs and lows swapped), so one rule written for tops also finds bottoms. ``real(x)`` undoes it."""
    sign: int
    op: list[float]
    hi: list[float]
    lo: list[float]
    cl: list[float]

    def real(self, value: float) -> float:
        return self.sign * value


@dataclass(frozen=True)
class Chart:
    bars: Sequence[Candle]
    ends: list[datetime]  # the close time of every bar
    atr: list[float | None]

    @classmethod
    def of(cls, bars: Sequence[Candle], bar_end: Callable[[Candle], datetime], atr_period: int) -> Chart:
        atr = indicators.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], atr_period)
        return cls(bars, [bar_end(b) for b in bars], atr)

    def __len__(self) -> int:
        return len(self.bars)

    def view(self, sign: int) -> View:
        if sign == 1:
            return View(1, [b.open for b in self.bars], [b.high for b in self.bars], [b.low for b in self.bars],
                        [b.close for b in self.bars])
        return View(-1, [-b.open for b in self.bars], [-b.low for b in self.bars], [-b.high for b in self.bars],
                    [-b.close for b in self.bars])

    def yardstick(self, i: int) -> float | None:
        """The ATR at bar ``i`` when it is defined and positive."""
        a = self.atr[i]
        return a if a is not None and a > 0 else None


def pivot_highs(hi: Sequence[float], window: int) -> list[int]:
    """Bars whose high is strictly above the ``window`` bars before and not below the ``window`` after
    (the rule of ``analysis/levels.py``, on any series, so a flipped view finds swing lows)."""
    if window < 1:
        raise ValueError(f"pivot_window must be at least 1, got {window}")
    return [i for i in range(window, len(hi) - window)
            if all(hi[k] < hi[i] for k in range(i - window, i)) and all(hi[k] <= hi[i] for k in range(i + 1, i + window + 1))]


def settle(chart: Chart, trigger: int, last_pivot_confirmed: int, hold: int,
           fails: Callable[[int], bool]) -> tuple[int, int | None] | None:
    """(index of the confirming bar, index of the bar that failed it or None), or None if it failed before
    it could be known. ``fails(m)`` says whether bar ``m`` is a close back through the pattern."""
    confirm = max(trigger, last_pivot_confirmed)
    for m in range(trigger + 1, min(len(chart), trigger + hold + 1)):
        if fails(m):
            return None if m <= confirm else (confirm, m)
    return confirm, None


def make_event(spec: DetectorSpec, chart: Chart, pattern: str, direction: str, anchor: int, confirm: int,
               failed: int | None, price: float, invalidation_price: float, rule: str, evidence: dict) -> PatternEvent:
    return PatternEvent(pattern, direction, spec.name, spec.version, chart.bars[anchor].start, chart.ends[confirm],
                        price, invalidation_price, rule, evidence,
                        chart.ends[failed] if failed is not None else None)


def bar_ref(chart: Chart, i: int) -> dict:
    b = chart.bars[i]
    return {"start": iso(b.start), "open": b.open, "high": b.high, "low": b.low, "close": b.close}


def check_params(p: dict, **limits: float) -> None:
    """Each keyword is ``name=minimum``; refuse a spec whose parameter is below it."""
    for name, minimum in limits.items():
        if p[name] < minimum:
            raise ValueError(f"{name} must be at least {minimum}, got {p[name]}")
