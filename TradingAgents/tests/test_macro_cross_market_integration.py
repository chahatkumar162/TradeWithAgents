"""Macro releases and cross-market closes stored and read on a real Postgres, and the CLI commands (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis.cross_market import DailyClose
from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors.yahoo import cross_market as yahoo_cross
from tradingagents.market.macro import MacroRelease, parse_macro
from tradingagents.store.cross_market import load_closes, read_closes
from tradingagents.store.macro import LoadReport, load_macro, read_macro

pytestmark = pytest.mark.integration

SOURCE = "official"
REFERENCE = "Nov 2026 release"
OCT = date(2026, 10, 31)
NOV_12 = date(2026, 11, 12)
DEC_12 = date(2026, 12, 12)
AS_OF_NOV_20 = "2026-11-20T09:00+05:30"
MACRO_CSV = (
    "series,period,value,released_on\n"
    "repo_rate,2026-10-08,5.25,2026-10-08\n"
    "cpi_headline_yoy,2026-10-31,5.5,2026-11-12\n"
)


def _release(period: date, released_on: date, value: float) -> MacroRelease:
    return MacroRelease("cpi_headline_yoy", period, released_on, value, SOURCE, REFERENCE)


def _close(day: date, close: float) -> DailyClose:
    return DailyClose("nasdaq_composite", day, close, "yfinance")


def _write(tmp_path: Path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _invoke(*args: str):
    return CliRunner().invoke(m.app, list(args))


def _show(command: str, as_of: str):
    return _invoke(command, "--as-of", as_of)


def _flat(text: str) -> str:
    return " ".join(text.split())


@pytest.fixture
def cli_db(migrated, monkeypatch):
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(migrated))
    monkeypatch.setattr(m.console, "width", 250)


# Stored macro releases

def test_the_macro_and_cross_market_tables_exist_after_migration(migrated):
    row = migrated.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'market'"
        " AND table_name IN ('macro_release', 'cross_market_close')"
    ).fetchone()
    assert row[0] == 2


def test_a_macro_release_loads_once_and_repeating_it_is_unchanged(migrated):
    release = _release(OCT, NOV_12, 5.5)
    first = load_macro(migrated, [release])
    second = load_macro(migrated, [release])
    assert first == LoadReport(added=1, unchanged=0)
    assert second == LoadReport(added=0, unchanged=1)


def test_a_different_figure_for_a_stored_release_is_refused(migrated):
    load_macro(migrated, [_release(OCT, NOV_12, 5.5)])
    clash = _release(OCT, NOV_12, 5.6)
    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_macro(migrated, [clash])


def test_a_refused_macro_load_stores_none_of_its_rows(migrated):
    load_macro(migrated, [_release(OCT, NOV_12, 5.5)])
    fresh = _release(date(2026, 11, 30), DEC_12, 5.1)
    clash = _release(OCT, NOV_12, 5.6)
    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_macro(migrated, [fresh, clash])
    stored = read_macro(migrated, released_before=date(2027, 1, 1))
    assert [(row.period, row.value) for row in stored] == [(OCT, 5.5)]


def test_a_macro_read_leaves_out_releases_published_on_or_after_the_day(migrated):
    load_macro(migrated, [_release(OCT, NOV_12, 5.5), _release(OCT, DEC_12, 5.7)])
    releases = read_macro(migrated, released_before=DEC_12)
    assert [(row.released_on, row.value) for row in releases] == [(NOV_12, 5.5)]
    assert releases[0].reference == REFERENCE


# Stored cross-market closes

def test_closes_load_once_and_repeating_them_is_unchanged(migrated):
    closes = [_close(date(2026, 11, 12), 17950.0), _close(date(2026, 11, 13), 18000.0)]
    first = load_closes(migrated, closes)
    second = load_closes(migrated, closes)
    assert first == LoadReport(added=2, unchanged=0)
    assert second == LoadReport(added=0, unchanged=2)


def test_a_different_close_for_a_stored_day_is_refused(migrated):
    load_closes(migrated, [_close(date(2026, 11, 13), 18000.0)])
    clash = _close(date(2026, 11, 13), 18100.0)
    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_closes(migrated, [clash])


def test_a_close_read_leaves_out_the_trade_day_itself(migrated):
    load_closes(migrated, [_close(date(2026, 11, 12), 17950.0), _close(date(2026, 11, 13), 18000.0)])
    closes = read_closes(migrated, trade_before=date(2026, 11, 13))
    assert [(row.trade_date, row.close) for row in closes] == [(date(2026, 11, 12), 17950.0)]


# CLI: macro

def test_the_macro_load_command_stores_the_file_then_reports_it_unchanged(migrated, cli_db, tmp_path):
    path = _write(tmp_path, "macro.csv", MACRO_CSV)
    args = ["macro-load", "--file", path, "--source", SOURCE, "--reference", REFERENCE]
    first = _invoke(*args)
    second = _invoke(*args)
    assert first.exit_code == 0, first.output
    assert f"Macro figures from {SOURCE}: 2 stored, 0 already stored unchanged." in _flat(first.output)
    assert "0 stored, 2 already stored unchanged" in _flat(second.output)


def test_the_macro_show_command_lists_the_figures_known_on_the_day(migrated, cli_db):
    load_macro(migrated, parse_macro(MACRO_CSV, source=SOURCE, reference=REFERENCE))
    shown = _flat(_show("macro-show", AS_OF_NOV_20).output)
    assert "CPI headline inflation, year on year" in shown
    assert "5.50" in shown
    assert "5.25" in shown
    assert "Nothing known for: gdp_growth_yoy, gsec_10y_yield." in shown


def test_the_macro_show_command_does_not_use_a_figure_released_on_the_as_of_day(migrated, cli_db):
    load_macro(migrated, [_release(OCT, NOV_12, 5.5)])
    shown = _flat(_show("macro-show", "2026-11-12T20:00+05:30").output)
    assert "5.50" not in shown
    assert "No macro figure stored" in shown


def test_a_macro_revision_shows_only_from_its_own_release_day(migrated, cli_db):
    load_macro(migrated, [_release(OCT, NOV_12, 5.5), _release(OCT, DEC_12, 5.7)])
    before = _flat(_show("macro-show", "2026-12-11T09:00+05:30").output)
    after = _flat(_show("macro-show", "2026-12-13T09:00+05:30").output)
    assert "5.50" in before
    assert "5.70" not in before
    assert "5.70" in after
    assert "5.50" not in after


# CLI: cross-market

def test_the_cross_market_fetch_command_stores_closes_and_names_the_empty_series(migrated, cli_db, monkeypatch):
    calls: list[tuple[str, date, date]] = []

    def fake_fetch(key, first, last):
        calls.append((key, first, last))
        if key != "nasdaq_composite":
            return []
        return [(date(2026, 11, 12), 17950.0), (date(2026, 11, 13), 18000.0)]

    monkeypatch.setattr(yahoo_cross, "fetch_daily_closes", fake_fetch)
    monkeypatch.setattr(m, "_utc_now", lambda: datetime(2026, 11, 20, 4, 0, tzinfo=UTC))
    result = _invoke("cross-market-fetch")
    text = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "Cross-market closes from Yahoo Finance: 2 stored, 0 already stored unchanged." in text
    assert "No close returned for: crude_wti, crude_brent, usd_inr." in text
    assert "stays unverified" in text
    assert {(first, last) for _, first, last in calls} == {(date(2026, 11, 8), date(2026, 11, 18))}
    assert len(read_closes(migrated, trade_before=date(2026, 11, 21))) == 2


def test_the_cross_market_fetch_stops_two_days_back_across_midnight_ist(migrated, cli_db, monkeypatch):
    ends: list[date] = []

    def fake_fetch(key, first, last):
        ends.append(last)
        return []

    monkeypatch.setattr(yahoo_cross, "fetch_daily_closes", fake_fetch)
    monkeypatch.setattr(m, "_utc_now", lambda: datetime(2026, 11, 20, 18, 30, tzinfo=UTC))
    result = _invoke("cross-market-fetch")
    assert result.exit_code == 0, result.output
    assert set(ends) == {date(2026, 11, 19)}


def test_the_cross_market_fetch_names_the_series_it_could_not_fetch_and_stores_none(migrated, cli_db, monkeypatch):
    def fake_fetch(key, first, last):
        if key == "usd_inr":
            raise VendorUnavailableError("Yahoo Finance request failed: ConnectionError")
        return [(date(2026, 11, 12), 17950.0)]

    monkeypatch.setattr(yahoo_cross, "fetch_daily_closes", fake_fetch)
    monkeypatch.setattr(m, "_utc_now", lambda: datetime(2026, 11, 20, 4, 0, tzinfo=UTC))
    result = _invoke("cross-market-fetch")
    text = _flat(result.output)
    assert result.exit_code == 1
    assert "usd_inr: Yahoo Finance request failed" in text
    assert read_closes(migrated, trade_before=date(2026, 11, 21)) == []


def test_the_cross_market_show_command_prints_the_latest_close_and_its_change(migrated, cli_db):
    load_closes(migrated, [_close(date(2026, 11, 12), 17950.0), _close(date(2026, 11, 13), 18000.0)])
    shown = _flat(_show("cross-market-show", "2026-11-14T09:00+05:30").output)
    assert "Nasdaq Composite (index points)" in shown
    assert "18,000.00" in shown
    assert "+0.28%" in shown
    assert "current │ 2026-11-13" in shown
    assert "unverified" in shown


def test_the_cross_market_show_command_labels_a_close_older_than_four_days_stale(migrated, cli_db):
    load_closes(migrated, [_close(date(2026, 11, 13), 18000.0)])
    shown = _flat(_show("cross-market-show", AS_OF_NOV_20).output)
    assert "stale │ 2026-11-13" in shown


def test_the_cross_market_show_command_does_not_use_a_close_dated_on_the_as_of_day(migrated, cli_db):
    load_closes(migrated, [_close(date(2026, 11, 12), 17950.0), _close(date(2026, 11, 13), 18000.0)])
    shown = _flat(_show("cross-market-show", "2026-11-13T09:00+05:30").output)
    assert "17,950.00" in shown
    assert "18,000.00" not in shown
