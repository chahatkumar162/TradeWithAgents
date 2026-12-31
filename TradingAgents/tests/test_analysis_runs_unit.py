"""Analysis runs without a database: request rules, the daily quota, the worker loop, and the routes."""

from __future__ import annotations

import contextlib
import threading
from datetime import UTC, date, datetime

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import create_app
from api.settings import Settings, SettingsError
from cli.display import ANALYST_ORDER
from cli.models import AnalystType, AssetType
from cli.prompts import filter_analysts_for_asset_type
from tests.test_reporting import SETTINGS, _state
from tradingagents.default_config import run_env_gaps
from tradingagents.graph.analyst_execution import ANALYST_NODE_SPECS
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.reporting import complete_markdown, write_report_tree
from tradingagents.services import analysis_runs
from tradingagents.services.analysis_runs import (
    ANALYSTS,
    CRYPTO_UNAVAILABLE,
    DailyLimitError,
    NotConfiguredError,
    NotQueuedError,
    ReportNotReadyError,
    RunInputError,
    RunNotFoundError,
    RunRequest,
    analysts_for,
    asset_type_for,
)
from tradingagents.services.analysis_worker import INTERRUPTED, RunResult, Worker
from tradingagents.store import analysis_jobs as store, db
from tradingagents.store.analysis_jobs import Job

pytestmark = pytest.mark.unit

KEY = "k" * 40
URL = "postgresql://ta:s3cret-pw@db.invalid:5432/ta"
AUTH = {"Authorization": f"Bearer {KEY}"}
RUNS = "/api/v1/analysis-runs"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=IST)
BODY = {"symbol": "RELIANCE", "trade_date": "2026-11-17", "analysts": ["market"]}


class FakeConn:
    """Stands in for a connection where a test needs only a transaction, and to be closed."""

    def transaction(self):
        return contextlib.nullcontext()

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


def make_job(**overrides) -> Job:
    fields = {
        "id": 1, "status": "queued", "symbol": "RELIANCE", "trade_date": date(2026, 11, 17),
        "asset_type": "stock", "analysts": ("market",), "focus": "", "portfolio": None,
        "created_at": NOW, "started_at": None, "finished_at": None,
        "rating": None, "decision": None, "error": None,
    }
    return Job(**{**fields, **overrides})


def request(**overrides) -> RunRequest:
    fields = {"symbol": "RELIANCE", "trade_date": date(2026, 11, 17), "analysts": ("market",)}
    return RunRequest(**{**fields, **overrides})


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    """Unit tests never reach a database; a test that tries fails loudly."""

    def refuse(url=None):
        raise AssertionError("a unit test tried to reach the database")

    monkeypatch.setattr(db, "connect", refuse)


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    """The server counts as configured unless a test says otherwise."""
    monkeypatch.setattr(analysis_runs, "run_env_gaps", lambda: [])


@pytest.fixture
def client():
    app = create_app(Settings(api_key=KEY, database_url=URL), calendar=MarketCalendar())
    app.dependency_overrides[deps.get_now] = lambda: NOW
    app.dependency_overrides[deps.get_conn] = lambda: FakeConn()
    return TestClient(app)


# --- Parity with the graph and the CLI ---------------------------------------------------------


def test_analyst_keys_match_the_graph_and_the_cli():
    assert tuple(ANALYST_ORDER) == ANALYSTS
    assert set(ANALYSTS) == set(ANALYST_NODE_SPECS)


def test_crypto_refusals_match_the_cli_filter():
    kept = {a.value for a in filter_analysts_for_asset_type(list(AnalystType), AssetType.CRYPTO)}
    assert {a.value for a in AnalystType} - kept == CRYPTO_UNAVAILABLE


# --- Request rules -----------------------------------------------------------------------------


def test_asset_type_follows_the_crypto_rule():
    assert asset_type_for("BTC-USD") == "crypto"
    assert asset_type_for("RELIANCE") == "stock"


def test_analysts_keep_graph_order_and_drop_repeats():
    assert analysts_for(["news", "market", "news"], "stock") == ("market", "news")


def test_an_unknown_analyst_is_refused():
    with pytest.raises(RunInputError, match="Unknown analysts: bogus."):
        analysts_for(["market", "bogus"], "stock")


def test_no_analyst_is_refused():
    with pytest.raises(RunInputError, match="Choose at least one analyst."):
        analysts_for([], "stock")


