"""Candle validation against the 2026 calendar: rejections, gaps and completeness."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Interval
from tradingagents.market.validate import validate_candles

CAL = MarketCalendar()


def ist(*args) -> datetime:
    return datetime(*args, tzinfo=IST)


def bar(start, interval=Interval.M1, o=100.0, h=101.0, lo=99.0, c=100.5, v=10, segment="NSE_FNO"):
    return Candle(segment, "48704", interval, start, o, h, lo, c, v, None, "test")


def day_bars(day=(2026, 10, 30), interval=Interval.M1, step=1, first=(9, 15), count=375, segment="NSE_FNO"):
    t = ist(*day, *first)
    return [bar(t + timedelta(minutes=step * i), interval, segment=segment) for i in range(count)]


def check(candles, interval=Interval.M1, start=ist(2026, 10, 30), end=ist(2026, 10, 31),
          now=ist(2026, 10, 30, 16, 0), segment="NSE_FNO"):
    return validate_candles(candles, segment, interval, CAL, start, end, now)


def kinds(result):
    return sorted(i.kind for i in result.issues)


@pytest.mark.unit
def test_a_full_clean_session_is_accepted_with_nothing_missing():
    result = check(day_bars())
    assert len(result.accepted) == 375
    assert (result.rejected, result.missing, result.issues) == (0, 0, [])


@pytest.mark.unit
@pytest.mark.parametrize(("candle", "kind"), [
    (bar(ist(2026, 10, 30, 10, 0), h=98.0), "bad_ohlc"),
    (bar(ist(2026, 10, 30, 10, 0), o=0.0, lo=0.0), "bad_ohlc"),
    (bar(ist(2026, 10, 30, 10, 0), c=102.0), "bad_ohlc"),
    (bar(ist(2026, 10, 30, 15, 30)), "outside_session"),
    (bar(ist(2026, 10, 30, 9, 0)), "outside_session"),
    (bar(ist(2026, 10, 30, 10, 0, 30)), "misaligned"),
    (bar(ist(2026, 10, 20, 10, 0)), "non_trading_day"),
    (bar(ist(2026, 10, 31, 10, 0)), "non_trading_day"),
])
def test_bad_candles_are_rejected(candle, kind):
    result = check([candle], start=ist(2026, 10, 19), end=ist(2026, 11, 1), now=ist(2026, 11, 1))
    assert result.accepted == []
    assert kind in kinds(result)
    assert result.rejected == 1


@pytest.mark.unit
def test_a_duplicate_keeps_the_first():
    first = bar(ist(2026, 10, 30, 10, 0))
    second = bar(ist(2026, 10, 30, 10, 0), c=100.9)
    result = check([first, second], end=ist(2026, 10, 30, 10, 1))
    assert result.accepted == [first]
    assert "duplicate" in kinds(result)


@pytest.mark.unit
def test_a_candle_still_forming_is_not_stored():
    result = check([bar(ist(2026, 10, 30, 10, 0))], start=ist(2026, 10, 30, 10, 0), end=ist(2026, 10, 30, 10, 1),
                   now=ist(2026, 10, 30, 10, 0, 30))
    assert result.accepted == []
    assert kinds(result) == ["incomplete"]
    assert result.missing == 0


@pytest.mark.unit
def test_missing_bars_are_counted_per_day_but_kept():
    bars = day_bars()
    del bars[100:103]
    result = check(bars)
    assert len(result.accepted) == 372
    assert result.missing == 3
    assert result.rejected == 0
    (issue,) = result.issues
    assert issue.kind == "missing" and "3 of 375" in issue.detail


@pytest.mark.unit
def test_hourly_bars_end_at_the_close():
    bars = day_bars(interval=Interval.M60, step=60, count=7)  # 09:15 ... 15:15
    result = check(bars, Interval.M60, now=ist(2026, 10, 30, 15, 31))
    assert len(result.accepted) == 7
    assert result.missing == 0
    still_open = check(bars, Interval.M60, now=ist(2026, 10, 30, 15, 20))
    assert [i.kind for i in still_open.issues] == ["incomplete"]


@pytest.mark.unit
def test_daily_candles_need_midnight_starts_and_a_closed_session():
    good = bar(ist(2026, 10, 30), Interval.D1)
    assert check([good], Interval.D1).accepted == [good]
    assert kinds(check([good], Interval.D1, now=ist(2026, 10, 30, 15, 0))) == ["incomplete"]
    assert "misaligned" in kinds(check([bar(ist(2026, 10, 30, 9, 15), Interval.D1)], Interval.D1))


@pytest.mark.unit
def test_daily_gaps_skip_holidays_and_weekends():
    days = [bar(ist(2026, 10, d), Interval.D1) for d in (19, 21, 22, 23)]  # 20th is Dussehra
    result = check(days, Interval.D1, start=ist(2026, 10, 19), end=ist(2026, 10, 26), now=ist(2026, 10, 26, 16, 0))
    assert result.missing == 0
    assert result.rejected == 0


@pytest.mark.unit
def test_years_without_a_calendar_are_only_weekend_checked():
    weekday, weekend = bar(ist(2025, 6, 2, 10, 0)), bar(ist(2025, 6, 7, 10, 0))
    result = check([weekday, weekend], start=ist(2025, 6, 1), end=ist(2025, 6, 8))
    assert result.accepted == [weekday]
    assert result.unchecked_years == {2025}
    assert "unchecked" in kinds(result)
    assert "non_trading_day" in kinds(result)


@pytest.mark.unit
def test_mcx_evening_only_day_accepts_evening_bars_only():
    evening, morning = bar(ist(2026, 10, 20, 17, 0), segment="MCX_COMM"), bar(ist(2026, 10, 20, 10, 0), segment="MCX_COMM")
    result = check([evening, morning], start=ist(2026, 10, 20, 17, 0), end=ist(2026, 10, 20, 17, 1),
                   now=ist(2026, 10, 21, 9, 0), segment="MCX_COMM")
    assert result.accepted == [evening]
    assert "outside_session" in kinds(result)
