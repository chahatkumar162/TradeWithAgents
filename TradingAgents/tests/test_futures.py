"""Basis, price/OI moves and the label heuristic on hand-built candles. No database."""

from __future__ import annotations

import statistics
from datetime import date, datetime, time, timedelta

import pytest

from tradingagents.analysis import futures as fx
from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle, Interval

pytestmark = pytest.mark.unit

DAY0 = date(2026, 11, 2)  # a Monday
EXPIRY = date(2026, 11, 24)


def start(n):
    return datetime.combine(DAY0 + timedelta(days=n), time(), IST)


def end_of(candle):
    return candle.start + timedelta(days=1)


def bar(n, close, oi=None, segment="NSE_FNO"):
    return Candle(segment, "x", Interval.D1, start(n), close, close, close, close, 0, oi, "t")


def spot_bars(closes):
    return [bar(i, c, segment="IDX_I") for i, c in enumerate(closes)]


# --- basis ---------------------------------------------------------------------------

def test_basis_is_the_future_less_the_spot_of_the_same_bar_in_points_and_percent_and_annualised():
    spot, fut = spot_bars([24000.0]), [bar(0, 24120.0)]

    (p,) = fx.basis_series(spot, fut, date(2026, 12, 2), end_of)  # 30 days from 2 Nov

    assert (p.spot, p.future, p.basis) == (24000.0, 24120.0, 120.0)
    assert p.basis_pct == pytest.approx(0.5)
    assert p.days_to_expiry == 30 and p.annualised_pct == pytest.approx(0.5 * 365 / 30)
    assert p.start == start(0) and p.end == start(1) and p.zscore is None


def test_a_discount_is_negative_and_the_expiry_day_has_no_annualised_figure():
    (below,) = fx.basis_series(spot_bars([100.0]), [bar(0, 99.0)], EXPIRY, end_of)
    (on_expiry,) = fx.basis_series(spot_bars([100.0]), [bar(0, 100.4)], DAY0, end_of)

    assert below.basis == -1.0 and below.basis_pct == pytest.approx(-1.0) and below.annualised_pct < 0
    assert on_expiry.days_to_expiry == 0 and on_expiry.annualised_pct is None


def test_only_bars_with_the_same_start_in_both_series_are_compared():
    spot = spot_bars([100.0, 101.0, 0.0, 103.0])
    fut = [bar(0, 100.5), bar(1, 101.5), bar(2, 103.0), bar(5, 106.0)]  # day 2 spot is no price; day 5 has no spot

    points = fx.basis_series(spot, fut, EXPIRY, end_of)

    assert [p.start for p in points] == [start(0), start(1)]


def test_the_zscore_compares_a_bar_with_the_bars_before_it_and_needs_enough_of_them():
    spots = [1000.0] * 14
    wiggle = [0.10, 0.12, 0.09, 0.11, 0.10, 0.13, 0.08, 0.12, 0.10, 0.11, 0.30, 0.10, 0.11, 0.10]
    fut = [bar(i, 1000.0 * (1 + w / 100)) for i, w in enumerate(wiggle)]

    points = fx.basis_series(spot_bars(spots), fut, EXPIRY, end_of, z_window=20, z_min=10)

    assert [p.zscore for p in points[:10]] == [None] * 10
    prior = [p.basis_pct for p in points[:10]]
    assert points[10].zscore == pytest.approx((0.30 - statistics.fmean(prior)) / statistics.stdev(prior))
    assert points[10].zscore > 5  # the spike stands out, and is not part of its own yardstick
    assert points[11].zscore < 1


def test_a_basis_that_never_moves_has_no_zscore():
    fut = [bar(i, 1001.0) for i in range(15)]

    assert all(p.zscore is None for p in fx.basis_series(spot_bars([1000.0] * 15), fut, EXPIRY, end_of))


# --- the heuristic label --------------------------------------------------------------------

@pytest.mark.parametrize(("price", "oi", "label"), [
    (0.5, 2.0, fx.LONG_BUILDUP), (-0.5, 2.0, fx.SHORT_BUILDUP),
    (0.5, -2.0, fx.SHORT_COVERING), (-0.5, -2.0, fx.LONG_UNWINDING),
    (0.05, 2.0, fx.UNCLEAR), (0.5, 0.2, fx.UNCLEAR), (0.0, 0.0, fx.UNCLEAR),
    (0.5, None, fx.NO_OI),
])
def test_price_and_oi_together_give_the_conventional_label_and_small_moves_give_none(price, oi, label):
    assert fx.classify(price, oi, min_price_pct=0.1, min_oi_pct=0.5) == label