@pytest.mark.parametrize("analyst", sorted(CRYPTO_UNAVAILABLE))
def test_crypto_refuses_the_analysts_it_cannot_use(analyst):
    with pytest.raises(RunInputError, match="A crypto run cannot use these analysts"):
        analysts_for(["market", analyst], "crypto")


def test_crypto_keeps_the_analysts_it_can_use():
    assert analysts_for(["news", "market", "social"], "crypto") == ("market", "social", "news")


def test_run_env_gaps_lists_what_is_missing_in_order(monkeypatch):
    for name in ("TRADINGAGENTS_OUTPUT_LANGUAGE", "TRADINGAGENTS_MAX_DEBATE_ROUNDS",
                 "TRADINGAGENTS_MAX_RISK_ROUNDS", "TRADINGAGENTS_LLM_PROVIDER",
                 "TRADINGAGENTS_QUICK_THINK_LLM", "TRADINGAGENTS_DEEP_THINK_LLM"):
        monkeypatch.delenv(name, raising=False)
    assert run_env_gaps() == [
        "TRADINGAGENTS_OUTPUT_LANGUAGE",
        "TRADINGAGENTS_MAX_DEBATE_ROUNDS and TRADINGAGENTS_MAX_RISK_ROUNDS",
        "TRADINGAGENTS_LLM_PROVIDER",
        "TRADINGAGENTS_QUICK_THINK_LLM or TRADINGAGENTS_DEEP_THINK_LLM",
    ]


def test_run_env_gaps_is_empty_when_configured(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_OUTPUT_LANGUAGE", "English")
    monkeypatch.setenv("TRADINGAGENTS_MAX_DEBATE_ROUNDS", "1")
    monkeypatch.setenv("TRADINGAGENTS_MAX_RISK_ROUNDS", "1")
    monkeypatch.setenv("TRADINGAGENTS_LLM_PROVIDER", "openai")
    monkeypatch.setenv("TRADINGAGENTS_DEEP_THINK_LLM", "gpt-x")
    assert run_env_gaps() == []


def test_max_runs_per_day_must_be_at_least_one():
    with pytest.raises(SettingsError, match="TRADINGAGENTS_API_MAX_RUNS_PER_DAY"):
        Settings(api_key=KEY, database_url=URL, max_runs_per_day=0)


# --- Submit, cancel, report (service level) ----------------------------------------------------


def test_the_service_refuses_a_future_trade_date():
    with pytest.raises(RunInputError, match="in the future"):
        analysis_runs.submit(FakeConn(), request(trade_date=date(2026, 11, 18)), now=NOW, max_per_day=20)


def test_submit_refuses_when_the_server_is_not_configured(monkeypatch):
    monkeypatch.setattr(analysis_runs, "run_env_gaps", lambda: ["TRADINGAGENTS_LLM_PROVIDER"])
    with pytest.raises(NotConfiguredError) as caught:
        analysis_runs.submit(FakeConn(), request(), now=NOW, max_per_day=20)
    assert caught.value.gaps == ["TRADINGAGENTS_LLM_PROVIDER"]


def test_submit_refuses_past_the_daily_limit(monkeypatch):
    monkeypatch.setattr(store, "lock_quota", lambda conn: None)
    monkeypatch.setattr(store, "created_between", lambda conn, start, end: 3)
    with pytest.raises(DailyLimitError, match="limit of 3"):
        analysis_runs.submit(FakeConn(), request(), now=NOW, max_per_day=3)


def test_submit_counts_the_india_day_and_queues_the_run(monkeypatch):
    windows, inserted = [], {}

    def created_between(conn, start, end):
        windows.append((start, end))
        return 0

    def insert(conn, **fields):
        inserted.update(fields)
        return make_job(id=9)

    monkeypatch.setattr(store, "lock_quota", lambda conn: None)
    monkeypatch.setattr(store, "created_between", created_between)
    monkeypatch.setattr(store, "insert", insert)
    now = datetime(2026, 11, 16, 20, 0, tzinfo=UTC)  # 01:30 on 17 November in India

    job = analysis_runs.submit(FakeConn(), request(portfolio={"cash": 5}), now=now, max_per_day=20)

    assert job.id == 9
    assert windows == [(datetime(2026, 11, 17, tzinfo=IST), datetime(2026, 11, 18, tzinfo=IST))]
    assert inserted["asset_type"] == "stock"
    assert inserted["analysts"] == ("market",)
    assert inserted["portfolio"] == {"cash": 5}
    assert inserted["created_at"] == now


def test_cancel_refuses_a_run_that_has_started(monkeypatch):
    monkeypatch.setattr(store, "cancel", lambda conn, job_id, at: False)
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="running"))
    with pytest.raises(NotQueuedError, match="The run is running"):
        analysis_runs.cancel(FakeConn(), 1, now=NOW)


