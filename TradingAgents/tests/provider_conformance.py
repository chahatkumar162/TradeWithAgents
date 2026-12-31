"""Checks every market data provider's output must pass, whichever vendor it wraps.

A new provider's tests call these on its (mocked) results; see
``test_dhan_market.py`` for the Dhan adapter.
"""

from __future__ import annotations

from datetime import UTC, datetime

from tradingagents.market.models import Candle, ChainSnapshot, Interval
from tradingagents.market.provider import MarketDataProvider


def check_provider(provider) -> None:
    assert isinstance(provider, MarketDataProvider)
    assert isinstance(provider.name, str)
    assert provider.name


def check_candles(provider, candles: list[Candle], interval: Interval,
                  start: datetime, end: datetime) -> None:
    starts = [c.start for c in candles]
    assert starts == sorted(starts), "candles must be oldest first"
    assert len(set(starts)) == len(starts), "one candle per start time"
    for c in candles:
        assert c.start.utcoffset() is not None
        assert c.start.tzinfo is not None
        assert start <= c.start < end, f"{c.start} is outside [{start}, {end})"
        assert c.interval == interval
        assert c.source == provider.name
        assert isinstance(c.open, float)
        assert isinstance(c.volume, int)
        assert c.volume >= 0
        assert c.oi is None or c.oi >= 0


def check_chain(provider, chain: ChainSnapshot) -> None:
    assert chain.source == provider.name
    assert chain.captured_at.utcoffset() is not None
    assert chain.captured_at <= datetime.now(UTC)
    keys = [(q.strike, q.option_type) for q in chain.quotes]
    assert keys == sorted(keys), "quotes are ordered by strike, then CE before PE"
    assert len(set(keys)) == len(keys), "one quote per strike and side"
    assert {q.option_type for q in chain.quotes} <= {"CE", "PE"}
