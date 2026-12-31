"""The pattern library on hand-built charts: every detector, its mirror, its failures, and never seeing the future.

Charts are drawn as straight segments between waypoints (``zig``), so every pivot, ATR and break can be checked by
eye. Bars are daily, one a day from ``DAY0``; days in the expectations are bar numbers.
"""

from __future__ import annotations

import dataclasses
import json
import math
import random
from datetime import datetime, timedelta

import pytest

from tradingagents.analysis.levels import find_swings
from tradingagents.analysis.patterns import (
    candles,
    cups,
    divergence,
    flags,
    harmonics,
    library,
    reversals,
    trendline,
    triangles,
)
from tradingagents.analysis.patterns.common import Chart, pivot_highs, settle
from tradingagents.analysis.patterns.registry import (
    CANDLESTICKS_V1,
    CUP_HANDLE_V1,
    DETECTORS,
    DIVERGENCE_V1,
    FLAGS_V1,
    HARMONICS_V1,
    REVERSALS_V1,
    TRENDLINE_BREAK_V1,
    TRIANGLES_V1,
    current,
)
from tradingagents.analysis.patterns.triangles import _classify
from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle, Interval

pytestmark = pytest.mark.unit

DAY0 = datetime(2026, 1, 1, tzinfo=IST)


def day(n):
    return DAY0 + timedelta(days=n)


def end_of(candle):
    return candle.start + timedelta(days=1)


def zig(points, lead=16):
    """Closes: a quiet lead-in, then straight lines through (bar, price) waypoints (the first at bar ``lead - 1``)."""
    closes = [100 + (2 if i % 2 else 0) for i in range(lead)]
    closes[-1] = points[0][1]
    for (i0, p0), (i1, p1) in zip(points, points[1:], strict=False):
        closes.extend(p0 + (p1 - p0) * (i - i0) / (i1 - i0) for i in range(i0 + 1, i1 + 1))
    return closes


def bars_of(closes, wick=0.5):
    out, previous = [], closes[0]
    for i, c in enumerate(closes):
        out.append(Candle("IDX_I", "13", Interval.D1, day(i), previous, max(previous, c) + wick,
                          min(previous, c) - wick, c, 0, None, "t"))
        previous = c
    return out


def mirror(closes):
    return [200 - c for c in closes]


def rows_to_bars(rows):
    return [Candle("IDX_I", "13", Interval.D1, day(i), o, h, lo, c, 0, None, "t") for i, (o, h, lo, c) in enumerate(rows)]


def found(module, closes, *names, spec=None):
    """(pattern, direction, anchor bar, confirming bar, failing bar or None) for each event, oldest first."""
    bars = bars_of(closes) if closes and not isinstance(closes[0], Candle) else closes
    events = module.detect(bars, end_of) if spec is None else module.detect(bars, end_of, spec)
    return [(e.pattern, e.direction, (e.anchor_start - DAY0).days, (e.confirmed_at - DAY0).days,
             (e.invalidated_at - DAY0).days if e.invalidated_at else None)
            for e in events if not names or e.pattern in names]


def tweaked(spec, **params):
    return dataclasses.replace(spec, version="test", params={**spec.params, **params})


# --- reversals --------------------------------------------------------------

DOUBLE = [(15, 100), (30, 120), (36, 108), (44, 120), (56, 100), (66, 100)]
TRIPLE = [(15, 100), (30, 120), (36, 108), (44, 120), (50, 108), (58, 120), (70, 100), (78, 100)]
HEAD = [(15, 100), (30, 120), (36, 108), (44, 130), (52, 108), (60, 120), (72, 96), (80, 96)]


def test_a_double_top_is_confirmed_by_the_neckline_break_and_a_double_bottom_is_its_mirror():
    top = reversals.detect(bars_of(zig(DOUBLE)), end_of)
    bottom = reversals.detect(bars_of(mirror(zig(DOUBLE))), end_of)

    assert found(reversals, zig(DOUBLE), "double_top") == [("double_top", "bearish", 44, 53, None)]
    assert found(reversals, mirror(zig(DOUBLE)), "double_bottom") == [("double_bottom", "bullish", 44, 53, None)]
    event = next(e for e in top if e.pattern == "double_top")
    assert (event.price, event.invalidation_price) == (107.5, 107.5)
    assert [p["price"] for p in event.evidence["pivots"]] == [120.5, 120.5]
    assert event.evidence["neckline"] == 107.5 and event.evidence["target"] == 94.5
    assert event.evidence["breakout_bar"]["margin_atr"] > 0.1
    assert "a close back through the neckline within 10 bars" in event.invalidation_rule
    mirrored = next(e for e in bottom if e.pattern == "double_bottom")
    assert (mirrored.price, mirrored.evidence["target"]) == (92.5, 105.5)


