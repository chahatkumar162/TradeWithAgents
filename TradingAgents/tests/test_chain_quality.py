"""Spreads, quality flags and the strike window on hand-built quotes. No database."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tradingagents.market import chain_quality as cq
from tradingagents.market.models import OptionQuote

pytestmark = pytest.mark.unit

# The Nifty 25650 CE sample from the Dhan option-chain recording.
HEALTHY = OptionQuote(
    strike=25650.0, option_type="CE", security_id="42528", ltp=134.0, average_price=146.99,
    bid=133.55, bid_quantity=1625, ask=134.0, ask_quantity=1365, volume=117567970, previous_volume=31931705,
    oi=3786445, previous_oi=402220, previous_close=244.85, iv=9.789, delta=0.53871, gamma=0.00132,
    theta=-15.1539, vega=12.18593)
PUT = replace(HEALTHY, option_type="PE", delta=-0.46732)
STRIKES = [24900.0, 24950.0, 25000.0, 25050.0, 25100.0]


def test_spread_and_spread_percent_are_plain_arithmetic():
    assert cq.spread(HEALTHY) == pytest.approx(0.45)
    assert cq.spread_pct(HEALTHY) == pytest.approx(0.45 / 133.775 * 100)


def test_a_spread_needs_both_sides_and_a_positive_mid():
    one_sided = replace(HEALTHY, bid=None)
    assert cq.spread(one_sided) is None
    assert cq.spread_pct(one_sided) is None
    zero_mid = replace(HEALTHY, bid=0.0, ask=0.0)
    assert cq.spread(zero_mid) == 0.0
    assert cq.spread_pct(zero_mid) is None
    crossed = replace(HEALTHY, bid=134.5, ask=134.0)
    assert cq.spread(crossed) == pytest.approx(-0.5)
    assert cq.spread_pct(crossed) == pytest.approx(-0.5 / 134.25 * 100)


def test_a_healthy_quote_on_either_side_has_no_flags():
    assert cq.quote_flags(HEALTHY) == ()
    assert cq.quote_flags(PUT) == ()


@pytest.mark.parametrize("changes, flag", [
    ({"bid": None, "ask": None}, cq.NO_QUOTE),
    ({"ask": None}, cq.ONE_SIDED),
    ({"bid": 134.5}, cq.CROSSED),
    ({"ltp": -1.0}, cq.NEGATIVE),
    ({"oi": -5}, cq.NEGATIVE),
    ({"iv": None}, cq.NO_IV),
    ({"iv": 0.0}, cq.IV_IMPLAUSIBLE),
    ({"iv": 900.0}, cq.IV_IMPLAUSIBLE),
    ({"gamma": None}, cq.GREEKS_PARTIAL),
    ({"delta": -0.1}, cq.DELTA_RANGE),
    ({"gamma": -0.001}, cq.GREEK_SIGN),
    ({"vega": -2.0}, cq.GREEK_SIGN),
])
def test_each_flag_fires_on_its_own_case(changes, flag):
    assert cq.quote_flags(replace(HEALTHY, **changes)) == (flag,)


def test_the_delta_range_depends_on_the_side():
    assert cq.quote_flags(replace(HEALTHY, delta=1.0)) == ()
    assert cq.quote_flags(replace(PUT, delta=0.0)) == ()
    assert cq.quote_flags(replace(PUT, delta=0.2)) == (cq.DELTA_RANGE,)
    assert cq.quote_flags(replace(HEALTHY, delta=1.2)) == (cq.DELTA_RANGE,)


def test_a_quote_with_no_greeks_is_not_partial_and_no_missing_iv_is_filled():
    bare = replace(HEALTHY, delta=None, gamma=None, theta=None, vega=None)
    assert cq.quote_flags(bare) == ()
    assert cq.quote_flags(replace(HEALTHY, iv=None)) == (cq.NO_IV,)


def test_the_window_is_centred_on_the_strike_nearest_the_spot():
    assert cq.strike_window(STRIKES, 25030.0, 1) == [25000.0, 25050.0, 25100.0]
    assert cq.strike_window(STRIKES, 24000.0, 1) == [24900.0, 24950.0]
    assert cq.strike_window(STRIKES, 26000.0, 0) == [25100.0]


def test_without_a_spot_the_middle_is_the_centre_and_a_repeated_strike_counts_once():
    assert cq.strike_window(STRIKES + STRIKES, None, 1) == [24950.0, 25000.0, 25050.0]
    assert cq.strike_window([], 25000.0, 3) == []
