"""Build longer timeframes from stored base candles.

Intraday targets (5, 15, 25 and 60 minutes) come from shorter intraday bars and
are aligned to each session's open, so the last bar of the day may be short.
Weekly, monthly, quarterly, yearly and max bars come from daily bars and are
labelled with the period's first calendar day at midnight India time. Indian
fiscal quarters (April start) share calendar quarter boundaries, so one set of
quarterly bars serves both.

A bar combines its inputs as: first open, highest high, lowest low, last close,
summed volume and the last known open interest. Bars whose period has not ended
by ``as_of`` are left out unless ``include_partial`` is set. Prices are passed
through unchanged, so adjusted or unadjusted is whatever the base source stored.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from tradingagents.market.calendar import IST, CalendarNotAvailableError, MarketCalendar
from tradingagents.market.models import Candle, Interval
from tradingagents.market.validate import DURATION

INTRADAY = (Interval.M1, Interval.M5, Interval.M15, Interval.M25, Interval.M60)
FROM_DAILY = (Interval.W1, Interval.MO1, Interval.Q1, Interval.Y1, Interval.MAX)


@dataclass(frozen=True)
class AggregatedBar:
    candle: Candle
    inputs: int           # base bars combined into this bar
    expected: int | None  # base bars the period should have, when the calendar knows
    complete: bool        # the period has ended by as_of


def _check_inputs(candles: list[Candle], base: Interval) -> None:
    keys = {(c.source, c.exchange_segment, c.security_id) for c in candles}
    if len(keys) > 1:
        raise ValueError("Aggregate one instrument from one source at a time.")
    wrong = {c.interval for c in candles} - {base}
    if wrong:
        raise ValueError(f"Expected {base} input candles, got {sorted(str(w) for w in wrong)}.")


def _combine(group: list[Candle], interval: Interval, start: datetime) -> Candle:
    first, last = group[0], group[-1]
    oi = next((c.oi for c in reversed(group) if c.oi is not None), None)
    return Candle(
        exchange_segment=first.exchange_segment, security_id=first.security_id, interval=interval,
        start=start, open=first.open, high=max(c.high for c in group), low=min(c.low for c in group),
        close=last.close, volume=sum(c.volume for c in group), oi=oi, source=first.source,
    )


def aggregate(candles: Iterable[Candle], target: Interval, *, base: Interval | None = None,
              calendar: MarketCalendar | None = None, as_of: datetime,
              include_partial: bool = False) -> list[AggregatedBar]:
    """Combine ``base`` candles of one instrument into ``target`` bars, oldest first."""
    target = Interval(target)
    rows = sorted(candles, key=lambda c: c.start)
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if target in FROM_DAILY:
        base = Interval(base or Interval.D1)
        if base != Interval.D1:
            raise ValueError(f"{target} bars are built from 1d candles, not {base}.")
    elif target in INTRADAY:
        base = Interval(base or Interval.M1)
        if base not in INTRADAY or DURATION[target] % DURATION[base] or DURATION[target] <= DURATION[base]:
            raise ValueError(f"{target} bars cannot be built from {base} candles.")
    else:
        raise ValueError(f"{target} is a base timeframe; read it directly instead of aggregating.")
    if not rows:
        return []
    _check_inputs(rows, base)
    if target in INTRADAY:
        bars = _intraday(rows, target, base, calendar or MarketCalendar(), as_of)
    else:
        bars = _calendar_periods(rows, target, as_of)
    return [b for b in bars if include_partial or b.complete]


def _intraday(rows: list[Candle], target: Interval, base: Interval, calendar: MarketCalendar,
              as_of: datetime) -> list[AggregatedBar]:
    segment = rows[0].exchange_segment
    groups: dict[datetime, list[Candle]] = {}
    bounds: dict[datetime, tuple[datetime, int | None]] = {}
    sessions_by_day: dict[date, list] = {}
    for c in rows:
        day = c.start.astimezone(IST).date()
        if day not in sessions_by_day:
            try:
                sessions_by_day[day] = [s for s in calendar.sessions(segment, day) if s.opens is not None]
            except CalendarNotAvailableError:
                raise ValueError(
                    f"No trading calendar for {day.year}; add calendars/{day.year}.toml to build intraday bars."
                ) from None
        session = next((s for s in sessions_by_day[day] if s.opens <= c.start < s.closes), None)
        if session is None:
            raise ValueError(f"Candle at {c.start} is outside a known session; validate before aggregating.")
        offset = (c.start - session.opens) // DURATION[target]
        start = session.opens + offset * DURATION[target]
        end = min(start + DURATION[target], session.closes)
        groups.setdefault(start, []).append(c)
        bounds[start] = (end, (end - start) // DURATION[base])
    return [
        AggregatedBar(_combine(groups[s], target, s), len(groups[s]), bounds[s][1], bounds[s][0] <= as_of)
        for s in sorted(groups)
    ]


def _period_start(day: date, target: Interval) -> date:
    if target == Interval.W1:
        return day - timedelta(days=day.weekday())
    if target == Interval.MO1:
        return day.replace(day=1)
    if target == Interval.Q1:
        return date(day.year, (day.month - 1) // 3 * 3 + 1, 1)
    return day.replace(month=1, day=1)


def _next_period(start: date, target: Interval) -> date:
    if target == Interval.W1:
        return start + timedelta(days=7)
    months = {Interval.MO1: 1, Interval.Q1: 3, Interval.Y1: 12}[target]
    total = start.month - 1 + months
    return date(start.year + total // 12, total % 12 + 1, 1)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), IST)

def period_end(start: datetime, target: Interval) -> datetime:
    """When a weekly or longer bar labelled ``start`` is final: midnight India time after its period.

    Never earlier than the last trading day's close, so a decision made at this time cannot have used
    a bar that was still forming.
    """
    if target not in FROM_DAILY or target == Interval.MAX:
        raise ValueError(f"{target} bars have no period end")
    return _midnight(_next_period(_period_start(start.astimezone(IST).date(), target), target))

def _calendar_periods(rows: list[Candle], target: Interval, as_of: datetime) -> list[AggregatedBar]:
    if target == Interval.MAX:
        # One summary bar of everything stored; it is never "closed", so it is always shown.
        return [AggregatedBar(_combine(rows, target, rows[0].start), len(rows), None, True)]
    groups: dict[date, list[Candle]] = {}
    for c in rows:
        groups.setdefault(_period_start(c.start.astimezone(IST).date(), target), []).append(c)
    return [
        AggregatedBar(_combine(groups[p], target, _midnight(p)), len(groups[p]), None,
                      _midnight(_next_period(p, target)) <= as_of)
        for p in sorted(groups)
    ]
