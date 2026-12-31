"""Timeframe aggregation: session-aligned intraday bars and calendar periods from daily bars."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tradingagents.market.aggregate import aggregate
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Interval

CAL = MarketCalendar()
AFTER = datetime(2027, 1, 1, tzinfo=IST)


def ist(*args) -> datetime:
    return datetime(*args, tzinfo=IST)


def bar(start, interval=Interval.M1, o=100.0, h=101.0, lo=99.0, c=100.5, v=10, oi=None, segment="NSE_FNO",
        source="t", security="1"):
    return Candle(segment, security, interval, start, o, h, lo, c, v, oi, source)


def minutes(first, count, segment="NSE_FNO", **kw):
    return [bar(first + timedelta(minutes=i), segment=segment, **kw) for i in range(count)]


def session_1m(day=(2026, 10, 30)):
    # Prices climb by 1 a minute so OHLC choices are visible.
    first = ist(*day, 9, 15)
    return [bar(first + timedelta(minutes=i), o=100 + i, h=100.5 + i, lo=99.5 + i, c=100.2 + i, v=i + 1, oi=1000 + i)
            for i in range(375)]


@pytest.mark.unit
def test_five_minute_bars_combine_ohlc_volume_and_last_oi():
    bars = aggregate(session_1m(), Interval.M5, calendar=CAL, as_of=AFTER)
    assert len(bars) == 75
    first = bars[0]
    assert first.candle.start == ist(2026, 10, 30, 9, 15)
    assert (first.candle.open, first.candle.high, first.candle.low, first.candle.close) == (100, 104.5, 99.5, 104.2)
    assert (first.candle.volume, first.candle.oi) == (1 + 2 + 3 + 4 + 5, 1004)
    assert (first.inputs, first.expected, first.complete) == (5, 5, True)
    assert bars[-1].candle.start == ist(2026, 10, 30, 15, 25)


@pytest.mark.unit
@pytest.mark.parametrize(("target", "count", "last_start", "last_expected"), [
    (Interval.M15, 25, (15, 15), 15),
    (Interval.M25, 15, (15, 5), 25),
    (Interval.M60, 7, (15, 15), 15),  # the last hour is only 15 minutes long
])
def test_bars_align_to_the_session_open(target, count, last_start, last_expected):
    bars = aggregate(session_1m(), target, calendar=CAL, as_of=AFTER)
    assert len(bars) == count
    assert bars[-1].candle.start == ist(2026, 10, 30, *last_start)
    assert bars[-1].expected == last_expected
    assert bars[-1].inputs == last_expected


@pytest.mark.unit
def test_missing_minutes_are_visible_in_the_input_count():
    rows = [b for b in session_1m() if b.start != ist(2026, 10, 30, 9, 16)]
    first = aggregate(rows, Interval.M5, calendar=CAL, as_of=AFTER)[0]
    assert (first.inputs, first.expected) == (4, 5)


@pytest.mark.unit
def test_the_forming_bar_is_left_out_unless_asked():
    rows = minutes(ist(2026, 10, 30, 9, 15), 7)
    as_of = ist(2026, 10, 30, 9, 22)
    assert [b.candle.start for b in aggregate(rows, Interval.M5, calendar=CAL, as_of=as_of)] == [ist(2026, 10, 30, 9, 15)]
    both = aggregate(rows, Interval.M5, calendar=CAL, as_of=as_of, include_partial=True)
    assert [b.complete for b in both] == [True, False]


@pytest.mark.unit
def test_mcx_evening_only_day_aligns_to_the_evening_open():
    rows = minutes(ist(2026, 10, 20, 17, 0), 30, segment="MCX_COMM")
    bars = aggregate(rows, Interval.M15, calendar=CAL, as_of=AFTER)
    assert [b.candle.start for b in bars] == [ist(2026, 10, 20, 17, 0), ist(2026, 10, 20, 17, 15)]


@pytest.mark.unit
def test_fifteen_minute_bars_from_five_minute_bars():
    rows = [bar(ist(2026, 10, 30, 9, 15) + timedelta(minutes=5 * i), Interval.M5) for i in range(6)]
    bars = aggregate(rows, Interval.M15, base=Interval.M5, calendar=CAL, as_of=AFTER)
    assert [(b.inputs, b.expected) for b in bars] == [(3, 3), (3, 3)]


def daily(days):
    return [bar(ist(*d), Interval.D1, o=float(i + 1), h=float(i + 2), lo=float(i), c=float(i + 1.5), v=1)
            for i, d in enumerate(days)]


OCTOBER = [(2026, 10, d) for d in (1, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19, 21, 22, 23, 26, 27, 28, 29, 30)]


@pytest.mark.unit
def test_weeks_start_on_monday_and_skip_nothing():
    weeks = aggregate(daily(OCTOBER), Interval.W1, as_of=AFTER)
    assert [w.candle.start for w in weeks] == [ist(2026, 9, 28), ist(2026, 10, 5), ist(2026, 10, 12),
                                               ist(2026, 10, 19), ist(2026, 10, 26)]
    assert [w.inputs for w in weeks] == [1, 5, 5, 4, 5]
    dussehra_week = weeks[3].candle
    assert (dussehra_week.open, dussehra_week.close, dussehra_week.volume) == (12.0, 15.5, 4)


@pytest.mark.unit
def test_the_current_week_is_partial_until_it_ends():
    as_of = ist(2026, 10, 30, 16, 0)
    weeks = aggregate(daily(OCTOBER), Interval.W1, as_of=as_of)
    assert weeks[-1].candle.start == ist(2026, 10, 19)
    assert aggregate(daily(OCTOBER), Interval.W1, as_of=as_of, include_partial=True)[-1].complete is False


@pytest.mark.unit
def test_months_quarters_years_and_max():
    days = [(2026, 3, 31), (2026, 4, 1), (2026, 6, 30), (2026, 7, 1), (2026, 12, 31)]
    rows = daily(days)
    months = aggregate(rows, Interval.MO1, as_of=AFTER)
    assert [m.candle.start for m in months] == [ist(2026, 3, 1), ist(2026, 4, 1), ist(2026, 6, 1),
                                                ist(2026, 7, 1), ist(2026, 12, 1)]
    calendar_q = aggregate(rows, Interval.Q1, as_of=AFTER)
    assert [q.candle.start for q in calendar_q] == [ist(2026, 1, 1), ist(2026, 4, 1), ist(2026, 7, 1), ist(2026, 10, 1)]
    assert [q.inputs for q in calendar_q] == [1, 2, 1, 1]
    (year,) = aggregate(rows, Interval.Y1, as_of=AFTER)
    assert (year.inputs, year.candle.open, year.candle.close, year.candle.high, year.candle.low) == (5, 1.0, 5.5, 6.0, 0.0)
    (everything,) = aggregate(rows, Interval.MAX, as_of=ist(2026, 7, 2))
    assert (everything.inputs, everything.complete, everything.candle.start) == (5, True, ist(2026, 3, 31))


@pytest.mark.unit
def test_quarters_follow_calendar_boundaries():
    (q,) = aggregate(daily([(2026, 1, 15)]), Interval.Q1, as_of=AFTER)
    assert q.candle.start == ist(2026, 1, 1)


@pytest.mark.unit
@pytest.mark.parametrize(("rows", "target", "base", "message"), [
    ([bar(ist(2026, 10, 30, 9, 15))], Interval.W1, Interval.M1, "built from 1d"),
    ([bar(ist(2026, 10, 30), Interval.D1)], Interval.D1, None, "base timeframe"),
    ([bar(ist(2026, 10, 30, 9, 15))], Interval.M1, None, "cannot be built"),
    ([bar(ist(2026, 10, 30, 9, 15), Interval.M5)], Interval.M25, Interval.M15, "cannot be built"),
    ([bar(ist(2026, 10, 30, 9, 15)), bar(ist(2026, 10, 30, 9, 16), source="other")], Interval.M5, None, "one source"),
    ([bar(ist(2026, 10, 30, 9, 15), Interval.M5)], Interval.M15, None, "Expected 1m"),
    ([bar(ist(2026, 10, 30, 8, 0))], Interval.M5, None, "outside a known session"),
    ([bar(ist(2025, 6, 2, 9, 15))], Interval.M5, None, "No trading calendar for 2025"),
])
def test_bad_requests_are_refused(rows, target, base, message):
    with pytest.raises(ValueError, match=message):
        aggregate(rows, target, base=base, calendar=CAL, as_of=AFTER)


@pytest.mark.unit
def test_nothing_in_nothing_out():
    assert aggregate([], Interval.W1, as_of=AFTER) == []