def test_a_double_top_is_not_reported_before_the_neckline_breaks():
    assert found(reversals, zig([(15, 100), (30, 120), (36, 108), (44, 120), (48, 112)])) == []


def test_tops_that_are_not_level_are_not_a_double_top():
    uneven = [(15, 100), (30, 120), (36, 108), (44, 128), (56, 100), (66, 100)]

    assert found(reversals, zig(uneven), "double_top") == []


def test_a_rally_through_the_top_cancels_the_pattern():
    rally = [(15, 100), (30, 120), (36, 108), (44, 120), (48, 112), (51, 124), (60, 100)]

    assert found(reversals, zig(rally), "double_top") == []


def test_a_close_back_above_the_neckline_marks_the_break_as_failed():
    fails = [(15, 100), (30, 120), (36, 108), (44, 120), (52, 104), (56, 114), (62, 100), (70, 100)]

    assert found(reversals, zig(fails), "double_top") == [("double_top", "bearish", 44, 52, 55)]


def test_three_level_tops_are_a_triple_top_as_well_as_a_double_top():
    assert found(reversals, zig(TRIPLE), "double_top", "triple_top") == [
        ("double_top", "bearish", 58, 67, None), ("triple_top", "bearish", 58, 67, None)]
    assert found(reversals, mirror(zig(TRIPLE)), "double_bottom", "triple_bottom") == [
        ("double_bottom", "bullish", 58, 67, None), ("triple_bottom", "bullish", 58, 67, None)]


def test_head_and_shoulders_and_its_inverse():
    event = next(e for e in reversals.detect(bars_of(zig(HEAD)), end_of) if e.pattern == "head_and_shoulders")

    assert found(reversals, zig(HEAD)) == [("head_and_shoulders", "bearish", 60, 68, None)]
    assert found(reversals, mirror(zig(HEAD))) == [("inverse_head_and_shoulders", "bullish", 60, 68, None)]
    assert [p["price"] for p in event.evidence["pivots"]] == [120.5, 130.5, 120.5]
    assert event.price == 107.5 and event.evidence["target"] == 84.5  # neckline less the head's height


def test_a_head_that_is_not_clearly_higher_is_not_head_and_shoulders():
    low_head = [(15, 100), (30, 120), (36, 108), (44, 120.3), (52, 108), (60, 120), (72, 96), (80, 96)]

    assert "head_and_shoulders" not in {r[0] for r in found(reversals, zig(low_head))}


# --- trendline break ----------------------------------------------------------

LINE = [(15, 100), (20, 130), (26, 110), (32, 122), (38, 100), (44, 112), (50, 100), (62, 125), (70, 125)]


def test_a_close_above_a_falling_line_over_swing_highs_and_the_mirror_below_a_rising_one():
    assert found(trendline, zig(LINE)) == [("trendline_break", "bullish", 44, 54, None),
                                           ("trendline_break", "bullish", 32, 56, None),
                                           ("trendline_break", "bullish", 62, 71, None)]
    assert found(trendline, mirror(zig(LINE))) == [("trendline_break", "bearish", 44, 54, None),
                                                   ("trendline_break", "bearish", 32, 56, None),
                                                   ("trendline_break", "bearish", 62, 71, None)]
    event = trendline.detect(bars_of(zig(LINE)), end_of)[0]
    assert event.evidence["bars_between"] == 12 and event.evidence["slope_atr"] < 0
    assert [p["price"] for p in event.evidence["points"]] == [122.5, 112.5]
    assert event.evidence["breakout_bar"]["margin_atr"] > 0.2


def test_a_close_back_under_the_line_fails_the_break():
    back = [(15, 100), (20, 130), (26, 110), (32, 122), (38, 100), (44, 112), (50, 100), (56, 112), (60, 98), (70, 98)]

    first = found(trendline, zig(back))[0]

    assert first[:4] == ("trendline_break", "bullish", 44, 54) and first[4] is not None and first[4] > 54


