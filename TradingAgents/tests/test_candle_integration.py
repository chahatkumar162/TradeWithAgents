"""Candle storage and backfill against a real Postgres (``-m integration``)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.market.backfill import backfill
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Instrument, Interval
from tradingagents.store import candles as store
from tradingagents.store.instruments import find_underlying, load_instruments, nearest_future

pytestmark = pytest.mark.integration

FUT = Instrument("48704", "NSE_FNO", "FUTIDX", "NIFTY", "NIFTY", "NIFTY NOV FUT", 65, date(2026, 11, 24), None, None)
DAY_OPEN = datetime(2026, 10, 30, 9, 15, tzinfo=IST)
AFTER_CLOSE = datetime(2026, 10, 30, 16, 0, tzinfo=IST)


def bar(start, close=100.5, source="fake"):
    return Candle("NSE_FNO", "48704", Interval.M1, start, 100.0, 101.0, 99.0, close, 10, 500, source)


class FakeProvider:
    name = "fake"

    def __init__(self, candles):
        self.data, self.calls = candles, []

    def candles(self, instrument, interval, start, end):
        self.calls.append((start, end))
        return [c for c in self.data if start <= c.start < end]


def full_day():
    return [bar(DAY_OPEN + timedelta(minutes=i)) for i in range(375)]


def test_upsert_counts_new_changed_and_unchanged(migrated):
    bars = full_day()[:3]
    assert store.upsert_candles(migrated, bars) == (3, 0, 0)
    assert store.upsert_candles(migrated, bars) == (0, 0, 3)
    changed = [bars[0], bars[1], bar(bars[2].start, close=100.9)]
    assert store.upsert_candles(migrated, changed) == (0, 1, 2)
    stored = store.read_candles(migrated, "fake", "NSE_FNO", "48704", Interval.M1, DAY_OPEN, AFTER_CLOSE)
    assert stored == changed


def test_cross_provider_bars_have_one_owner_and_priority_wins(migrated):
    yahoo = bar(DAY_OPEN, close=100.5, source="yfinance")
    upstox = bar(DAY_OPEN, close=100.7, source="upstox")

    assert store.upsert_candles(migrated, [yahoo]) == (1, 0, 0)
    assert store.upsert_candles(migrated, [upstox]) == (0, 1, 0)
    assert store.upsert_candles(migrated, [bar(DAY_OPEN, close=100.8, source="dhan")]) == (0, 0, 1)

    stored = store.read_candles(migrated, "dhan", "NSE_FNO", "48704", Interval.M1,
                                DAY_OPEN, AFTER_CLOSE)
    assert len(stored) == 1
    assert stored[0].source == "upstox"
    assert stored[0].close == 100.7
    assert migrated.execute("SELECT count(*) FROM market.candle").fetchone()[0] == 1


def test_backfill_resumes_after_the_latest_stored_candle(migrated):
    provider = FakeProvider(full_day())
    cal = MarketCalendar()
    noon = datetime(2026, 10, 30, 12, 0, tzinfo=IST)
    first = backfill(migrated, provider, FUT, Interval.M1, DAY_OPEN, noon, calendar=cal, now=AFTER_CLOSE)
    assert (first.inserted, first.missing, first.resumed) == (165, 0, False)

    again = backfill(migrated, provider, FUT, Interval.M1, DAY_OPEN, noon, calendar=cal, now=AFTER_CLOSE)
    assert (again.resumed, again.chunks, again.fetched) == (True, 0, 0)

    rest = backfill(migrated, provider, FUT, Interval.M1, DAY_OPEN, AFTER_CLOSE, calendar=cal, now=AFTER_CLOSE)
    assert rest.start == noon
    assert (rest.inserted, rest.missing) == (210, 0)
    assert migrated.execute("SELECT count(*) FROM market.candle").fetchone()[0] == 375
    assert migrated.execute("SELECT count(*) FROM ops.candle_fetch").fetchone()[0] == 2

    full = backfill(migrated, provider, FUT, Interval.M1, DAY_OPEN, AFTER_CLOSE, calendar=cal, now=AFTER_CLOSE,
                    full=True)
    assert (full.inserted, full.unchanged) == (0, 375)


def test_rejected_candles_are_logged_not_stored(migrated):
    bad = bar(datetime(2026, 10, 30, 15, 30, tzinfo=IST))
    provider = FakeProvider([*full_day(), bad])
    summary = backfill(migrated, provider, FUT, Interval.M1, DAY_OPEN, AFTER_CLOSE, calendar=MarketCalendar(),
                       now=AFTER_CLOSE)
    assert (summary.inserted, summary.rejected) == (375, 1)
    assert summary.issue_counts == {"outside_session": 1}
    issues = migrated.execute("SELECT rejected, issues FROM ops.candle_fetch").fetchone()
    assert issues[0] == 1
    assert issues[1][0]["kind"] == "outside_session"


def test_the_future_never_gets_fetched(migrated):
    provider = FakeProvider(full_day())
    backfill(migrated, provider, FUT, Interval.M1, DAY_OPEN, AFTER_CLOSE + timedelta(days=5),
             calendar=MarketCalendar(), now=AFTER_CLOSE)
    assert max(end for _, end in provider.calls) == AFTER_CLOSE


def test_instrument_lookups(migrated):
    nifty = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
    tcs_nse = Instrument("11536", "NSE_EQ", "EQUITY", "TATA CONSULTANCY SERV LT", "TCS", "TCS", 1, None, None, None)
    tcs_bse = Instrument("532540", "BSE_EQ", "EQUITY", "TATA CONSULTANCY SERVICES", "TCS", "TCS", 1, None, None, None)
    oct_fut = Instrument("1", "NSE_FNO", "FUTIDX", "NIFTY", "NIFTY", "NIFTY OCT FUT", 65, date(2026, 10, 27), None, None)
    load_instruments(migrated, [nifty, tcs_bse, tcs_nse, oct_fut, FUT], date(2026, 10, 26))
    assert find_underlying(migrated, "nifty") == [nifty]
    assert [i.exchange_segment for i in find_underlying(migrated, "TCS")] == ["NSE_EQ", "BSE_EQ"]
    assert find_underlying(migrated, "TCS", "BSE_EQ") == [tcs_bse]
    assert nearest_future(migrated, "NIFTY", date(2026, 10, 26)) == oct_fut
    assert nearest_future(migrated, "NIFTY", date(2026, 10, 28)) == FUT
    assert nearest_future(migrated, "NIFTY", date(2026, 12, 1)) is None
