"""Stored swing levels on a real Postgres (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta

import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis.level_snapshot import level_snapshot
from tradingagents.analysis.levels import find_swings
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Instrument, Interval
from tradingagents.market.series import bar_end, load_bars
from tradingagents.store import levels as stored
from tradingagents.store.candles import upsert_candles

pytestmark = pytest.mark.integration

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
CAL = MarketCalendar()
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)


def daily(first, last, drop_at=None):
    """A weekday candle series that swings up and down; ``drop_at`` pulls the last bars far below everything."""
    out, day, n = [], first, 0
    while day <= last:
        if day.weekday() < 5:
            close = 100.0 + (n % 17) - (n % 5) * 0.5 + n * 0.1
            if drop_at is not None and day >= drop_at:
                close -= 80
            out.append(Candle("IDX_I", "13", Interval.D1, datetime.combine(day, time(), IST),
                              close - 0.5, close + 1.0, close - 1.0, close, 0, None, "yfinance"))
            n += 1
        day += timedelta(days=1)
    return out


def count(conn, where=""):
    return conn.execute(f"SELECT count(*) FROM analysis.swing_level {where}").fetchone()[0]


def test_levels_are_stored_per_window_and_recomputing_changes_nothing(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))

    first = level_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, windows=(3, 8))
    again = level_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, windows=(3, 8))

    assert [w.window for w in first.windows] == [3, 8] and first.windows[0].levels >= first.windows[1].levels > 0
    assert all((w.updated, w.removed) == (0, 0) and w.inserted == w.levels for w in first.windows)
    assert all((w.inserted, w.updated, w.removed) == (0, 0, 0) and w.unchanged == w.levels for w in again.windows)
    assert count(migrated) == sum(w.levels for w in first.windows)


def test_stored_levels_read_back_exactly_as_found(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))
    level_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, windows=(3,))
    found, _ = load_bars(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)

    expected = find_swings([b.candle for b in found], 3, lambda c: bar_end(c, Interval.D1, CAL))
    got = stored.read_levels(migrated, "yfinance", "IDX_I", "13", Interval.D1, 3)

    assert got == expected and len(got) > 10
    assert all(lv.confirmed_at > lv.pivot_start for lv in got)


def test_a_later_break_fills_in_broken_at_and_a_vanished_swing_is_removed(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 9, 30)))
    before = level_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, windows=(3,))
    migrated.execute(
        "INSERT INTO analysis.swing_level (source, exchange_segment, security_id, timeframe, swing_window, kind,"
        " pivot_ts, price, confirmed_at, rule_version) VALUES ('yfinance', 'IDX_I', '13', '1d', 3, 'high',"
        " '2026-02-07T00:00:00+05:30', 999, '2026-02-11T00:00:00+05:30', 'v1')")  # a Saturday: no candle gives it

    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30), drop_at=date(2026, 10, 1)))
    after = level_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, windows=(3,))

    assert after.windows[0].removed == 1 and after.windows[0].updated > 0 and after.windows[0].inserted > 0
    assert count(migrated, "WHERE price = 999") == 0
    assert count(migrated, "WHERE broken_at IS NOT NULL") > before.windows[0].levels - before.windows[0].active


def test_nothing_is_stored_without_candles_or_for_max(migrated):
    none = level_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)
    single = level_snapshot(migrated, "yfinance", NIFTY, Interval.MAX, calendar=CAL, now=NOW)

    assert none.skipped == "no stored 1d candles from yfinance" and "single bar" in single.skipped
    assert count(migrated) == 0


def test_the_commands_compute_and_show_the_levels_around_the_last_close(migrated, monkeypatch):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))
    migrated.execute(
        "INSERT INTO ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,"
        " display_name, lot_size, valid_from) VALUES ('dhan', 'IDX_I', '13', 'INDEX', 'NIFTY', 'NIFTY',"
        " 'Nifty 50', 1, '2026-11-01')")
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    run = CliRunner().invoke

    computed = run(m.app, ["levels-compute", "NIFTY", "--provider", "yfinance", "--timeframes", "1d,5m",
                           "--windows", "3,8"])
    out = " ".join(computed.output.split())
    assert computed.exit_code == 0, computed.output
    assert "1d (from 1d):" in out and "window 3:" in out and "window 8:" in out
    assert "5m: skipped: no stored 1m candles from yfinance" in out

    shown = run(m.app, ["levels-show", "NIFTY", "--provider", "yfinance", "--limit", "6"])
    text = " ".join(shown.output.split())
    assert shown.exit_code == 0, shown.output
    assert "Nifty 50 1d swing levels, window 3 (yfinance)" in text and "Last close" in text
    assert "Nearest support:" in text and "Nearest resistance:" in text and "Known from" in text

    missing = run(m.app, ["levels-show", "NIFTY", "--provider", "dhan"])
    assert missing.exit_code == 1 and "run `levels-compute` first" in " ".join(missing.output.split())

    bad = run(m.app, ["levels-compute", "NIFTY", "--provider", "yfinance", "--windows", "0"])
    assert bad.exit_code == 1 and "windows are whole numbers" in " ".join(bad.output.split())
