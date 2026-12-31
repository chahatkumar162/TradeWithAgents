"""Cross-market closes: the newest close known by a session, through the vendor, router, and agent tool."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date

import pytest

from tradingagents.agents import tools
from tradingagents.analysis.cross_market import CAVEAT, DailyClose
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.dataflows import router
from tradingagents.dataflows.errors import VendorNotConfiguredError
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.cross_market import CROSS_SERIES
from tradingagents.store import cross_market as stored

pytestmark = pytest.mark.unit

AS_OF = "2026-11-19"
SOURCE = "yahoo"
NASDAQ = "nasdaq_composite"
WTI = "crude_wti"
EARLIER = date(2026, 11, 17)
PREVIOUS = date(2026, 11, 18)
ON_AS_OF_DAY = date(2026, 11, 19)
NASDAQ_ROW = (
    "| Nasdaq Composite (index points) | United States | current | 2026-11-18 | 23,900.00 | +0.42% | 1 "
    "| unverified | yahoo |"
)


def close(key: str, day: date, value: float) -> DailyClose:
    return DailyClose(key, day, value, SOURCE)


class FakeStore:
    def __init__(self) -> None:
        self.closes: list[DailyClose] = []


@pytest.fixture
def store(monkeypatch) -> FakeStore:
    fake = FakeStore()

    def read_closes(conn, *, trade_before):
        return [row for row in fake.closes if row.trade_date < trade_before]

    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(stored, "read_closes", read_closes)
    return fake


def test_a_close_dated_on_the_session_day_is_not_used(store):
    store.closes = [
        close(NASDAQ, EARLIER, 23_800.0),
        close(NASDAQ, PREVIOUS, 23_900.0),
        close(NASDAQ, ON_AS_OF_DAY, 24_000.0),
    ]

    out = postgres.get_cross_market(AS_OF)

    assert NASDAQ_ROW in out
    assert "24,000" not in out


def test_the_move_is_against_the_close_before_the_latest(store):
    store.closes = [close(NASDAQ, EARLIER, 23_800.0), close(NASDAQ, PREVIOUS, 23_900.0)]

    out = postgres.get_cross_market(AS_OF)

    assert NASDAQ_ROW in out


def test_a_close_more_than_four_days_old_is_labelled_stale(store):
    store.closes = [close(NASDAQ, date(2026, 11, 10), 23_000.0)]

    out = postgres.get_cross_market(AS_OF)

    assert (
        "| Nasdaq Composite (index points) | United States | stale | 2026-11-10 | 23,000.00 | - | 9 "
        "| unverified | yahoo |"
    ) in out


def test_a_series_with_no_close_known_is_listed_as_none(store):
    store.closes = [close(NASDAQ, PREVIOUS, 23_900.0)]

    out = postgres.get_cross_market(AS_OF)

    assert (
        "| WTI crude, front month (US dollars per barrel) | NYMEX | none | - | - | - | - | unverified | - |"
    ) in out


def test_every_series_is_listed_once_unverified_and_the_caveat_is_given(store):
    store.closes = [close(NASDAQ, PREVIOUS, 23_900.0)]

    out = postgres.get_cross_market(AS_OF)

    rows = [line for line in out.splitlines() if line.startswith(tuple(f"| {s.label}" for s in CROSS_SERIES))]
    assert len(rows) == len(CROSS_SERIES)
    assert "| verified |" not in out
    assert CAVEAT in out


def test_nothing_stored_before_the_session_says_so(store):
    store.closes = [close(NASDAQ, ON_AS_OF_DAY, 24_000.0)]

    out = postgres.get_cross_market(AS_OF)

    assert out == (
        "No cross-market close for a trading day before 2026-11-19 is stored. "
        "Closes are loaded with `cross-market-fetch`."
    )


def test_without_a_database_the_closes_degrade_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_cross_market", AS_OF)

    assert out.startswith("DATA_UNAVAILABLE: optional cross_market")


def test_the_cross_market_closes_are_a_postgres_optional_category():
    assert router.get_category_for_method("get_cross_market") == "cross_market"
    assert "cross_market" in router.OPTIONAL_CATEGORIES
    assert set(router.VENDOR_METHODS["get_cross_market"]) == {"postgres"}
    assert DEFAULT_CONFIG["data_vendors"]["cross_market"] == "postgres"


def test_the_tool_takes_no_symbol_and_hides_trade_date_from_the_model():
    props = tools.get_cross_market.tool_call_schema.model_json_schema()["properties"]

    assert "curr_date" in props
    assert "symbol" not in props
    assert "trade_date" not in props


def test_the_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_cross_market.func(curr_date="2026-11-20", trade_date="2026-11-19")

    assert out == "routed"
    assert calls == [("get_cross_market", "2026-11-19")]


def test_a_bad_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    out = tools.get_cross_market.func(curr_date="someday", trade_date="")

    assert out == "curr_date 'someday' is not a date; give it as yyyy-mm-dd"
