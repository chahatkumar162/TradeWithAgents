"""Chart-structure tools: stored pattern events and swing levels, as they were known at the analysis date."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date, datetime

import pandas as pd
import pytest

from tradingagents.agents import tools
from tradingagents.analysis.levels import SwingLevel
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.dataflows import router
from tradingagents.dataflows.errors import NoMarketDataError, VendorNotConfiguredError
from tradingagents.dataflows.vendors import postgres
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.market.calendar import IST
from tradingagents.market.models import Instrument, Interval

pytestmark = pytest.mark.unit

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", None, None, None, None)
# A bar of 29 Oct is known from its close, which is 30 Oct 00:00 IST.
AS_OF = "2026-10-29"


def at(year: int, month: int, day: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, 0, minute, tzinfo=IST)


def event(confirmed: datetime, invalidated: datetime | None = None, pattern: str = "double_bottom") -> PatternEvent:
    return PatternEvent(
        pattern=pattern,
        direction="bullish",
        detector="double_bottom",
        detector_version="v1",
        anchor_start=confirmed,
        confirmed_at=confirmed,
        price=24800.0,
        invalidation_price=24650.0,
        invalidation_rule="close below the trough",
        invalidated_at=invalidated,
    )


def level(kind: str, window: int, pivot: datetime, price: float, confirmed: datetime,
          broken: datetime | None = None) -> SwingLevel:
    return SwingLevel(kind=kind, window=window, pivot_start=pivot, price=price,
                      confirmed_at=confirmed, broken_at=broken)


class FakeStore:
    """Rows the vendor reads. Like the real readers, events and levels are not masked by the store
    beyond what the reader itself does; the vendor must apply the as-of cut and failure status."""

    def __init__(self) -> None:
        self.events: list[PatternEvent] = []
        self.levels: list[SwingLevel] = []
        self.closes: list[tuple[date, float]] = []
        self.daily_reads: list[date] = []


@pytest.fixture
def store(monkeypatch) -> FakeStore:
    fake = FakeStore()

    def read_events(conn, source, segment, security_id, timeframe, known_by=None):
        assert timeframe == Interval.D1
        return [e for e in fake.events if known_by is None or e.confirmed_at <= known_by]

    def read_levels(conn, source, segment, security_id, timeframe, window=None):
        assert timeframe == Interval.D1
        return list(fake.levels)

    def read_daily(symbol, first, last):
        fake.daily_reads.append(last)
        rows = [(d, c) for d, c in fake.closes if first <= d <= last]
        if not rows:
            raise NoMarketDataError(symbol, "NIFTY", "no stored daily candles")
        return pd.DataFrame({"Date": [pd.Timestamp(d) for d, _ in rows], "Close": [c for _, c in rows]})

    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(postgres, "_resolve", lambda conn, symbol: NIFTY)
    monkeypatch.setattr(postgres, "candle_sources", lambda: ["yfinance"])
    monkeypatch.setattr(postgres, "read_events", read_events)
    monkeypatch.setattr(postgres, "read_levels", read_levels)
    monkeypatch.setattr(postgres, "read_daily", read_daily)
    return fake


def test_events_confirmed_by_the_as_of_close_are_listed_and_later_ones_are_not(store):
    store.events = [
        event(at(2026, 10, 30), pattern="double_bottom"),  # confirmed at the 29 Oct close
        event(at(2026, 10, 30, minute=1), pattern="breakout"),  # one minute after it
    ]

    out = postgres.get_pattern_events("NIFTY", AS_OF)

    assert "double_bottom" in out
    assert "breakout" not in out
    assert "1 known" in out


def test_a_failure_after_the_as_of_close_shows_as_holding(store):
    store.events = [event(at(2026, 10, 27), invalidated=at(2026, 11, 2))]

    out = postgres.get_pattern_events("NIFTY", AS_OF)

    assert "holding" in out
    assert "2026-11-02" not in out
    assert "failed" not in out


def test_a_failure_known_by_the_as_of_close_is_reported(store):
    store.events = [event(at(2026, 10, 27), invalidated=at(2026, 10, 30))]

    out = postgres.get_pattern_events("NIFTY", AS_OF)

    assert "failed 2026-10-30 00:00" in out
    assert "holding" not in out


def test_no_stored_events_says_the_table_may_not_have_been_computed(store):
    out = postgres.get_pattern_events("NIFTY", AS_OF)

    assert out.startswith("No pattern events")
    assert "patterns-compute" in out


def test_only_levels_confirmed_and_unbroken_at_the_as_of_close_are_listed(store):
    store.closes = [(date(2026, 10, 29), 24900.0)]
    store.levels = [
        level("high", 3, at(2026, 10, 20), 25100.0, confirmed=at(2026, 10, 23)),  # active
        level("low", 3, at(2026, 10, 12), 24800.0, confirmed=at(2026, 10, 15), broken=at(2026, 10, 28)),
        level("low", 8, at(2026, 10, 22), 24700.0, confirmed=at(2026, 10, 25), broken=at(2026, 11, 3)),
        level("high", 3, at(2026, 10, 28), 25300.0, confirmed=at(2026, 10, 31)),  # confirmed after the cut
    ]

    out = postgres.get_swing_levels("NIFTY", AS_OF)

    assert "25100.00" in out
    assert "24700.00" in out  # broken on 3 Nov, which is not yet known on 29 Oct
    assert "24800.00" not in out  # broken on 28 Oct, before the cut
    assert "25300.00" not in out
    assert "2026-11-03" not in out


def test_nearest_levels_are_placed_against_the_last_close_on_or_before_the_as_of_date(store):
    store.closes = [(date(2026, 10, 28), 24850.0), (date(2026, 10, 29), 24900.0), (date(2026, 11, 2), 25500.0)]
    store.levels = [
        level("high", 3, at(2026, 10, 20), 25100.0, confirmed=at(2026, 10, 23)),
        level("low", 8, at(2026, 10, 22), 24700.0, confirmed=at(2026, 10, 25), broken=at(2026, 11, 3)),
    ]

    out = postgres.get_swing_levels("NIFTY", AS_OF)

    assert "Reference: last stored close 24900.00 on 2026-10-29." in out
    assert ("Nearest support: 24700.00 (window 8, confirmed 2026-10-25 00:00). "
            "Nearest resistance: 25100.00 (window 3, confirmed 2026-10-23 00:00).") in out
    assert "25500" not in out
    assert max(store.daily_reads) <= date(2026, 10, 29)


def test_without_a_stored_close_levels_are_listed_but_not_placed(store):
    store.levels = [level("high", 3, at(2026, 10, 20), 25100.0, confirmed=at(2026, 10, 23))]

    out = postgres.get_swing_levels("NIFTY", AS_OF)

    assert "No stored daily close" in out
    assert "25100.00" in out
    assert "n/a" in out


def test_when_every_level_was_broken_by_the_cut_none_are_listed(store):
    store.closes = [(date(2026, 10, 29), 24900.0)]
    store.levels = [level("high", 3, at(2026, 10, 20), 25100.0, confirmed=at(2026, 10, 23), broken=at(2026, 10, 27))]

    out = postgres.get_swing_levels("NIFTY", AS_OF)

    assert "No level was still unbroken" in out


def test_no_stored_levels_says_the_table_may_not_have_been_computed(store):
    out = postgres.get_swing_levels("NIFTY", AS_OF)

    assert out.startswith("No swing levels")
    assert "levels-compute" in out


def test_a_run_time_cut_lists_only_events_confirmed_by_that_moment(store):
    run_at = datetime(2026, 10, 29, 10, 15, tzinfo=IST)
    store.events = [
        event(datetime(2026, 10, 29, 9, 0, tzinfo=IST), pattern="double_bottom"),
        event(datetime(2026, 10, 29, 10, 30, tzinfo=IST), pattern="breakout"),
    ]

    out = postgres.get_pattern_events("NIFTY", "2026-10-29", at=run_at)

    assert "double_bottom" in out
    assert "breakout" not in out


def test_a_run_time_cut_places_levels_against_the_close_before_the_run_day(store):
    run_at = datetime(2026, 10, 29, 10, 15, tzinfo=IST)  # the 29 Oct close is not known yet
    store.closes = [(date(2026, 10, 28), 24850.0), (date(2026, 10, 29), 24900.0)]
    store.levels = [
        level("high", 3, at(2026, 10, 20), 25100.0, confirmed=datetime(2026, 10, 29, 9, 0, tzinfo=IST)),
        level("low", 3, at(2026, 10, 21), 24600.0, confirmed=datetime(2026, 10, 29, 10, 30, tzinfo=IST)),
    ]

    out = postgres.get_swing_levels("NIFTY", "2026-10-29", at=run_at)

    assert "Reference: last stored close 24850.00 on 2026-10-28." in out
    assert "25100.00" in out
    assert "24600.00" not in out
    assert max(store.daily_reads) <= date(2026, 10, 28)


@pytest.mark.parametrize("value", ["max", "2h", "weekly"])
def test_unknown_or_unbounded_timeframes_are_refused(value):
    with pytest.raises(ValueError, match="is not one of"):
        postgres.parse_timeframe(value)


def test_timeframe_defaults_to_daily_and_is_case_insensitive():
    assert postgres.parse_timeframe(None) is Interval.D1
    assert postgres.parse_timeframe("") is Interval.D1
    assert postgres.parse_timeframe(" 60M ") == Interval("60m")


def test_chart_structure_is_an_optional_postgres_category():
    assert router.get_category_for_method("get_pattern_events") == "chart_structure"
    assert router.get_category_for_method("get_swing_levels") == "chart_structure"
    assert "chart_structure" in router.OPTIONAL_CATEGORIES
    assert set(router.VENDOR_METHODS["get_pattern_events"]) == {"postgres"}
    assert set(router.VENDOR_METHODS["get_swing_levels"]) == {"postgres"}
    assert DEFAULT_CONFIG["data_vendors"]["chart_structure"] == "postgres"


def test_without_a_database_the_optional_category_degrades_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_swing_levels", "NIFTY", AS_OF, "1d")

    assert out.startswith("DATA_UNAVAILABLE: optional chart_structure")


def test_the_tools_take_symbol_and_trade_date_from_state_not_from_the_model():
    for tool in (tools.get_pattern_events, tools.get_swing_levels):
        props = tool.tool_call_schema.model_json_schema()["properties"]
        assert "curr_date" in props
        assert "timeframe" in props
        assert "symbol" not in props
        assert "trade_date" not in props


def test_the_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_pattern_events.func(symbol="NIFTY", curr_date="2026-11-05", timeframe="1d",
                                        trade_date="2026-10-29")

    assert out == "routed"
    assert calls == [("get_pattern_events", "NIFTY", "2026-10-29", "1d")]


def test_a_bad_timeframe_or_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    assert "is not one of" in tools.get_swing_levels.func(symbol="NIFTY", curr_date="2026-10-29",
                                                          timeframe="max", trade_date="")
    assert "yyyy-mm-dd" in tools.get_pattern_events.func(symbol="NIFTY", curr_date="someday", trade_date="")
