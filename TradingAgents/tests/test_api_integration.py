"""The API service against a real database: each endpoint end to end, the migration gate and the connection."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

from api import deps  # noqa: E402
from api.main import create_app  # noqa: E402
from api.settings import Settings  # noqa: E402
from tests.db_fixtures import conn, migrated  # noqa: E402, F401  (pytest fixtures)
from tradingagents.analysis import alert_scan  # noqa: E402
from tradingagents.analysis.levels import SwingLevel  # noqa: E402
from tradingagents.analysis.patterns.events import PatternEvent  # noqa: E402
from tradingagents.analysis.patterns.registry import BREAKOUT_RETEST_V1  # noqa: E402
from tradingagents.analysis.technical import IndicatorValue  # noqa: E402
from tradingagents.market.calendar import IST, MarketCalendar  # noqa: E402
from tradingagents.market.models import Candle, Interval  # noqa: E402
from tradingagents.store import candles, instruments, migrate, watchlist  # noqa: E402
from tradingagents.store.indicators import upsert_indicators  # noqa: E402
from tradingagents.store.levels import sync_levels  # noqa: E402
from tradingagents.store.patterns import sync_events  # noqa: E402

pytestmark = pytest.mark.integration

KEY = "i" * 40
AUTH = {"Authorization": f"Bearer {KEY}"}
CAL = MarketCalendar()
SEG, SEC = "IDX_I", "13"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=IST)  # Tuesday, before the close
MON_CLOSE = datetime(2026, 11, 16, 15, 30, tzinfo=IST)
FRI = datetime(2026, 11, 13, tzinfo=IST)
YF = {"provider": "yfinance"}


def url_of(connection) -> str:
    return make_conninfo(**{**conninfo_to_dict(os.environ["TEST_DATABASE_URL"]), "dbname": connection.info.dbname})


def client_for(connection, *, now: datetime = NOW, own_connection: bool = False,
               timeout_ms: int = 30_000) -> TestClient:
    """A client on the test database; requests share the test's connection unless ``own_connection``."""
    settings = Settings(api_key=KEY, database_url=url_of(connection), statement_timeout_ms=timeout_ms)
    app = create_app(settings, calendar=CAL)
    app.dependency_overrides[deps.get_now] = lambda: now
    if not own_connection:
        app.dependency_overrides[deps.get_conn] = lambda: connection
    return TestClient(app)


def seed_nifty(connection):
    connection.execute(
        "INSERT INTO ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,"
        " display_name, lot_size, valid_from) VALUES ('dhan', 'IDX_I', '13', 'INDEX', 'NIFTY', 'NIFTY', 'Nifty 50', 1,"
        " '2026-11-01')")
    return instruments.current_instrument(connection, SEG, SEC)


def trading_days(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if CAL.sessions(SEG, day):
            days.append(day)
        day += timedelta(days=1)
    return days


DAYS = trading_days(date(2026, 10, 1), date(2026, 11, 16))


def close_on(day: date) -> float:
    return 101.0 + DAYS.index(day) % 7


def seed_candles(connection):
    candles.upsert_candles(connection, [
        Candle(SEG, SEC, Interval.D1, datetime(d.year, d.month, d.day, tzinfo=IST), close_on(d) - 1, close_on(d) + 2,
               close_on(d) - 4, close_on(d), 1000, None, "yfinance")
        for d in DAYS])


def ev(*, confirmed, anchor, invalidated=None):
    return PatternEvent("breakout", "bullish", BREAKOUT_RETEST_V1.name, BREAKOUT_RETEST_V1.version, anchor, confirmed,
                        100.0, 95.0, "a close below 95", {"level": 100.0}, invalidated)


def seed_events(connection, events):
    return sync_events(connection, "yfinance", SEG, SEC, Interval.D1, BREAKOUT_RETEST_V1, events)


def test_readiness_and_the_migration_gate(conn):  # noqa: F811
    client = client_for(conn, own_connection=True)
    pending = client.get("/ready")
    assert pending.status_code == 503
    assert pending.json() == {"status": "not_ready", "database": "ok", "migrations": "pending",
                              "worker": "not_started"}
    blocked = client.get("/api/v1/watchlist", headers=AUTH)
    assert blocked.status_code == 503 and blocked.json()["error"]["code"] == "database_not_ready"
    migrate.migrate(conn)
    assert client.get("/ready").json() == {"status": "ready", "database": "ok", "migrations": "applied",
                                            "worker": "not_started"}
    assert client.get("/api/v1/watchlist", headers=AUTH).json() == {"items": []}


def test_each_request_gets_a_connection_with_the_statement_timeout(migrated):  # noqa: F811
    settings = Settings(api_key=KEY, database_url=url_of(migrated), statement_timeout_ms=1234)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(migrated=False)))
    supplied = deps.get_conn(request, settings)
    connection = next(supplied)
    assert connection.execute("SHOW statement_timeout").fetchone()[0] == "1234ms"
    assert request.app.state.migrated
    supplied.close()
    assert connection.closed