def test_cancel_returns_the_cancelled_run(monkeypatch):
    monkeypatch.setattr(store, "cancel", lambda conn, job_id, at: True)
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="cancelled"))
    assert analysis_runs.cancel(FakeConn(), 1, now=NOW).status == "cancelled"


def test_an_unknown_run_is_not_found(monkeypatch):
    monkeypatch.setattr(store, "get", lambda conn, job_id: None)
    with pytest.raises(RunNotFoundError):
        analysis_runs.get(FakeConn(), 99)


def test_a_report_exists_only_for_a_succeeded_run(monkeypatch):
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="failed"))
    with pytest.raises(ReportNotReadyError, match="The run is failed"):
        analysis_runs.report(FakeConn(), 1)


def test_report_returns_the_stored_text(monkeypatch):
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="succeeded"))
    monkeypatch.setattr(store, "report", lambda conn, job_id: "# Report")
    assert analysis_runs.report(FakeConn(), 1) == "# Report"


# --- Report parity with the CLI writer ---------------------------------------------------------


def test_complete_markdown_is_the_report_the_writer_saves(tmp_path):
    text = complete_markdown(_state(), "AAPL", SETTINGS)
    write_report_tree(_state(), "AAPL", tmp_path, settings=SETTINGS, html=False)
    assert (tmp_path / "complete_report.md").read_text(encoding="utf-8") == text


# --- Worker ------------------------------------------------------------------------------------


def drive(monkeypatch, run, *jobs, save_failures: int = 0) -> dict:
    """Run the worker loop over ``jobs`` and return what the store was told about each one.

    The first ``save_failures`` saves raise a connection error, as a database outage would.
    """
    told: dict[str, list] = {"succeeded": [], "failed": []}
    done = threading.Semaphore(0)
    queue = list(jobs)
    outages = {"left": save_failures}

    def claim_next(conn, at):
        return queue.pop(0) if queue else None

    def outage():
        if outages["left"]:
            outages["left"] -= 1
            raise psycopg.OperationalError("server closed the connection unexpectedly")

    def succeeded(conn, job_id, **fields):
        outage()
        told["succeeded"].append((job_id, fields))
        done.release()

    def failed(conn, job_id, **fields):
        outage()
        told["failed"].append((job_id, fields))
        done.release()

    monkeypatch.setattr(db, "connect", lambda url=None: FakeConn())
    monkeypatch.setattr(store, "fail_interrupted", lambda conn, **fields: 0)
    monkeypatch.setattr(store, "claim_next", claim_next)
    monkeypatch.setattr(store, "finish_succeeded", succeeded)
    monkeypatch.setattr(store, "finish_failed", failed)
    worker = Worker(URL, run=run, poll_seconds=0.01)
    worker.start()
    try:
        for _ in jobs:
            assert done.acquire(timeout=5)
    finally:
        worker.stop()
    return told


def test_worker_records_a_successful_run(monkeypatch):
    told = drive(monkeypatch, lambda job: RunResult("Buy", "Buy 10", "# Report"), make_job(id=4))
    job_id, fields = told["succeeded"][0]
    assert job_id == 4
    assert fields["rating"] == "Buy"
    assert fields["decision"] == "Buy 10"
    assert fields["report"] == "# Report"
    assert told["failed"] == []


def test_worker_fails_a_run_without_leaking_the_error(monkeypatch):
    def run(job):
        raise RuntimeError("key sk-live-123 rejected")

    told = drive(monkeypatch, run, make_job(id=5))
    job_id, fields = told["failed"][0]
    assert job_id == 5
    assert fields["error"] == "The analysis failed (RuntimeError). The details are in the server log."
    assert "sk-live" not in fields["error"]
    assert told["succeeded"] == []


