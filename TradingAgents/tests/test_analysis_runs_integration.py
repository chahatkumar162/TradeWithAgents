"""Analysis runs against a real database: queueing, the daily quota, cancel, the report, and the worker."""

from __future__ import annotations

import os
import time
from datetime import date, datetime

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

from api import deps  # noqa: E402
from api.main import create_app  # noqa: E402
from api.settings import Settings  # noqa: E402
from tests.db_fixtures import conn, migrated  # noqa: E402, F401  (pytest fixtures)
from tradingagents.market.calendar import IST, MarketCalendar  # noqa: E402
from tradingagents.services import analysis_runs  # noqa: E402
from tradingagents.services.analysis_worker import INTERRUPTED, RunResult, Worker  # noqa: E402
from tradingagents.store import analysis_jobs as store  # noqa: E402
from tradingagents.store.analysis_jobs import Job  # noqa: E402

pytestmark = pytest.mark.integration

KEY = "r" * 40
AUTH = {"Authorization": f"Bearer {KEY}"}
RUNS = "/api/v1/analysis-runs"
CAL = MarketCalendar()
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=IST)
BODY = {"symbol": "RELIANCE", "trade_date": "2026-11-17", "analysts": ["market"]}
FAILURE = "The analysis failed (RuntimeError). The details are in the server log."
TERMINAL = ("succeeded", "failed", "cancelled")


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    """The server counts as configured; the env check has its own unit tests."""
    monkeypatch.setattr(analysis_runs, "run_env_gaps", lambda: [])


@pytest.fixture
def db(request):
    """The migrated test database, under a name that does not shadow the imported fixture."""
    return request.getfixturevalue("migrated")


def url_of(connection) -> str:
    return make_conninfo(**{**conninfo_to_dict(os.environ["TEST_DATABASE_URL"]), "dbname": connection.info.dbname})


def client_for(connection, *, max_runs_per_day: int = 20) -> TestClient:
    """A client whose requests share the test's connection; the worker keeps its own."""
    settings = Settings(api_key=KEY, database_url=url_of(connection), max_runs_per_day=max_runs_per_day)
    app = create_app(settings, calendar=CAL)
    app.dependency_overrides[deps.get_now] = lambda: NOW
    app.dependency_overrides[deps.get_conn] = lambda: connection
    return TestClient(app)


def submit(client: TestClient, **overrides) -> int:
    response = client.post(RUNS, json={**BODY, **overrides}, headers=AUTH)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def wait_until_finished(connection, run_id: int, timeout: float = 10.0) -> Job:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = store.get(connection, run_id)
        if job is not None and job.status in TERMINAL:
            return job
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not finish within {timeout} seconds")


def run_worker_until_finished(connection, run_id: int, run) -> Job:
    worker = Worker(url_of(connection), run=run, poll_seconds=0.02)
    worker.start()
    try:
        return wait_until_finished(connection, run_id)
    finally:
        worker.stop()


def test_a_submitted_run_is_stored_queued_and_can_be_read_back(db):
    client = client_for(db)
    run_id = submit(client)

    fetched = client.get(f"{RUNS}/{run_id}", headers=AUTH)

    assert fetched.status_code == 200
    assert fetched.json()["status"] == "queued"
    assert fetched.json()["symbol"] == "RELIANCE"
    assert fetched.json()["analysts"] == ["market"]


def test_the_list_shows_the_newest_run_first_and_filters_by_status(db):
    client = client_for(db)
    first = submit(client)
    second = submit(client, symbol="TCS")

    items = client.get(RUNS, headers=AUTH).json()["items"]
    queued = client.get(f"{RUNS}?status=queued", headers=AUTH).json()["items"]
    cancelled = client.get(f"{RUNS}?status=cancelled", headers=AUTH).json()["items"]

    assert [item["id"] for item in items] == [second, first]
    assert [item["id"] for item in queued] == [second, first]
    assert cancelled == []


def test_the_daily_limit_refuses_a_run_past_the_limit(db):
    client = client_for(db, max_runs_per_day=2)
    submit(client)
    submit(client, symbol="TCS")

    refused = client.post(RUNS, json={**BODY, "symbol": "INFY"}, headers=AUTH)

    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "daily_limit_reached"


def test_a_cancelled_run_does_not_use_up_the_daily_limit(db):
    client = client_for(db, max_runs_per_day=1)
    run_id = submit(client)
    assert client.post(f"{RUNS}/{run_id}/cancel", headers=AUTH).status_code == 200

    submit(client, symbol="TCS")


def test_a_queued_run_can_be_cancelled_once(db):
    client = client_for(db)
    run_id = submit(client)

    cancelled = client.post(f"{RUNS}/{run_id}/cancel", headers=AUTH)
    again = client.post(f"{RUNS}/{run_id}/cancel", headers=AUTH)

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "run_not_queued"


def test_a_queued_run_has_no_report_yet(db):
    client = client_for(db)
    run_id = submit(client)

    response = client.get(f"{RUNS}/{run_id}/report", headers=AUTH)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "report_not_ready"


def test_the_worker_runs_a_queued_run_and_stores_its_report(db):
    client = client_for(db)
    run_id = submit(client)

    job = run_worker_until_finished(
        db, run_id, lambda job: RunResult("Buy", "Buy 10 shares", "# Report\n"))

    assert job.status == "succeeded"
    assert job.rating == "Buy"
    assert job.decision == "Buy 10 shares"
    report = client.get(f"{RUNS}/{run_id}/report", headers=AUTH)
    assert report.status_code == 200
    assert report.text == "# Report\n"


def test_a_failed_run_is_stored_with_a_safe_message(db):
    client = client_for(db)
    run_id = submit(client)

    def run(job):
        raise RuntimeError("key sk-live-123 rejected")

    job = run_worker_until_finished(db, run_id, run)

    assert job.status == "failed"
    assert job.error == FAILURE
    assert "sk-live" not in client.get(f"{RUNS}/{run_id}", headers=AUTH).text
    assert client.get(f"{RUNS}/{run_id}/report", headers=AUTH).status_code == 409


def test_a_run_left_running_is_failed_when_the_server_restarts(db):
    run_id = store.insert(
        db, symbol="RELIANCE", trade_date=date(2026, 11, 17), asset_type="stock",
        analysts=("market",), focus="", portfolio=None, created_at=NOW,
    ).id
    claimed = store.claim_next(db, NOW)
    assert claimed is not None
    assert claimed.id == run_id
    assert claimed.status == "running"

    worker = Worker(url_of(db), run=lambda job: RunResult("", "", ""), poll_seconds=0.02)
    worker.start()
    worker.stop()

    job = store.get(db, run_id)
    assert job.status == "failed"
    assert job.error == INTERRUPTED
