"""Complete bars of one instrument in any timeframe, from what is stored.

A timeframe that is stored itself is read directly; weekly and longer are built from stored
daily candles; an intraday timeframe that is not stored is built from stored 1-minute
candles. Bars whose period has not ended are never returned, so what comes back is final.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

import psycopg

from tradingagents.market import aggregate as agg
from tradingagents.market.calendar import IST, CalendarNotAvailableError, MarketCalendar
from tradingagents.market.models import FETCHABLE, Candle, Instrument, Interval
from tradingagents.market.validate import candle_end
from tradingagents.store import candles as stored

EARLIEST = datetime.combine(datetime(1990, 1, 1).date(), time(), IST)


def bar_end(bar: Candle, timeframe: Interval, calendar: MarketCalendar) -> datetime:
    """The moment ``bar`` is final: its close, which is when anything computed from it becomes knowable.

    Intraday: the start plus the duration, or the session close if that comes first. Daily: the day's last
    session close. Weekly and longer: midnight India time after the period. A year with no calendar file
    falls back to the plain duration and midnight.
    """
    timeframe = Interval(timeframe)
    if timeframe in agg.FROM_DAILY:
        return agg.period_end(bar.start, timeframe)
    try:
        sessions = calendar.sessions(bar.exchange_segment, bar.start.astimezone(IST).date())
    except CalendarNotAvailableError:
        sessions = None
    return candle_end(bar, timeframe, sessions)


def base_for(target: Interval) -> Interval:
    return target if target in FETCHABLE else Interval.D1 if target in agg.FROM_DAILY else Interval.M1


def load_bars(conn: psycopg.Connection, source: str, instrument: Instrument, target: Interval, *,
              calendar: MarketCalendar, now: datetime) -> tuple[list[agg.AggregatedBar], Interval]:
    """All complete ``target`` bars up to ``now``, oldest first, and the stored timeframe they came from."""
    target = Interval(target)
    end = now + timedelta(days=1)
    base = base_for(target)
    rows = stored.read_candles(conn, source, instrument.exchange_segment, instrument.security_id, base, EARLIEST, end)
    if not rows and target in agg.INTRADAY and target != Interval.M1:
        base = Interval.M1
        rows = stored.read_candles(conn, source, instrument.exchange_segment, instrument.security_id, base,
                                   EARLIEST, end)
    if not rows:
        return [], base
    if target == base:
        return [agg.AggregatedBar(c, 1, 1, True) for c in rows], base
    return agg.aggregate(rows, target, base=base, calendar=calendar, as_of=now), base