def test_a_symbol_lists_its_current_instruments(migrated):  # noqa: F811
    seed_nifty(migrated)
    client = client_for(migrated)
    items = client.get("/api/v1/instruments", params={"symbol": "nifty"}, headers=AUTH).json()["items"]
    assert [(i["exchange_segment"], i["security_id"], i["display_name"]) for i in items] == [(SEG, SEC, "Nifty 50")]
    assert client.get("/api/v1/instruments", params={"symbol": "NOPE"}, headers=AUTH).json() == {"items": []}


def test_candles_daily_weekly_and_an_unknown_symbol(migrated):  # noqa: F811
    seed_nifty(migrated)
    seed_candles(migrated)
    client = client_for(migrated)
    week = [d for d in DAYS if date(2026, 11, 9) <= d <= date(2026, 11, 13)]
    daily = client.get("/api/v1/instruments/NIFTY/candles", headers=AUTH,
                       params={**YF, "start": "2026-11-09", "end": "2026-11-13", "limit": 50}).json()
    assert (daily["base"], daily["total"], daily["instrument"]["security_id"]) == ("1d", len(week), SEC)
    assert [b["start"] for b in daily["bars"]] == [f"{d.isoformat()}T00:00:00+05:30" for d in week]
    assert daily["bars"][-1]["close"] == close_on(week[-1])
    weekly = client.get("/api/v1/instruments/NIFTY/candles", headers=AUTH,
                        params={**YF, "timeframe": "1w", "start": "2026-10-01", "end": "2026-11-16", "limit": 2}).json()
    assert weekly["base"] == "1d" and len(weekly["bars"]) == 2 and all(b["complete"] for b in weekly["bars"])
    assert weekly["bars"][-1]["close"] == close_on(week[-1])  # the week of the 16th is still forming
    unknown = client.get("/api/v1/instruments/NOPE/candles", params={"start": "2026-11-09"}, headers=AUTH)
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "instrument_not_found"


def test_stored_indicators(migrated):  # noqa: F811
    seed_nifty(migrated)
    start = datetime(2026, 11, 16, tzinfo=IST)
    upsert_indicators(migrated, "yfinance", SEG, SEC, Interval.D1,
                      [IndicatorValue(start, "ema_20", 101.5, 20), IndicatorValue(start, "rsi_14", 55.0, 15)])
    body = client_for(migrated).get("/api/v1/instruments/NIFTY/indicators", params=YF, headers=AUTH).json()
    assert body["names"][:3] == ["ema_20", "ema_50", "ema_200"]
    assert body["rows"] == [{"start": "2026-11-16T00:00:00+05:30",
                             "values": {"ema_20": {"value": 101.5, "bars_used": 20},
                                        "rsi_14": {"value": 55.0, "bars_used": 15}}}]


def test_swing_levels_around_the_last_close(migrated):  # noqa: F811
    seed_nifty(migrated)
    seed_candles(migrated)
    pivot = datetime(2026, 10, 20, tzinfo=IST)
    known = datetime(2026, 10, 23, 15, 30, tzinfo=IST)
    sync_levels(migrated, "yfinance", SEG, SEC, Interval.D1, 3, [
        SwingLevel("low", 3, pivot, 90.0, known),
        SwingLevel("high", 3, pivot + timedelta(days=1), 120.0, known + timedelta(days=1)),
        SwingLevel("high", 3, pivot + timedelta(days=2), 104.0, known + timedelta(days=2), known + timedelta(days=5)),
    ])
    client = client_for(migrated)
    body = client.get("/api/v1/instruments/NIFTY/levels", params=YF, headers=AUTH).json()
    assert body["last_close"] == close_on(DAYS[-1])
    assert (body["nearest_support"]["price"], body["nearest_resistance"]["price"]) == (90.0, 120.0)
    assert (body["stored"], body["unbroken"]) == (3, 2)
    assert [lv["price"] for lv in body["levels"]] == [120.0, 90.0]
    every = client.get("/api/v1/instruments/NIFTY/levels", params={**YF, "include_broken": True}, headers=AUTH).json()
    assert [lv["price"] for lv in every["levels"]] == [120.0, 104.0, 90.0]


