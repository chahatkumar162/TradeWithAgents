"""Participant flows: the newest market-wide report known by a date, through the vendor, router, and agent tool."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date

import pytest

from tradingagents.agents import tools
from tradingagents.analysis.participants import CAVEAT
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.dataflows import router
from tradingagents.dataflows.errors import VendorNotConfiguredError
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.participants import BUCKETS, CATEGORIES, CashReport, CashRow, OiReport, OiRow
from tradingagents.store import participants as stored

pytestmark = pytest.mark.unit

AS_OF = "2026-11-19"
DAY = date(2026, 11, 19)
PREVIOUS = date(2026, 11, 18)
AFTER = date(2026, 11, 20)
CASH = CashReport(
    DAY, (CashRow("DII", 1000.5, 900.25, 100.25), CashRow("FII", 2000.0, 2500.0, -500.0))
)


def report(day: date, longs: int = 10, shorts: int = 4) -> OiReport:
    return OiReport(day, tuple(OiRow(c, b, longs, shorts) for c in CATEGORIES for b in BUCKETS))


class FakeStore:
    def __init__(self) -> None:
        self.oi: dict[date, OiReport] = {}
        self.cash: dict[date, CashReport] = {}


@pytest.fixture
def store(monkeypatch) -> FakeStore:
    fake = FakeStore()

    def latest_oi_date(conn, before=None):
        days = [d for d in fake.oi if before is None or d < before]
        return max(days, default=None)

    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(stored, "latest_oi_date", latest_oi_date)
    monkeypatch.setattr(stored, "read_oi", lambda conn, day: fake.oi.get(day))
    monkeypatch.setattr(stored, "read_cash", lambda conn, day: fake.cash.get(day))
    return fake


def test_the_newest_report_on_or_before_the_close_is_used(store):
    store.oi = {PREVIOUS: report(PREVIOUS, 6, 4), DAY: report(DAY, 10, 4), AFTER: report(AFTER, 99, 1)}

    out = postgres.get_participant_flows(AS_OF)

    assert "Trading day 2026-11-19. Change in net is against 2026-11-18." in out
    assert "| FII | future index | 10 | 4 | +6 | +4 |" in out
    assert "2026-11-20" not in out
    assert "| 99 |" not in out


def test_a_report_from_an_earlier_day_is_marked_as_such(store):
    store.oi = {PREVIOUS: report(PREVIOUS, 6, 4)}

    out = postgres.get_participant_flows(AS_OF)

    assert (
        "Trading day 2026-11-18. It is from an earlier day. "
        "No earlier day is stored, so no change in net is given."
    ) in out
    assert "| FII | future index | 6 | 4 | +2 | - |" in out


def test_every_category_and_bucket_is_shown_once_and_the_caveat_is_given(store):
    store.oi = {DAY: report(DAY)}

    out = postgres.get_participant_flows(AS_OF)

    rows = [line for line in out.splitlines() if line.startswith(("| Client |", "| DII |", "| FII |", "| Pro |"))]
    assert len(rows) == len(CATEGORIES) * len(BUCKETS)
    assert CAVEAT in out


def test_no_report_known_by_the_close_says_so(store):
    store.oi = {AFTER: report(AFTER)}

    out = postgres.get_participant_flows(AS_OF)

    assert out == (
        "No participant open interest for a trading day on or before 2026-11-19 is stored. "
        "Official participant files are loaded with `participants-oi-load`."
    )


def test_cash_is_given_only_for_the_same_day(store):
    store.oi = {DAY: report(DAY)}
    store.cash = {PREVIOUS: CashReport(PREVIOUS, CASH.rows)}

    out = postgres.get_participant_flows(AS_OF)

    assert "No cash activity is stored for 2026-11-19." in out
    assert "1,000.50" not in out


def test_the_day_cash_is_shown_in_rupee_crore(store):
    store.oi = {DAY: report(DAY)}
    store.cash = {DAY: CASH}

    out = postgres.get_participant_flows(AS_OF)

    assert "### Cash activity (Rs crore, DII and FII)" in out
    assert "| DII | 1,000.50 | 900.25 | +100.25 |" in out
    assert "| FII | 2,000.00 | 2,500.00 | -500.00 |" in out


def test_without_a_database_the_flows_degrade_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_participant_flows", AS_OF)

    assert out.startswith("DATA_UNAVAILABLE: optional participant_flows")


def test_the_participant_flows_are_a_postgres_optional_category():
    assert router.get_category_for_method("get_participant_flows") == "participant_flows"
    assert "participant_flows" in router.OPTIONAL_CATEGORIES
    assert set(router.VENDOR_METHODS["get_participant_flows"]) == {"postgres"}
    assert DEFAULT_CONFIG["data_vendors"]["participant_flows"] == "postgres"


def test_the_tool_takes_no_symbol_and_hides_trade_date_from_the_model():
    props = tools.get_participant_flows.tool_call_schema.model_json_schema()["properties"]

    assert "curr_date" in props
    assert "symbol" not in props
    assert "trade_date" not in props


def test_the_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_participant_flows.func(curr_date="2026-11-20", trade_date="2026-11-19")

    assert out == "routed"
    assert calls == [("get_participant_flows", "2026-11-19")]


def test_a_bad_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    out = tools.get_participant_flows.func(curr_date="someday", trade_date="")

    assert "is not a date" in out
    assert "yyyy-mm-dd" in out
