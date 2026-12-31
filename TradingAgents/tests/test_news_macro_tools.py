"""News scope and Indian macro through the vendor, router, and agent tools, with no database."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime

import pytest

from tradingagents.agents import tools
from tradingagents.context import news
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.dataflows import router
from tradingagents.dataflows.errors import VendorNotConfiguredError
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.constituents import Constituent, WeightPeriod
from tradingagents.market.macro import MacroRelease
from tradingagents.store import constituents as stored_weights
from tradingagents.store import macro as stored_macro
from tradingagents.store import news as stored_news

pytestmark = pytest.mark.unit

AS_OF = "2026-11-20"
TRADE_DAY = "2026-11-19"


def headline(title: str, published: datetime, *, entities: tuple[str, ...] = (),
             retrieved: datetime | None = None) -> news.NewsItem:
    link = "https://example.com/" + title.lower().replace(" ", "-")
    return news.NewsItem(
        url=link,
        title=title,
        source="Mint",
        region="india",
        published_ts=published,
        retrieved_ts=retrieved or published,
        dedupe_key=news.dedupe_key(link),
        entities=entities,
        events=(),
        sectors=(),
    )


def release(series: str, period: date, released_on: date, value: float) -> MacroRelease:
    return MacroRelease(series, period, released_on, value, "RBI", "Policy")


@pytest.fixture
def connected(monkeypatch):
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(object()))


@pytest.fixture
def pool(monkeypatch, connected) -> list[news.NewsItem]:
    items: list[news.NewsItem] = []

    def recent_items(conn, *, as_of, region=None, limit=20, since=None):
        kept = [
            item for item in items
            if item.published_ts < as_of
            and item.retrieved_ts < as_of
            and (since is None or item.published_ts >= since)
        ]
        return kept[:limit]

    monkeypatch.setattr(stored_news, "recent_items", recent_items)
    return items


@pytest.fixture
def weights(monkeypatch, connected) -> list[WeightPeriod]:
    periods: list[WeightPeriod] = []
    monkeypatch.setattr(stored_weights, "weight_periods", lambda conn, symbol: periods)
    return periods


@pytest.fixture
def releases(monkeypatch, connected) -> list[MacroRelease]:
    rows: list[MacroRelease] = []

    def read_macro(conn, *, released_before):
        return [row for row in rows if row.released_on < released_before]

    monkeypatch.setattr(stored_macro, "read_macro", read_macro)
    return rows


# News scope


def test_a_headline_published_on_the_session_day_is_not_used(pool):
    pool.append(headline("TCS shares rise after Q2 results", datetime(2026, 11, 18, 4, 30, tzinfo=UTC)))
    pool.append(headline("TCS shares fall on guidance cut", datetime(2026, 11, 20, 4, 0, tzinfo=UTC)))

    out = postgres.get_news_scope("TCS", "stock", None, None, AS_OF)

    assert "TCS shares rise after Q2 results" in out
    assert "guidance cut" not in out


def test_a_headline_retrieved_on_the_session_day_is_not_used(pool):
    pool.append(headline(
        "TCS wins large deal",
        datetime(2026, 11, 18, 4, 30, tzinfo=UTC),
        retrieved=datetime(2026, 11, 20, 6, 0, tzinfo=UTC),
    ))

    out = postgres.get_news_scope("TCS", "stock", None, None, AS_OF)

    assert "wins large deal" not in out


def test_a_headline_older_than_the_horizon_is_left_out(pool):
    pool.append(headline("TCS shares slide on margin worry", datetime(2026, 11, 10, 4, 30, tzinfo=UTC)))

    out = postgres.get_news_scope("TCS", "stock", None, None, AS_OF)

    assert "margin worry" not in out


def test_a_headline_in_scope_is_listed_with_its_ist_time_source_and_entity_count(pool):
    pool.append(headline(
        "TCS shares rise after Q2 results",
        datetime(2026, 11, 19, 10, 0, tzinfo=UTC),
        entities=("TCS",),
    ))

    out = postgres.get_news_scope("TCS", "stock", None, None, AS_OF)

    assert "| 2026-11-19 15:30 |" in out
    assert "| Mint |" in out
    assert "| india | TCS | 1 |" in out


def test_the_header_gives_the_moment_the_scope_is_known_by(pool):
    out = postgres.get_news_scope("TCS", "stock", None, None, AS_OF)

    assert out.startswith("## News scope for TCS (stock), known by 2026-11-20 00:00 IST")


def test_an_instrument_that_cannot_be_used_is_reported_as_text(pool):
    out = postgres.get_news_scope("TCS", "bond", None, None, AS_OF)

    assert out.startswith("News scope not built: ")


def test_a_focus_word_that_names_no_topic_is_said_so(pool):
    out = postgres.get_news_scope("TCS", "stock", None, "zzqx", AS_OF)

    assert "No focus word matched a topic" in out


def test_index_constituents_come_from_the_weights_in_force_on_the_day(pool, weights):
    weights.append(WeightPeriod(
        date(2026, 10, 1), None, "NSE", "factsheet",
        (Constituent("HDFCBANK", 40.0), Constituent("TCS", 30.0), Constituent("INFY", 30.0)),
    ))

    out = postgres.get_news_scope("NIFTY", "index", None, None, AS_OF)

    assert "| HDFCBANK | constituent" in out


def test_a_rebalance_from_after_the_session_day_is_not_used(pool, weights):
    weights.append(WeightPeriod(
        date(2026, 12, 1), None, "NSE", "factsheet",
        (Constituent("HDFCBANK", 40.0), Constituent("TCS", 30.0), Constituent("INFY", 30.0)),
    ))

    out = postgres.get_news_scope("NIFTY", "index", None, None, AS_OF)

    assert "| HDFCBANK |" not in out


def test_only_an_index_reads_the_stored_weights(pool, monkeypatch):
    monkeypatch.setattr(stored_weights, "weight_periods", lambda conn, symbol: pytest.fail("weights must not be read"))

    postgres.get_news_scope("TCS", "stock", None, None, AS_OF)


def test_the_news_scope_tool_hides_the_symbol_and_trade_date_from_the_model():
    props = tools.get_news_scope.tool_call_schema.model_json_schema()["properties"]

    assert {"curr_date", "sector"} <= props.keys()
    assert "focus" not in props
    assert "instrument" not in props
    assert "instrument_type" not in props
    assert "symbol" not in props
    assert "trade_date" not in props


def test_the_news_scope_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_news_scope.func(symbol="TCS", instrument_type="stock", curr_date=AS_OF, trade_date=TRADE_DAY)

    assert out == "routed"
    assert calls == [("get_news_scope", "TCS", "stock", None, None, TRADE_DAY)]


def test_a_bad_news_scope_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    out = tools.get_news_scope.func(symbol="TCS", instrument_type="stock", curr_date="someday", trade_date="")

    assert out == "curr_date 'someday' is not a date; give it as yyyy-mm-dd"


# Indian macro


def test_a_figure_released_on_the_session_day_is_not_used(releases):
    releases.append(release("repo_rate", date(2026, 10, 1), date(2026, 10, 1), 5.25))
    releases.append(release("cpi_headline_yoy", date(2026, 9, 30), date(2026, 10, 12), 1.54))
    releases.append(release("cpi_headline_yoy", date(2026, 10, 31), date(2026, 11, 20), 9.99))

    out = postgres.get_indian_macro(AS_OF)

    assert "| 2026-09-30 | 1.54 | 2026-10-12 |" in out
    assert "9.99" not in out


def test_a_reading_shows_its_label_period_value_age_and_source(releases):
    releases.append(release("repo_rate", date(2026, 10, 1), date(2026, 10, 1), 5.25))

    out = postgres.get_indian_macro(AS_OF)

    assert "| RBI policy repo rate (percent) | 2026-10-01 | 5.25 | 2026-10-01 | 50 | 1 | RBI Policy |" in out


def test_a_revised_figure_shows_the_latest_value_and_the_revisions_known(releases):
    releases.append(release("cpi_headline_yoy", date(2026, 9, 30), date(2026, 10, 12), 1.54))
    releases.append(release("cpi_headline_yoy", date(2026, 9, 30), date(2026, 11, 12), 1.60))

    out = postgres.get_indian_macro(AS_OF)

    assert "| 2026-09-30 | 1.60 | 2026-11-12 | 8 | 2 | RBI Policy |" in out


def test_a_series_with_no_release_known_is_listed_as_missing(releases):
    releases.append(release("repo_rate", date(2026, 10, 1), date(2026, 10, 1), 5.25))

    out = postgres.get_indian_macro(AS_OF)

    assert "No release known by then for: cpi_headline_yoy, gdp_growth_yoy, gsec_10y_yield." in out


def test_nothing_released_before_the_session_says_so(releases):
    releases.append(release("repo_rate", date(2026, 11, 1), date(2026, 11, 20), 5.25))

    out = postgres.get_indian_macro(AS_OF)

    assert out == (
        "No Indian macro figure released before 2026-11-20 is stored. "
        "Official figures are loaded with `macro-load`."
    )


def test_the_indian_macro_tool_hides_trade_date_from_the_model():
    props = tools.get_indian_macro.tool_call_schema.model_json_schema()["properties"]

    assert set(props) == {"curr_date"}


def test_the_indian_macro_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_indian_macro.func(curr_date=AS_OF, trade_date=TRADE_DAY)

    assert out == "routed"
    assert calls == [("get_indian_macro", TRADE_DAY)]


def test_a_bad_macro_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    out = tools.get_indian_macro.func(curr_date="someday", trade_date="")

    assert out == "curr_date 'someday' is not a date; give it as yyyy-mm-dd"


# Router and config


def test_the_news_scope_and_indian_macro_are_postgres_optional_categories():
    assert router.get_category_for_method("get_news_scope") == "news_scope"
    assert router.get_category_for_method("get_indian_macro") == "indian_macro"
    assert {"news_scope", "indian_macro"} <= router.OPTIONAL_CATEGORIES
    assert set(router.VENDOR_METHODS["get_news_scope"]) == {"postgres"}
    assert set(router.VENDOR_METHODS["get_indian_macro"]) == {"postgres"}
    assert DEFAULT_CONFIG["data_vendors"]["news_scope"] == "postgres"
    assert DEFAULT_CONFIG["data_vendors"]["indian_macro"] == "postgres"


def test_without_a_database_the_news_scope_degrades_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_news_scope", "TCS", "stock", None, None, AS_OF)

    assert out.startswith("DATA_UNAVAILABLE: optional news_scope")


def test_without_a_database_the_indian_macro_degrades_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_indian_macro", AS_OF)

    assert out.startswith("DATA_UNAVAILABLE: optional indian_macro")