def test_a_line_that_is_too_flat_is_a_level_and_not_a_trendline():
    flat = tweaked(TRENDLINE_BREAK_V1, min_slope_atr=0.5)

    assert found(trendline, zig(LINE), spec=flat) == []


# --- triangles, wedges, channels, rectangles -------------------------------------

ASCENDING = [(15, 100), (24, 120), (30, 104), (36, 120), (42, 108), (48, 120), (54, 112), (60, 130), (70, 130)]
SYMMETRICAL = [(15, 110), (24, 130), (30, 100), (36, 124), (42, 106), (48, 118), (54, 112), (62, 130), (70, 130)]
RECTANGLE = [(15, 110), (24, 120), (30, 100), (36, 120), (42, 100), (48, 120), (54, 100), (62, 125), (70, 125)]
RISING_WEDGE = [(15, 100), (24, 112), (30, 100), (36, 118), (42, 108), (48, 122), (54, 114), (60, 100), (70, 100)]


def test_each_shape_is_named_from_its_two_lines_and_broken_on_the_side_that_gives_way():
    assert found(triangles, zig(ASCENDING)) == [("ascending_triangle", "bullish", 42, 58, None)]
    assert found(triangles, mirror(zig(ASCENDING))) == [("descending_triangle", "bearish", 42, 58, None)]
    assert found(triangles, zig(SYMMETRICAL)) == [("symmetrical_triangle", "bullish", 42, 57, None)]
    assert found(triangles, zig(RECTANGLE)) == [("rectangle", "bullish", 42, 62, None)]
    assert found(triangles, zig(RISING_WEDGE)) == [("rising_wedge", "bearish", 42, 55, None)]
    assert found(triangles, mirror(zig(RISING_WEDGE))) == [("falling_wedge", "bullish", 42, 55, None)]


def test_a_triangle_break_carries_both_lines_and_how_far_the_break_went():
    event = triangles.detect(bars_of(zig(ASCENDING)), end_of)[0]

    assert [p["price"] for p in event.evidence["upper_line"]] == [120.5, 120.5]
    assert event.evidence["upper_slope_atr"] == 0 and event.evidence["lower_slope_atr"] > 0.03
    assert event.price == 120.5 and event.evidence["breakout_bar"]["margin_atr"] >= 0.1
    assert "upper line broken" in event.evidence["summary"]


def test_a_close_back_inside_marks_the_triangle_break_as_failed():
    back = ASCENDING[:-2] + [(60, 130), (64, 118), (70, 118)]

    assert found(triangles, zig(back)) == [("ascending_triangle", "bullish", 42, 58, 65)]


@pytest.mark.parametrize(("upper", "lower", "name"), [
    (0, 0, "rectangle"), (0, 0.2, "ascending_triangle"), (-0.2, 0, "descending_triangle"),
    (-0.2, 0.2, "symmetrical_triangle"), (0.1, 0.3, "rising_wedge"), (-0.3, -0.1, "falling_wedge"),
    (0.3, 0.3, "rising_channel"), (-0.2, -0.2, "falling_channel"),
    (0.3, 0.1, None), (-0.1, -0.3, None), (0.2, -0.2, None), (0, -0.2, None), (0.2, 0, None),
])
def test_slopes_are_classified_and_lines_moving_apart_are_not_reported(upper, lower, name):
    assert _classify(upper, lower, 0.03) == name


# --- flags and pennants -------------------------------------------------------------

FLAG = [(15, 100), (22, 100), (30, 125), (33, 120), (36, 124), (39, 119), (42, 123), (46, 135), (56, 135)]
PENNANT = [(15, 100), (22, 100), (30, 125), (33, 115), (36, 124), (39, 119), (42, 122), (44, 121), (46, 135),
           (56, 135)]


def test_a_pause_of_steady_width_is_a_flag_and_one_that_narrows_is_a_pennant():
    assert found(flags, zig(FLAG)) == [("flag", "bullish", 30, 44, None)]
    assert found(flags, zig(PENNANT)) == [("pennant", "bullish", 30, 46, None)]
    assert found(flags, mirror(zig(FLAG))) == [("flag", "bearish", 30, 44, None)]
    assert found(flags, mirror(zig(PENNANT))) == [("pennant", "bearish", 30, 46, None)]