def test_pattern_events_and_their_scoreboard(migrated):  # noqa: F811
    seed_nifty(migrated)
    seed_candles(migrated)
    seed_events(migrated, [
        ev(confirmed=datetime(2026, 11, 10, 15, 30, tzinfo=IST), anchor=datetime(2026, 11, 6, tzinfo=IST)),
        ev(confirmed=MON_CLOSE, anchor=FRI, invalidated=datetime(2026, 11, 17, 10, 0, tzinfo=IST)),
    ])
    client = client_for(migrated)
    body = client.get("/api/v1/instruments/NIFTY/patterns", params=YF, headers=AUTH).json()
    assert body["stored"] == 2
    assert [(e["confirmed_at"], e["status"]) for e in body["events"]] == [
        ("2026-11-16T15:30:00+05:30", "failed"), ("2026-11-10T15:30:00+05:30", "holding")]
    assert body["events"][0]["evidence"] == {"level": 100.0} and body["events"][0]["summary"] is None
    active = client.get("/api/v1/instruments/NIFTY/patterns", params={**YF, "active": True}, headers=AUTH).json()
    assert [e["status"] for e in active["events"]] == ["holding"]
    board = client.get("/api/v1/instruments/NIFTY/pattern-scoreboard", params=YF, headers=AUTH).json()
    assert (board["events"], board["min_samples"], board["timeframe"]) == (2, 30, "1d") and board["rows"]


def test_setup_report_from_stored_data(migrated):  # noqa: F811
    seed_nifty(migrated)
    seed_candles(migrated)
    body = client_for(migrated).get("/api/v1/instruments/NIFTY/setup-report", headers=AUTH,
                                    params={**YF, "as_of": "2026-11-17T06:30:00Z"}).json()
    assert [s["key"] for s in body["sections"]] == ["technical", "futures", "options", "context"]
    assert body["as_of"] == "2026-11-17T12:00:00+05:30" and body["markdown"].startswith("# Setup report: NIFTY 1d")


def test_watch_add_list_and_remove(migrated):  # noqa: F811
    seed_nifty(migrated)
    client = client_for(migrated)
    first = client.post("/api/v1/watchlist", json={"symbol": "NIFTY", **YF}, headers=AUTH)
    assert first.status_code == 201 and first.json()["added"] == ["1d", "60m", "15m"] and first.json()["note"] is None
    again = client.post("/api/v1/watchlist", json={"symbol": "nifty", "timeframes": ["15m", "5m"], **YF},
                        headers=AUTH)
    assert again.status_code == 201 and (again.json()["added"], again.json()["already_watched"]) == (["5m"], ["15m"])
    same = client.post("/api/v1/watchlist", json={"symbol": "NIFTY", "timeframes": ["5m"], **YF}, headers=AUTH)
    assert same.status_code == 200 and same.json()["added"] == []
    items = client.get("/api/v1/watchlist", headers=AUTH).json()["items"]
    assert [w["timeframe"] for w in items] == ["15m", "1d", "5m", "60m"] and items[0]["symbol"] == "Nifty 50"
    some = client.delete("/api/v1/watchlist/NIFTY", params={**YF, "timeframe": ["15m", "5m"]}, headers=AUTH)
    assert some.json()["removed"] == 2
    assert client.delete("/api/v1/watchlist/NIFTY", params=YF, headers=AUTH).json()["removed"] == 2
    assert client.get("/api/v1/watchlist", headers=AUTH).json() == {"items": []}
    unknown = client.post("/api/v1/watchlist", json={"symbol": "NOPE"}, headers=AUTH)
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "instrument_not_found"


def test_the_scan_reports_fresh_and_stale_watches(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watchlist.add(migrated, "yfinance", inst, Interval.D1)
    seed_candles(migrated)
    fresh = client_for(migrated).post("/api/v1/alert-scans", headers=AUTH)
    assert fresh.status_code == 200
    body = fresh.json()
    assert body["all_ok"] and body["results"][0]["freshness"]["state"] == "fresh"
    assert body["scanned_at"] == "2026-11-17T12:00:00+05:30" and "no alert is sent anywhere" in body["caveat"]
    stale = client_for(migrated, now=datetime(2026, 11, 18, 12, 0, tzinfo=IST)).post(
        "/api/v1/alert-scans", json={"grace_minutes": 15, "lookback_hours": 24}, headers=AUTH).json()
    assert not stale["all_ok"] and stale["results"][0]["freshness"]["state"] == "stale"


def test_alerts_list_what_the_scan_raised(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watchlist.add(migrated, "yfinance", inst, Interval.D1)
    seed_candles(migrated)
    seed_events(migrated, [ev(confirmed=MON_CLOSE, anchor=FRI)])
    alert_scan.scan_watch(migrated, watchlist.watches(migrated)[0], inst, calendar=CAL, now=NOW,
                          detect=lambda *args, **kwargs: None)
    client = client_for(migrated)
    opened = client.get("/api/v1/alerts", headers=AUTH).json()
    assert opened["status"] == "open"
    assert [(a["symbol"], a["pattern"], a["status"], a["confirmed_at"]) for a in opened["items"]] == [
        ("Nifty 50", "breakout", "open", "2026-11-16T15:30:00+05:30")]
    assert client.get("/api/v1/alerts", params={"status": "withdrawn"}, headers=AUTH).json()["items"] == []
