"""When a recorder should be running: the exchanges' session windows, from the market calendar.

A window starts a little before the open and ends a little after the close, so the
first and last ticks of a session are not missed. Sessions of different segments
that overlap (an index and its future) become one window. A special session whose
timings are not announced yet cannot be scheduled and is reported, not guessed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from tradingagents.market.calendar import IST, CalendarNotAvailableError, MarketCalendar

LEAD = timedelta(minutes=2)
TAIL = timedelta(minutes=2)
HORIZON_DAYS = 10


@dataclass(frozen=True)
class Window:
    start: datetime  # begin recording: the open minus the lead
    end: datetime  # stop recording: the close plus the tail
    opens: datetime
    closes: datetime
    segments: tuple[str, ...]

    def contains(self, moment: datetime) -> bool:
        return self.start <= moment < self.end

    def describe(self) -> str:
        return (f"{self.opens.astimezone(IST):%a %d %b %H:%M}-{self.closes.astimezone(IST):%H:%M} IST "
                f"({', '.join(self.segments)})")


def upcoming_windows(calendar: MarketCalendar, segments: Iterable[str], now: datetime, *,
                     lead: timedelta = LEAD, tail: timedelta = TAIL,
                     horizon_days: int = HORIZON_DAYS) -> tuple[list[Window], list[str]]:
    """Windows that have not ended by ``now``, soonest first, and notes about what could not be scheduled."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError(f"now must be timezone-aware, got {now!r}")
    segments = sorted(set(segments))
    raw: list[tuple[datetime, datetime, str]] = []
    notes: list[str] = []
    first = now.astimezone(IST).date() - timedelta(days=1)  # last night's late MCX session may still be on
    for offset in range(horizon_days + 1):
        day = first + timedelta(days=offset)
        try:
            for segment in segments:
                for session in calendar.sessions(segment, day):
                    if session.opens is None:
                        notes.append(f"{day}: {session.note or 'special session'} has no announced timings, not scheduled")
                    elif session.closes + tail > now:
                        raw.append((session.opens, session.closes, segment))
        except CalendarNotAvailableError as exc:
            notes.append(f"{day}: {exc} Nothing later can be scheduled.")
            break
    raw.sort()
    windows: list[Window] = []
    for opens, closes, segment in raw:
        if windows and opens - lead <= windows[-1].end:
            last = windows[-1]
            windows[-1] = Window(last.start, max(last.end, closes + tail), last.opens, max(last.closes, closes),
                                 tuple(sorted({*last.segments, segment})))
        else:
            windows.append(Window(opens - lead, closes + tail, opens, closes, (segment,)))
    return windows, notes


def next_window(calendar: MarketCalendar, segments: Iterable[str], now: datetime, **kwargs) -> Window | None:
    """The window now in progress, else the next one; ``None`` when the calendar offers none."""
    windows, _ = upcoming_windows(calendar, segments, now, **kwargs)
    return windows[0] if windows else None