def test_a_flag_carries_the_pole_the_pause_and_the_measured_target():
    event = flags.detect(bars_of(zig(FLAG)), end_of)[0]

    assert event.price == 125.5 and event.invalidation_price == 125.5
    assert event.evidence["pause_bars"] == 12 and event.evidence["pole"]["from"] == 99.5
    assert event.evidence["target"] == 125.5 + 26 and 0 < event.evidence["retrace"] < 0.5


def test_a_continuation_with_no_pause_is_not_a_flag():
    assert found(flags, zig([(15, 100), (22, 100), (30, 125), (34, 135), (40, 135)])) == []


def test_a_move_that_is_too_small_is_not_a_pole():
    small = [(15, 100), (22, 100), (30, 104), (33, 102), (36, 103), (39, 102), (42, 103), (46, 108), (56, 108)]

    assert found(flags, zig(small)) == []


def test_a_pause_that_gives_back_too_much_is_not_a_flag():
    deep = [(15, 100), (22, 100), (30, 125), (36, 108), (42, 122), (46, 135), (56, 135)]

    assert found(flags, zig(deep)) == []


def test_a_close_back_below_the_pole_end_fails_the_flag():
    back = FLAG[:-2] + [(46, 135), (50, 120), (56, 120)]

    assert found(flags, zig(back)) == [("flag", "bullish", 30, 44, 50)]


def test_a_flag_needs_a_pause_at_least_as_long_as_the_pivot_window():
    with pytest.raises(ValueError, match="flag_min must be at least"):
        flags.detect(bars_of(zig(FLAG)), end_of, tweaked(FLAGS_V1, flag_min=2))


# --- divergence -----------------------------------------------------------------------

BEARISH_DIV = [(15, 100), (26, 120), (32, 110), (44, 121), (55, 100), (60, 100)]
HIDDEN = [(15, 100), (18, 140), (24, 112), (30, 121), (34, 90), (44, 120), (52, 100), (60, 100)]


def test_a_higher_high_on_weaker_indicators_is_a_bearish_divergence_and_the_mirror_a_bullish_one():
    up = divergence.detect(bars_of(zig(BEARISH_DIV)), end_of)
    down = divergence.detect(bars_of(mirror(zig(BEARISH_DIV))), end_of)

    assert found(divergence, zig(BEARISH_DIV)) == [("macd_divergence", "bearish", 44, 48, None),
                                                   ("rsi_divergence", "bearish", 44, 48, None)]
    assert [(e.pattern, e.direction) for e in down] == [("macd_divergence", "bullish"), ("rsi_divergence", "bullish")]
    rsi = next(e for e in up if e.pattern == "rsi_divergence")
    assert rsi.price == 121.5 and [p["price"] for p in rsi.evidence["points"]] == [120.5, 121.5]
    assert rsi.evidence["points"][0]["indicator"] - rsi.evidence["points"][1]["indicator"] >= 3
    assert "swing high" in rsi.invalidation_rule and rsi.evidence["indicator"] == "rsi"


def test_a_lower_high_on_stronger_indicators_is_a_hidden_divergence():
    spec = tweaked(DIVERGENCE_V1, min_rsi_diff=2.0)

    up = found(divergence, zig(HIDDEN), spec=spec)
    down = found(divergence, mirror(zig(HIDDEN)), spec=spec)

    assert ("rsi_hidden_divergence", "bearish", 44, 48, None) in up
    assert ("rsi_hidden_divergence", "bullish", 44, 48, None) in down


def test_a_divergence_fails_on_a_close_beyond_the_second_swing_point():
    beyond = [(15, 100), (26, 120), (32, 110), (44, 121), (50, 110), (54, 124), (60, 124)]

    events = {r[0]: r for r in found(divergence, zig(beyond)) if r[2] == 44}

    assert events["rsi_divergence"][:4] == ("rsi_divergence", "bearish", 44, 48) and events["rsi_divergence"][4] > 48


def test_equal_indicator_readings_are_no_divergence():
    steady = [(15, 100), (26, 120), (32, 110), (44, 121), (55, 100)]
    strict = tweaked(DIVERGENCE_V1, min_rsi_diff=60, min_macd_diff_atr=60)

    assert found(divergence, zig(steady), spec=strict) == []


# --- candlesticks ---------------------------------------------------------------------------

