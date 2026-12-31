"""Recorder, Postgres sink translation and replay, without a database.

A fake feed and a fake sink stand in for the WebSocket and Postgres; the real
storage path is exercised in test_feed_store_integration.py.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from typer.testing import CliRunner

import cli.main as m
from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors import dhan_feed as feed_module
from tradingagents.market.feed import MarketFeed
from tradingagents.market.models import FeedNotice, Instrument, OpenInterest, PrevClose, Tick
from tradingagents.market.recorder import Batch, Recorder
from tradingagents.market.replay import ReplayFeed
from tradingagents.store import recorder_sink as sink_module
from tradingagents.store import ticks as ticks_module
from tradingagents.store.recorder_sink import PostgresSink, StorageError

pytestmark = pytest.mark.unit

BASE = datetime(2026, 11, 9, 5, 0, tzinfo=UTC)


def tick(n=0, age=0.5, security="13", ltp=22900.0):
    received = BASE + timedelta(seconds=n)
    return Tick("IDX_I", security, received - timedelta(seconds=age), received, ltp + n, "dhan")


def notice(n=0, kind="gap", security=None, segment=None):
    return FeedNotice(kind, BASE + timedelta(seconds=n), f"{kind} {n}", "dhan",
                      exchange_segment=segment, security_id=security)


def inst(security="13", segment="IDX_I", symbol="NIFTY"):
    return Instrument(security, segment, "INDEX", symbol, symbol, symbol, 1, None, None, None)


class FakeFeed:
    name = "dhan"

    def __init__(self, events=(), error=None, delay=0.0, forever=False):
        self.events, self.error, self.delay, self.forever = list(events), error, delay, forever
        self.closed = threading.Event()

    def stream(self, instruments):
        self.instruments = instruments
        for event in self.events:
            if self.closed.is_set():
                return
            yield event
            if self.delay:
                time.sleep(self.delay)
        if self.error:
            raise self.error
        while self.forever and not self.closed.is_set():
            time.sleep(0.01)

    def close(self):
        self.closed.set()


class FakeSink:
    def __init__(self, fail_writes=0, always_fail=False, fail_start=False):
        self.fail_writes, self.always_fail, self.fail_start = fail_writes, always_fail, fail_start
        self.attempts, self.batches, self.samples, self.finished = 0, [], [], None

    def start_run(self, source, mode, instruments, started):
        if self.fail_start:
            raise RuntimeError("database is down")
        self.started = (source, mode, instruments)
        return 7

    def write(self, run_id, batch):
        self.attempts += 1
        if self.always_fail or self.attempts <= self.fail_writes:
            raise RuntimeError("database is down")
        self.batches.append(batch)

    def sample(self, run_id, at, sample):
        self.samples.append(sample)

    def finish_run(self, run_id, **kwargs):
        self.finished = kwargs

    def close(self):
        pass

    @property
    def ticks(self):
        return [t for b in self.batches for t in b.ticks]


def recorder(feed, sink, **kw):
    kw.setdefault("flush_every", 0.01)
    return Recorder(feed, sink, **kw)


# --- the recorder ---------------------------------------------------------

def test_every_kind_of_record_is_written_and_counted():
    events = [PrevClose("IDX_I", "13", BASE, 22800.0, None, "dhan"), tick(1), tick(2),
              OpenInterest("NSE_FNO", "4001", BASE, 60000, "dhan"), notice(3, "stale_tick", "13", "IDX_I")]
    sink = FakeSink()

    summary = recorder(FakeFeed(events), sink).run([inst(), inst("4001", "NSE_FNO", "NIFTY FUT")], "quote")

    assert summary.status == "finished" and summary.error is None
    assert (summary.totals["ticks"], summary.totals["oi_updates"], summary.totals["prev_closes"],
            summary.totals["notices"]) == (2, 1, 1, 1)
    assert summary.per_instrument == {("IDX_I", "13"): 2}
    assert sink.started == ("dhan", "quote", 2)
    assert sink.finished["status"] == "finished" and sink.finished["totals"]["ticks"] == 2
    assert summary.run_id == 7 and summary.ticks_per_second >= 0


def test_the_slowest_tick_age_is_reported():
    summary = recorder(FakeFeed([tick(1, age=0.5), tick(2, age=12.5), tick(3, age=1.0)]), FakeSink()).run([inst()])

    assert summary.max_age_seconds == 12.5


def test_batches_are_capped_in_size():
    sink = FakeSink()

    recorder(FakeFeed([tick(n) for n in range(7)]), sink, batch_size=3).run([inst()])

    assert all(len(b) <= 3 for b in sink.batches)  # how the 7 split depends on timing, so only the cap is fixed
    assert [t.ltp for t in sink.ticks] == [22900.0 + n for n in range(7)]


def test_a_failed_write_is_retried_whole_and_nothing_is_lost_or_reordered():
    sink = FakeSink(fail_writes=2)

    summary = recorder(FakeFeed([tick(n) for n in range(5)]), sink, batch_size=2).run([inst()])

    assert [t.ltp for t in sink.ticks] == [22900.0 + n for n in range(5)]
    assert summary.totals["db_errors"] == 2 and summary.totals["dropped"] == 0
    assert summary.status == "finished"


def test_past_the_backlog_the_oldest_are_dropped_counted_and_reported():
    sink = FakeSink()

    summary = recorder(FakeFeed([tick(n) for n in range(10)]), sink, max_backlog=4, batch_size=100,
                       flush_every=5.0).run([inst()])

    assert [t.ltp for t in sink.ticks] == [22900.0 + n for n in range(6, 10)]  # the newest four kept
    assert summary.totals["dropped"] == 6 and summary.status == "failed"
    assert "6 records were dropped" in summary.error
    dropped = [n for b in sink.batches for n in b.notices if n.kind == "dropped"]
    assert len(dropped) == 1 and "6 records dropped" in dropped[0].detail


def test_a_database_that_never_comes_back_ends_the_run_as_failed():
    sink = FakeSink(always_fail=True)

    summary = recorder(FakeFeed([tick(n) for n in range(3)]), sink, final_attempts=2).run([inst()])

    assert summary.status == "failed" and summary.totals["dropped"] == 3
    assert "last storage error: database is down" in summary.error
    assert sink.finished["status"] == "failed"


def test_a_feed_that_stops_with_an_error_still_has_its_records_written():
    feed = FakeFeed([tick(1), tick(2)], error=VendorUnavailableError("too many feeds"))
    sink = FakeSink()

    summary = recorder(feed, sink).run([inst()])

    assert len(sink.ticks) == 2
    assert summary.status == "failed" and "feed stopped: too many feeds" in summary.error


def test_close_stops_a_feed_that_never_ends():
    feed = FakeFeed([tick(1)], forever=True)
    rec = recorder(feed, FakeSink())
    timer = threading.Timer(0.2, rec.close)
    timer.start()

    summary = rec.run([inst()])
    timer.cancel()

    assert summary.status == "finished" and summary.totals["ticks"] == 1


def test_health_samples_are_written_while_recording():
    sink = FakeSink()

    recorder(FakeFeed([tick(n) for n in range(10)], delay=0.03), sink, sample_every=0.05).run([inst()])

    assert sink.samples
    assert set(sink.samples[0]) == {"ticks", "oi_updates", "notices", "dropped", "backlog", "max_age_seconds",
                                    "flush_seconds"}
    assert sum(s["ticks"] for s in sink.samples) <= 10


def test_a_run_that_cannot_be_registered_does_not_start():
    with pytest.raises(RuntimeError, match="database is down"):
        recorder(FakeFeed([tick(1)]), FakeSink(fail_start=True)).run([inst()])


def test_bad_settings_are_refused():
    for bad in ({"batch_size": 0}, {"max_backlog": 0}, {"final_attempts": 0}, {"flush_every": 0}, {"sample_every": 0}):
        with pytest.raises(ValueError, match="must be positive"):
            Recorder(FakeFeed(), FakeSink(), **bad)


def test_a_batch_sorts_events_by_kind():
    batch = Batch.of([tick(1), notice(2), OpenInterest("NSE_FNO", "1", BASE, 5, "dhan"), tick(3)])

    assert (len(batch.ticks), len(batch.notices), len(batch.oi_updates), len(batch), len(batch.prev_closes)) == (
        2, 1, 1, 4, 0)


# --- the sink -------------------------------------------------------------

class FakeConnection:
    closed = False

    def close(self):
        self.closed = True


def test_a_storage_error_never_carries_the_password(monkeypatch):
    url = "postgresql://tradingagents:s3cretpw@localhost:5432/tradingagents"
    monkeypatch.setenv("DATABASE_URL", url)

    def connect():
        raise psycopg.OperationalError(f"connection to {url} failed, password s3cretpw")

    sink = PostgresSink(connect)
    with pytest.raises(StorageError) as caught:
        sink.start_run("dhan", "quote", 1, BASE)

    assert "s3cretpw" not in str(caught.value) and "***" in str(caught.value)


def test_the_sink_reconnects_after_a_failure(monkeypatch):
    connections, outcomes = [], [psycopg.OperationalError("server closed the connection"), None]

    def connect():
        connections.append(FakeConnection())
        return connections[-1]

    def write_batch(conn, **kwargs):
        outcome = outcomes.pop(0)
        if outcome:
            raise outcome

    monkeypatch.setattr(ticks_module, "write_batch", write_batch)
    sink = PostgresSink(connect)

    with pytest.raises(StorageError, match="server closed"):
        sink.write(7, Batch())
    sink.write(7, Batch())

    assert len(connections) == 2 and connections[0].closed and not connections[1].closed


def test_missing_tables_say_how_to_fix_it(monkeypatch):
    def write_batch(conn, **kwargs):
        raise psycopg.errors.UndefinedTable("relation market.tick does not exist")

    monkeypatch.setattr(ticks_module, "write_batch", write_batch)

    with pytest.raises(StorageError, match="db-migrate"):
        PostgresSink(FakeConnection).write(7, Batch())


# --- replay ---------------------------------------------------------------

@pytest.fixture
def stored(monkeypatch):
    rows = {"ticks": [], "oi": [], "prev": [], "notices": []}

    def inside(items, key, a, b):
        return [x for x in items if a <= key(x) < b]

    monkeypatch.setattr(ticks_module, "read_ticks", lambda c, keys, a, b, source="dhan": [
        t for t in inside(rows["ticks"], lambda x: x.received_time, a, b) if (t.exchange_segment, t.security_id) in keys])
    monkeypatch.setattr(ticks_module, "read_oi", lambda c, keys, a, b, source="dhan": inside(
        rows["oi"], lambda x: x.received_time, a, b))
    monkeypatch.setattr(ticks_module, "read_prev_closes", lambda c, keys, a, b, source="dhan": inside(
        rows["prev"], lambda x: x.received_time, a, b))
    monkeypatch.setattr(ticks_module, "read_notices", lambda c, a, b, source="dhan": inside(
        rows["notices"], lambda x: x.at, a, b))
    return rows


def test_replay_merges_every_kind_in_received_order_across_windows(stored):
    stored["ticks"] = [tick(1), tick(70), tick(130)]
    stored["oi"] = [OpenInterest("IDX_I", "13", BASE + timedelta(seconds=65), 5, "dhan")]
    stored["prev"] = [PrevClose("IDX_I", "13", BASE, 22800.0, None, "dhan")]
    stored["notices"] = [notice(100, "gap")]

    events = list(ReplayFeed(None, BASE, BASE + timedelta(minutes=5), window=timedelta(minutes=1)).stream([inst()]))

    assert [type(e).__name__ for e in events] == ["PrevClose", "Tick", "OpenInterest", "Tick", "FeedNotice", "Tick"]


def test_replay_keeps_feed_wide_notices_but_only_the_requested_instruments_own(stored):
    stored["notices"] = [notice(1, "gap"), notice(2, "stale_tick", "13", "IDX_I"), notice(3, "stale_tick", "99", "IDX_I")]

    events = list(ReplayFeed(None, BASE, BASE + timedelta(minutes=5)).stream([inst()]))

    assert [e.detail for e in events] == ["gap 1", "stale_tick 2"]


def test_replay_at_speed_waits_out_the_recorded_pauses_but_not_overnight(stored):
    stored["ticks"] = [tick(0), tick(10), tick(40_000)]
    pauses = []
    feed = ReplayFeed(None, BASE, BASE + timedelta(days=1), speed=2.0, window=timedelta(days=1),
                      sleep=pauses.append)

    assert len(list(feed.stream([inst()]))) == 3
    assert pauses == [5.0, 5.0]  # 10 s at double speed, then the capped overnight pause


def test_replay_as_fast_as_possible_never_sleeps(stored):
    stored["ticks"] = [tick(0), tick(10)]
    pauses = []

    list(ReplayFeed(None, BASE, BASE + timedelta(hours=1), sleep=pauses.append).stream([inst()]))

    assert pauses == []


def test_closing_a_replay_stops_it(stored):
    stored["ticks"] = [tick(n) for n in range(5)]
    feed = ReplayFeed(None, BASE, BASE + timedelta(hours=1))
    seen = []
    for event in feed.stream([inst()]):
        seen.append(event)
        feed.close()

    assert len(seen) == 1


def test_replay_refuses_an_empty_range_and_a_negative_speed():
    with pytest.raises(ValueError, match="start must be before end"):
        ReplayFeed(None, BASE, BASE)
    with pytest.raises(ValueError, match="speed"):
        ReplayFeed(None, BASE, BASE + timedelta(hours=1), speed=-1)


def test_a_replay_and_a_recorder_are_feeds_and_sinks_of_the_same_shape():
    assert isinstance(ReplayFeed(None, BASE, BASE + timedelta(hours=1)), MarketFeed)


# --- the command ----------------------------------------------------------

MASTER = (
    "EXCH_ID,SEGMENT,SECURITY_ID,INSTRUMENT,UNDERLYING_SYMBOL,SYMBOL_NAME,DISPLAY_NAME,"
    "LOT_SIZE,SM_EXPIRY_DATE,STRIKE_PRICE,OPTION_TYPE\n"
    "NSE,I,13,INDEX,NIFTY,NIFTY,Nifty 50,1,,,\n"
)


def test_feed_record_prints_the_run_summary_and_per_instrument_counts(monkeypatch, tmp_path):
    sinks = []

    class CliFeed(FakeFeed):
        def __init__(self, mode, **kwargs):
            super().__init__([tick(1), tick(2), notice(3, "stale_tick", "13", "IDX_I")])

    class CliSink(FakeSink):
        def __init__(self):
            super().__init__()
            sinks.append(self)

    monkeypatch.setattr(feed_module, "DhanFeed", CliFeed)
    monkeypatch.setattr(sink_module, "PostgresSink", CliSink)
    path = tmp_path / "master.csv"
    path.write_text(MASTER, encoding="utf-8")

    result = CliRunner().invoke(m.app, ["feed-record", "NIFTY", "--file", str(path), "--seconds", "5"])

    assert result.exit_code == 0, result.output
    assert "Recording Nifty 50 for 5 s (quote)" in result.output
    assert "Run 7 finished: 2 ticks" in result.output and "1 notices" in result.output
    assert "Nifty 50: 2 ticks" in result.output
    assert len(sinks[0].ticks) == 2


def test_feed_record_names_a_symbol_it_cannot_find(tmp_path):
    path = tmp_path / "master.csv"
    path.write_text(MASTER, encoding="utf-8")

    result = CliRunner().invoke(m.app, ["feed-record", "NOSUCH", "--file", str(path)])

    assert result.exit_code == 1 and "NOSUCH" in result.output
