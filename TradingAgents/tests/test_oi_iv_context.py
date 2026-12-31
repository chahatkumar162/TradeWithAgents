"""OI and IV context: the stored chain as it was known at a date, through the vendor and the agent tool."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date, datetime, timedelta

import pytest

from tradingagents.agents import tools
from tradingagents.dataflows import router
from tradingagents.dataflows.errors import VendorNotConfiguredError
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.calendar import IST
from tradingagents.market.models import ChainSnapshot, Instrument, IvSample, OptionQuote

pytestmark = pytest.mark.unit

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", None, None, None, None)
# The close of 29 Oct is 30 Oct 00:00 IST, so a capture on 29 Oct at any hour is known by it.
AS_OF = "2026-10-29"
EXPIRY = date(2026, 11, 26)  # 28 days after 29 Oct
LOT = 75


def ist(day: int, hour: int = 10, minute: int = 0, month: int = 10) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=IST)


def quote(strike: float, side: str, *, ltp: float | None = 101.0, oi: int | None = 10000,
          iv: float | None = 12.0) -> OptionQuote:
    return OptionQuote(strike=strike, option_type=side, security_id=f"{strike:.0f}{side}", ltp=ltp,
                       average_price=None, bid=100.0, bid_quantity=10, ask=102.0, ask_quantity=10,
                       volume=500, previous_volume=400, oi=oi, previous_oi=900, previous_close=None,
                       iv=iv, delta=None, gamma=None, theta=None, vega=None)


def chain(captured: datetime, quotes: list[OptionQuote], *, expiry: date = EXPIRY,
          spot: float | None = 25040.0) -> ChainSnapshot:
    return ChainSnapshot("IDX_I", "13", expiry, spot, captured, tuple(quotes), "dhan")


def history_days(days: range) -> list[IvSample]:
    """Five captures a day on each October day, each at a tenor of 28 days, with IV 10 to 14."""
    return [IvSample(ist(d, 10 + i), date(2026, 10, d) + timedelta(days=28), iv)
            for d in days for i, iv in enumerate((10.0, 11.0, 12.0, 13.0, 14.0))]


def line_starting(out: str, prefix: str) -> str:
    return next(line for line in out.splitlines() if line.startswith(prefix))


class FakeChains:
    def __init__(self) -> None:
        self.snapshots: list[ChainSnapshot] = []
        self.history: list[IvSample] = []
        self.lot_size: int | None = LOT


@pytest.fixture
def chains(monkeypatch) -> FakeChains:
    """Stands in for the store. Like the real readers, it honours the ``at`` and ``until`` cuts the vendor passes."""
    fake = FakeChains()

    def stored_expiry(conn, source, segment, security_id, on_or_after, *, at=None):
        assert (source, segment, security_id) == ("dhan", "IDX_I", "13")
        expiries = [s.expiry for s in fake.snapshots
                    if s.expiry >= on_or_after and (at is None or s.captured_at <= at)]
        return min(expiries, default=None)

    def read_chain(conn, source, segment, security_id, expiry, at):
        rows = [s for s in fake.snapshots if s.expiry == expiry and s.captured_at <= at]
        return max(rows, key=lambda s: s.captured_at, default=None)

    def atm_iv_history(conn, source, segment, security_id, *, since, until):
        return [s for s in fake.history if since <= s.captured_at < until]

    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(postgres, "_resolve", lambda conn, symbol: NIFTY)
    monkeypatch.setattr(postgres, "stored_expiry", stored_expiry)
    monkeypatch.setattr(postgres, "read_chain", read_chain)
    monkeypatch.setattr(postgres, "option_lot_size", lambda conn, underlying, expiry, source="dhan": fake.lot_size)
    monkeypatch.setattr(postgres, "atm_iv_history", atm_iv_history)
    return fake


def test_the_capture_by_the_close_is_used_and_later_ones_are_not(chains):
    chains.snapshots = [
        chain(ist(28, 10), [quote(25050, "CE", oi=100)]),
        chain(ist(29, 15, 29), [quote(25050, "CE", oi=500)]),  # latest by the 29 Oct close
        chain(ist(30, 9, 30), [quote(25050, "CE", oi=9999)]),  # after the close
    ]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert "Latest stored capture by the 2026-10-29 close: 2026-10-29 15:29 IST." in out
    assert "Build-up since 2026-10-28 10:00 IST (1769 minutes earlier)" in out
    assert "9,999" not in out
    assert "2026-10-30" not in out


def test_the_oi_by_side_is_from_stored_values_and_missing_oi_is_counted_not_zero(chains):
    chains.snapshots = [chain(ist(29, 10), [
        quote(25000, "CE", oi=400), quote(25050, "CE", oi=800),
        quote(25000, "PE", oi=1000), quote(25050, "PE", oi=None),
    ])]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert "Spot 25,040.00; 28 days to expiry; lot size 75." in out
    assert "| CE | 2 | 1,200 | 0 | 25,050 | 800 | 66.67% | 2,253,600,000 |" in out
    assert "| PE | 2 | 1,000 | 1 | 25,000 | 1,000 | 100.00% | 1,878,000,000 |" in out
    assert "Put-call OI ratio (put OI over call OI, stored values): 0.83." in out


def test_without_a_single_lot_size_the_estimated_notional_is_not_given(chains):
    chains.snapshots = [chain(ist(29, 10), [quote(25050, "CE", oi=800)])]
    chains.lot_size = None

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert "no single option lot size is stored for this expiry, so estimated notional is not given" in out
    assert "| CE | 1 | 800 | 0 | 25,050 | 800 | 100.00% | - |" in out


def test_the_build_up_compares_with_the_capture_before_and_labels_each_move(chains):
    chains.snapshots = [
        chain(ist(29, 10), [quote(25050, "CE", ltp=100.0, oi=1000), quote(25050, "PE", ltp=90.0, oi=2000)]),
        chain(ist(29, 11), [quote(25050, "CE", ltp=110.0, oi=1500), quote(25050, "PE", ltp=85.0, oi=2500)]),
        chain(ist(30, 9, 30), [quote(25050, "CE", ltp=999.0, oi=9000)]),  # after the close: not used
    ]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert ("Build-up since 2026-10-29 10:00 IST (60 minutes earlier): 2 contracts compared, 0 in one capture only. "
            "Labels: long_buildup 1, short_buildup 1.") in out
    assert "| CE | 25,050 | 100.00 | 110.00 | +10.00% | 1,000 | 1,500 | +500 | +50.00% | long_buildup |" in out
    assert "| PE | 25,050 | 90.00 | 85.00 | -5.56% | 2,000 | 2,500 | +500 | +25.00% | short_buildup |" in out
    assert "999" not in out
    assert "9,000" not in out


def test_with_no_earlier_capture_no_build_up_is_given(chains):
    chains.snapshots = [chain(ist(28, 15, 0), [quote(25050, "CE", oi=800)])]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert "2026-10-28 15:00 IST. It was captured on an earlier day." in out
    assert "No earlier stored capture of this expiry, so no build-up is given." in out


def test_the_atm_iv_has_no_percentile_without_enough_comparable_history(chains):
    chains.snapshots = [chain(ist(29, 10), [quote(25050, "CE", iv=12.0), quote(25050, "PE", iv=12.0)])]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert ("ATM IV 12.00 at strike 25,050 (mean of 2 side(s)), 28 days to expiry: no percentile, "
            "need 20 comparable captures on 5 days, have 0 on 0.") in out


def test_the_atm_iv_percentile_uses_only_earlier_comparable_captures(chains):
    chains.snapshots = [chain(ist(29, 10), [quote(25050, "CE", iv=12.0), quote(25050, "PE", iv=12.0)])]
    chains.history = history_days(range(1, 6)) + [
        IvSample(ist(3, 11), EXPIRY, 1.0),  # tenor 54 days: not comparable
        IvSample(ist(30, 9, 30), date(2026, 11, 27), 1.0),  # captured after the close: not used
    ]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert ("ATM IV 12.00 at strike 25,050 (mean of 2 side(s)), 28 days to expiry: percentile 60 of 25 earlier "
            "captures at a comparable tenor on 5 days.") in out


def test_a_chain_without_positive_iv_gives_no_iv_context(chains):
    chains.snapshots = [chain(ist(29, 10), [quote(25050, "CE", iv=None), quote(25050, "PE", iv=0.0)])]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert "No positive ATM IV in this capture, so IV context is not given." in out


def test_a_chain_without_spot_gives_no_iv_context(chains):
    chains.snapshots = [chain(ist(29, 10), [quote(25050, "CE", iv=12.0)], spot=None)]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert "Spot is not stored, so the ATM IV context is not given." in out
    assert "| CE | 1 | 10,000 | 0 | 25,050 | 10,000 | 100.00% | - |" in out


def test_no_capture_by_the_close_says_so(chains):
    chains.snapshots = [chain(ist(30, 9, 30), [quote(25050, "CE")])]

    out = postgres.get_oi_iv_context("NIFTY", AS_OF)

    assert out.startswith("No option chain for NIFTY (IDX_I NIFTY) captured by the 2026-10-29 close is stored.")
    assert line_starting(out, "No option chain").endswith("Chains exist only where `chain-record` has run.")


def test_the_oi_iv_context_is_in_the_option_chain_category():
    assert router.get_category_for_method("get_oi_iv_context") == "option_chain"
    assert "get_oi_iv_context" in router.TOOLS_CATEGORIES["option_chain"]["tools"]
    assert set(router.VENDOR_METHODS["get_oi_iv_context"]) == {"postgres"}


def test_without_a_database_the_oi_iv_context_degrades_to_a_sentinel(monkeypatch):
    def unconfigured():
        raise VendorNotConfiguredError("DATABASE_URL is not set")

    monkeypatch.setattr(postgres, "_connect", unconfigured)

    out = router.route_to_vendor("get_oi_iv_context", "NIFTY", AS_OF)

    assert out.startswith("DATA_UNAVAILABLE: optional option_chain")


def test_the_tool_hides_symbol_and_trade_date_from_the_model():
    props = tools.get_oi_iv_context.tool_call_schema.model_json_schema()["properties"]

    assert "curr_date" in props
    assert "symbol" not in props
    assert "trade_date" not in props


def test_the_tool_clamps_curr_date_to_the_trade_date(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: calls.append(args) or "routed")

    out = tools.get_oi_iv_context.func(symbol="NIFTY", curr_date="2026-11-05", trade_date="2026-10-29")

    assert out == "routed"
    assert calls == [("get_oi_iv_context", "NIFTY", "2026-10-29")]


def test_a_bad_date_is_reported_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(tools, "route_to_vendor", lambda *args: pytest.fail("the vendor must not be called"))

    out = tools.get_oi_iv_context.func(symbol="NIFTY", curr_date="someday", trade_date="")

    assert "is not a date" in out
    assert "yyyy-mm-dd" in out
