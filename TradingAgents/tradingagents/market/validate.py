"""Checks applied to candles before they are stored.

Rejected (not stored): impossible OHLC, a second candle for the same start, a
candle outside the segment's session or off its interval grid, a candle on a
non-trading day, and a candle whose period has not ended yet. Reported but
kept: missing bars, which are normal for thinly traded contracts. Years with
no calendar file are checked only for weekends and reported as unchecked.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from tradingagents.market.calendar import IST, CalendarNotAvailableError, MarketCalendar, Session
from tradingagents.market.models import Candle, Interval

DURATION = {
    Interval.M1: timedelta(minutes=1),
    Interval.M5: timedelta(minutes=5),
    Interval.M15: timedelta(minutes=15),
    Interval.M25: timedelta(minutes=25),
    Interval.M60: timedelta(minutes=60),
    Interval.D1: timedelta(days=1),
}
REJECTED = {"bad_ohlc", "duplicate", "outside_session", "misaligned", "non_trading_day", "incomplete"}


@dataclass(frozen=True)
class Issue:
    kind: str
    start: datetime | None
    detail: str

    def as_json(self) -> dict:
        return {"kind": self.kind, "start": self.start.isoformat() if self.start else None,
                "detail": self.detail}


@dataclass
class ValidationResult:
    accepted: list[Candle] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    missing: int = 0
    unchecked_years: set[int] = field(default_factory=set)

    @property
    def rejected(self) -> int:
        return sum(1 for i in self.issues if i.kind in REJECTED)


def _ist_day(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def _midnight(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), IST)


def _bad_ohlc(c: Candle) -> str:
    if min(c.open, c.high, c.low, c.close) <= 0:
        return "a price is zero or negative"
    if c.low > c.high:
        return f"low {c.low} is above high {c.high}"
    if not (c.low <= c.open <= c.high and c.low <= c.close <= c.high):
        return "open or close is outside the low-high range"
    if c.volume < 0:
        return "negative volume"
    return ""


class _Sessions:
    """Day lookups with years lacking a calendar file treated as weekday-only."""

    def __init__(self, calendar: MarketCalendar, segment: str, result: ValidationResult):
        self._calendar, self._segment, self._result = calendar, segment, result
        self._cache: dict[date, list[Session] | None] = {}

    def get(self, day: date) -> list[Session] | None:
        """The day's sessions, or None when no calendar covers the year."""
        if day not in self._cache:
            try:
                self._cache[day] = self._calendar.sessions(self._segment, day)
            except CalendarNotAvailableError:
                self._result.unchecked_years.add(day.year)
                self._cache[day] = None
        return self._cache[day]


def candle_end(c: Candle, interval: Interval, sessions: list[Session] | None) -> datetime:
    if interval != Interval.D1:
        return _bar_end(c.start, interval, sessions)
    return _day_end(_ist_day(c.start), sessions)


def _day_end(day: date, sessions: list[Session] | None) -> datetime:
    """A daily bar is final once the day's last session closes."""
    known = [s.closes for s in sessions or [] if s.closes is not None]
    return max(known) if known else _midnight(day + timedelta(days=1))


def _bar_end(start: datetime, interval: Interval, sessions: list[Session] | None) -> datetime:
    """An intraday bar ends after its duration, or at the close if the session ends first."""
    end = start + DURATION[interval]
    for s in sessions or []:
        if s.opens is not None and s.opens <= start < s.closes:
            return min(end, s.closes)
    return end


def _placement_problem(c: Candle, interval: Interval, sessions: list[Session] | None) -> tuple[str, str]:
    day = _ist_day(c.start)
    if sessions is None:
        return ("non_trading_day", "weekend") if day.weekday() >= 5 else ("", "")
    if not sessions:
        return "non_trading_day", f"{day} is not a trading day for this segment"
    if interval == Interval.D1:
        return ("misaligned", "a daily candle must start at midnight India time") \
            if c.start != _midnight(day) else ("", "")
    timed = [s for s in sessions if s.opens is not None]
    if not timed:
        return "", ""  # a special session whose timings are not announced cannot be checked
    for s in timed:
        if s.opens <= c.start < s.closes:
            offset = c.start - s.opens
            if offset % DURATION[interval]:
                return "misaligned", f"not on the {interval} grid from the {s.opens.astimezone(IST):%H:%M} open"
            return "", ""
    return "outside_session", "starts outside the trading session"


def validate_candles(candles: list[Candle], exchange_segment: str, interval: Interval,
                     calendar: MarketCalendar, start: datetime, end: datetime,
                     now: datetime) -> ValidationResult:
    interval = Interval(interval)
    result = ValidationResult()
    days = _Sessions(calendar, exchange_segment, result)
    seen: set[datetime] = set()
    for c in sorted(candles, key=lambda x: x.start):
        if c.start in seen:
            result.issues.append(Issue("duplicate", c.start, "a second candle for this start time"))
            continue
        seen.add(c.start)
        sessions = days.get(_ist_day(c.start))
        if candle_end(c, interval, sessions) > now:
            result.issues.append(Issue("incomplete", c.start, "the candle's period has not ended"))
            continue
        problem = _bad_ohlc(c)
        if problem:
            result.issues.append(Issue("bad_ohlc", c.start, problem))
            continue
        kind, detail = _placement_problem(c, interval, sessions)
        if kind:
            result.issues.append(Issue(kind, c.start, detail))
            continue
        result.accepted.append(c)
    _report_missing(result, days, interval, start, end, now)
    for year in sorted(result.unchecked_years):
        result.issues.append(Issue("unchecked", None, f"no trading calendar for {year}; only weekends were checked"))
    return result


def _expected_starts(sessions: list[Session], interval: Interval, day: date) -> list[datetime]:
    if interval == Interval.D1:
        return [_midnight(day)]
    starts = []
    for s in sessions:
        if s.opens is None:
            return []
        t = s.opens
        while t < s.closes:
            starts.append(t)
            t += DURATION[interval]
    return starts


def _report_missing(result: ValidationResult, days: _Sessions, interval: Interval,
                    start: datetime, end: datetime, now: datetime) -> None:
    present = {c.start for c in result.accepted}
    missing_by_day: dict[date, list[int]] = defaultdict(lambda: [0, 0])
    day, last = _ist_day(start), _ist_day(end)
    while day <= last:
        sessions = days.get(day)
        for t in _expected_starts(sessions, interval, day) if sessions else []:
            done = _day_end(day, sessions) if interval == Interval.D1 else _bar_end(t, interval, sessions)
            if start <= t < end and done <= now:
                missing_by_day[day][1] += 1
                if t not in present:
                    missing_by_day[day][0] += 1
        day += timedelta(days=1)
    for d, (missing, expected) in sorted(missing_by_day.items()):
        if missing:
            result.missing += missing
            result.issues.append(Issue("missing", _midnight(d), f"{missing} of {expected} {interval} bars missing"))
