"""Exchange trading calendar: which days and hours each segment trades.

Holidays and special sessions come from one TOML file per year in
``calendars/``, copied from the exchanges' published lists. A year without a
file raises ``CalendarNotAvailableError`` instead of guessing. Times are
returned as UTC-aware datetimes; session times are defined in IST.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path

import pytz

IST = timezone(timedelta(hours=5, minutes=30), "IST")
CALENDAR_DIR = Path(__file__).with_name("calendars")

# exchange_segment -> holiday group
SEGMENT_GROUP = {
    "NSE_EQ": "nse_equity",
    "NSE_FNO": "nse_equity",
    "IDX_I": "nse_equity",  # NSE and BSE index holidays are identical in the 2026 lists
    "BSE_EQ": "bse_equity",
    "BSE_FNO": "bse_equity",
    "NSE_CURRENCY": "nse_currency",
    "BSE_CURRENCY": "bse_currency",
    "MCX_COMM": "mcx",
}
_GROUPS = {"nse_equity", "bse_equity", "nse_currency", "bse_currency", "mcx_morning", "mcx_evening"}

# Normal-market hours in IST. Equity hours verified on NSE's market-timings page
# (2026-10-30); currency hours and the MCX close rule are not yet re-verified.
_REGULAR = {
    "nse_equity": (time(9, 15), time(15, 30)),
    "bse_equity": (time(9, 15), time(15, 30)),
    "nse_currency": (time(9, 0), time(17, 0)),
    "bse_currency": (time(9, 0), time(17, 0)),
}
MCX_MORNING = (time(9, 0), time(17, 0))
_NEW_YORK = pytz.timezone("America/New_York")


class CalendarNotAvailableError(LookupError):
    """No calendar file covers the requested year."""


@dataclass(frozen=True)
class Session:
    exchange_segment: str
    day: date
    opens: datetime | None  # None for a special session whose timings are not yet announced
    closes: datetime | None
    kind: str  # regular, morning_only, evening_only or special
    note: str = ""

    def contains(self, moment: datetime) -> bool:
        return self.opens is not None and self.opens <= moment < self.closes


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, IST).astimezone(UTC)


def mcx_close(day: date) -> time:
    """MCX's evening close: 23:30 while US daylight saving time is in force, else 23:55.

    MCX's page states "11:30/11:55pm"; tying the switch to US DST is not yet verified.
    """
    noon = _NEW_YORK.localize(datetime.combine(day, time(12)))
    return time(23, 30) if noon.dst() else time(23, 55)


@dataclass(frozen=True)
class _Year:
    closed: dict[date, tuple[set[str], str]]
    special: dict[date, tuple[set[str], str, time | None, time | None]]


def _parse_time(value) -> time | None:
    return None if value in (None, "") else time.fromisoformat(str(value))


def load_year(path: Path) -> tuple[int, _Year]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    year = int(data["year"])
    closed: dict[date, tuple[set[str], str]] = {}
    special: dict[date, tuple[set[str], str, time | None, time | None]] = {}
    for item in data.get("holiday", []):
        day, groups = item["date"], set(item["closed"])
        if day.year != year or day in closed or groups - _GROUPS:
            raise ValueError(f"{path.name}: bad holiday entry {item!r}")
        closed[day] = (groups, item["name"])
    for item in data.get("special", []):
        day, groups = item["date"], set(item["groups"])
        if day.year != year or day in special or groups - _GROUPS:
            raise ValueError(f"{path.name}: bad special session {item!r}")
        special[day] = (groups, item["name"], _parse_time(item.get("opens")), _parse_time(item.get("closes")))
    return year, _Year(closed, special)


class MarketCalendar:
    def __init__(self, directory: Path = CALENDAR_DIR):
        self._years = dict(load_year(p) for p in sorted(directory.glob("*.toml")))

    @property
    def years(self) -> list[int]:
        return sorted(self._years)

    def _year(self, day: date) -> _Year:
        if day.year not in self._years:
            raise CalendarNotAvailableError(
                f"No trading calendar for {day.year}; covered years: {self.years or 'none'}."
            )
        return self._years[day.year]

    def sessions(self, exchange_segment: str, day: date) -> list[Session]:
        """The day's trading sessions for the segment; empty when it is closed."""
        group = SEGMENT_GROUP.get(exchange_segment)
        if group is None:
            raise ValueError(f"No calendar for segment {exchange_segment!r}.")
        year = self._year(day)
        if day in year.special:
            groups, name, opens, closes = year.special[day]
            if group in groups or (group == "mcx" and groups & {"mcx_morning", "mcx_evening"}):
                both = opens is not None and closes is not None
                return [Session(exchange_segment, day, _at(day, opens) if both else None,
                                _at(day, closes) if both else None, "special", name)]
        if day.weekday() >= 5:
            return []
        closed, name = year.closed.get(day, (set(), ""))
        if group != "mcx":
            if group in closed:
                return []
            opens, closes = _REGULAR[group]
            return [Session(exchange_segment, day, _at(day, opens), _at(day, closes), "regular")]
        morning, evening = "mcx_morning" not in closed, "mcx_evening" not in closed
        if not (morning or evening):
            return []
        start = MCX_MORNING[0] if morning else MCX_MORNING[1]
        end = mcx_close(day) if evening else MCX_MORNING[1]
        kind = "regular" if morning and evening else "morning_only" if morning else "evening_only"
        return [Session(exchange_segment, day, _at(day, start), _at(day, end), kind, name)]

    def is_trading_day(self, exchange_segment: str, day: date) -> bool:
        return bool(self.sessions(exchange_segment, day))

    def trading_days(self, exchange_segment: str, start: date, end: date) -> list[date]:
        """Trading days in ``[start, end]``."""
        days, day = [], start
        while day <= end:
            if self.is_trading_day(exchange_segment, day):
                days.append(day)
            day += timedelta(days=1)
        return days

    def next_trading_day(self, exchange_segment: str, after: date) -> date:
        day = after + timedelta(days=1)
        while not self.is_trading_day(exchange_segment, day):
            day += timedelta(days=1)
        return day

    def previous_trading_day(self, exchange_segment: str, before: date) -> date:
        day = before - timedelta(days=1)
        while not self.is_trading_day(exchange_segment, day):
            day -= timedelta(days=1)
        return day

    def is_open(self, exchange_segment: str, moment: datetime) -> bool:
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError(f"moment must be timezone-aware, got {moment!r}")
        day = moment.astimezone(IST).date()
        return any(s.contains(moment) for s in self.sessions(exchange_segment, day))
