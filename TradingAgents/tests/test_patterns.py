"""The breakout/retest detector on hand-built charts, and its registry. No database."""

from __future__ import annotations

import dataclasses
import json
import math
from datetime import UTC, datetime, timedelta

import pytest

from tradingagents.analysis.patterns.breakout_retest import detect
from tradingagents.analysis.patterns.registry import BREAKOUT_RETEST_V1, DETECTORS, DetectorSpec, current
from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle, Interval

pytestmark = pytest.mark.unit

DAY0 = datetime(2026, 1, 1, tzinfo=IST)
BASE = {"level_window": 3, "atr_period": 5, "break_atr": 0.1, "touch_atr": 0.25, "retest_window": 10,
        "hold_window": 20}


def spec(**override):
    return dataclasses.replace(BREAKOUT_RETEST_V1, version="test", params={**BASE, **override})


def day(n):
    return DAY0 + timedelta(days=n)


def end_of(candle):
    return candle.start + timedelta(days=1)


def make(rows):
    """Bars from (high, low, close) rows, one a day; open is the close."""
    return [Candle("IDX_I", "13", Interval.D1, day(i), c, h, lo, c, 0, None, "t") for i, (h, lo, c) in enumerate(rows)]


def mirror(rows):
    return [(200 - lo, 200 - h, 200 - c) for h, lo, c in rows]


# A flat base, a swing high of 105 on bar 20 (known when bar 23 closes), then bar 24 closes at 107 above it.
BASE_ROWS = [(101, 99, 100)] * 20 + [(105, 99, 100)] + [(101, 99, 100)] * 3 + [(108, 100, 107)]
HOLDING = [(109, 107, 108), (108, 105.5, 106.5)] + [(108, 106, 107)] * 4  # bar 26 comes back to 105.5 and holds


def at_105(events):
    return [e for e in events if e.price == 105 or e.price == 95]


def summary(events):
    return [(e.pattern, e.direction, e.confirmed_at, e.invalidated_at) for e in events]


def test_a_close_beyond_a_swing_high_and_a_return_that_holds_are_a_breakout_and_a_retest():
    events = at_105(detect(make(BASE_ROWS + HOLDING), end_of, spec()))

    assert summary(events) == [("breakout", "bullish", day(25), None), ("retest", "bullish", day(27), None)]
    breakout, retest = events
    assert (breakout.anchor_start, breakout.price, breakout.invalidation_price) == (day(20), 105, 105)
    assert breakout.detector == "breakout_retest" and breakout.detector_version == "test"
    assert "close back through the level within 20 bars" in breakout.invalidation_rule
    assert breakout.evidence["level"] == {"kind": "high", "window": 3, "pivot_start": day(20).astimezone(UTC).isoformat(),
                                          "price": 105, "confirmed_at": day(24).astimezone(UTC).isoformat()}
    assert breakout.evidence["breakout_bar"]["close"] == 107
    assert breakout.evidence["breakout_bar"]["margin_atr"] == pytest.approx(2 / 3.52768, abs=1e-4)
    assert retest.evidence["retest_bar"]["extreme"] == 105.5 and retest.evidence["retest_bar"]["close"] == 106.5
    assert 0 < retest.evidence["retest_bar"]["reach_atr"] < 0.25 and retest.evidence["level"] == breakout.evidence["level"]


def test_a_close_back_through_the_level_is_a_false_breakout_with_no_retest():
    rows = BASE_ROWS + [(106, 103, 104)] + [(105, 103, 104)] * 3

    events = at_105(detect(make(rows), end_of, spec()))

    assert summary(events) == [("breakout", "bullish", day(25), day(26))]


def test_a_marginal_close_beyond_the_level_is_not_a_breakout():
    rows = BASE_ROWS[:-1] + [(105.5, 100, 105.1)] + HOLDING  # closes 0.1 beyond the level; 0.1 ATR is about 0.3

    assert at_105(detect(make(rows), end_of, spec())) == []


def test_a_return_after_the_retest_window_is_not_a_retest():
    rows = BASE_ROWS + [(109, 107, 108)] * 3 + [(108, 105.5, 106.5)]  # the touch is on bar 28, 4 bars after 24

    events = at_105(detect(make(rows), end_of, spec(retest_window=3)))

    assert summary(events) == [("breakout", "bullish", day(25), None)]


def test_a_close_exactly_at_the_level_is_neither_a_failure_nor_too_weak_for_a_retest():
    rows = BASE_ROWS + [(106, 104, 105)]  # pierces and closes right on the level

    events = at_105(detect(make(rows), end_of, spec()))

    assert summary(events) == [("breakout", "bullish", day(25), None), ("retest", "bullish", day(26), None)]