def _down_base(n=31):
    rows, previous = [], 131.0
    for i in range(n):
        close = 130.0 - i
        rows.append((previous, previous + 0.3, close - 0.3, close))
        previous = close
    return rows


def _flat_base(n=31):
    rows, previous = [], 100.0
    for i in range(n):
        close = 100.5 if i % 2 == 0 else 100.0
        rows.append((previous, max(previous, close) + 0.2, min(previous, close) - 0.2, close))
        previous = close
    return rows


def _mirror_rows(rows):
    return [(200 - o, 200 - lo, 200 - h, 200 - c) for o, h, lo, c in rows]


# pattern -> (bars that follow a fall to 100, expected (pattern, direction), what the mirror should show)
CANDLES = {
    "hammer": ([(100, 100.6, 97, 100.5)], ("hammer", "bullish"), ("shooting_star", "bearish")),
    "inverted_hammer": ([(100, 103.5, 99.9, 100.5)], ("inverted_hammer", "bullish"), ("hanging_man", "bearish")),
    "doji": ([(100, 101.5, 98.5, 100.1)], ("doji", "neutral"), ("doji", "neutral")),
    "engulfing": ([(100.3, 100.5, 98.8, 99), (98.8, 101.5, 98.5, 101)], ("engulfing", "bullish"),
                  ("engulfing", "bearish")),
    "harami": ([(100, 100.2, 96.8, 97), (98, 98.6, 97.4, 98.5)], ("harami", "bullish"), ("harami", "bearish")),
    "piercing": ([(100, 100.2, 96.8, 97), (96.5, 99.0, 96.3, 98.9)], ("piercing_line", "bullish"),
                 ("dark_cloud_cover", "bearish")),
    "tweezer": ([(100.5, 100.6, 98.2, 98.5), (98.6, 100, 98.2, 99.8)], ("tweezer_bottom", "bullish"),
                ("tweezer_top", "bearish")),
    "morning_star": ([(100, 100.2, 96.8, 97), (96.5, 97.0, 96.0, 96.6), (96.8, 99.5, 96.7, 99.2)],
                     ("morning_star", "bullish"), ("evening_star", "bearish")),
    "soldiers": ([(96.5, 99.2, 96.4, 99), (98.5, 101.8, 98.4, 101.5), (101, 104.2, 100.9, 104)],
                 ("three_white_soldiers", "bullish"), ("three_black_crows", "bearish")),
    "marubozu": ([(100, 103.1, 99.95, 103)], ("marubozu", "bullish"), ("marubozu", "bearish")),
    "gap": ([(102.2, 102.8, 102.0, 102.5)], ("gap_up", "bullish"), ("gap_down", "bearish")),
    "inside_bar": ([(100.2, 100.8, 99.9, 100.5)], ("inside_bar", "neutral"), ("inside_bar", "neutral")),
}


def _last_bar_patterns(rows):
    bars = rows_to_bars(rows)
    last = (day(len(bars) - 1))
    return {(e.pattern, e.direction) for e in candles.detect(bars, end_of) if e.anchor_start == last}


@pytest.mark.parametrize("name", sorted(CANDLES))
def test_a_candlestick_pattern_after_a_fall_and_its_mirror_after_a_rise(name):
    rows, expected, mirrored = CANDLES[name]
    base = _down_base()

    assert expected in _last_bar_patterns(base + rows)
    assert mirrored in _last_bar_patterns(_mirror_rows(base) + _mirror_rows(rows))


@pytest.mark.parametrize("name", ["hammer", "inverted_hammer", "engulfing", "harami", "piercing", "tweezer",
                                  "morning_star", "soldiers"])
def test_a_reversal_pattern_needs_a_trend_to_reverse(name):
    rows, expected, _ = CANDLES[name]

    assert expected not in _last_bar_patterns(_flat_base() + rows)


def test_a_hammer_is_confirmed_at_its_close_and_fails_on_a_close_below_its_low():
    rows = _down_base() + CANDLES["hammer"][0]
    held = candles.detect(rows_to_bars(rows + [(100.5, 102, 100.3, 101.8)]), end_of)
    broken = candles.detect(rows_to_bars(rows + [(100.5, 100.7, 95, 96)]), end_of)

    hammer = next(e for e in held if e.pattern == "hammer")
    assert hammer.confirmed_at == day(32) and hammer.anchor_start == day(31) and hammer.invalidated_at is None
    assert (hammer.price, hammer.invalidation_price) == (100.5, 97)
    assert next(e for e in broken if e.pattern == "hammer").invalidated_at == day(33)
    assert hammer.evidence["prior_trend"] == "down" and len(hammer.evidence["bars"]) == 1


