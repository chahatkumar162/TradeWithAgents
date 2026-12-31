"""Recorded feed data against a real Postgres (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.dataflows.errors import NoMarketDataError
from tradingagents.market.calendar import IST
from tradingagents.market.chains import record_chain
from tradingagents.market.models import ChainSnapshot, FeedNotice, Instrument, OpenInterest, OptionQuote, PrevClose, Tick
from tradingagents.market.recorder import Recorder
from tradingagents.market.replay import ReplayFeed
from tradingagents.store import chains, ticks
from tradingagents.store.recorder_sink import PostgresSink

pytestmark = pytest.mark.integration

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
# 10:30 India time on Monday 9 Nov 2026
NOON = datetime(2026, 11, 9, 5, 0, tzinfo=UTC)


def tick(seconds=0.0, ltp=22936.55, **fields):
    received = NOON + timedelta(seconds=seconds)
    return Tick("IDX_I", "13", received - timedelta(seconds=0.4), received, ltp, "dhan", **fields)


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_partitions_are_created_per_india_day_and_only_once(migrated):
    days = [date(2026, 11, 9), date(2026, 11, 10)]

    assert ticks.ensure_partitions(migrated, days) == [
        "tick_20261109", "oi_update_20261109", "tick_20261110", "oi_update_20261110"]
    assert ticks.ensure_partitions(migrated, days) == []
    assert [(t, d) for t, _, d in ticks.partitions(migrated)] == [
        ("oi_update", days[0]), ("tick", days[0]), ("oi_update", days[1]), ("tick", days[1])]


def test_a_record_lands_in_the_partition_of_its_india_day(migrated):
    before_midnight = datetime(2026, 11, 9, 23, 59, 30, tzinfo=IST)
    after_midnight = datetime(2026, 11, 10, 0, 0, 30, tzinfo=IST)
    batch = [Tick("IDX_I", "13", t - timedelta(seconds=1), t, 22900.0, "dhan") for t in (before_midnight, after_midnight)]

    ticks.write_batch(migrated, ticks=batch)

    assert count(migrated, "market.tick_20261109") == 1
    assert count(migrated, "market.tick_20261110") == 1


def test_every_kind_of_record_reads_back_as_it_was_written(migrated):
    written_ticks = [
        tick(1, 22936.55),
        tick(2, 4012.55, last_quantity=25, volume=123456, oi=55000, bid=4012.5, bid_quantity=100, ask=4012.6,
             ask_quantity=200),
    ]
    oi = [OpenInterest("NSE_FNO", "4001", NOON, 61000, "dhan")]
    prev = [PrevClose("IDX_I", "13", NOON, 22800.25, 0, "dhan")]
    notices = [FeedNotice("gap", NOON + timedelta(seconds=3), "no data for 4 s", "dhan", since=NOON)]

    ticks.write_batch(migrated, ticks=written_ticks, oi_updates=oi, prev_closes=prev, notices=notices)
    start, end = NOON - timedelta(hours=1), NOON + timedelta(hours=1)

    assert ticks.read_ticks(migrated, [("IDX_I", "13")], start, end) == written_ticks
    assert ticks.read_oi(migrated, [("NSE_FNO", "4001")], start, end) == oi
    assert ticks.read_prev_closes(migrated, [("IDX_I", "13")], start, end) == prev
    assert ticks.read_notices(migrated, start, end) == notices
    assert ticks.read_ticks(migrated, [("IDX_I", "99")], start, end) == []


def test_a_bad_record_leaves_the_whole_batch_unwritten(migrated):
    good, bad = tick(1), tick(2, ltp=-1.0)

    with pytest.raises(psycopg.errors.CheckViolation):
        ticks.write_batch(migrated, ticks=[good, bad], notices=[FeedNotice("gap", NOON, "x", "dhan")])

    assert count(migrated, "market.tick") == 0 and count(migrated, "ops.feed_notice") == 0


def test_a_day_nobody_prepared_is_refused_not_swept_into_a_default_partition(migrated):
    with pytest.raises(psycopg.errors.CheckViolation, match="no partition"):
        migrated.execute(
            "INSERT INTO market.tick (source, exchange_segment, security_id, exchange_time, received_time, ltp)"
            " VALUES ('dhan', 'IDX_I', '13', %s, %s, 1)", (NOON, NOON))


def test_prune_drops_whole_old_days_and_old_samples_only(migrated):
    days = [date(2026, 11, 7), date(2026, 11, 8), date(2026, 11, 9)]
    ticks.ensure_partitions(migrated, days)
    run = ticks.start_run(migrated, "dhan", "quote", 1, NOON)
    for at in (datetime(2026, 11, 7, 6, tzinfo=UTC), NOON):
        ticks.add_sample(migrated, run, at, {"ticks": 1, "oi_updates": 0, "notices": 0, "dropped": 0, "backlog": 0,
                                             "max_age_seconds": 0.4, "flush_seconds": 0.01})

    dropped = ticks.prune(migrated, 2, date(2026, 11, 9))  # keeps the 8th and 9th

    assert sorted(dropped) == ["oi_update_20261107", "tick_20261107"]
    assert {d for _, _, d in ticks.partitions(migrated)} == {date(2026, 11, 8), date(2026, 11, 9)}
    assert count(migrated, "ops.recorder_sample") == 1
    with pytest.raises(ValueError, match="at least 1"):
        ticks.prune(migrated, 0, date(2026, 11, 9))


def test_partition_stats_count_rows_and_size(migrated):
    ticks.write_batch(migrated, ticks=[tick(n) for n in range(3)])

    [(name, day, rows, size)] = [s for s in ticks.partition_stats(migrated) if s[0] == "tick_20261109"]

    assert (day, rows) == (date(2026, 11, 9), 3) and size > 0


def test_a_run_row_records_its_totals_and_samples(migrated):
    run = ticks.start_run(migrated, "dhan", "quote", 2, NOON)
    assert migrated.execute("SELECT status FROM ops.recorder_run WHERE id = %s", (run,)).fetchone() == ("running",)

    ticks.finish_run(migrated, run, status="failed", finished=NOON + timedelta(minutes=5),
                     totals={"ticks": 10, "dropped": 2}, max_age_seconds=3.5, error="2 records were dropped")

    row = migrated.execute("SELECT status, ticks, dropped, notices, max_age_seconds, error FROM ops.recorder_run"
                           " WHERE id = %s", (run,)).fetchone()
    assert row == ("failed", 10, 2, 0, 3.5, "2 records were dropped")


def test_recent_runs_are_newest_first_with_their_totals(migrated):
    first = ticks.start_run(migrated, "dhan", "quote", 1, NOON)
    second = ticks.start_run(migrated, "dhan", "quote", 2, NOON + timedelta(hours=1))
    ticks.finish_run(migrated, first, status="finished", finished=NOON + timedelta(minutes=5),
                     totals={"ticks": 12, "oi_updates": 1, "dropped": 0}, max_age_seconds=0.75, error=None)

    runs = ticks.recent_runs(migrated, 5)

    assert [r.id for r in runs] == [second, first]
    assert runs[1] == ticks.RecorderRun(first, "finished", NOON, 12, 1, 0, 0, 0, 0.75)
    assert runs[0].status == "running" and runs[0].max_age_seconds is None
    assert [r.id for r in ticks.recent_runs(migrated, 1)] == [second]


class ListFeed:
    name = "dhan"

    def __init__(self, events):
        self.events = events

    def stream(self, instruments):
        yield from self.events

    def close(self):
        pass


def test_a_recorded_session_replays_exactly_with_its_gap(migrated):
    session = [PrevClose("IDX_I", "13", NOON, 22800.0, None, "dhan"), tick(1), tick(2),
               FeedNotice("gap", NOON + timedelta(seconds=30), "no data for 28 s", "dhan",
                          since=NOON + timedelta(seconds=2)),
               tick(31, 22950.5), OpenInterest("IDX_I", "13", NOON + timedelta(seconds=32), 7, "dhan")]
    sink = PostgresSink(lambda: migrated)

    summary = Recorder(ListFeed(session), sink, flush_every=0.01).run([NIFTY], "quote")

    assert summary.status == "finished" and summary.totals["ticks"] == 3
    assert summary.run_id == migrated.execute("SELECT max(id) FROM ops.recorder_run").fetchone()[0]
    replayed = list(ReplayFeed(migrated, NOON - timedelta(hours=1), NOON + timedelta(hours=1)).stream([NIFTY]))
    assert replayed == session
    run = migrated.execute("SELECT status, ticks, oi_updates, prev_closes, notices FROM ops.recorder_run").fetchone()
    assert run == ("finished", 3, 1, 1, 1)
    assert migrated.execute("SELECT run_id FROM ops.feed_notice").fetchone()[0] == summary.run_id


def test_feed_commands_show_replay_and_prune_what_was_recorded(migrated, monkeypatch):
    ticks.write_batch(migrated, ticks=[tick(1), tick(2, 22937.05)], notices=[FeedNotice("gap", NOON, "x", "dhan")])
    migrated.execute(
        "INSERT INTO ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,"
        " display_name, lot_size, valid_from) VALUES ('dhan', 'IDX_I', '13', 'INDEX', 'NIFTY', 'NIFTY',"
        " 'Nifty 50', 1, '2026-11-01')")
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    monkeypatch.setattr(m, "_india_today", lambda on=None: date.fromisoformat(on) if on else date(2026, 11, 20))
    run = CliRunner().invoke

    status = run(m.app, ["feed-status"])
    assert status.exit_code == 0, status.output
    assert "tick_20261109" in status.output

    replay = run(m.app, ["feed-replay", "NIFTY", "--from", "2026-11-09", "--limit", "10"])
    assert replay.exit_code == 0, replay.output
    assert "10:30:01.000 Nifty 50 22936.55" in replay.output.replace("\n", " ")
    assert "Replayed: FeedNotice 1, Tick 2" in replay.output

    prune = run(m.app, ["feed-prune", "--keep-days", "1"])
    assert prune.exit_code == 0, prune.output
    assert "Dropped 2 partitions" in prune.output
    assert ticks.partitions(migrated) == []


def test_feed_health_refuses_a_symbol_with_no_current_instrument(migrated, monkeypatch):
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))

    result = CliRunner().invoke(m.app, ["feed-health", "NOPE"])

    assert result.exit_code == 1, result.output
    assert "No current instrument for 'NOPE'." in result.output


def snapshot(at=NOON, spot=22936.5):
    quotes = (
        OptionQuote(25000.0, "CE", "3001", 120.5, 119.0, 120.0, 150, 121.0, 75, 1000, 900, 5000, 4800, 110.0, 12.5,
                    0.45, 0.001, -3.2, 8.1),
        OptionQuote(25000.0, "PE", "3002", None, None, None, None, None, None, None, None, None, None, None, None,
                    None, None, None, None),
    )
    return ChainSnapshot("IDX_I", "13", date(2026, 11, 12), spot, at, quotes, "dhan")


def test_a_chain_snapshot_is_stored_once_and_read_back_whole(migrated):
    first = snapshot()

    assert chains.insert_chain(migrated, first) is not None
    assert chains.insert_chain(migrated, first) is None  # the same capture is not stored twice
    later = snapshot(NOON + timedelta(minutes=1), 22950.0)
    chains.insert_chain(migrated, later)

    assert chains.read_chain(migrated, "dhan", "IDX_I", "13", date(2026, 11, 12), NOON) == first
    assert chains.read_chain(migrated, "dhan", "IDX_I", "13", date(2026, 11, 12), NOON + timedelta(hours=1)) == later
    assert chains.read_chain(migrated, "dhan", "IDX_I", "13", date(2026, 11, 12), NOON - timedelta(seconds=1)) is None
    assert chains.chain_times(migrated, "dhan", "IDX_I", "13", date(2026, 11, 12), NOON - timedelta(hours=1),
                              NOON + timedelta(hours=1)) == [NOON, NOON + timedelta(minutes=1)]
    assert count(migrated, "market.chain_quote") == 4


class FakeProvider:
    name = "dhan"

    def __init__(self, expiries):
        self._expiries, self.asked = expiries, None

    def expiries(self, underlying):
        return self._expiries

    def option_chain(self, underlying, expiry):
        self.asked = expiry
        return snapshot()


def test_record_chain_picks_the_nearest_upcoming_expiry(migrated):
    provider = FakeProvider([date(2026, 11, 5), date(2026, 11, 12), date(2026, 11, 19)])

    snap, stored_id = record_chain(migrated, provider, NIFTY, date(2026, 11, 9))

    assert snap.expiry == date(2026, 11, 12) and stored_id is not None
    assert provider.asked == date(2026, 11, 12)  # the 5th had passed
    with pytest.raises(NoMarketDataError, match="no option expiry"):
        record_chain(migrated, FakeProvider([date(2026, 11, 5)]), NIFTY, date(2026, 11, 9))