def test_a_failure_after_the_retest_marks_both_events_and_keeps_the_retest():
    rows = BASE_ROWS + HOLDING[:2] + [(106, 103, 104)]  # bar 27 closes below 105

    events = at_105(detect(make(rows), end_of, spec()))

    assert summary(events) == [("breakout", "bullish", day(25), day(28)), ("retest", "bullish", day(27), day(28))]


def test_a_failure_after_the_tracking_window_is_not_tracked():
    rows = BASE_ROWS + [(109, 107, 108)] * 3 + [(106, 103, 104)]  # the fall comes on bar 28; the window ends at 27

    events = at_105(detect(make(rows), end_of, spec(retest_window=3, hold_window=3)))

    assert summary(events) == [("breakout", "bullish", day(25), None)]


@pytest.mark.parametrize("extra", [HOLDING, [(106, 103, 104)] + [(105, 103, 104)] * 3, HOLDING[:2] + [(106, 103, 104)]])
def test_a_swing_low_is_the_exact_mirror_of_a_swing_high(extra):
    up = detect(make(BASE_ROWS + extra), end_of, spec())
    down = detect(make(mirror(BASE_ROWS + extra)), end_of, spec())

    assert [(e.pattern, e.anchor_start, e.confirmed_at, e.invalidated_at) for e in up] == [
        (e.pattern, e.anchor_start, e.confirmed_at, e.invalidated_at) for e in down] and up
    assert {e.direction for e in up} == {"bullish"} and {e.direction for e in down} == {"bearish"}
    assert [200 - e.price for e in up] == [e.price for e in down]
    assert [e.evidence["breakout_bar"]["margin_atr"] for e in up] == [e.evidence["breakout_bar"]["margin_atr"]
                                                                     for e in down]


def test_a_bearish_retest_touches_from_below_and_still_closes_under_the_level():
    rows = mirror(BASE_ROWS + HOLDING)

    retest = next(e for e in detect(make(rows), end_of, spec()) if e.pattern == "retest")

    assert retest.direction == "bearish" and retest.price == 95
    assert retest.evidence["retest_bar"]["extreme"] == 94.5 and retest.evidence["retest_bar"]["close"] == 93.5


def test_no_event_without_an_atr_to_measure_the_break_by():
    short = make(BASE_ROWS + HOLDING)

    assert detect(short, end_of, spec(atr_period=60)) == []


def test_a_retest_window_longer_than_the_hold_window_is_refused():
    with pytest.raises(ValueError, match="retest_window cannot be longer"):
        detect(make(BASE_ROWS), end_of, spec(retest_window=30, hold_window=20))


# --- never seeing the future ----------------------------------------------

def wandering(n=420):
    closes = [100 + 10 * math.sin(i / 9) + 4 * math.sin(i / 3.1) + i * 0.02 for i in range(n)]
    return make([(c + 1 + 0.5 * abs(math.cos(i)), c - 1 - 0.5 * abs(math.sin(i * 1.3)), c) for i, c in enumerate(closes)])


def key(event):
    return (event.pattern, event.direction, event.anchor_start, event.confirmed_at, event.price, event.invalidated_at,
            json.dumps(event.evidence, sort_keys=True))


def test_what_was_found_by_any_moment_is_the_same_whatever_came_after():
    walk = spec(break_atr=0.05, touch_atr=0.5, atr_period=14)
    bars = wandering()
    full = detect(bars, end_of, walk)
    assert len(full) >= 6 and {e.pattern for e in full} == {"breakout", "retest"}
    assert any(e.invalidated_at for e in full) and any(e.invalidated_at is None for e in full)

    for m in range(30, len(bars) + 1, 13):
        known_at = end_of(bars[m - 1])
        prefix = {key(e) for e in detect(bars[:m], end_of, walk)}
        expected = {key(dataclasses.replace(e, invalidated_at=e.invalidated_at if e.invalidated_at
                                            and e.invalidated_at <= known_at else None))
                    for e in full if e.confirmed_at <= known_at}
        assert prefix == expected


# --- the registry ---------------------------------------------------------

def test_the_breakout_retest_detector_is_registered_and_the_newest_version_is_found():
    assert ("breakout_retest", "v1") in DETECTORS and current("breakout_retest") is BREAKOUT_RETEST_V1
    with pytest.raises(KeyError, match="no detector named"):
        current("head_and_shoulders")


def test_the_parameter_fingerprint_follows_the_values_not_their_order():
    a = DetectorSpec("d", "v1", {"x": 1, "y": 2.5}, "")
    b = DetectorSpec("d", "v1", {"y": 2.5, "x": 1}, "")
    c = DetectorSpec("d", "v1", {"x": 1, "y": 2.6}, "")

    assert a.params_hash == b.params_hash != c.params_hash and len(a.params_hash) == 16
