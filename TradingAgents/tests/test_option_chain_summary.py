"""Option-chain summary: the stored chain as it was known at a date, through the vendor and the agent tool."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date, datetime

import pytest

from tradingagents.agents import tools
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.dataflows import router
from tradingagents.dataflows.errors import VendorNotConfiguredError
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.calendar import IST
from tradingagents.market.models import ChainSnapshot, Instrument, OptionQuote

pytestmark = pytest.mark.unit

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", None, None, None, None)
# The close of 29 Oct is 30 Oct 00:00 IST, so a capture on 29 Oct at any hour is known by it.
AS_OF = "2026-10-29"
EXPIRY = date(2026, 11, 26)
STRIKES = range(24800, 25301, 50)  # 11 strikes; 25050 is the nearest to a spot of 25040


def ist(day: int, hour: int = 10, minute: int = 0, month: int = 10) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=IST)


def quote(strike: float, side: str, *, bid: float | None = 100.0, ask: float | None = 102.0,
          ltp: float = 101.0, oi: int = 10000, iv: float | None = 12.0) -> OptionQuote:
    return OptionQuote(strike=strike, option_type=side, security_id=f"{strike:.0f}{side}", ltp=ltp,
                       average_price=None, bid=bid, bid_quantity=10, ask=ask, ask_quantity=10,
                       volume=500, previous_volume=400, oi=oi, previous_oi=900, previous_close=None,
                       iv=iv, delta=None, gamma=None, theta=None, vega=None)


def default_quotes() -> list[OptionQuote]:
    return [quote(strike, side) for strike in STRIKES for side in ("CE", "PE")]


def chain(captured: datetime, quotes: list[OptionQuote] | None = None, *, expiry: date = EXPIRY,
          spot: float | None = 25040.0) -> ChainSnapshot:
    return ChainSnapshot("IDX_I", "13", expiry, spot, captured, tuple(quotes or default_quotes()), "dhan")


def row_for(out: str, strike: str) -> list[str]:
    line = next(line for line in out.splitlines() if line.startswith(f"| {strike} |"))
    return [cell.strip() for cell in line.strip("|").split("|")]


class FakeChains:
    def __init__(self) -> None:
        self.snapshots: list[ChainSnapshot] = []


@pytest.fixture
def chains(monkeypatch) -> FakeChains:
    """Stands in for the store. Like the real readers, it honours the ``at`` cut the vendor passes."""
    fake = FakeChains()

    def stored_expiry(conn, source, segment, security_id, on_or_after, *, at=None):
        assert (source, segment, security_id) == ("dhan", "IDX_I", "13")
        expiries = [s.expiry for s in fake.snapshots
                    if s.expiry >= on_or_after and (at is None or s.captured_at <= at)]
        return min(expiries, default=None)

    def read_chain(conn, source, segment, security_id, expiry, at):
        rows = [s for s in fake.snapshots if s.expiry == expiry and s.captured_at <= at]
        return max(rows, key=lambda s: s.captured_at, default=None)

    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(postgres, "_resolve", lambda conn, symbol: NIFTY)
    monkeypatch.setattr(postgres, "stored_expiry", stored_expiry)
    monkeypatch.setattr(postgres, "read_chain", read_chain)
    return fake


def test_the_latest_capture_by_the_close_is_summarised_and_later_ones_are_not(chains):
    chains.snapshots = [
        chain(ist(28, 10), spot=24900.0),
        chain(ist(29, 15, 29), spot=25100.0),  # latest by the 29 Oct close
        chain(ist(30, 9, 30), spot=25500.0),  # after the close
    ]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert "Latest stored capture by the 2026-10-29 close: 2026-10-29 15:29 IST." in out
    assert "Spot 25,100.00; 28 days to expiry" in out
    assert "25,500" not in out
    assert "2026-10-30" not in out
    assert "earlier day" not in out


def test_a_capture_from_an_earlier_day_is_labelled(chains):
    chains.snapshots = [chain(ist(28, 15, 0))]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert "2026-10-28 15:00 IST. It was captured on an earlier day." in out


def test_an_expiry_known_only_after_the_close_is_not_chosen(chains):
    near = date(2026, 11, 5)
    chains.snapshots = [
        chain(ist(30, 9, 30), expiry=near),  # captured after the close
        chain(ist(29, 10), expiry=EXPIRY),
    ]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert "expiry 2026-11-26" in out
    assert "2026-11-05" not in out


def test_no_capture_by_the_close_says_so(chains):
    chains.snapshots = [chain(ist(30, 9, 30))]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert out.startswith("No option chain for NIFTY (IDX_I NIFTY) captured by the 2026-10-29 close is stored.")
    assert "chain-record" in out


def test_an_empty_store_says_so(chains):
    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert out.startswith("No option chain for NIFTY")


def test_the_strike_window_is_the_three_strikes_either_side_of_the_nearest_to_the_spot(chains):
    chains.snapshots = [chain(ist(29, 10))]  # spot 25040, nearest strike 25050

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    for strike in ("24,900", "24,950", "25,000", "25,050", "25,100", "25,150", "25,200"):
        assert row_for(out, strike)[0] == strike
    assert "| 24,850 |" not in out
    assert "| 25,250 |" not in out
    assert "Strikes 3 either side of the spot" in out


def test_spread_is_a_percent_of_the_mid_and_a_missing_side_is_not_filled(chains):
    quotes = default_quotes()
    quotes = [quote(25050, "CE", bid=None) if (q.strike, q.option_type) == (25050, "CE") else q for q in quotes]
    chains.snapshots = [chain(ist(29, 10), quotes)]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    cells = row_for(out, "25,050")
    # Strike, CE LTP, CE spread %, CE OI, CE IV, PE LTP, PE spread %, PE OI, PE IV, Flags
    assert cells[2] == "-"  # CE has no bid, so no spread
    assert cells[6] == "1.98"  # PE: (102 - 100) / 101 as a percent
    assert "CE one_sided" in cells[-1]
    assert "1 with a quality flag." in out


def test_atm_strike_and_iv_come_from_the_nearest_strike_with_positive_iv(chains):
    quotes = default_quotes()
    quotes = [quote(25050, "PE", iv=14.0) if (q.strike, q.option_type) == (25050, "PE") else q for q in quotes]
    chains.snapshots = [chain(ist(29, 10), quotes)]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert "ATM strike 25,050, ATM IV 13.00 (mean of 2 side(s))." in out
    assert "units are not verified on live data" in out


def test_no_positive_iv_says_so(chains):
    quotes = [quote(s, side, iv=None) for s in STRIKES for side in ("CE", "PE")]
    chains.snapshots = [chain(ist(29, 10), quotes)]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert "No positive ATM IV in this capture." in out


def test_a_missing_spot_gives_no_atm_and_shows_the_middle_of_the_chain(chains):
    chains.snapshots = [chain(ist(29, 10), spot=None)]

    out = postgres.get_option_chain_summary("NIFTY", AS_OF)

    assert "Spot -;" in out
    assert "Spot is not stored, so the ATM strike and IV are not given" in out
    assert not any(line.startswith("ATM strike") for line in out.splitlines())
    # The middle of the 11 strikes is 25,050, so the window runs from 24,900 to 25,200.
    assert row_for(out, "24,900")[0] == "24,900"
    assert row_for(out, "25,200")[0] == "25,200"
    assert "| 24,850 |" not in out


def test_the_option_chain_is_a_postgres_optional_category():
    assert router.get_category_for_method("get_option_chain_summary") == "option_chain"
    assert "option_chain" in router.OPTIONAL_CATEGORIES
    assert set(router.VENDOR_METHODS["get_option_chain_summary"]) == {"postgres"}
    assert DEFAULT_CONFIG["data_vendors"]["option_chain"] == "postgres"


def test_without_a_database_the_option_chain_degrades_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_option_chain_summary", "NIFTY", AS_OF)

    assert out.startswith("DATA_UNAVAILABLE: optional option_chain")


def test_the_tool_hides_symbol_and_trade_date_from_the_model():
    props = tools.get_option_chain_summary.tool_call_schema.model_json_schema()["properties"]

    assert "curr_date" in props
    assert "symbol" not in props
    assert "trade_date" not in props


def test_the_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_option_chain_summary.func(symbol="NIFTY", curr_date="2026-11-05", trade_date="2026-10-29")

    assert out == "routed"
    assert calls == [("get_option_chain_summary", "NIFTY", "2026-10-29")]


def test_a_bad_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    out = tools.get_option_chain_summary.func(symbol="NIFTY", curr_date="someday", trade_date="")

    assert "is not a date" in out
    assert "yyyy-mm-dd" in out