def test_worker_carries_on_after_a_failed_run(monkeypatch):
    def run(job):
        if job.id == 1:
            raise ValueError("boom")
        return RunResult("Hold", "Hold", "# R")

    told = drive(monkeypatch, run, make_job(id=1), make_job(id=2))
    assert [job_id for job_id, _ in told["failed"]] == [1]
    assert [job_id for job_id, _ in told["succeeded"]] == [2]


def test_worker_fails_runs_left_by_a_previous_process(monkeypatch):
    seen = []

    def fail_interrupted(conn, **fields):
        seen.append(fields)
        return 2

    monkeypatch.setattr(db, "connect", lambda url=None: FakeConn())
    monkeypatch.setattr(store, "fail_interrupted", fail_interrupted)
    monkeypatch.setattr(store, "claim_next", lambda conn, at: None)
    worker = Worker(URL, run=lambda job: RunResult("", "", ""), poll_seconds=0.01)
    worker.start()
    worker.stop()
    assert seen[0]["error"] == INTERRUPTED


def test_worker_starts_even_when_the_database_is_down(monkeypatch):
    def refuse(url=None):
        raise psycopg.OperationalError("could not connect")

    monkeypatch.setattr(db, "connect", refuse)
    worker = Worker(URL, run=lambda job: RunResult("", "", ""), poll_seconds=0.01)
    worker.start()
    worker.stop()


def test_worker_reports_whether_its_thread_runs(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda url=None: FakeConn())
    monkeypatch.setattr(store, "fail_interrupted", lambda conn, **fields: 0)
    monkeypatch.setattr(store, "claim_next", lambda conn, at: None)
    worker = Worker(URL, run=lambda job: RunResult("", "", ""), poll_seconds=0.01)
    assert not worker.alive
    worker.start()
    assert worker.alive
    worker.stop()
    assert not worker.alive


def test_a_run_is_saved_once_the_database_is_back(monkeypatch):
    told = drive(monkeypatch, lambda job: RunResult("Buy", "Buy 10", "# R"), make_job(id=6), save_failures=2)
    assert [job_id for job_id, _ in told["succeeded"]] == [6]
    assert told["failed"] == []


def test_a_failed_run_is_saved_once_the_database_is_back(monkeypatch):
    def run(job):
        raise ValueError("boom")

    told = drive(monkeypatch, run, make_job(id=7), save_failures=1)
    assert [job_id for job_id, _ in told["failed"]] == [7]
    assert told["succeeded"] == []


def test_worker_does_not_retry_an_outcome_the_database_rejects(monkeypatch):
    attempts = []

    def rejected(conn, job_id, **fields):
        attempts.append(job_id)
        raise psycopg.DataError("value too long for type")

    monkeypatch.setattr(db, "connect", lambda url=None: FakeConn())
    monkeypatch.setattr(store, "finish_succeeded", rejected)
    worker = Worker(URL, run=lambda job: RunResult("Buy", "", ""), poll_seconds=0.01)
    worker._execute(make_job(id=8))
    assert attempts == [8]


def test_worker_stops_retrying_a_save_when_it_is_halted(monkeypatch):
    attempts = []
    worker = Worker(URL, run=lambda job: RunResult("Buy", "", ""), poll_seconds=0.01)

    def down(conn, job_id, **fields):
        attempts.append(job_id)
        if len(attempts) == 2:
            worker._halt.set()
        raise psycopg.OperationalError("could not connect")

    monkeypatch.setattr(db, "connect", lambda url=None: FakeConn())
    monkeypatch.setattr(store, "finish_succeeded", down)
    worker._execute(make_job(id=9))
    assert attempts == [9, 9]


# --- Routes ------------------------------------------------------------------------------------


def test_the_run_routes_need_the_api_key(client):
    assert client.post(RUNS, json=BODY).status_code == 401


def test_submit_queues_the_run_and_accepts_it(client, monkeypatch):
    inserted = {}

    def insert(conn, **fields):
        inserted.update(fields)
        return make_job(id=7)

    monkeypatch.setattr(store, "lock_quota", lambda conn: None)
    monkeypatch.setattr(store, "created_between", lambda conn, start, end: 0)
    monkeypatch.setattr(store, "insert", insert)

    response = client.post(RUNS, json=BODY, headers=AUTH)

    assert response.status_code == 202
    body = response.json()
    assert body["id"] == 7
    assert body["status"] == "queued"
    assert body["analysts"] == ["market"]
    assert inserted["analysts"] == ("market",)


