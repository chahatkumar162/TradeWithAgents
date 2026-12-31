"""Yahoo candle provider: ticker mapping, parsing, chunking and refusals. No network."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from tests import provider_conformance as conformance
from tradingagents.dataflows.vendors.yahoo import provider as yahoo
from tradingagents.dataflows.vendors.yahoo.provider import YahooProvider, yahoo_ticker
from tradingagents.market.calendar import IST
from tradingagents.market.models import Instrument, Interval
from tradingagents.market.provider import NotSupportedByProvider

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
TCS_NSE = Instrument("11536", "NSE_EQ", "EQUITY", "TATA CONSULTANCY SERV LT", "TCS", "Tata Consultancy Services",
                     1, None, None, None)
TCS_BSE = Instrument("532540", "BSE_EQ", "EQUITY", "TATA CONSULTANCY SERVICES", "TCS", "Tata Consultancy Services",
                     1, None, None, None)
NIFTY_FUT = Instrument("48704", "NSE_FNO", "FUTIDX", "NIFTY", "NIFTY", "NIFTY OCT FUT", 65, date(2026, 10, 27),
                       None, None)
NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)


def frame(stamps, closes=None):
    n = len(stamps)
    closes = closes or [100.5] * n
    index = pd.DatetimeIndex(stamps).tz_convert("Asia/Kolkata") if stamps else pd.DatetimeIndex([], tz="Asia/Kolkata")
    return pd.DataFrame(
        {"Open": [100.0] * n, "High": [101.0] * n, "Low": [99.0] * n, "Close": closes, "Volume": [5] * n},
        index=index,
    )


@pytest.fixture
def history(monkeypatch):
    calls, answers = [], []

    class FakeTicker:
        def __init__(self, ticker):
            self.ticker = ticker

        def history(self, **kwargs):
            calls.append((self.ticker, kwargs))
            return answers.pop(0) if answers else frame([])

    monkeypatch.setattr(yahoo.yf, "Ticker", FakeTicker)
    return calls, answers


@pytest.fixture
def provider():
    return YahooProvider(now=lambda: NOW)


@pytest.mark.unit
def test_meets_the_interface(provider):
    conformance.check_provider(provider)


@pytest.mark.unit
@pytest.mark.parametrize(("instrument", "ticker"), [(NIFTY, "^NSEI"), (TCS_NSE, "TCS.NS"), (TCS_BSE, "TCS.BO")])
def test_tickers(instrument, ticker):
    assert yahoo_ticker(instrument) == ticker


@pytest.mark.unit
def test_derivatives_and_unmapped_indices_are_not_supported():
    with pytest.raises(NotSupportedByProvider, match="only Indian indices"):
        yahoo_ticker(NIFTY_FUT)
    other = Instrument("51", "IDX_I", "INDEX", "SNSX50", "SNSX50", "BSE Sensex 50", 1, None, None, None)
    with pytest.raises(NotSupportedByProvider, match="No Yahoo ticker"):
        yahoo_ticker(other)


@pytest.mark.unit
def test_daily_candles_start_at_ist_midnight(history, provider):
    calls, answers = history
    answers.append(frame([datetime(2026, 10, 28, tzinfo=IST), datetime(2026, 10, 29, tzinfo=IST)]))
    start, end = datetime(2026, 10, 28, tzinfo=IST), datetime(2026, 10, 30, tzinfo=IST)
    candles = provider.candles(NIFTY, Interval.D1, start, end)
    (ticker, kwargs), = calls
    assert ticker == "^NSEI"
    assert (kwargs["interval"], kwargs["start"], kwargs["end"], kwargs["auto_adjust"]) == ("1d", "2026-10-28", "2026-10-31", False)
    assert [c.start for c in candles] == [datetime(2026, 10, 28, tzinfo=IST), datetime(2026, 10, 29, tzinfo=IST)]
    assert all(c.oi is None and c.source == "yfinance" and c.security_id == "13" for c in candles)
    conformance.check_candles(provider, candles, Interval.D1, start, end)


@pytest.mark.unit
def test_rows_with_missing_prices_are_skipped(history, provider):
    _, answers = history
    answers.append(frame([datetime(2026, 10, 28, tzinfo=IST), datetime(2026, 10, 29, tzinfo=IST)],
                         closes=[float("nan"), 100.5]))
    candles = provider.candles(NIFTY, Interval.D1, datetime(2026, 10, 28, tzinfo=IST), datetime(2026, 10, 30, tzinfo=IST))
    assert len(candles) == 1


@pytest.mark.unit
def test_one_minute_requests_are_split_into_weeks(history, provider):
    calls, answers = history
    start = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
    answers += [frame([start, start + timedelta(minutes=1)]), frame([])]
    candles = provider.candles(TCS_NSE, Interval.M1, start, start + timedelta(days=10))
    assert len(calls) == 2
    assert calls[0][1]["end"] - calls[0][1]["start"] == timedelta(days=7)
    assert [c.start for c in candles] == [start, start + timedelta(minutes=1)]


@pytest.mark.unit
def test_intraday_older_than_yahoo_keeps_is_refused(history, provider):
    with pytest.raises(NotSupportedByProvider, match="about 29 days"):
        provider.candles(NIFTY, Interval.M1, NOW - timedelta(days=40), NOW - timedelta(days=39))
    assert history[0] == []


@pytest.mark.unit
def test_unsupported_requests_are_refused(provider):
    with pytest.raises(NotSupportedByProvider):
        provider.candles(NIFTY, Interval.M25, NOW - timedelta(days=1), NOW)
    for call in (lambda: provider.instruments(date(2026, 10, 30)), lambda: provider.expiries(NIFTY),
                 lambda: provider.option_chain(NIFTY, date(2026, 10, 27))):
        with pytest.raises(NotSupportedByProvider):
            call()
