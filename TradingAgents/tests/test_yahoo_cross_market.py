"""Unit tests for the Yahoo daily-close fetch behind the cross-market series (Phase 27). No network: yfinance is faked."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pytest
from yfinance.exceptions import YFRateLimitError

from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors.yahoo import common, cross_market as yahoo_cross

pytestmark = pytest.mark.unit

NASDAQ = "nasdaq_composite"
FIRST = date(2026, 11, 12)
LAST = date(2026, 11, 13)


class _Frame:
    """The part of a yfinance history frame the fetch reads: ``empty`` and ``iterrows``."""

    def __init__(self, rows):
        self._rows = rows

    @property
    def empty(self):
        return not self._rows

    def iterrows(self):
        return iter(self._rows)


def _bars(*rows):
    """A frame of ``(datetime, close)`` rows, indexed the way yfinance indexes daily bars."""
    return _Frame([(stamp, {"Close": close}) for stamp, close in rows])


class _NotFound(Exception):
    """A failed request whose HTTP status is 404: Yahoo has no such symbol."""

    response = SimpleNamespace(status_code=404)


@pytest.fixture
def yahoo(monkeypatch):
    """A fake yfinance.Ticker that records each symbol and history() call, and answers with ``answer``."""
    fake = SimpleNamespace(tickers=[], requests=[], answer=None)

    class _Ticker:
        def __init__(self, symbol):
            fake.tickers.append(symbol)

        def history(self, **kwargs):
            fake.requests.append(kwargs)
            if isinstance(fake.answer, Exception):
                raise fake.answer
            return fake.answer

    monkeypatch.setattr(yahoo_cross.yf, "Ticker", _Ticker)
    monkeypatch.setattr(common.time, "sleep", lambda seconds: None)
    return fake


# Ticker mapping and refusals

@pytest.mark.parametrize(("key", "ticker"), [
    ("nasdaq_composite", "^IXIC"),
    ("crude_wti", "CL=F"),
    ("crude_brent", "BZ=F"),
    ("usd_inr", "INR=X"),
])
def test_each_series_is_fetched_under_its_yahoo_ticker(yahoo, key, ticker):
    yahoo.answer = _Frame([])
    yahoo_cross.fetch_daily_closes(key, FIRST, LAST)
    assert yahoo.tickers == [ticker]


def test_a_series_with_no_ticker_is_refused_before_any_request(yahoo):
    with pytest.raises(ValueError, match="no Yahoo ticker"):
        yahoo_cross.fetch_daily_closes("gift_nifty", FIRST, LAST)
    assert yahoo.tickers == []


def test_dates_out_of_order_are_refused(yahoo):
    after, before = date(2026, 11, 16), date(2026, 11, 13)
    with pytest.raises(ValueError, match="on or after"):
        yahoo_cross.fetch_daily_closes(NASDAQ, after, before)


# The request

def test_the_request_is_daily_bars_with_the_end_day_exclusive(yahoo):
    yahoo.answer = _Frame([])
    yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST)
    assert yahoo.requests == [{
        "start": "2026-11-12", "end": "2026-11-14", "interval": "1d", "auto_adjust": False, "actions": False,
    }]


# Answers

@pytest.mark.parametrize("answer", [None, _Frame([])], ids=["no-frame", "empty-frame"])
def test_an_empty_answer_gives_no_closes(yahoo, answer):
    yahoo.answer = answer
    assert yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST) == []


def test_closes_come_back_oldest_first_with_their_trade_dates(yahoo):
    yahoo.answer = _bars((datetime(2026, 11, 12), 25000.5), (datetime(2026, 11, 13), 25100.0))
    assert yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST) == [
        (date(2026, 11, 12), 25000.5), (date(2026, 11, 13), 25100.0)]


@pytest.mark.parametrize("close", [float("nan"), 0.0, -1.0], ids=["nan", "zero", "negative"])
def test_a_row_without_a_positive_close_is_skipped(yahoo, close):
    yahoo.answer = _bars((datetime(2026, 11, 12), close), (datetime(2026, 11, 13), 25100.0))
    assert yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST) == [(date(2026, 11, 13), 25100.0)]


def test_rows_outside_the_requested_days_are_dropped(yahoo):
    yahoo.answer = _bars(
        (datetime(2026, 11, 11), 24900.0),
        (datetime(2026, 11, 12), 25000.0),
        (datetime(2026, 11, 14), 25200.0),
    )
    assert yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST) == [(date(2026, 11, 12), 25000.0)]


# Failures

def test_a_transient_failure_is_a_vendor_outage_not_an_empty_answer(yahoo):
    yahoo.answer = ConnectionError("connection reset")
    with pytest.raises(VendorUnavailableError, match="request failed"):
        yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST)


def test_a_404_is_an_answer_that_the_symbol_does_not_exist(yahoo):
    yahoo.answer = _NotFound()
    assert yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST) == []


def test_a_rate_limit_that_outlasts_the_retries_is_a_vendor_outage(yahoo):
    yahoo.answer = YFRateLimitError()
    with pytest.raises(VendorUnavailableError, match="rate limited"):
        yahoo_cross.fetch_daily_closes(NASDAQ, FIRST, LAST)
    assert len(yahoo.requests) == 4  # the first try and three retries