def test_submit_passes_the_portfolio_on_but_does_not_echo_it(client, monkeypatch):
    inserted = {}

    def insert(conn, **fields):
        inserted.update(fields)
        return make_job(id=8)

    monkeypatch.setattr(store, "lock_quota", lambda conn: None)
    monkeypatch.setattr(store, "created_between", lambda conn, start, end: 0)
    monkeypatch.setattr(store, "insert", insert)
    body = {**BODY, "portfolio": {"cash": 5000, "currency": "INR",
                                  "positions": [{"ticker": "RELIANCE", "quantity": 10}]}}

    response = client.post(RUNS, json=body, headers=AUTH)

    assert response.status_code == 202
    assert "portfolio" not in response.json()
    assert inserted["portfolio"]["currency"] == "INR"
    assert inserted["portfolio"]["positions"][0]["ticker"] == "RELIANCE"


def test_submit_rejects_unknown_fields(client):
    response = client.post(RUNS, json={**BODY, "order": "BUY"}, headers=AUTH)
    assert response.status_code == 422


def test_submit_refuses_a_crypto_run_with_stock_only_analysts(client):
    response = client.post(RUNS, json={**BODY, "symbol": "BTC-USD", "analysts": ["market", "fundamentals"]},
                           headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_run"


def test_submit_refuses_a_future_trade_date(client):
    response = client.post(RUNS, json={**BODY, "trade_date": "2026-11-18"}, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_run"


def test_submit_reports_when_analysis_is_not_configured(client, monkeypatch):
    monkeypatch.setattr(analysis_runs, "run_env_gaps", lambda: ["TRADINGAGENTS_LLM_PROVIDER"])
    response = client.post(RUNS, json=BODY, headers=AUTH)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "analysis_not_configured"


def test_submit_reports_the_daily_limit(client, monkeypatch):
    monkeypatch.setattr(store, "lock_quota", lambda conn: None)
    monkeypatch.setattr(store, "created_between", lambda conn, start, end: 20)
    response = client.post(RUNS, json=BODY, headers=AUTH)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "daily_limit_reached"


def test_an_unknown_run_is_404(client, monkeypatch):
    monkeypatch.setattr(store, "get", lambda conn, job_id: None)
    response = client.get(f"{RUNS}/99", headers=AUTH)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "run_not_found"


def test_run_id_must_be_positive(client):
    assert client.get(f"{RUNS}/0", headers=AUTH).status_code == 422


def test_list_passes_the_filter_and_limit_through(client, monkeypatch):
    seen = {}

    def listed(conn, status, limit):
        seen.update(status=status, limit=limit)
        return [make_job(id=2), make_job(id=1)]

    monkeypatch.setattr(store, "listed", listed)
    response = client.get(f"{RUNS}?status=queued&limit=5", headers=AUTH)
    assert response.status_code == 200
    assert seen == {"status": "queued", "limit": 5}
    assert [item["id"] for item in response.json()["items"]] == [2, 1]


def test_list_rejects_an_unknown_status(client):
    assert client.get(f"{RUNS}?status=paused", headers=AUTH).status_code == 422


def test_the_report_of_an_unfinished_run_is_409(client, monkeypatch):
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="running", started_at=NOW))
    response = client.get(f"{RUNS}/1/report", headers=AUTH)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "report_not_ready"


def test_the_report_of_a_succeeded_run_is_markdown(client, monkeypatch):
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(
        status="succeeded", started_at=NOW, finished_at=NOW, rating="Buy"))
    monkeypatch.setattr(store, "report", lambda conn, job_id: "# Report\n")
    response = client.get(f"{RUNS}/1/report", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert response.text == "# Report\n"


def test_cancel_a_queued_run(client, monkeypatch):
    monkeypatch.setattr(store, "cancel", lambda conn, job_id, at: True)
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="cancelled", finished_at=NOW))
    response = client.post(f"{RUNS}/1/cancel", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_cancel_a_started_run_is_409(client, monkeypatch):
    monkeypatch.setattr(store, "cancel", lambda conn, job_id, at: False)
    monkeypatch.setattr(store, "get", lambda conn, job_id: make_job(status="running", started_at=NOW))
    response = client.post(f"{RUNS}/1/cancel", headers=AUTH)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "run_not_queued"
