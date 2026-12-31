"""Swing levels: how pivots are found, when they become knowable, and that they never see the future."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pytest

from tradingagents.analysis.levels import SwingLevel, active_as_of, find_swings, nearest
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Interval
from tradingagents.market.series import bar_end

pytestmark = pytest.mark.unit

DAY0 = datetime(2026, 1, 1, tzinfo=IST)


def end_of(candle):
    return candle.start + timedelta(days=1)


def day(n):
    return DAY0 + timedelta(days=n)


def make(highs, lows=None, closes=None):
    lows = lows or [h - 0.5 for h in highs]
    closes = closes or [h - 0.1 for h in highs]
    return [Candle("IDX_I", "13", Interval.D1, day(i), c, h, lo, c, 0, None, "t")
            for i, (h, lo, c) in enumerate(zip(highs, lows, closes, strict=True))]


# --- finding pivots -------------------------------------------------------

def test_a_peak_is_a_swing_high_known_only_when_the_bar_after_its_window_has_closed():
    bars = make([1, 2, 3, 4, 5, 4, 3, 2, 1])

    [level] = find_swings(bars, 2, end_of)

    assert (level.kind, level.window, level.price, level.pivot_start) == ("high", 2, 5, day(4))
    assert level.confirmed_at == day(7)  # bar 6 (two after the pivot) closes at the start of day 7
    assert level.broken_at is None and level.rule_version == "v1"


def test_a_valley_is_a_swing_low():
    [level] = find_swings(make([5, 4, 3, 2, 1, 2, 3, 4, 5]), 2, end_of)

    assert (level.kind, level.price, level.pivot_start) == ("low", 0.5, day(4))


def test_a_flat_top_gives_one_pivot_its_first_bar():
    [level] = find_swings(make([1, 2, 5, 5, 2, 1, 0.5]), 2, end_of)

    assert (level.kind, level.pivot_start, level.price) == ("high", day(2), 5)


def test_an_outside_bar_is_both_a_high_and_a_low():
    levels = find_swings(make([1, 1, 5, 1, 1], lows=[3, 3, 0, 3, 3]), 2, end_of)

    assert [(lv.kind, lv.price) for lv in levels] == [("high", 5), ("low", 0)]


def test_a_pivot_without_enough_bars_after_it_does_not_exist_yet():
    peak = [1, 2, 3, 4, 5, 4]  # the bar after the peak has closed, the second has not
    assert find_swings(make(peak), 2, end_of) == []
    [level] = find_swings(make(peak + [3]), 2, end_of)
    assert level.confirmed_at == day(7)


def test_a_wider_window_asks_more_of_a_pivot():
    highs = [1, 2, 5, 3, 4, 3, 2, 1, 0.5]

    narrow = find_swings(make(highs), 1, end_of)
    wide = find_swings(make(highs), 3, end_of)

    assert [lv.price for lv in narrow if lv.kind == "high"] == [5, 4]
    assert [lv.price for lv in wide if lv.kind == "high"] == []  # bar 2 has only two bars before it


def test_a_window_below_one_is_refused_and_no_bars_give_no_levels():
    with pytest.raises(ValueError, match="window must be at least 1"):
        find_swings(make([1, 2, 3]), 0, end_of)
    assert find_swings([], 3, end_of) == []


# --- breaking a level -----------------------------------------------------

def test_a_swing_high_breaks_on_a_close_above_it_not_on_a_wick_or_an_equal_close():
    highs = [1, 2, 3, 4, 5, 4, 3, 6, 5.2, 5.5]
    closes = [0.9, 1.9, 2.9, 3.9, 4.9, 3.9, 2.9, 4.9, 5.0, 5.1]  # a wick to 6, a close at exactly 5, then 5.1

    levels = find_swings(make(highs, closes=closes), 2, end_of)
    resistance = next(lv for lv in levels if lv.kind == "high" and lv.price == 5)

    assert resistance.broken_at == day(10)  # bar 9, the first to close above 5, closes at the start of day 10


def test_a_swing_low_breaks_on_a_close_below_it():
    highs = [5, 4, 3, 2, 1, 2, 3, 2.5, 2.5]
    lows = [4.5, 3.5, 2.5, 1.5, 0.5, 1.5, 2.5, 2.0, 0.4]
    closes = [4.9, 3.9, 2.9, 1.9, 0.9, 1.9, 2.9, 2.2, 0.45]  # only the last bar closes below the 0.5 low

    support = next(lv for lv in find_swings(make(highs, lows, closes), 2, end_of) if lv.price == 0.5)

    assert support.broken_at == day(9)


def test_a_level_cannot_be_broken_before_it_is_known():
    for level in find_swings(make([1, 2, 3, 4, 5, 4, 3, 2, 1, 9, 9, 9]), 2, end_of):
        assert level.broken_at is None or level.broken_at > level.confirmed_at


# --- never seeing the future ----------------------------------------------

def wandering(n=220):
    closes = [100 + 6 * math.sin(i / 6) + 3 * math.sin(i / 2.3) + i * 0.03 for i in range(n)]
    highs = [c + 0.8 + 0.4 * math.cos(i * 1.7) for i, c in enumerate(closes)]
    lows = [c - 0.8 - 0.4 * math.sin(i * 1.3) for i, c in enumerate(closes)]
    return make(highs, lows, closes)


def key(level):
    return (level.kind, level.pivot_start, level.price, level.confirmed_at, level.broken_at)


def test_what_is_known_at_any_moment_is_the_same_whatever_came_after():
    bars = wandering()
    full = find_swings(bars, 3, end_of)
    assert len(full) > 20

    for m in range(8, len(bars) + 1, 7):
        known_at = end_of(bars[m - 1])
        prefix = {key(lv) for lv in find_swings(bars[:m], 3, end_of)}
        expected = {key(SwingLevel(lv.kind, lv.window, lv.pivot_start, lv.price, lv.confirmed_at,
                                   lv.broken_at if lv.broken_at and lv.broken_at <= known_at else None))
                    for lv in full if lv.confirmed_at <= known_at}
        assert prefix == expected


def test_every_wide_window_swing_is_also_a_narrow_window_swing():
    bars = wandering()

    narrow = {(lv.kind, lv.pivot_start) for lv in find_swings(bars, 3, end_of)}
    wide = {(lv.kind, lv.pivot_start) for lv in find_swings(bars, 8, end_of)}

    assert wide and wide < narrow  # a strict subset: the wide window keeps only the major turns


# --- using the levels -----------------------------------------------------

def level(price, confirmed, broken=None, kind="low", window=3):
    return SwingLevel(kind, window, day(confirmed - 3), price, day(confirmed), None if broken is None else day(broken))


def test_a_level_is_active_from_the_moment_it_is_known_until_it_is_broken():
    levels = [level(100, 5), level(90, 3, broken=6), level(110, 9, kind="high")]

    assert active_as_of(levels, day(2)) == []
    assert active_as_of(levels, day(3)) == [levels[1]]  # known exactly at its confirmation time
    assert active_as_of(levels, day(5) + timedelta(hours=12)) == [levels[0], levels[1]]
    assert active_as_of(levels, day(6)) == [levels[0]]  # broken exactly at 6: no longer active
    assert active_as_of(levels, day(10)) == [levels[0], levels[2]]


def test_nearest_support_and_resistance_follow_the_price():
    levels = [level(100, 5), level(90, 5), level(110, 5, kind="high"), level(120, 5, kind="high")]

    support, resistance = nearest(levels, 105)

    assert (support.price, resistance.price) == (100, 110)
    assert [lv.price if lv else None for lv in nearest(levels, 110)] == [110, 120]  # at a level: that level supports
    assert [lv.price if lv else None for lv in nearest(levels, 125)] == [120, None]
    assert [lv.price if lv else None for lv in nearest(levels, 50)] == [None, 90]


def test_equal_levels_prefer_the_wider_window():
    levels = [level(100, 5, window=3), level(100, 5, window=8)]

    assert nearest(levels, 105)[0].window == 8
    assert nearest(levels, 95)[1].window == 8


# --- when a bar is final --------------------------------------------------

CAL = MarketCalendar()


def candle(timeframe, start, segment="NSE_EQ"):
    return Candle(segment, "11536", timeframe, start, 1, 1, 1, 1, 0, None, "t")


@pytest.mark.parametrize("timeframe, start, end", [
    (Interval.M5, datetime(2026, 11, 9, 9, 15, tzinfo=IST), datetime(2026, 11, 9, 9, 20, tzinfo=IST)),
    (Interval.M5, datetime(2026, 11, 9, 15, 25, tzinfo=IST), datetime(2026, 11, 9, 15, 30, tzinfo=IST)),
    (Interval.M60, datetime(2026, 11, 9, 15, 15, tzinfo=IST), datetime(2026, 11, 9, 15, 30, tzinfo=IST)),
    (Interval.D1, datetime(2026, 11, 9, 0, 0, tzinfo=IST), datetime(2026, 11, 9, 15, 30, tzinfo=IST)),
    (Interval.D1, datetime(2025, 3, 3, 0, 0, tzinfo=IST), datetime(2025, 3, 4, 0, 0, tzinfo=IST)),  # no 2025 calendar
    (Interval.W1, datetime(2026, 11, 9, 0, 0, tzinfo=IST), datetime(2026, 11, 16, 0, 0, tzinfo=IST)),
    (Interval.MO1, datetime(2026, 11, 1, 0, 0, tzinfo=IST), datetime(2026, 12, 1, 0, 0, tzinfo=IST)),
    (Interval.Q1, datetime(2026, 10, 1, 0, 0, tzinfo=IST), datetime(2027, 1, 1, 0, 0, tzinfo=IST)),
    (Interval.Y1, datetime(2026, 1, 1, 0, 0, tzinfo=IST), datetime(2027, 1, 1, 0, 0, tzinfo=IST)),
])
def test_a_bar_is_final_at_its_close(timeframe, start, end):
    assert bar_end(candle(timeframe, start), timeframe, CAL) == end


def test_max_has_no_end():
    with pytest.raises(ValueError, match="no period end"):
        bar_end(candle(Interval.MAX, datetime(2026, 1, 1, tzinfo=IST)), Interval.MAX, CAL)
