"""The API service without a database: auth, request ids, the error shape, settings, logs and input checks."""

from __future__ import annotations

import json
import logging

import psycopg
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from api import deps  # noqa: E402
from api.log import JsonFormatter  # noqa: E402
from api.main import create_app  # noqa: E402
from api.security import require_api_key  # noqa: E402
from api.settings import Settings, SettingsError  # noqa: E402
from tradingagents.analysis.patterns.registry import DETECTORS  # noqa: E402
from tradingagents.market.calendar import MarketCalendar  # noqa: E402
from tradingagents.store import db, migrate  # noqa: E402

pytestmark = pytest.mark.unit

KEY = "k" * 40
URL = "postgresql://ta:s3cret-pw@db.invalid:5432/ta"
AUTH = {"Authorization": f"Bearer {KEY}"}
CAL = MarketCalendar()


@pytest.fixture
def app():
    return create_app(Settings(api_key=KEY, database_url=URL), calendar=CAL)


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def no_db(app):
    """Endpoints get a placeholder connection; for tests that fail before any query."""
    app.dependency_overrides[deps.get_conn] = lambda: object()


def database_down(monkeypatch):
    def refuse(*args, **kwargs):
        raise psycopg.OperationalError(f'connection to "db.invalid" failed: {URL} password s3cret-pw rejected')

    monkeypatch.setattr(db, "connect", refuse)


class FakeWorker:
    """Stands in for the analysis worker, which only reports whether its thread is alive."""

    def __init__(self, alive: bool):
        self.alive = alive


