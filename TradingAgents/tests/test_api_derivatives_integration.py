"""The derivatives endpoints against a real database: futures basis, chain, shortlist, OI and IV, charts and risk."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

import tests.test_futures_integration as fut  # noqa: E402
import tests.test_oi_iv_integration as oi  # noqa: E402
import tests.test_option_chart_integration as chart  # noqa: E402
import tests.test_options_shortlist_integration as short  # noqa: E402
import tests.test_risk_integration as risk  # noqa: E402
from api import deps  # noqa: E402
from api.main import create_app  # noqa: E402
from api.settings import Settings  # noqa: E402
from tests.db_fixtures import conn, migrated  # noqa: E402, F401  (pytest fixtures)
from tradingagents.analysis import futures as fx, option_chart as oc  # noqa: E402
from tradingagents.market.calendar import MarketCalendar  # noqa: E402
from tradingagents.store import instruments  # noqa: E402
from tradingagents.store.candles import upsert_candles  # noqa: E402
from tradingagents.store.chains import insert_chain  # noqa: E402

pytestmark = pytest.mark.integration

KEY = "d" * 40
AUTH = {"Authorization": f"Bearer {KEY}"}
CAL = MarketCalendar()
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)


def client_for(connection, now: datetime = NOW) -> TestClient:
    url = make_conninfo(**{**conninfo_to_dict(os.environ["TEST_DATABASE_URL"]), "dbname": connection.info.dbname})
    app = create_app(Settings(api_key=KEY, database_url=url), calendar=CAL)
    app.dependency_overrides[deps.get_conn] = lambda: connection
    app.dependency_overrides[deps.get_now] = lambda: now
    return TestClient(app)


def get(client: TestClient, path: str, **params):
    return client.get(f"/api/v1/instruments/{path}", params=params, headers=AUTH)


def test_futures_basis_newest_bar_first(migrated):  # noqa: F811
    near, following, bars = fut.load(migrated, date(2026, 11, 24), date(2026, 12, 29))
    body = get(client_for(migrated), "NIFTY/futures-basis", limit=3).json()
    assert body["skipped"] is None and body["total"] == bars and len(body["bars"]) == 3
    assert (body["near"]["security_id"], body["following"]["security_id"]) == (near.security_id, following.security_id)
    newest = body["bars"][0]
    assert newest["start"].startswith("2026-11-06") and newest["move"]["label"] == fx.LONG_BUILDUP
    assert newest["future"] - newest["spot"] == 100 + bars - 1 and body["trading_days_to_expiry"] > 0
    missing = get(client_for(migrated), "NIFTY/futures-basis", future_source="yfinance").json()
    assert missing["skipped"].startswith("no stored 1d candles") and missing["bars"] == []


def test_the_chain_around_the_spot_and_its_shortlist(migrated):  # noqa: F811
    instruments.load_instruments(migrated, [short.NIFTY], date(2026, 11, 1))
    client = client_for(migrated)
    missing = get(client, "NIFTY/option-chain")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "chain_not_found"
    insert_chain(migrated, short.SNAPSHOT)
    chain_ = get(client, "NIFTY/option-chain", strikes=1).json()
    assert (chain_["expiry"], chain_["quotes_stored"], chain_["spot"]) == ("2026-11-26", 4, 25642.8)
    assert [r["strike"] for r in chain_["rows"]] == [25600.0, 25650.0, 25700.0]
    one_sided = chain_["rows"][0]["ce"]
    assert one_sided["ask"] is None and "one_sided" in one_sided["flags"] and chain_["rows"][0]["pe"] is None
    listed = get(client, "NIFTY/option-shortlist", expiry="2026-11-26").json()
    assert (listed["eligible_total"], listed["rejected_total"], listed["days_to_expiry"]) == (2, 2, 17)
    assert listed["rejections_by_rule"]["oi"] == 1 and listed["rules"]["min_oi"] == 10_000
    assert {(c["option_type"], c["strike"]) for c in listed["eligible"]} == {("CE", 25650.0), ("PE", 25650.0)}


def test_oi_concentration_build_up_and_iv_context(migrated):  # noqa: F811
    instruments.load_instruments(migrated, [oi.NIFTY, *oi.OPTIONS], date(2026, 11, 1))
    oi._seed_history(migrated)
    insert_chain(migrated, oi._chain(oi.CURRENT, oi.CURRENT_QUOTES))
    body = get(client_for(migrated, oi.CURRENT), "NIFTY/option-oi").json()
    assert (body["expiry"], body["days_to_expiry"], body["lot_size"]) == ("2026-11-26", 17, 75)
    assert (body["calls"]["total_oi"], body["puts"]["total_oi"], body["put_call_ratio"]) == (2000, 1500, 0.75)
    assert body["calls"]["estimated_notional"] == 3_846_420_000
    assert body["build_up"]["labels"] == {fx.LONG_BUILDUP: 1, fx.SHORT_BUILDUP: 1, fx.UNCLEAR: 1}
    assert [abs(m["oi_change"]) for m in body["build_up"]["moves"]] == [500, 500, 0]
    assert body["atm_iv"] == {"strike": 25650.0, "iv": 20.5, "sides": 2}
    assert (body["iv_context"]["status"], round(body["iv_context"]["percentile"]), body["iv_context"]["samples"]) == (
        "ok", 52, 21)


def test_premium_events_are_labelled_against_the_underlying(migrated):  # noqa: F811
    instruments.load_instruments(migrated, [chart.SPOT, chart.CALL, chart.CALL_HIGH, chart.PUT, chart.BSE_CALL],
                                 date(2026, 9, 1))
    upsert_candles(migrated, chart.bars("IDX_I", "13", chart.ORIGINAL) + chart.bars("NSE_FNO", "70001", chart.ORIGINAL))
    client = client_for(migrated, chart.NOW)
    body = get(client, "NIFTY/option-chart", expiry=str(chart.EXPIRY), strike=24500, option_type="CE").json()
    assert body["skipped"] is None and (body["premium_bars"], body["underlying_bars"]) == (33, 40)
    engulfing = [c for c in body["checks"] if c["premium"]["pattern"] == "engulfing"]
    assert [(c["premium"]["direction"], c["label"]) for c in engulfing] == [("bullish", oc.AGREES)]
    assert body["contract"]["security_id"] == "70001"
    other = get(client, "NIFTY/option-chart", expiry=str(chart.EXPIRY), strike=24600, option_type="CE").json()
    assert other["skipped"] == f"no current NIFTY 24600 CE expiring {chart.EXPIRY} in the master" and not other["checks"]


def test_position_risk_uses_the_master_lot_size(migrated):  # noqa: F811
    instruments.load_instruments(migrated, [risk.CALL], date(2026, 11, 1))
    client = client_for(migrated)
    params = {"expiry": str(risk.EXPIRY), "strike": 24500, "option_type": "CE", "side": "long", "premium": 300,
              "spot": 24500, "date": risk.VALUATION}
    body = get(client, "NIFTY/option-risk", lots=2, **params).json()
    assert (body["position"]["quantity"], body["premium_risk"]["premium_value"]) == (150, 45_000)
    assert (body["premium_risk"]["breakeven"], body["days_to_expiry"], body["valuation_day"]) == (
        24_800, 20, "2026-11-06")
    assert len(body["scenarios"]) == 2 * 5 * 3 and body["premium_risk"]["max_gain"] is None
    short_call = get(client, "NIFTY/option-risk", **{**params, "side": "short"}).json()
    assert short_call["premium_risk"]["max_loss"] is None
    unknown = get(client, "NIFTY/option-risk", **{**params, "strike": 24600})
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "contract_not_found"