def test_a_gap_fails_on_a_close_back_into_the_gap():
    rows = _down_base() + CANDLES["gap"][0] + [(102.4, 102.5, 100.8, 101.0)]

    gap = next(e for e in candles.detect(rows_to_bars(rows), end_of) if e.pattern == "gap_up")

    assert gap.invalidation_price == pytest.approx(101.3) and gap.invalidated_at == day(33)
    assert "back into the gap" in gap.invalidation_rule


def test_neutral_patterns_have_no_failure():
    doji = next(e for e in candles.detect(rows_to_bars(_down_base() + CANDLES["doji"][0]), end_of)
                if e.pattern == "doji")

    assert doji.direction == "neutral" and doji.invalidated_at is None and doji.invalidation_rule.startswith("none")


def test_a_multi_bar_pattern_lists_all_its_bars_and_starts_the_trend_before_the_first():
    rows = _down_base() + CANDLES["morning_star"][0]

    star = next(e for e in candles.detect(rows_to_bars(rows), end_of) if e.pattern == "morning_star")

    assert len(star.evidence["bars"]) == 3 and star.anchor_start == day(33) and star.confirmed_at == day(34)
    assert star.invalidation_price == 96.0  # the lowest low of the three bars


def test_too_few_bars_give_no_events_and_no_error():
    for module in (candles, reversals, triangles, trendline, flags, divergence):
        assert module.detect(bars_of([100, 101, 102]), end_of) == []
        assert module.detect([], end_of) == []


# --- the shared pieces --------------------------------------------------------------------------

def _chart(n):
    bars = bars_of([100.0 + i for i in range(n)])
    return Chart.of(bars, end_of, 14)


def test_a_failure_before_the_pattern_could_be_known_drops_it_and_a_later_one_is_recorded():
    chart = _chart(30)

    assert settle(chart, 10, 14, 10, lambda m: m == 12) is None  # failed at 12, known only at 14
    assert settle(chart, 10, 14, 10, lambda m: m == 15) == (14, 15)
    assert settle(chart, 10, 14, 10, lambda m: m == 25) == (14, None)  # beyond the tracking window
    assert settle(chart, 20, 20, 5, lambda m: m == 26) == (20, None)
    assert settle(chart, 27, 27, 10, lambda m: True) == (27, 28)


def test_pivots_of_a_view_are_the_swing_highs_and_lows_of_the_levels_module():
    bars = random_walk(300, seed=5)
    chart = Chart.of(bars, end_of, 14)

    swings = find_swings(bars, 3, end_of)
    highs = [i for i, b in enumerate(bars) if any(s.kind == "high" and s.pivot_start == b.start for s in swings)]
    lows = [i for i, b in enumerate(bars) if any(s.kind == "low" and s.pivot_start == b.start for s in swings)]

    assert pivot_highs(chart.view(1).hi, 3) == highs and pivot_highs(chart.view(-1).hi, 3) == lows and highs and lows


# --- registry ----------------------------------------------------------------------------------------

def test_every_registered_detector_has_a_runner_and_the_newest_versions_are_listed_once():
    names = {n for n, _ in DETECTORS}

    assert names == set(library.RUNNERS) == {
        "breakout_retest", "candlesticks", "reversals", "triangles", "trendline_break", "flags", "divergence",
        "cup_handle", "harmonics"}
    assert [s.name for s in library.current_specs()] == sorted(names)
    assert all(current(n) is next(s for (m, _), s in DETECTORS.items() if m == n) for n in names)


def test_every_version_fingerprint_differs_and_the_parameters_are_plain_numbers():
    hashes = {s.params_hash for s in DETECTORS.values()}

    assert len(hashes) == len(DETECTORS)
    assert all(isinstance(v, (int, float)) for s in DETECTORS.values() for v in s.params.values())


# --- never seeing the future ---------------------------------------------------------------------------------

