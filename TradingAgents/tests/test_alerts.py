"""Pure tests for the watchlist alert rules: expected bar, freshness and what to raise, invalidate or withdraw."""

from datetime import datetime, timedelta

import pytest

from tradingagents.analysis import alerts as rules
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Interval

pytestmark = pytest.mark.unit

CAL = MarketCalendar()
SEG = "IDX_I"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=IST)  # Tuesday, before the close
MON_CLOSE = datetime(2026, 11, 16, 15, 30, tzinfo=IST)
TUE_CLOSE = datetime(2026, 11, 17, 15, 30, tzinfo=IST)
ANCHOR = datetime(2026, 11, 13, 9, 15, tzinfo=IST)


class NoSessions:
    def sessions(self, exchange_segment, day):
        return []


def event(*, confirmed, anchor=ANCHOR, pattern="breakout", direction="bullish", version="v1", invalidated=None):
    return PatternEvent(pattern, direction, "breakout_retest", version, anchor, confirmed, 100.0, 95.0,
                        "a close below 95", {"level": 100.0}, invalidated)


def ident(e):
    return rules.identity(e)


def test_daily_expectation_is_the_latest_close_at_or_before_the_cutoff():
    assert rules.expected_end(CAL, SEG, Interval.D1, NOW) == MON_CLOSE
    assert rules.expected_end(CAL, SEG, Interval.D1, datetime(2026, 11, 17, 15, 45, tzinfo=IST)) == TUE_CLOSE
    # Saturday: the latest session is Friday
    assert rules.expected_end(CAL, SEG, Interval.D1, datetime(2026, 11, 21, 12, 0, tzinfo=IST)) == datetime(
        2026, 11, 20, 15, 30, tzinfo=IST)


def test_intraday_expectation_steps_from_the_open_and_stops_at_the_close():
    assert rules.expected_end(CAL, SEG, Interval.M15, datetime(2026, 11, 17, 11, 7, tzinfo=IST)) == datetime(
        2026, 11, 17, 11, 0, tzinfo=IST)
    assert rules.expected_end(CAL, SEG, Interval.M15, datetime(2026, 11, 17, 15, 45, tzinfo=IST)) == TUE_CLOSE
    # Before the open the previous session's close is expected
    assert rules.expected_end(CAL, SEG, Interval.M15, datetime(2026, 11, 17, 8, 0, tzinfo=IST)) == MON_CLOSE


def test_timeframes_without_a_fetch_are_refused():
    with pytest.raises(ValueError):
        rules.expected_end(CAL, SEG, Interval.MAX, NOW)


def test_freshness_states():
    assert rules.freshness(CAL, SEG, Interval.D1, MON_CLOSE, now=NOW).state == rules.FRESH
    stale = rules.freshness(CAL, SEG, Interval.D1, datetime(2026, 11, 13, 15, 30, tzinfo=IST), now=NOW)
    assert stale.state == rules.STALE and not stale.ok
    missing = rules.freshness(CAL, SEG, Interval.D1, None, now=NOW)
    assert missing.state == rules.NO_DATA and not missing.ok
    no_session = rules.freshness(NoSessions(), SEG, Interval.D1, MON_CLOSE, now=NOW)
    assert no_session.state == rules.NO_SESSION and no_session.ok


def test_grace_delays_the_expectation_just_after_the_close():
    just_after_close = datetime(2026, 11, 17, 15, 35, tzinfo=IST)
    assert rules.freshness(CAL, SEG, Interval.D1, MON_CLOSE, now=just_after_close).state == rules.FRESH
    assert rules.freshness(CAL, SEG, Interval.D1, MON_CLOSE, now=just_after_close,
                           grace=timedelta(0)).state == rules.STALE


def test_new_events_inside_the_lookback_are_raised_oldest_first():
    late = event(confirmed=MON_CLOSE, anchor=datetime(2026, 11, 12, 9, 15, tzinfo=IST))
    earlier = event(confirmed=datetime(2026, 11, 16, 13, 0, tzinfo=IST))
    out = rules.plan([late, earlier], {}, now=NOW)
    assert out.new == (earlier, late)
    assert out.invalidated == () and out.withdrawn == ()


def test_events_outside_the_lookback_or_after_now_are_not_raised():
    old = event(confirmed=datetime(2026, 11, 14, 15, 30, tzinfo=IST))
    future = event(confirmed=datetime(2026, 11, 17, 13, 0, tzinfo=IST))
    assert rules.plan([old, future], {}, now=NOW).new == ()


def test_an_event_already_failed_by_now_is_not_raised_but_a_later_failure_is():
    failed = event(confirmed=MON_CLOSE, invalidated=datetime(2026, 11, 17, 10, 0, tzinfo=IST))
    assert rules.plan([failed], {}, now=NOW).new == ()
    failing_later = event(confirmed=MON_CLOSE, invalidated=datetime(2026, 11, 17, 13, 0, tzinfo=IST))
    assert rules.plan([failing_later], {}, now=NOW).new == (failing_later,)


@pytest.mark.parametrize("status", [rules.OPEN, rules.INVALIDATED, rules.WITHDRAWN])
def test_an_identity_is_raised_at_most_once(status):
    e = event(confirmed=MON_CLOSE)
    assert rules.plan([e], {ident(e): status}, now=NOW).new == ()


def test_a_changed_detector_version_keeps_the_identity():
    old = event(confirmed=MON_CLOSE, version="v1")
    new_version = event(confirmed=MON_CLOSE, version="v2")
    assert ident(old) == ident(new_version)
    out = rules.plan([new_version], {ident(old): rules.OPEN}, now=NOW)
    assert out.new == () and out.withdrawn == ()


def test_an_open_alert_is_invalidated_at_the_bar_that_failed_it():
    failed_at = datetime(2026, 11, 17, 10, 0, tzinfo=IST)
    e = event(confirmed=MON_CLOSE, invalidated=failed_at)
    out = rules.plan([e], {ident(e): rules.OPEN}, now=NOW)
    assert out.invalidated == ((ident(e), failed_at),)
    assert out.withdrawn == ()


def test_a_failure_after_now_is_not_applied_yet():
    e = event(confirmed=MON_CLOSE, invalidated=datetime(2026, 11, 17, 13, 0, tzinfo=IST))
    assert rules.plan([e], {ident(e): rules.OPEN}, now=NOW).invalidated == ()


def test_an_open_alert_is_withdrawn_when_its_event_is_gone():
    e = event(confirmed=MON_CLOSE)
    out = rules.plan([], {ident(e): rules.OPEN}, now=NOW)
    assert out.withdrawn == (ident(e),)
    assert out.invalidated == ()


def test_a_closed_alert_is_not_withdrawn_again():
    e = event(confirmed=MON_CLOSE)
    assert rules.plan([], {ident(e): rules.INVALIDATED}, now=NOW).withdrawn == ()
    assert rules.plan([], {ident(e): rules.WITHDRAWN}, now=NOW).withdrawn == ()
