"""Background jobs and request connections: one leader per job across processes, the scheduler switch, the pooled
request connection, F&O retry backoff, intraday freshness, atomic calculation snapshots and scoreboard intervals.

No database: connections, pools and locks are fakes.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from api import main  # noqa: E402
from api.main import create_app  # noqa: E402
from api.settings import Settings, SettingsError  # noqa: E402
from tradingagents.analysis.patterns.events import PatternEvent  # noqa: E402
from tradingagents.analysis.patterns.scoreboard import MIN_SAMPLES, Outcome, summarize, wilson_interval  # noqa: E402
from tradingagents.market.calendar import MarketCalendar  # noqa: E402
from tradingagents.services import analysis_worker, data_status, fno_scheduler, leader  # noqa: E402
from tradingagents.store import migrate, pipeline  # noqa: E402

pytestmark = pytest.mark.unit

KEY = "k" * 40
URL = "postgresql://ta:pw@db.invalid:5432/ta"
AUTH = {"Authorization": f"Bearer {KEY}"}
CAL = MarketCalendar()
NOW = datetime(2026, 12, 4, 5, 0, tzinfo=UTC)  # Friday 10:30 IST, NSE F&O open


class Cursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class LockConn:
    """Grants the advisory lock when ``granted``; every statement fails once ``broken``."""

    def __init__(self, granted: bool):
        self.granted = granted
        self.broken = False
        self.closed = False
        self.statements: list[str] = []

    def execute(self, sql, params=None):
        if self.broken:
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        self.statements.append(sql)
        return Cursor((self.granted,))

    def close(self):
        self.closed = True


def test_only_the_lock_holder_leads_and_a_dropped_session_is_retried(monkeypatch):
    first, second = LockConn(granted=False), LockConn(granted=True)
    supply = iter([first, second])
    opened = []
    monkeypatch.setattr(leader.psycopg, "connect", lambda *a, **k: opened.append(k) or next(supply))
    lock = leader.LeaderLock(URL, "fno-capture")

    assert not lock.acquire()  # another process holds the job
    first.granted = True
    assert lock.acquire() and lock.held  # the holder went away
    first.broken = True
    assert not lock.acquire() and first.closed  # our session dropped, so the server released the lock
    assert lock.acquire()  # a new session takes the job again
    assert "pg_try_advisory_lock" in second.statements[-1]
    assert all(kwargs["autocommit"] and kwargs["keepalives"] == 1 for kwargs in opened)


def test_an_unreachable_database_means_no_leader_and_one_warning(monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(leader.psycopg, "connect", refuse)
    lock = leader.LeaderLock(URL, "yahoo-daily")

    with caplog.at_level("WARNING", logger=leader.__name__):
        assert not any(lock.acquire() for _ in range(3))

    assert len(caplog.records) == 1


class JobConn:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def close(self):
        pass


def test_a_standby_analysis_worker_recovers_and_claims_only_once_it_leads(monkeypatch):
    events: list[str] = []
    grants = iter([False, False, True])

    class Lock:
        def acquire(self):
            return next(grants, True)

        def release(self):
            events.append("release")

    worker = analysis_worker.Worker(URL, run=lambda job: analysis_worker.RunResult("", "", ""), poll_seconds=0.001,
                                    leader=Lock())

    def claim(conn, at):
        events.append("claim")
        worker._halt.set()

    monkeypatch.setattr(analysis_worker.db, "connect", lambda url=None: JobConn())
    monkeypatch.setattr(analysis_worker.store, "fail_interrupted", lambda conn, **k: events.append("recover") or 0)
    monkeypatch.setattr(analysis_worker.store, "claim_next", claim)

    worker._loop()

    assert events == ["recover", "claim", "release"]


def test_the_worker_starts_at_once_however_slow_the_database_is(monkeypatch):
    release = threading.Event()

    def slow_connect(url=None):
        release.wait(5)
        raise psycopg.OperationalError("connection timeout expired")

    monkeypatch.setattr(analysis_worker.db, "connect", slow_connect)
    worker = analysis_worker.Worker(URL, run=lambda job: analysis_worker.RunResult("", "", ""), poll_seconds=0.01)

    started = time.monotonic()
    worker.start()
    elapsed = time.monotonic() - started
    release.set()
    worker.stop()

    assert elapsed < 1.0


class GrantedJob(leader.ScheduledJob):
    """Leads on the ticks given by ``grants`` and stops when they run out; the first run raises."""

    def __init__(self, grants: list[bool]):
        super().__init__(URL, "test-job", 0)
        job = self
        self.ran = 0
        self.released = False
        pending = iter(grants)

        class Lock:
            def acquire(self):
                granted = next(pending, None)
                if granted is None:
                    job.stop_event.set()
                return bool(granted)

            def release(self):
                job.released = True

        self.leader = Lock()

    def _run_once(self):
        self.ran += 1
        if self.ran == 1:
            raise RuntimeError("one bad tick")


def test_a_job_ticks_only_while_it_leads_survives_a_bad_tick_and_releases_on_stop():
    job = GrantedJob([False, True, False, True, True])

    job._run()

    assert job.ran == 3 and job.released


def test_the_scheduler_switch_and_pool_size_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_API_KEY", KEY)
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("TRADINGAGENTS_FNO_PROVIDER", "dhan")
    monkeypatch.setenv("TRADINGAGENTS_SCHEDULERS", "off")
    monkeypatch.setenv("TRADINGAGENTS_API_DB_POOL_MAX", "4")

    settings = Settings.from_env()

    assert settings.schedulers is False and settings.db_pool_max == 4
    assert Settings(api_key=KEY, database_url=URL).schedulers is True
    with pytest.raises(SettingsError, match="TRADINGAGENTS_API_DB_POOL_MAX"):
        Settings(api_key=KEY, database_url=URL, db_pool_max=0)


class FakePool:
    def __init__(self):
        self.refuse = False
        self.lent: list[object] = []
        self.returned: list[object] = []
        self.closed = False

    def getconn(self, timeout=None):
        if self.refuse:
            raise psycopg.OperationalError("couldn't get a connection after 3.00 sec")
        conn = object()
        self.lent.append(conn)
        return conn

    def putconn(self, conn):
        self.returned.append(conn)

    def close(self):
        self.closed = True


@pytest.fixture
def lifespan(monkeypatch):
    """Fakes for everything the API lifespan starts; returns what it started and stopped."""
    seen: dict = {"ingest": [], "stopped": [], "pool": None}

    class Idle:
        alive = True

        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

        def stop(self, *args, **kwargs):
            pass

    def open_pool(url, **kwargs):
        seen["pool"], seen["pool_kwargs"] = FakePool(), kwargs
        return seen["pool"]

    monkeypatch.setattr(main, "Worker", Idle)
    monkeypatch.setattr(main, "Listener", Idle)
    monkeypatch.setattr(main.db, "open_pool", open_pool)
    monkeypatch.setattr(main, "start_ingest", lambda url, **kwargs: seen["ingest"].append(kwargs) or ["job"])
    monkeypatch.setattr(main, "stop_ingest", lambda jobs: seen["stopped"].append(list(jobs)))
    monkeypatch.setattr(migrate, "status", lambda conn: [])
    monkeypatch.setattr(data_status, "status", lambda conn, calendar, now: data_status.DataStatus(
        now, True, "live", now - timedelta(seconds=30), 30, 300,
        [{"provider": "dhan", "dataset": "fno_capture", "last_attempt_at": now, "last_status": "succeeded",
          "last_error_code": None, "last_success_at": now - timedelta(seconds=30)}]))
    return seen


@pytest.mark.parametrize("enabled", [True, False])
def test_the_switch_decides_whether_the_api_process_polls_providers(lifespan, enabled):
    app = create_app(Settings(api_key=KEY, database_url=URL, schedulers=enabled, db_pool_max=7), calendar=CAL)

    with TestClient(app):
        assert app.state.pool is lifespan["pool"]

    assert lifespan["pool_kwargs"]["max_size"] == 7
    assert len(lifespan["ingest"]) == int(enabled)
    assert lifespan["stopped"] == [["job"] if enabled else []]
    assert lifespan["pool"].closed and app.state.pool is None


def test_a_request_borrows_a_pooled_connection_and_gives_it_back(lifespan):
    app = create_app(Settings(api_key=KEY, database_url=URL), calendar=CAL)

    with TestClient(app) as client:
        response = client.get("/api/v1/data-health/status", headers=AUTH)

    pool = lifespan["pool"]
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "live" and body["age_seconds"] == 30 and body["jobs"][0]["dataset"] == "fno_capture"
    assert len(pool.lent) == 1 and pool.returned == pool.lent


def test_an_exhausted_or_unreachable_pool_answers_503(lifespan):
    app = create_app(Settings(api_key=KEY, database_url=URL), calendar=CAL)

    with TestClient(app) as client:
        lifespan["pool"].refuse = True
        response = client.get("/api/v1/data-health/status", headers=AUTH)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"


class Opened:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class OpenCalendar:
    def is_open(self, segment, moment):
        return True


def test_fno_capture_backs_off_exponentially_and_resets_after_a_success(monkeypatch):
    clock = {"now": NOW}
    database = {"up": False}

    def connect(*args):
        if not database["up"]:
            raise psycopg.OperationalError("database is starting up")
        return Opened()

    monkeypatch.setattr(fno_scheduler, "create_fno_providers", lambda name: [])
    monkeypatch.setattr(fno_scheduler.db, "connect", connect)
    monkeypatch.setattr(fno_scheduler, "resolve_underlyings", lambda conn, plan, today: [])
    monkeypatch.setattr(fno_scheduler, "tracked_capture_cycle_with_fallback",
                        lambda *a, **k: type("Result", (), {"observed_symbols": {"NIFTY"}})())
    scheduler = fno_scheduler.Scheduler(URL, provider_name="dhan", calendar=OpenCalendar(), now=lambda: clock["now"])

    delays = []
    for _ in range(6):
        scheduler._run_once()
        delays.append(scheduler.next_run - clock["now"])
        clock["now"] = scheduler.next_run
    database["up"] = True
    scheduler._run_once()

    assert delays == [timedelta(minutes=m) for m in (1, 2, 4, 8, 15, 15)]
    assert scheduler.next_run - clock["now"] == timedelta(seconds=60) and scheduler.failures == 0


@pytest.mark.parametrize("market_open, age, state", [
    (True, timedelta(minutes=1), "live"),
    (True, timedelta(minutes=5), "live"),
    (True, timedelta(minutes=6), "delayed"),
    (True, None, "no_data"),
    (False, timedelta(hours=20), "closed"),
    (None, timedelta(minutes=1), "unknown"),
])
def test_intraday_freshness_states(market_open, age, state):
    assert data_status.classify(market_open, None if age is None else NOW - age, NOW) == state


def test_status_uses_the_newest_capture_success_of_any_provider(monkeypatch):
    jobs = [
        {"provider": "dhan", "dataset": "fno_capture", "last_attempt_at": NOW, "last_status": "failed",
         "last_error_code": "chain_unavailable", "last_success_at": NOW - timedelta(minutes=40)},
        {"provider": "upstox", "dataset": "fno_capture", "last_attempt_at": NOW, "last_status": "succeeded",
         "last_error_code": None, "last_success_at": NOW - timedelta(minutes=2)},
        {"provider": "yfinance", "dataset": "watchlist_daily", "last_attempt_at": NOW, "last_status": "succeeded",
         "last_error_code": None, "last_success_at": NOW},
    ]
    monkeypatch.setattr(data_status.pipeline, "job_summary", lambda conn, since: jobs)

    found = data_status.status(object(), CAL, NOW)

    assert found.market_open is True and found.state == "live" and found.age_seconds == 120
    assert found.latest_capture_at == NOW - timedelta(minutes=2) and found.jobs == jobs


class TxConn:
    """Records whether each statement ran inside ``transaction()``; the snapshot insert fails."""

    def __init__(self):
        self.depth = 0
        self.inside: list[bool] = []
        self.outcomes: list[str | None] = []

    @contextmanager
    def transaction(self):
        self.depth += 1
        try:
            yield
        except BaseException as exc:
            self.outcomes.append(type(exc).__name__)
            raise
        else:
            self.outcomes.append(None)
        finally:
            self.depth -= 1

    def execute(self, sql, params=None):
        self.inside.append(self.depth > 0)
        if "calculated_snapshot" in sql:
            raise psycopg.OperationalError("could not extend file: No space left on device")
        return Cursor((7,))


def test_a_failed_snapshot_write_rolls_back_its_calculation_run():
    conn = TxConn()

    with pytest.raises(psycopg.OperationalError):
        pipeline.persist_calculation(conn, kind="fno_analysis", scope_key="NIFTY", rule_version="v1",
                                     payload={}, as_of=NOW, input={})

    assert conn.inside == [True, True] and conn.outcomes == ["OperationalError"]


def test_wilson_interval_matches_reference_values_and_bounds():
    assert tuple(round(x, 4) for x in wilson_interval(18, 31)) == (0.4077, 0.7358)
    assert wilson_interval(0, 30)[0] == 0.0 and wilson_interval(30, 30)[1] == 1.0
    assert wilson_interval(0, 0) is None and wilson_interval(5, 4) is None


def _event(direction: str) -> PatternEvent:
    return PatternEvent(pattern="hammer", direction=direction, detector="candlesticks", detector_version="v1",
                        anchor_start=NOW - timedelta(minutes=5), confirmed_at=NOW, price=100.0,
                        invalidation_price=99.0, invalidation_rule="close below 99", evidence={})


def test_a_scoreboard_row_carries_its_interval_only_when_the_hit_rate_shows():
    def row(hits: int, scored: int, direction: str = "bullish"):
        pairs = [(_event(direction), [Outcome("5m", 1.0 if i < hits else -1.0, i < hits)]) for i in range(scored)]
        return summarize(pairs)[0]

    shown = row(20, MIN_SAMPLES)
    hidden = row(10, MIN_SAMPLES - 1)

    assert (shown.hit_rate_low, shown.hit_rate_high) == wilson_interval(20, MIN_SAMPLES)
    assert shown.hit_rate_low < shown.hit_rate < shown.hit_rate_high
    assert hidden.hit_rate is None and hidden.hit_rate_low is None and hidden.hit_rate_high is None
