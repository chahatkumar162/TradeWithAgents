"""Option-chain expiry choice, the record guards and ``chain-show`` on a real Postgres (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.dataflows.errors import NoMarketDataError
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.chains import record_chain
from tradingagents.market.models import ChainSnapshot, Instrument, OptionQuote
from tradingagents.store import instruments
from tradingagents.store.chains import insert_chain, stored_expiry

pytestmark = pytest.mark.integration

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
EXPIRY = date(2099, 1, 28)  # far ahead, so "today" never passes it
CAPTURED = datetime(2026, 11, 9, 4, 30, tzinfo=UTC)  # 10:00 IST
DEFAULT_QUOTES = (
    OptionQuote(25600.0, "CE", "25600C", None, None, 150.0, 10, 151.0, 10, 500, 400, 1000, 900, None, 12.5, 0.6,
                0.001, -3.0, 8.0),
    OptionQuote(25650.0, "CE", "25650C", None, None, 134.5, 10, 134.0, 10, 500, 400, 3000, 900, None, 12.5, 0.5,
                0.001, -3.0, 8.0),
    OptionQuote(25650.0, "PE", "25650P", None, None, 98.0, 10, 99.0, 10, 500, 400, 2000, 900, None, 11.0, -0.5,
                0.001, -3.0, 8.0),
    OptionQuote(25700.0, "CE", "25700C", None, None, 110.0, 10, 111.0, 10, 500, 400, 1000, 900, None, 12.0, 0.4,
                0.001, -3.0, 8.0),
    OptionQuote(25750.0, "CE", "25750C", None, None, 90.0, 10, 91.0, 10, 500, 400, 1000, 900, None, 12.0, 0.3,
                0.001, -3.0, 8.0),
)


def chain(expiry=EXPIRY, captured=CAPTURED, spot=25642.8, quotes=None):
    return ChainSnapshot("IDX_I", "13", expiry, spot, captured,
                         DEFAULT_QUOTES if quotes is None else tuple(quotes), "dhan")


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


class ListedProvider:
    name = "dhan"

    def __init__(self, expiries, quotes):
        self._expiries, self._quotes, self.asked = expiries, quotes, []

    def expiries(self, underlying):
        return self._expiries

    def option_chain(self, underlying, expiry):
        self.asked.append(expiry)
        return chain(expiry=expiry, quotes=self._quotes)


def test_the_stored_expiry_is_the_nearest_one_on_or_after_the_day(migrated):
    insert_chain(migrated, chain(expiry=date(2099, 2, 25)))
    insert_chain(migrated, chain(expiry=EXPIRY))

    assert stored_expiry(migrated, "dhan", "IDX_I", "13", date(2099, 1, 1)) == EXPIRY
    assert stored_expiry(migrated, "dhan", "IDX_I", "13", date(2099, 1, 29)) == date(2099, 2, 25)
    assert stored_expiry(migrated, "dhan", "IDX_I", "13", date(2099, 3, 1)) is None
    assert stored_expiry(migrated, "dhan", "NSE_EQ", "13", date(2099, 1, 1)) is None


def test_the_expiry_choice_as_of_a_moment_ignores_chains_captured_after_it(migrated):
    near = date(2099, 1, 14)
    insert_chain(migrated, chain(expiry=near, captured=CAPTURED + timedelta(hours=2)))  # after the cut
    insert_chain(migrated, chain(expiry=EXPIRY, captured=CAPTURED - timedelta(hours=2)))  # before it

    assert stored_expiry(migrated, "dhan", "IDX_I", "13", date(2099, 1, 1)) == near
    assert stored_expiry(migrated, "dhan", "IDX_I", "13", date(2099, 1, 1), at=CAPTURED) == EXPIRY
    assert stored_expiry(migrated, "dhan", "IDX_I", "13", date(2099, 1, 1), at=CAPTURED - timedelta(days=1)) is None


def test_record_chain_refuses_an_unlisted_expiry_and_asks_nothing(migrated):
    provider = ListedProvider([EXPIRY, date(2099, 2, 25)], DEFAULT_QUOTES)
    today, unlisted = date(2099, 1, 1), date(2099, 1, 14)
    with pytest.raises(NoMarketDataError, match="not an option expiry"):
        record_chain(migrated, provider, NIFTY, today, unlisted)
    assert provider.asked == []
    assert count(migrated, "market.chain_snapshot") == 0


def test_record_chain_refuses_an_empty_chain_before_storing(migrated):
    today = date(2099, 1, 1)
    empty = ListedProvider([EXPIRY], ())
    with pytest.raises(NoMarketDataError, match="no quotes"):
        record_chain(migrated, empty, NIFTY, today)
    assert count(migrated, "market.chain_snapshot") == 0


def test_record_chain_stores_a_listed_expiry(migrated):
    provider = ListedProvider([EXPIRY, date(2099, 2, 25)], DEFAULT_QUOTES)

    snap, stored_id = record_chain(migrated, provider, NIFTY, date(2099, 1, 1), date(2099, 2, 25))

    assert snap.expiry == date(2099, 2, 25)
    assert stored_id is not None
    assert provider.asked == [date(2099, 2, 25)]
    assert count(migrated, "market.chain_snapshot") == 1


def run(*args):
    return CliRunner().invoke(m.app, ["chain-show", *args])


def test_chain_show_prints_the_latest_chain_around_the_spot_with_flags(migrated, monkeypatch):
    instruments.load_instruments(migrated, [NIFTY], date(2026, 11, 1))
    insert_chain(migrated, chain(captured=CAPTURED - timedelta(minutes=5), spot=25000.0))
    insert_chain(migrated, chain())
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    monkeypatch.setattr(m.console, "width", 250)

    shown = run("NIFTY", "--expiry", str(EXPIRY), "--strikes", "1")
    text = " ".join(shown.output.split())

    assert shown.exit_code == 0, shown.output
    assert "Nifty 50 expiry 2099-01-28: captured 2026-11-09 10:00:00 IST, spot 25642.8" in text
    assert "25,600" in text
    assert "25,650" in text
    assert "25,700" in text
    assert "25,750" not in text
    assert "spot 25000.0" not in text  # the older capture is not shown
    assert "CE crossed" in text
    assert "-0.37" in text  # bid 134.50 above ask 134.00
    assert "Spread is ask minus bid" in text
    assert "not yet verified on live data" in text


def test_chain_show_says_what_is_missing(migrated, monkeypatch):
    instruments.load_instruments(migrated, [NIFTY], date(2026, 11, 1))
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))

    unknown = run("NOSUCH")
    no_chain = run("NIFTY")
    insert_chain(migrated, chain())
    other_expiry = run("NIFTY", "--expiry", "2099-03-01")
    bad_date = run("NIFTY", "--expiry", "2099-13-01")

    assert unknown.exit_code == 1
    assert "No current instrument" in unknown.output
    assert no_chain.exit_code == 1
    assert "No stored option chain" in no_chain.output
    assert other_expiry.exit_code == 1
    assert "expiring 2099-03-01" in " ".join(other_expiry.output.split())
    assert bad_date.exit_code == 1
    assert "YYYY-MM-DD" in bad_date.output


def test_the_option_chain_summary_reads_the_chain_known_by_the_close_and_not_a_later_one(migrated, monkeypatch):
    instruments.load_instruments(migrated, [NIFTY], date(2026, 11, 1))
    insert_chain(migrated, chain(captured=datetime(2026, 11, 8, 9, 30, tzinfo=UTC), spot=25000.0))  # 15:00 IST, 8 Nov
    insert_chain(migrated, chain())  # 10:00 IST on 9 Nov, after the 8 Nov close
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))

    text = postgres.get_option_chain_summary("NIFTY", "2026-11-08")
    too_early = postgres.get_option_chain_summary("NIFTY", "2026-11-07")

    assert "Latest stored capture by the 2026-11-08 close: 2026-11-08 15:00 IST." in text
    assert "Spot 25,000.00" in text
    assert "25,642" not in text
    assert "ATM strike 25,600, ATM IV 12.50" in text
    assert too_early.startswith("No option chain for NIFTY")


BUILD_UP_OPTIONS = (
    Instrument("35001", "NSE_FNO", "OPTIDX", "NIFTY28JAN2099 25600 CE", "NIFTY", "NIFTY 25600 CE", 75, EXPIRY,
               25600.0, "CE"),
    Instrument("35002", "NSE_FNO", "OPTIDX", "NIFTY28JAN2099 25600 PE", "NIFTY", "NIFTY 25600 PE", 75, EXPIRY,
               25600.0, "PE"),
)


def priced(side: str, ltp: float, oi: int, strike: float = 25600.0) -> OptionQuote:
    return OptionQuote(strike=strike, option_type=side, security_id=f"{strike:.0f}{side}", ltp=ltp,
                       average_price=None, bid=100.0, bid_quantity=10, ask=101.0, ask_quantity=10,
                       volume=500, previous_volume=400, oi=oi, previous_oi=900, previous_close=None,
                       iv=12.5, delta=None, gamma=None, theta=None, vega=None)


def test_the_oi_iv_context_uses_the_chains_known_by_the_close_and_the_stored_lot_size(migrated, monkeypatch):
    instruments.load_instruments(migrated, [NIFTY, *BUILD_UP_OPTIONS], date(2026, 11, 1))
    insert_chain(migrated, chain(captured=datetime(2026, 11, 8, 7, 30, tzinfo=UTC), spot=25000.0,  # 13:00 IST, 8 Nov
                                 quotes=[priced("CE", 100.0, 1000), priced("PE", 90.0, 2000)]))
    insert_chain(migrated, chain(captured=datetime(2026, 11, 8, 9, 30, tzinfo=UTC), spot=25000.0,  # 15:00 IST, 8 Nov
                                 quotes=[priced("CE", 110.0, 1500), priced("PE", 85.0, 2500)]))
    insert_chain(migrated, chain(spot=25000.0,  # 10:00 IST, 9 Nov: after the 8 Nov close
                                 quotes=[priced("CE", 999.0, 9000), priced("PE", 999.0, 9000)]))
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))

    text = postgres.get_oi_iv_context("NIFTY", "2026-11-08")

    assert "Latest stored capture by the 2026-11-08 close: 2026-11-08 15:00 IST." in text
    assert "lot size 75" in text
    assert "| CE | 1 | 1,500 | 0 | 25,600 | 1,500 | 100.00% | 2,812,500,000 |" in text
    assert "| PE | 1 | 2,500 | 0 | 25,600 | 2,500 | 100.00% | 4,687,500,000 |" in text
    assert "Build-up since 2026-11-08 13:00 IST (120 minutes earlier): 2 contracts compared, 0 in one capture only." in text
    assert "| CE | 25,600 | 100.00 | 110.00 | +10.00% | 1,000 | 1,500 | +500 | +50.00% | long_buildup |" in text
    assert "| PE | 25,600 | 90.00 | 85.00 | -5.56% | 2,000 | 2,500 | +500 | +25.00% | short_buildup |" in text
    assert "need 20 comparable captures on 5 days, have 1 on 1." in text  # the 15:00 capture is not in its own history
    assert "999" not in text
    assert "9,000" not in text


def test_the_oi_iv_context_says_when_no_single_lot_size_is_stored(migrated, monkeypatch):
    instruments.load_instruments(migrated, [NIFTY], date(2026, 11, 1))
    insert_chain(migrated, chain(captured=datetime(2026, 11, 8, 9, 30, tzinfo=UTC), spot=25000.0,
                                 quotes=[priced("CE", 110.0, 1500)]))
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))

    text = postgres.get_oi_iv_context("NIFTY", "2026-11-08")

    assert "no single option lot size is stored for this expiry, so estimated notional is not given" in text
    assert "| CE | 1 | 1,500 | 0 | 25,600 | 1,500 | 100.00% | - |" in text
