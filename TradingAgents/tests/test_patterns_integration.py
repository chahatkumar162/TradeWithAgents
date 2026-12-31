"""Stored detectors and pattern events on a real Postgres (``-m integration``)."""

from __future__ import annotations

import dataclasses
from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta

import psycopg
import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis.pattern_snapshot import pattern_snapshot
from tradingagents.analysis.patterns import library
from tradingagents.analysis.patterns.breakout_retest import detect
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import BREAKOUT_RETEST_V1, CANDLESTICKS_V1
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Instrument, Interval
from tradingagents.market.series import bar_end, load_bars
from tradingagents.store import patterns as stored
from tradingagents.store.candles import upsert_candles

pytestmark = pytest.mark.integration

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
CAL = MarketCalendar()
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
SPEC = dataclasses.replace(BREAKOUT_RETEST_V1, version="test-w3",
                           params={**BREAKOUT_RETEST_V1.params, "level_window": 3})


def daily(first, last, drop_at=None):
    """A weekday candle series that swings, with breakouts above its earlier highs."""
    out, day, n = [], first, 0
    while day <= last:
        if day.weekday() < 5:
            close = 100.0 + (n % 17) - (n % 5) * 0.5 + n * 0.3
            if drop_at is not None and day >= drop_at:
                close -= 60
            out.append(Candle("IDX_I", "13", Interval.D1, datetime.combine(day, time(), IST),
                              close - 0.5, close + 1.0, close - 1.0, close, 0, None, "yfinance"))
            n += 1
        day += timedelta(days=1)
    return out


def count(conn, table="pattern_event", where=""):
    return conn.execute(f"SELECT count(*) FROM analysis.{table} {where}").fetchone()[0]


def test_registering_a_detector_is_recorded_once_and_refuses_changed_parameters(migrated):
    assert stored.register_detector(migrated, BREAKOUT_RETEST_V1) is True
    assert stored.register_detector(migrated, BREAKOUT_RETEST_V1) is False
    changed = dataclasses.replace(BREAKOUT_RETEST_V1, params={**BREAKOUT_RETEST_V1.params, "break_atr": 0.5})

    with pytest.raises(stored.DetectorChangedError, match="needs a new version"):
        stored.register_detector(migrated, changed)

    params = migrated.execute("SELECT params FROM analysis.detector_version").fetchone()[0]
    assert params == dict(BREAKOUT_RETEST_V1.params) and count(migrated, "detector_version") == 1
    newer = dataclasses.replace(changed, version="v2")
    assert stored.register_detector(migrated, newer) is True


def test_events_are_stored_with_their_evidence_and_recomputing_changes_nothing(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))

    first = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, specs=(SPEC,))
    again = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, specs=(SPEC,))

    assert first.events > 5 and first.inserted == first.events and (first.updated, first.removed) == (0, 0)
    assert (again.inserted, again.updated, again.removed, again.unchanged) == (0, 0, 0, first.events)
    found, _ = load_bars(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)
    expected = detect([b.candle for b in found], lambda c: bar_end(c, Interval.D1, CAL), SPEC)
    got = stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1)
    assert got == expected and {e.pattern for e in got} == {"breakout", "retest"}


def test_known_by_leaves_out_what_was_not_yet_knowable_or_had_already_failed(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))
    pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, specs=(SPEC,))
    everything = stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1)
    cut = everything[len(everything) // 2].confirmed_at

    known = stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1, known_by=cut)
    holding = stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1, active_only=True, known_by=cut)

    assert known == [e for e in everything if e.confirmed_at <= cut]
    assert holding == [e for e in known if e.invalidated_at is None or e.invalidated_at > cut]
    assert [e.pattern for e in stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1,
                                                  pattern="retest")] == [e.pattern for e in everything
                                                                         if e.pattern == "retest"]


def test_a_later_fall_marks_events_failed_in_place_and_a_vanished_event_is_removed(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 9, 30)))
    before = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, specs=(SPEC,))
    ghost = PatternEvent("breakout", "bullish", SPEC.name, SPEC.version, datetime(2026, 2, 7, tzinfo=IST),
                         datetime(2026, 2, 12, tzinfo=IST), 999.0, 999.0, "a close back through the level", {})
    stored.sync_events(migrated, "yfinance", "IDX_I", "13", Interval.D1, SPEC,
                       stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1) + [ghost])
    assert count(migrated, where="WHERE price = 999") == 1

    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30), drop_at=date(2026, 10, 1)))
    after = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW, specs=(SPEC,))

    assert after.removed == 1 and count(migrated, where="WHERE price = 999") == 0
    assert after.events > before.events or after.updated > 0