class _Closed:
    """A connection stand-in for the readiness probe, which only opens and closes one."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_health_needs_no_key_and_returns_a_request_id(client):
    response = client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert len(response.headers["X-Request-ID"]) == 32


def test_v1_needs_the_api_key(client):
    missing = client.get("/api/v1/pattern-detectors")
    assert missing.status_code == 401 and missing.headers["WWW-Authenticate"] == "Bearer"
    assert missing.json()["error"]["code"] == "unauthorized"
    wrong = client.get("/api/v1/pattern-detectors", headers={"Authorization": "Bearer " + "x" * 40})
    assert wrong.status_code == 401
    assert client.get("/api/v1/pattern-detectors", headers=AUTH).status_code == 200


def test_a_safe_request_id_is_kept_and_an_unsafe_one_replaced(client):
    kept = client.get("/health", headers={"X-Request-ID": "trace-42.a_b"})
    assert kept.headers["X-Request-ID"] == "trace-42.a_b"
    replaced = client.get("/health", headers={"X-Request-ID": "two words"})
    assert replaced.headers["X-Request-ID"] != "two words" and len(replaced.headers["X-Request-ID"]) == 32


def test_detectors_list_the_registry(client):
    items = client.get("/api/v1/pattern-detectors", headers=AUTH).json()["items"]
    assert [(d["name"], d["version"]) for d in items] == sorted(DETECTORS)
    first = DETECTORS[(items[0]["name"], items[0]["version"])]
    assert items[0]["params_hash"] == first.params_hash and items[0]["params"] == dict(first.params)


def test_invalid_input_uses_the_error_shape_without_echoing_it(client, no_db):
    response = client.get("/api/v1/alerts", params={"status": "<b>bogus</b>"}, headers=AUTH)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["request_id"] == response.headers["X-Request-ID"]
    assert error["details"][0]["loc"] == ["query", "status"]
    assert "bogus" not in response.text


def test_unknown_paths_use_the_error_shape(client):
    response = client.get("/api/v1/nowhere", headers=AUTH)
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


def test_symbols_are_checked(client, no_db):
    response = client.get("/api/v1/instruments/%3Cscript%3E/patterns", headers=AUTH)
    assert response.status_code == 422 and response.json()["error"]["details"][0]["loc"] == ["path", "symbol"]


def test_a_database_outage_is_503_without_the_url(client, monkeypatch, caplog):
    database_down(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="api.deps"):
        response = client.get("/api/v1/watchlist", headers=AUTH)
    assert response.status_code == 503 and response.json()["error"]["code"] == "database_unavailable"
    assert "s3cret-pw" not in response.text and "db.invalid" not in response.text
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "database connection failed" in logged and "s3cret-pw" not in logged


def test_readiness_reports_an_unreachable_database(client, monkeypatch):
    database_down(monkeypatch)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "database": "unavailable", "migrations": "unknown",
                               "worker": "not_started"}


@pytest.mark.parametrize("worker, state", [(None, "not_started"), (FakeWorker(alive=True), "running"),
                                           (FakeWorker(alive=False), "stopped")])
def test_readiness_reports_the_worker_without_changing_the_status(app, client, monkeypatch, worker, state):
    monkeypatch.setattr(db, "connect", lambda *args, **kwargs: _Closed())
    monkeypatch.setattr(migrate, "status", lambda conn: [])
    app.state.worker = worker
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok", "migrations": "applied", "worker": state}


@pytest.mark.parametrize("error, status, code", [
    (psycopg.errors.QueryCanceled("canceling statement due to statement timeout"), 503, "database_timeout"),
    (psycopg.errors.UndefinedTable('relation "ops.watchlist" does not exist'), 503, "database_not_ready"),
    (psycopg.OperationalError("server closed the connection"), 503, "database_unavailable"),
    (psycopg.errors.DataError(f"bad value near {URL}"), 500, "database_error"),
])
def test_database_errors_become_status_codes_without_their_text(app, client, error, status, code):
    def failing():
        raise error

    app.dependency_overrides[deps.get_conn] = failing
    response = client.get("/api/v1/watchlist", headers=AUTH)
    assert response.status_code == status and response.json()["error"]["code"] == code
    assert str(error) not in response.text


def test_unexpected_errors_are_500_without_detail(app):
    def boom():
        raise RuntimeError("internal detail s3cret-pw")

    app.dependency_overrides[require_api_key] = boom
    response = TestClient(app, raise_server_exceptions=False).get("/api/v1/pattern-detectors")
    assert response.status_code == 500
    body = response.json()["error"]
    assert body["code"] == "internal_error" and "s3cret" not in response.text
    assert response.headers["X-Request-ID"] == body["request_id"]


def test_only_one_alert_scan_runs_at_a_time(app, client, no_db):
    app.state.scan_lock.acquire()
    try:
        response = client.post("/api/v1/alert-scans", headers=AUTH)
    finally:
        app.state.scan_lock.release()
    assert response.status_code == 409 and response.json()["error"]["code"] == "scan_in_progress"


def test_scan_settings_are_bounded(client, no_db):
    response = client.post("/api/v1/alert-scans", json={"grace_minutes": -1}, headers=AUTH)
    assert response.status_code == 422
    extra = client.post("/api/v1/alert-scans", json={"grace": 5}, headers=AUTH)
    assert extra.status_code == 422


def test_a_setup_report_refuses_max(client, no_db):
    response = client.get("/api/v1/instruments/NIFTY/setup-report", params={"timeframe": "max"}, headers=AUTH)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_timeframe"


def test_a_setup_report_needs_an_offset_on_as_of(client, no_db):
    response = client.get("/api/v1/instruments/NIFTY/setup-report", params={"as_of": "2026-11-20T09:00"},
                          headers=AUTH)
    assert response.status_code == 422


def test_candles_refuse_a_range_that_ends_before_it_starts(client, no_db):
    response = client.get("/api/v1/instruments/NIFTY/candles", params={"start": "2026-11-10", "end": "2026-11-01"},
                          headers=AUTH)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_range"


def test_watching_needs_fetchable_timeframes(client, no_db):
    response = client.post("/api/v1/watchlist", json={"symbol": "NIFTY", "timeframes": ["2m"]}, headers=AUTH)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_timeframe" and "'2m' is not a fetchable timeframe" in error["message"]


RISK = {"expiry": "2026-11-26", "strike": 24500, "option_type": "CE", "side": "long", "premium": 300, "spot": 24500}


@pytest.mark.parametrize("path, params, code", [
    ("option-chart", {"expiry": "2026-11-26", "strike": 24500, "option_type": "CE", "timeframe": "1w"},
     "invalid_timeframe"),
    ("option-risk", {**RISK, "date": "2026-11-27"}, "invalid_position"),
    ("option-risk", {**RISK, "side": "flat"}, "validation_error"),
    ("option-risk", {**RISK, "option_type": "XX"}, "validation_error"),
    ("option-shortlist", {"min_days": 10, "max_days": 5}, "invalid_rules"),
    ("option-shortlist", {"min_delta": 1.5}, "validation_error"),
])
def test_derivatives_input_is_checked_before_any_query(client, no_db, path, params, code):
    response = client.get(f"/api/v1/instruments/NIFTY/{path}", params=params, headers=AUTH)
    assert response.status_code == 422 and response.json()["error"]["code"] == code


def test_the_openapi_schema_documents_the_bearer_key(client):
    schema = client.get("/openapi.json").json()
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert {"/api/v1/watchlist", "/api/v1/alert-scans", "/health", "/ready"} <= set(schema["paths"])


def test_each_request_is_logged_once_without_the_query(client, caplog):
    with caplog.at_level(logging.INFO, logger="api.access"):
        client.get("/health", params={"note": "private"}, headers={"X-Request-ID": "abc"})
    [record] = [r for r in caplog.records if r.name == "api.access"]
    assert (record.method, record.path, record.status) == ("GET", "/health", 200)
    assert "private" not in record.getMessage()


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("TRADINGAGENTS_API_KEY", KEY)
    monkeypatch.setenv("TRADINGAGENTS_API_PORT", "8123")
    settings = Settings.from_env()
    assert (settings.host, settings.port, settings.statement_timeout_ms, settings.log_level) == (
        "127.0.0.1", 8123, 30_000, "INFO")
    assert KEY not in repr(settings) and "s3cret-pw" not in repr(settings)


@pytest.mark.parametrize("name, value, message", [
    ("TRADINGAGENTS_API_KEY", "short", "at least 32 characters"),
    ("TRADINGAGENTS_API_PORT", "eighty", "whole number"),
    ("TRADINGAGENTS_API_LOG_LEVEL", "LOUD", "must be one of"),
])
def test_bad_settings_stop_the_start(monkeypatch, name, value, message):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("TRADINGAGENTS_API_KEY", KEY)
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError, match=message):
        Settings.from_env()


def test_settings_need_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TRADINGAGENTS_API_KEY", KEY)
    with pytest.raises(SettingsError, match="DATABASE_URL"):
        Settings.from_env()


def test_log_lines_are_json_with_secrets_scrubbed():
    formatter = JsonFormatter(secrets=[KEY], urls=[URL])
    record = logging.LogRecord("api", logging.ERROR, __file__, 1, "key %s at %s", (KEY, URL), None)
    line = json.loads(formatter.format(record))
    assert line["level"] == "ERROR" and line["request_id"] == "-"
    assert KEY not in line["message"] and "s3cret-pw" not in line["message"]
