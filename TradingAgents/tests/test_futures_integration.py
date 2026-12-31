"""Spot-futures comparison read from stored candles on a real Postgres (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta

import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis import futures as fx
from tradingagents.analysis.futures_snapshot import futures_snapshot
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Instrument, Interval
from tradingagents.store import instruments
from tradingagents.store.candles import upsert_candles

pytestmark = pytest.mark.integration

CAL = MarketCalendar()
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
SPOT = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)


def future(security_id, expiry, segment="NSE_FNO"):
    return Instrument(security_id, segment, "FUTIDX", f"NIFTY-{expiry}-FUT", "NIFTY", f"NIFTY {expiry} FUT", 75,
                      expiry, None, None)


def weekdays(first, last):
    day = first
    while day <= last:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def candle(inst, day, close, oi=None):
    return Candle(inst.exchange_segment, inst.security_id, Interval.D1, datetime.combine(day, time(), IST),
                  close, close, close, close, 0, oi, "dhan")


def load(migrated, near_expiry, next_expiry, last_day=date(2026, 11, 6)):
    near, following = future("52001", near_expiry), future("52002", next_expiry)
    # A BSE contract expiring earlier must not be picked over the NSE one.
    bse = future("900", date(2026, 11, 12), "BSE_FNO")
    instruments.load_instruments(migrated, [SPOT, near, following, bse], date(2026, 11, 1))
    rows = []
    for n, day in enumerate(weekdays(date(2026, 10, 1), last_day)):
        spot = 24000.0 + 50 * n
        rows += [candle(SPOT, day, spot), candle(near, day, spot + 100 + n, 1_000_000 - 5000 * n),
                 candle(following, day, spot + 180 + n, 200_000 + 20_000 * n)]
    upsert_candles(migrated, rows)
    return near, following, n + 1


def test_the_futures_chain_is_the_soonest_contracts_on_one_segment_with_nse_first(migrated):
    load(migrated, date(2026, 11, 24), date(2026, 12, 29))

    chain = instruments.futures_chain(migrated, "nifty", date(2026, 11, 9))
    after_first = instruments.futures_chain(migrated, "NIFTY", date(2026, 11, 25))
    limited = instruments.futures_chain(migrated, "NIFTY", date(2026, 11, 9), limit=1)

    assert [i.security_id for i in chain] == ["52001", "52002"]
    assert [i.security_id for i in after_first] == ["52002"] and len(limited) == 1
    assert instruments.futures_chain(migrated, "BANKNIFTY", date(2026, 11, 9)) == []


def test_the_view_has_basis_and_price_oi_moves_for_every_bar_and_counts_the_days_left(migrated):
    near, following, bars = load(migrated, date(2026, 11, 24), date(2026, 12, 29))

    view = futures_snapshot(migrated, "NIFTY", Interval.D1, calendar=CAL, now=NOW)

    assert (view.near, view.following) == (near, following) and view.spot.symbol == "NIFTY" and not view.skipped
    assert len(view.basis) == bars and len(view.moves) == bars - 1
    last = view.basis[-1]
    assert (last.future - last.spot, last.days_to_expiry) == (100 + bars - 1, (date(2026, 11, 24) - date(2026, 11, 6)).days)
    assert last.annualised_pct == pytest.approx(last.basis_pct * 365 / last.days_to_expiry)
    assert {mv.oi_basis for mv in view.moves} == {"near+next"} and view.moves[-1].roll_share > 20
    assert view.moves[-1].label == fx.LONG_BUILDUP  # price up, near falls by 5k but near+next rises by 15k
    assert view.trading_days_to_expiry == len(CAL.trading_days("NSE_FNO", date(2026, 11, 10), date(2026, 11, 24)))


def test_nothing_is_made_up_when_a_series_is_missing(migrated):
    load(migrated, date(2026, 11, 24), date(2026, 12, 29))

    unknown = futures_snapshot(migrated, "NOSUCH", Interval.D1, calendar=CAL, now=NOW)
    no_future = futures_snapshot(migrated, "NIFTY", Interval.D1, calendar=CAL, now=datetime(2027, 1, 5, tzinfo=UTC))
    no_candles = futures_snapshot(migrated, "NIFTY", Interval.D1, calendar=CAL, now=NOW, future_source="yfinance")
    single = futures_snapshot(migrated, "NIFTY", Interval.MAX, calendar=CAL, now=NOW)

    assert "no current instrument" in unknown.skipped and "no current future" in no_future.skipped
    assert no_candles.skipped.startswith("no stored 1d candles of NIFTY-") and "from yfinance" in no_candles.skipped
    assert "single bar" in single.skipped and not unknown.basis and not no_candles.moves


def test_the_command_prints_observations_then_labels_them_as_a_convention(migrated, monkeypatch):
    load(migrated, date(2099, 1, 28), date(2099, 2, 25))
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    monkeypatch.setattr(m.console, "width", 250)
    run = CliRunner().invoke

    shown = run(m.app, ["futures-compare", "NIFTY", "--limit", "3"])
    text = " ".join(shown.output.split())

    assert shown.exit_code == 0, shown.output
    assert "Near future:" in text and "expires 2099-01-28" in text and "Next: 2099-02-25" in text
    assert "Basis %" in text and "Annualised %" in text and "Heuristic label" in text and "long_buildup" in text
    assert "observations from candles" in text and "not who opened them" in text

    missing = run(m.app, ["futures-compare", "NIFTY", "--future-source", "yfinance"])
    assert missing.exit_code == 1 and "no stored 1d candles" in " ".join(missing.output.split())
    assert run(m.app, ["futures-compare", "NIFTY", "--timeframe", "3d"]).exit_code == 1