def test_events_must_name_a_registered_detector(migrated):
    rogue = PatternEvent("breakout", "bullish", "unregistered", "v1", datetime(2026, 2, 7, tzinfo=IST),
                         datetime(2026, 2, 12, tzinfo=IST), 1.0, 1.0, "rule", {})

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        migrated.execute(
            "INSERT INTO analysis.pattern_event (source, exchange_segment, security_id, timeframe, detector,"
            " detector_version, pattern, direction, anchor_ts, confirmed_at, price, invalidation_price,"
            " invalidation_rule, evidence) VALUES ('s', 'IDX_I', '13', '1d', %s, %s, %s, %s, %s, %s, 1, 1, 'r', '{}')",
            (rogue.detector, rogue.detector_version, rogue.pattern, rogue.direction, rogue.anchor_start,
             rogue.confirmed_at))


def test_nothing_is_stored_without_candles_or_for_max(migrated):
    none = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)
    single = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.MAX, calendar=CAL, now=NOW)

    assert none.skipped == "no stored 1d candles from yfinance" and "single bar" in single.skipped
    assert count(migrated) == 0


def test_the_commands_compute_show_and_list_the_detectors(migrated, monkeypatch):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))
    migrated.execute(
        "INSERT INTO ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,"
        " display_name, lot_size, valid_from) VALUES ('dhan', 'IDX_I', '13', 'INDEX', 'NIFTY', 'NIFTY',"
        " 'Nifty 50', 1, '2026-11-01')")
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    run = CliRunner().invoke

    listed = run(m.app, ["patterns-registry"])
    text = " ".join(listed.output.split())
    assert listed.exit_code == 0 and "breakout_retest v1 (parameters" in text and "level_window = 8" in text
    assert all(f"{n} v1 (parameters" in text for n in library.RUNNERS)

    computed = run(m.app, ["patterns-compute", "NIFTY", "--provider", "yfinance", "--timeframes", "1d,5m"])
    out = " ".join(computed.output.split())
    assert computed.exit_code == 0, computed.output
    assert "1d (from 1d):" in out and "events" in out and "5m: skipped: no stored 1m candles" in out

    shown = run(m.app, ["patterns-show", "NIFTY", "--provider", "yfinance", "--limit", "5"])
    shown_text = " ".join(shown.output.split())
    assert shown.exit_code == 0, shown.output
    assert "Nifty 50 1d pattern events (yfinance)" in shown_text and "Known from" in shown_text
    assert "events stored" in shown_text

    nothing = run(m.app, ["patterns-show", "NIFTY", "--provider", "dhan"])
    assert nothing.exit_code == 1 and "run `patterns-compute` first" in " ".join(nothing.output.split())

    only = run(m.app, ["patterns-show", "NIFTY", "--provider", "yfinance", "--detector", "breakout_retest"])
    assert only.exit_code == 0, only.output
    unknown = run(m.app, ["patterns-show", "NIFTY", "--provider", "yfinance", "--pattern", "cup_and_handle"])
    assert unknown.exit_code == 1 and "run `patterns-compute` first" in " ".join(unknown.output.split())


def test_every_detector_is_registered_and_stored_under_its_own_version(migrated):
    upsert_candles(migrated, daily(date(2026, 1, 1), date(2026, 10, 30)))

    first = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)
    again = pattern_snapshot(migrated, "yfinance", NIFTY, Interval.D1, calendar=CAL, now=NOW)

    assert set(first.by_detector) == set(library.RUNNERS)
    assert count(migrated, "detector_version") == len(library.RUNNERS)
    stored_by = dict(migrated.execute("SELECT detector, count(*) FROM analysis.pattern_event GROUP BY detector").fetchall())
    assert stored_by == {n: e for n, (e, _) in first.by_detector.items() if e} and len(stored_by) >= 3
    assert count(migrated) == first.events == sum(stored_by.values())
    assert (again.inserted, again.updated, again.removed, again.unchanged) == (0, 0, 0, first.events)


def test_an_event_without_a_direction_is_stored_and_read_back(migrated):
    doji = PatternEvent("doji", "neutral", CANDLESTICKS_V1.name, CANDLESTICKS_V1.version,
                        datetime(2026, 3, 2, tzinfo=IST), datetime(2026, 3, 3, tzinfo=IST), 100.0, 99.0,
                        "none: an indecision pattern has no failure level", {"summary": ""})

    stored.sync_events(migrated, "yfinance", "IDX_I", "13", Interval.D1, CANDLESTICKS_V1, [doji])

    assert stored.read_events(migrated, "yfinance", "IDX_I", "13", Interval.D1, detector="candlesticks") == [doji]
    with pytest.raises(psycopg.errors.CheckViolation):
        migrated.execute("UPDATE analysis.pattern_event SET direction = 'sideways'")
