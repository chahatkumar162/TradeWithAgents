"""Stored technical snapshots on a real Postgres (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta

import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis.snapshot import snapshot
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Instrument, Interval
from tradingagents.market.series import load_bars
from tradingagents.store import indicators as stored
from tradingagents.store.candles import upsert_candles

pytestmark = pytest.mark.integration

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
TCS = Instrument("11536", "NSE_EQ", "EQUITY", "TCS", "TCS", "TCS", 1, None, None, None)
CAL = MarketCalendar()
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)  # after the 9 Nov session


def daily(inst, first, last, source="yfinance"):
    """One candle per weekday from ``first`` to ``last``, wandering up and down."""
    out, day, n = [], first, 0
    while day <= last:
        if day.weekday() < 5:
            close = 100.0 + (n % 17) - (n % 5) * 0.5 + n * 0.1
            out.append(Candle(inst.exchange_segment, inst.security_id, Interval.D1, datetime.combine(day, time(), IST),
                              close - 0.5, close + 1.0, close - 1.0, close, 1000 + n, None, source))
            n += 1
        day += timedelta(days=1)
    return out


def minutes(inst, day, price=100.0, volume=10):
    start = datetime.combine(day, time(9, 15), IST)
    return [Candle(inst.exchange_segment, inst.security_id, Interval.M1, start + timedelta(minutes=i), price, price,
                   price, price, volume, None, "yfinance") for i in range(375)]


def count(conn, where=""):
    return conn.execute(f"SELECT count(*) FROM analysis.indicator {where}").fetchone()[0]


def test_daily_indicators_are_stored_once_and_recomputing_changes_nothing(migrated):
    upsert_candles(migrated, daily(NIFTY, date(2026, 1, 1), date(2026, 10, 30)))

    first = snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)
    again = snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)

    assert first.skipped == "" and first.bars > 200 and first.inserted > 0 and first.updated == 0
    assert (again.inserted, again.updated, again.unchanged) == (0, 0, first.inserted)
    assert count(migrated, "WHERE name = 'ema_200'") == first.bars - 199
    assert count(migrated, "WHERE name = 'vwap'") == 0  # an index has no traded volume
    assert first.vwap_note == ""  # and a daily timeframe has no VWAP to explain


def test_the_latest_bars_read_back_with_what_each_value_rests_on(migrated):
    upsert_candles(migrated, daily(NIFTY, date(2026, 1, 1), date(2026, 10, 30)))
    result = snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)

    table = stored.read_table(migrated, "yfinance", "IDX_I", "13", Interval.D1, 3)

    assert len(table) == 3 and table[0][0] < table[-1][0]
    last = table[-1][1]
    assert set(last) == {"ema_20", "ema_50", "ema_200", "rsi_14", "atr_14"}
    assert last["ema_200"][1] == result.bars and 0 <= last["rsi_14"][0] <= 100 and last["atr_14"][0] > 0


def test_a_series_that_grows_backwards_updates_the_values_in_place(migrated):
    upsert_candles(migrated, daily(NIFTY, date(2026, 3, 2), date(2026, 10, 30)))
    first = snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)

    upsert_candles(migrated, [c for c in daily(NIFTY, date(2026, 1, 1), date(2026, 3, 1))])
    second = snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)

    assert second.bars > first.bars and second.inserted > 0 and second.updated > 0  # the seeds moved


def test_an_intraday_timeframe_is_built_from_minutes_and_vwap_is_for_traded_instruments_only(migrated):
    upsert_candles(migrated, minutes(TCS, date(2026, 11, 9)) + minutes(NIFTY, date(2026, 11, 9)))

    stock = snapshot(migrated, "yfinance", TCS, Interval.M5, calendar=CAL, now=NOW)
    index = snapshot(migrated, "yfinance", NIFTY, Interval.M5, calendar=CAL, now=NOW)

    assert (stock.base, stock.bars, stock.vwap_note) == (Interval.M1, 75, "")
    assert index.vwap_note == "an index has no traded volume"
    vwap = stored.read_series(migrated, "yfinance", "NSE_EQ", "11536", Interval.M5,
                              "vwap", datetime(2026, 11, 9, tzinfo=IST), datetime(2026, 11, 10, tzinfo=IST))
    assert len(vwap) == 75 and {v for _, v in vwap} == {100.0}  # a flat 100 all day
    assert stored.read_series(migrated, "yfinance", "IDX_I", "13", Interval.M5, "vwap",
                              datetime(2026, 11, 9, tzinfo=IST), datetime(2026, 11, 10, tzinfo=IST)) == []
    flat = {name: v for name, v in stored.read_table(migrated, "yfinance", "NSE_EQ", "11536", Interval.M5, 1)[0][1].items()}
    assert (flat["rsi_14"][0], flat["atr_14"][0], flat["ema_50"][0]) == (50.0, 0.0, 100.0)  # nothing moved


def test_a_bar_that_has_not_finished_is_never_stored(migrated):
    upsert_candles(migrated, minutes(TCS, date(2026, 11, 9)))
    midday = datetime(2026, 11, 9, 4, 33, tzinfo=UTC)  # 10:03 India time: the 10:00 five-minute bar is still forming

    bars, _ = load_bars(migrated, "yfinance", TCS, Interval.M5, calendar=CAL, now=midday)

    assert bars[-1].candle.start == datetime(2026, 11, 9, 9, 55, tzinfo=IST) and all(b.complete for b in bars)


def test_nothing_is_computed_without_candles_or_for_max(migrated):
    none = snapshot(migrated, "yfinance", TCS, Interval.D1, calendar=CAL, now=NOW)
    no_minutes = snapshot(migrated, "yfinance", TCS, Interval.M5, calendar=CAL, now=NOW)
    single = snapshot(migrated, "yfinance", TCS, Interval.MAX, calendar=CAL, now=NOW)

    assert none.skipped == "no stored 1d candles from yfinance"
    assert no_minutes.skipped == "no stored 1m candles from yfinance"
    assert "single bar" in single.skipped and count(migrated) == 0


def test_the_commands_compute_and_show_a_stored_snapshot(migrated, monkeypatch):
    upsert_candles(migrated, daily(NIFTY, date(2026, 1, 1), date(2026, 10, 30)))
    migrated.execute(
        "INSERT INTO ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,"
        " display_name, lot_size, valid_from) VALUES ('dhan', 'IDX_I', '13', 'INDEX', 'NIFTY', 'NIFTY',"
        " 'Nifty 50', 1, '2026-11-01')")
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    run = CliRunner().invoke

    computed = run(m.app, ["indicators-compute", "NIFTY", "--provider", "yfinance", "--timeframes", "1d,5m"])
    out = " ".join(computed.output.split())
    assert computed.exit_code == 0, computed.output
    assert "Instrument: Nifty 50 (IDX_I 13)" in out and "1d (from 1d):" in out
    assert "5m: skipped: no stored 1m candles from yfinance" in out

    shown = run(m.app, ["indicators-show", "NIFTY", "--provider", "yfinance", "--limit", "3"])
    assert shown.exit_code == 0, shown.output
    assert "Nifty 50 1d indicators (yfinance)" in " ".join(shown.output.split())

    nothing = run(m.app, ["indicators-show", "NIFTY", "--provider", "dhan"])
    assert nothing.exit_code == 1 and "run `indicators-compute` first" in " ".join(nothing.output.split())

    unknown = run(m.app, ["indicators-compute", "NIFTY", "--provider", "yfinance", "--timeframes", "2d"])
    assert unknown.exit_code == 1 and "Timeframes are" in unknown.output
