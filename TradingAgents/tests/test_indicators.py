"""Indicator formulas checked against numbers worked out by hand, and for never seeing the future."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pytest

from tradingagents.analysis import indicators as ind
from tradingagents.analysis.technical import NAMES, compute_indicators, vwap_status
from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle, Instrument, Interval

pytestmark = pytest.mark.unit

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
TCS = Instrument("11536", "NSE_EQ", "EQUITY", "TCS", "TCS", "TCS", 1, None, None, None)


def bar(start, high, low, close, volume=100, interval=Interval.M1):
    return Candle("NSE_EQ", "11536", interval, start, close, high, low, close, volume, None, "t")


def at(day, hour, minute):
    return datetime(2026, 11, day, hour, minute, tzinfo=IST)


# --- EMA ------------------------------------------------------------------

def test_ema_starts_from_the_average_of_the_first_n_closes():
    assert ind.ema([2, 4, 6, 8], 3) == [None, None, 4.0, 6.0]  # (2+4+6)/3, then 0.5*8 + 0.5*4


def test_ema_follows_the_recursion_after_the_seed():
    assert ind.ema([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]


def test_an_ema_of_one_is_the_series_itself_and_a_short_series_has_none():
    assert ind.ema([5.0, 7.0], 1) == [5.0, 7.0]
    assert ind.ema([1.0, 2.0], 3) == [None, None]


def test_a_period_below_one_is_refused():
    for call in (lambda: ind.ema([1.0], 0), lambda: ind.rsi([1.0], 0), lambda: ind.atr([1.0], [1.0], [1.0], 0)):
        with pytest.raises(ValueError, match="period must be at least 1"):
            call()


# --- RSI ------------------------------------------------------------------

TEXTBOOK = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28,
            46.28, 46.00, 46.03, 46.41, 46.22, 45.64, 46.21, 46.25, 45.71, 46.45, 45.78, 45.35, 44.03, 44.18,
            44.22, 44.57, 43.42, 42.66, 43.13]
TEXTBOOK_RSI = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97, 62.93, 63.26, 56.06, 62.38, 54.71, 50.42, 39.99, 41.46,
                41.87, 45.46, 37.30, 33.08, 37.77]


def test_the_first_rsi_is_worked_out_by_hand():
    # The first 14 changes gain 3.34 and lose 1.40: RS = (3.34/14) / (1.40/14), RSI = 100 - 100/(1+RS)
    values = ind.rsi(TEXTBOOK, 14)

    assert values[:14] == [None] * 14
    assert values[14] == pytest.approx(100 - 100 / (1 + 3.34 / 1.40), abs=1e-9)  # 70.464


def test_rsi_follows_the_published_wilder_example_to_within_rounding():
    """The published table was worked from unrounded prices, so it differs by up to 0.07 from these 2-place closes."""
    values = [v for v in ind.rsi(TEXTBOOK, 14) if v is not None]

    assert values == pytest.approx(TEXTBOOK_RSI, abs=0.1)


def test_rsi_of_a_flat_rising_and_falling_series():
    assert ind.rsi([10.0] * 20, 14)[14:] == [50.0] * 6
    assert ind.rsi([float(i) for i in range(20)], 14)[14:] == [100.0] * 6
    assert ind.rsi([float(20 - i) for i in range(20)], 14)[14:] == [0.0] * 6


def test_rsi_needs_more_than_n_closes():
    assert ind.rsi([1.0] * 14, 14) == [None] * 14


# --- ATR ------------------------------------------------------------------

def test_the_true_range_counts_a_gap_from_the_previous_close():
    assert ind.true_range([10, 20], [9, 18], [10, 19]) == [1, 10]  # 20 - 10 beats the bar's own range of 2


def test_atr_is_worked_out_by_hand():
    highs, lows, closes = [10, 11, 12, 15, 14], [8, 9, 10, 11, 12], [9, 10, 11, 14, 13]
    # true ranges 2, 2, 2, 4, 2; seed 2.0; then (2*2+4)/3 and ((8/3)*2+2)/3
    got = ind.atr(highs, lows, closes, 3)
    assert got[:2] == [None, None]
    assert got[2:] == pytest.approx([2.0, 8 / 3, 22 / 9])


def test_atr_needs_matching_series():
    with pytest.raises(ValueError, match="same length"):
        ind.atr([1.0, 2.0], [1.0], [1.0, 2.0], 1)


# --- VWAP -----------------------------------------------------------------

def test_vwap_weights_by_volume_and_restarts_each_day():
    bars = [bar(at(9, 9, 15), 11, 9, 10, 100), bar(at(9, 9, 16), 12, 10, 11, 300),
            bar(at(10, 9, 15), 20, 20, 20, 0), bar(at(10, 9, 16), 21, 21, 21, 50)]

    values = ind.session_vwap(bars)

    assert values[0] == pytest.approx(10.0) and values[1] == pytest.approx(10.75)
    assert values[2] is None and values[3] == pytest.approx(21.0)  # a session with no volume yet has no VWAP


# --- never seeing the future ----------------------------------------------

def series(n=140):
    closes = [100 + 5 * math.sin(i / 7) + i * 0.05 for i in range(n)]
    highs = [c + 1 + 0.3 * math.cos(i) for i, c in enumerate(closes)]
    lows = [c - 1 - 0.3 * math.sin(i) for i, c in enumerate(closes)]
    return highs, lows, closes


def test_appending_bars_never_changes_an_earlier_value():
    highs, lows, closes = series()
    full = {"ema": ind.ema(closes, 20), "rsi": ind.rsi(closes, 14), "atr": ind.atr(highs, lows, closes, 14)}
    for k in (15, 30, 77, 139):
        assert ind.ema(closes[:k], 20) == full["ema"][:k]
        assert ind.rsi(closes[:k], 14) == full["rsi"][:k]
        assert ind.atr(highs[:k], lows[:k], closes[:k], 14) == full["atr"][:k]


def test_vwap_at_a_bar_does_not_depend_on_later_bars():
    bars = [bar(at(9, 9, 15) + timedelta(minutes=i), 100 + i % 5 + 1, 100 + i % 5 - 1, 100 + i % 5, 10 + i)
            for i in range(60)]

    assert [ind.session_vwap(bars[:k]) for k in (10, 33)] == [ind.session_vwap(bars)[:10], ind.session_vwap(bars)[:33]]


# --- the snapshot of a series ---------------------------------------------

def daily_bars(n):
    highs, lows, closes = series(n)
    start = datetime(2026, 1, 1, tzinfo=IST)
    return [Candle("IDX_I", "13", Interval.D1, start + timedelta(days=i), closes[i], highs[i], lows[i], closes[i],
                   0, None, "t") for i in range(n)]


def test_values_appear_only_where_the_formula_is_defined():
    values = compute_indicators(daily_bars(250), with_vwap=False)
    by_name = {name: [v for v in values if v.name == name] for name in NAMES}

    assert [len(by_name[n]) for n in ("ema_20", "ema_50", "ema_200", "rsi_14", "atr_14", "vwap")] == [
        231, 201, 51, 236, 237, 0]
    first = by_name["ema_20"][0]
    assert first.start == daily_bars(250)[19].start and first.bars_used == 20 and first.rule_version == "v1"
    assert all(math.isfinite(v.value) for v in values)


def test_vwap_values_carry_the_bars_so_far_in_the_session():
    bars = [bar(at(9, 9, 15) + timedelta(minutes=i), 101, 99, 100, 10) for i in range(3)]
    bars += [bar(at(10, 9, 15), 101, 99, 100, 10)]

    vwap = [v for v in compute_indicators(bars, with_vwap=True) if v.name == "vwap"]

    assert [v.bars_used for v in vwap] == [1, 2, 3, 1] and {v.value for v in vwap} == {100.0}


@pytest.mark.parametrize("instrument, timeframe, bars, ok, why", [
    (TCS, Interval.D1, [bar(at(9, 9, 15), 1, 1, 1)], False, "only intraday timeframes"),
    (NIFTY, Interval.M5, [bar(at(9, 9, 15), 1, 1, 1)], False, "an index has no traded volume"),
    (TCS, Interval.M5, [bar(at(9, 9, 15), 1, 1, 1, volume=0)], False, "no traded volume"),
    (TCS, Interval.M5, [bar(at(9, 9, 15), 1, 1, 1, volume=5)], True, ""),
])
def test_vwap_is_only_for_traded_instruments_on_intraday_timeframes(instrument, timeframe, bars, ok, why):
    allowed, reason = vwap_status(instrument, timeframe, bars)

    assert allowed is ok and why in reason