# --- price and OI moves ----------------------------------------------------------------------

def test_each_bar_is_compared_with_the_bar_before_it_in_price_and_open_interest():
    near = [bar(0, 100.0, 1000), bar(1, 101.0, 1100), bar(2, 100.0, 1210), bar(3, 99.0, 1000)]

    moves = fx.oi_moves(near, EXPIRY, end_of)

    assert [m.start for m in moves] == [start(1), start(2), start(3)]
    first = moves[0]
    assert (first.price, first.price_change, first.oi, first.oi_change) == (101.0, 1.0, 1100, 100)
    assert first.price_change_pct == pytest.approx(1.0) and first.oi_change_pct == pytest.approx(10.0)
    assert [m.label for m in moves] == [fx.LONG_BUILDUP, fx.SHORT_BUILDUP, fx.LONG_UNWINDING]
    assert {m.oi_basis for m in moves} == {"near"} and moves[0].roll_share is None
    assert first.end == start(2)


def test_a_longer_lookback_compares_with_the_bar_that_many_places_back():
    near = [bar(0, 100.0, 1000), bar(1, 99.0, 900), bar(2, 98.0, 800), bar(3, 102.0, 1500)]

    (only,) = fx.oi_moves(near, EXPIRY, end_of, lookback=3)

    assert only.start == start(3) and only.price_change == 2.0 and only.oi_change == 500
    assert only.label == fx.LONG_BUILDUP
    with pytest.raises(ValueError, match="lookback must be at least 1"):
        fx.oi_moves(near, EXPIRY, end_of, lookback=0)


def test_missing_open_interest_is_no_oi_and_not_a_guess():
    near = [bar(0, 100.0), bar(1, 101.0, 500)]

    (move,) = fx.oi_moves(near, EXPIRY, end_of)

    assert move.label == fx.NO_OI and move.oi_change is None and move.oi_change_pct is None


def test_near_expiry_a_falling_near_oi_is_rolling_not_unwinding_unless_the_next_contract_is_added():
    days_left = (EXPIRY - DAY0).days  # bars 20 to 21 are within 3 days of expiry
    near = [bar(20, 100.0, 1000), bar(21, 100.5, 800)]
    following = [bar(20, 101.0, 200), bar(21, 101.5, 450)]

    alone = fx.oi_moves(near, EXPIRY, end_of, roll_days=3)[0]
    combined = fx.oi_moves(near, EXPIRY, end_of, next_bars=following, roll_days=3)[0]
    early = fx.oi_moves([bar(0, 100.0, 1000), bar(1, 100.5, 800)], EXPIRY, end_of, roll_days=3)[0]

    assert days_left == 22
    assert alone.label == fx.ROLL_DISTORTED and alone.oi_basis == "near" and alone.oi_change == -200
    assert early.label == fx.SHORT_COVERING  # far from expiry the same numbers are read plainly
    assert combined.oi_basis == "near+next" and (combined.oi, combined.oi_change) == (1250, 50)
    assert combined.oi_change_pct == pytest.approx(50 / 1200 * 100) and combined.label == fx.LONG_BUILDUP
    assert combined.roll_share == pytest.approx(450 / 1250 * 100)


def test_the_next_contract_is_used_only_where_both_of_its_bars_have_open_interest():
    near = [bar(0, 100.0, 1000), bar(1, 101.0, 1100)]
    partial = [bar(0, 101.0, 200)]  # nothing for the second bar

    (move,) = fx.oi_moves(near, EXPIRY, end_of, next_bars=partial)

    assert move.oi_basis == "near" and move.oi == 1100 and move.roll_share is None


def test_values_at_a_bar_never_depend_on_later_bars():
    closes = [100 + (i * 7 % 11) - 4 for i in range(40)]
    spot = spot_bars([float(c) for c in closes])
    near = [bar(i, c + 1.5, 1000 + (i * 37 % 211)) for i, c in enumerate(closes)]
    following = [bar(i, c + 2.5, 300 + i * 9) for i, c in enumerate(closes)]

    full_b = fx.basis_series(spot, near, EXPIRY, end_of)
    full_m = fx.oi_moves(near, EXPIRY, end_of, next_bars=following)
    for m in range(12, 41, 7):
        assert fx.basis_series(spot[:m], near[:m], EXPIRY, end_of) == full_b[:m]
        assert fx.oi_moves(near[:m], EXPIRY, end_of, next_bars=following[:m]) == full_m[:m - 1]