def random_walk(n=480, seed=11):
    rng, price, out = random.Random(seed), 100.0, []
    for i in range(n):
        close = price + (rng.random() - 0.5) * 4 + 1.5 * math.sin(i / 11)
        out.append(Candle("IDX_I", "13", Interval.D1, day(i), price, max(price, close) + rng.random() * 1.5,
                          min(price, close) - rng.random() * 1.5, close, 0, None, "t"))
        price = close
    return out


LOOSE = {
    "candlesticks": CANDLESTICKS_V1,
    "reversals": tweaked(REVERSALS_V1, tol_atr=1.0, depth_atr=0.5, min_sep=3),
    "triangles": tweaked(TRIANGLES_V1, touch_tol_atr=1.0, min_width_atr=0.5, flat_slope_atr=0.05),
    "trendline_break": tweaked(TRENDLINE_BREAK_V1, break_atr=0.05),
    "flags": tweaked(FLAGS_V1, pole_atr=1.5, retrace_max=0.8, flag_height_max=1.0),
    "divergence": tweaked(DIVERGENCE_V1, min_rsi_diff=1.0, min_move_atr=0.02),
    "cup_handle": tweaked(CUP_HANDLE_V1, depth_atr=1.5, roundness=0.5, rim_tol_atr=2.0, min_cup=8, handle_min=2,
                          handle_depth=0.8, break_atr=0.05),
    "harmonics": tweaked(HARMONICS_V1, tol=0.8, min_leg_atr=0.2),  # far looser than v1: only for the causality test
}


def wave_walk(n=480, seed=3):
    """Slow swings with noise, which give cups something to form on."""
    rng, out, previous = random.Random(seed), [], None
    for i in range(n):
        close = (100 + 14 * math.sin(i / 10) + 8 * math.sin(i / 37 + 1) + 4 * math.sin(i / 3.3)
                 + (rng.random() - 0.5) * 3)
        start = close if previous is None else previous
        out.append(Candle("IDX_I", "13", Interval.D1, day(i), start, max(start, close) + rng.random(),
                          min(start, close) - rng.random(), close, 0, None, "t"))
        previous = close
    return out


def series_for(name):
    return wave_walk() if name == "cup_handle" else random_walk()


def key(event):
    return (event.pattern, event.direction, event.anchor_start, event.confirmed_at, event.price, event.invalidated_at,
            json.dumps(event.evidence, sort_keys=True))


@pytest.mark.parametrize("name", sorted(LOOSE))
def test_what_was_found_by_any_moment_is_the_same_whatever_came_after(name):
    spec, bars = LOOSE[name], series_for(name)
    full = library.run(spec, bars, end_of)
    assert len(full) >= 3, f"the walk should give {name} enough events to test"

    for m in range(40, len(bars) + 1, 23):
        known_at = end_of(bars[m - 1])
        prefix = {key(e) for e in library.run(spec, bars[:m], end_of)}
        expected = {key(dataclasses.replace(e, invalidated_at=e.invalidated_at
                                            if e.invalidated_at and e.invalidated_at <= known_at else None))
                    for e in full if e.confirmed_at <= known_at}
        assert prefix == expected, f"{name} at bar {m}"


MIRROR_NAMES = {"double_top": "double_bottom", "triple_top": "triple_bottom",
                "head_and_shoulders": "inverse_head_and_shoulders", "cup_and_handle": "inverted_cup_and_handle"}
OPPOSITE = {"bullish": "bearish", "bearish": "bullish", "neutral": "neutral"}


@pytest.mark.parametrize("name", ["reversals", "trendline_break", "flags", "triangles", "cup_handle", "harmonics"])
def test_a_chart_turned_upside_down_gives_the_mirrored_patterns_at_the_same_times(name):
    spec, bars = LOOSE[name], series_for(name)
    flipped = [Candle(b.exchange_segment, b.security_id, b.interval, b.start, 1000 - b.open, 1000 - b.low,
                      1000 - b.high, 1000 - b.close, 0, None, "t") for b in bars]
    swap = {**MIRROR_NAMES, **{v: k for k, v in MIRROR_NAMES.items()}}
    if name == "triangles":
        swap.update({"ascending_triangle": "descending_triangle", "descending_triangle": "ascending_triangle",
                     "rising_wedge": "falling_wedge", "falling_wedge": "rising_wedge",
                     "rising_channel": "falling_channel", "falling_channel": "rising_channel"})

    up = library.run(spec, bars, end_of)
    down = library.run(spec, flipped, end_of)

    assert len(up) >= 3
    assert sorted((swap.get(e.pattern, e.pattern), OPPOSITE[e.direction], e.anchor_start, e.confirmed_at)
                  for e in up) == sorted((e.pattern, e.direction, e.anchor_start, e.confirmed_at) for e in down)


# --- cup and handle ---------------------------------------------------------------------------------

CUP = [(15, 100), (22, 100), (30, 120), (34, 106), (40, 101), (50, 100), (60, 101), (66, 106), (70, 120),
       (74, 114), (78, 116), (80, 114), (84, 128), (94, 128)]


def test_a_round_cup_with_a_short_handle_is_confirmed_by_a_close_above_the_rims_and_the_mirror_is_inverted():
    event = cups.detect(bars_of(zig(CUP)), end_of)[0]

    assert found(cups, zig(CUP)) == [("cup_and_handle", "bullish", 70, 83, None)]
    assert found(cups, mirror(zig(CUP))) == [("inverted_cup_and_handle", "bearish", 70, 83, None)]
    assert event.price == 120.5 and event.evidence["handle_bars"] == 11 and event.evidence["target"] == 141.5
    assert [event.evidence[k]["price"] for k in ("left_rim", "bottom", "right_rim")] == [120.5, 99.5, 120.5]


def test_a_v_shaped_dip_is_not_a_cup():
    v_shape = [(15, 100), (22, 100), (30, 120), (50, 100), (70, 120)] + CUP[9:]

    assert found(cups, zig(v_shape)) == []


def test_a_handle_that_gives_back_too_much_or_a_break_without_a_handle_is_not_reported():
    deep = CUP[:9] + [(74, 108), (78, 112), (84, 128), (94, 128)]
    rushed = CUP[:9] + [(72, 130), (80, 130)]

    assert found(cups, zig(deep)) == [] and found(cups, zig(rushed)) == []


def test_a_close_back_below_the_rim_fails_the_cup_break():
    back = CUP[:-2] + [(84, 128), (88, 115), (94, 115)]

    assert found(cups, zig(back)) == [("cup_and_handle", "bullish", 70, 83, 88)]


# --- harmonics ----------------------------------------------------------------------------------------

GARTLEY = [(15, 108), (22, 100), (30, 120), (38, 107.64), (45, 115.06), (52, 104.28), (62, 115), (70, 115)]
BAT = [(15, 108), (22, 100), (30, 120), (38, 111), (45, 116.8), (52, 102.28), (62, 115), (70, 115)]
BUTTERFLY = [(15, 108), (22, 100), (30, 120), (38, 104.28), (45, 113.71), (52, 94.56), (62, 110), (70, 110)]
CRAB = [(15, 108), (22, 100), (30, 120), (38, 110), (45, 118.5), (52, 87.64), (62, 105), (70, 105)]


@pytest.mark.parametrize(("points", "name"), [(GARTLEY, "gartley"), (BAT, "bat"), (BUTTERFLY, "butterfly"),
                                              (CRAB, "crab")])
def test_each_harmonic_pattern_is_found_ending_at_its_last_swing_point_and_its_mirror_is_the_other_way(points, name):
    up = found(harmonics, zig(points), name)
    down = found(harmonics, mirror(zig(points)), name)

    assert [r[:2] for r in up] == [(name, "bullish")] and [r[:2] for r in down] == [(name, "bearish")]
    assert up[0][2:] == down[0][2:] == (52, 56, None)


def test_a_harmonic_carries_its_five_points_and_ratios():
    event = harmonics.detect(bars_of(zig(GARTLEY)), end_of)[0]

    assert list(event.evidence["points"]) == ["X", "A", "B", "C", "D"]
    assert event.evidence["ratios"]["AB/XA"] == pytest.approx(0.636, abs=0.001)
    assert event.price == 103.78 and "swing low at D" in event.invalidation_rule


def test_ratios_that_fit_no_pattern_give_nothing_and_a_close_beyond_d_fails_it():
    off = [(15, 108), (22, 100), (30, 120), (38, 107.64), (45, 115.06), (52, 96), (62, 115), (70, 115)]
    beyond = GARTLEY[:-2] + [(56, 107), (60, 100), (70, 100)]

    assert found(harmonics, zig(off)) == []
    failed = found(harmonics, zig(beyond), "gartley")
    assert failed and failed[0][4] is not None and failed[0][4] > 56
