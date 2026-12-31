"""Shared pytest fixtures that prevent CI hangs when API keys are absent."""

import os
import socket

import pytest


def _blank_settings_overlay():
    """Blank every TRADINGAGENTS_* setting before the package is imported.

    The package loads .env on import and folds these variables into
    DEFAULT_CONFIG, so a contributor's own settings would become the defaults
    the suite asserts on. A blank value is still present, so load_dotenv leaves
    it alone, and the overlay reads it as unset. Tests of the overlay set their own.
    """
    from dotenv import dotenv_values, find_dotenv

    names = set(os.environ)
    for filename in (".env", ".env.enterprise"):
        names |= set(dotenv_values(find_dotenv(filename, usecwd=True)))
    for name in names:
        if name.startswith("TRADINGAGENTS_"):
            os.environ[name] = ""


_blank_settings_overlay()


def _own_file_locations():
    """Keep the suite's results, cache and memory log in a directory of its own.

    Set before the package is imported, whose defaults put them in the user's
    home: a test reading the user's cache would see what their runs fetched.
    """
    import tempfile

    home = tempfile.mkdtemp(prefix="tradingagents-tests-")
    os.environ["TRADINGAGENTS_RESULTS_DIR"] = os.path.join(home, "logs")
    os.environ["TRADINGAGENTS_CACHE_DIR"] = os.path.join(home, "cache")
    os.environ["TRADINGAGENTS_MEMORY_LOG_PATH"] = os.path.join(home, "memory", "trading_memory.md")


_own_file_locations()


def pytest_configure(config):
    for marker in ("unit", "integration", "smoke"):
        config.addinivalue_line("markers", f"{marker}: {marker}-level tests")
    # yfinance caches each symbol's time zone on disk, in the home directory
    # by default; the suite keeps it in a directory of its own.
    import tempfile

    import yfinance

    yfinance.set_tz_cache_location(tempfile.mkdtemp(prefix="tradingagents-tests-yf-"))


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """Tests do not reach the network; one that must is marked integration."""
    if request.node.get_closest_marker("integration"):
        return

    def refuse(*args, **kwargs):
        raise OSError(f"test tried to reach the network: {args[1:] or kwargs}")

    real_connect, real_pair = socket.socket.connect, socket.socketpair

    def local_pair(*args, **kwargs):
        # An event loop's self-pipe; on Windows socketpair is built from a loopback connect.
        with monkeypatch.context() as m:
            m.setattr(socket.socket, "connect", real_connect)
            return real_pair(*args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: refuse(None, *a))
    monkeypatch.setattr(socket, "socketpair", local_pair)
    # yfinance's HTTP client is libcurl, which never touches Python's sockets.
    from curl_cffi import requests as curl_requests

    monkeypatch.setattr(curl_requests.Session, "request", refuse)
    monkeypatch.setattr(curl_requests.AsyncSession, "request", refuse)


@pytest.fixture(autouse=True)
def _no_store_listing(request, monkeypatch):
    """Settlement asks the store for a bare name's listing; unit tests do not reach the store.

    The store answers None (no listing) here. A test of the listing sets its own answer.
    """
    if request.node.get_closest_marker("integration"):
        return
    from tradingagents.memory import settlement

    monkeypatch.setattr(settlement, "listing_of", lambda symbol: None)


@pytest.fixture(autouse=True)
def _at_a_terminal(monkeypatch):
    """Tests of the interactive steps run as if at a terminal; pytest's stdin is
    not one. A test of an unattended run sets isatty to False itself."""
    import sys

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)


@pytest.fixture(autouse=True)
def _own_cli_prefs(tmp_path, monkeypatch):
    """The CLI keeps the last run's selections in the user's home; tests keep theirs apart."""
    monkeypatch.setattr("cli.prefs._PREFS_PATH", tmp_path / "cli_prefs.json")


@pytest.fixture(autouse=True)
def _own_dhan_token(tmp_path, monkeypatch):
    """Dhan's token file is the test's own, and the user's TOTP login details are not visible."""
    monkeypatch.setenv("DHAN_TOKEN_FILE", str(tmp_path / "dhan_token.json"))
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)


_API_KEY_ENV_VARS = (
    "OPENAI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "XAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "DASHSCOPE_API_KEY",
    "DASHSCOPE_CN_API_KEY",
    "ZHIPU_API_KEY",
    "ZHIPU_CN_API_KEY",
    "MINIMAX_API_KEY",
    "MINIMAX_CN_API_KEY",
    "OPENROUTER_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "ALPHA_VANTAGE_API_KEY",
)


@pytest.fixture(autouse=True)
def _dummy_api_keys(monkeypatch):
    for env_var in _API_KEY_ENV_VARS:
        # `or` not a .get default: an env var present but empty (e.g. a key left
        # blank in a .env copied from .env.example) must still get the placeholder.
        monkeypatch.setenv(env_var, os.environ.get(env_var) or "placeholder")


@pytest.fixture(autouse=True)
def _isolate_config():
    """Reset the global dataflows config before and after each test.

    ``set_config`` merges (it never clears keys absent from the override), so a
    test that sets e.g. ``tool_vendors`` would otherwise leak into later tests
    and make routing behavior order-dependent. Replace the global outright so
    every test starts from a clean DEFAULT_CONFIG.
    """
    import copy

    import tradingagents.dataflows.config as config_module
    import tradingagents.default_config as default_config

    config_module._config = copy.deepcopy(default_config.DEFAULT_CONFIG)
    yield
    config_module._config = copy.deepcopy(default_config.DEFAULT_CONFIG)
"""Watchlist alerts against a real database: watch rows, raise once, invalidate, withdraw, freshness and the CLI."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date, datetime, timedelta

import pytest
from typer.testing import CliRunner

import cli.main as m
from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis import alert_scan, alerts as rules
from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import BREAKOUT_RETEST_V1
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Candle, Instrument, Interval
from tradingagents.store import alerts as alert_store, candles, instruments, watchlist
from tradingagents.store.patterns import sync_events

pytestmark = pytest.mark.integration

CAL = MarketCalendar()
SEG = "IDX_I"
SEC = "13"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=IST)  # Tuesday before the close
MON_CLOSE = datetime(2026, 11, 16, 15, 30, tzinfo=IST)
TUE_10 = datetime(2026, 11, 17, 10, 0, tzinfo=IST)
FRI = datetime(2026, 11, 13, tzinfo=IST)
THU = datetime(2026, 11, 12, tzinfo=IST)
runner = CliRunner()


def no_detect(conn, source, instrument, timeframe, **kwargs):
    """Stands in for the detectors so the scan only writes the events the test seeds."""
    return None


def seed_nifty(conn):
    conn.execute(
        "INSERT INTO ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,"
        " display_name, lot_size, valid_from) VALUES ('dhan', 'IDX_I', '13', 'INDEX', 'NIFTY', 'NIFTY', 'Nifty 50', 1,"
        " '2026-11-01')")
    return instruments.current_instrument(conn, SEG, SEC)


def watch_daily(conn, inst):
    assert watchlist.add(conn, "yfinance", inst, Interval.D1)
    return watchlist.watches(conn)[0]


def trading_days(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if CAL.sessions(SEG, day):
            days.append(day)
        day += timedelta(days=1)
    return days


def seed_candles(conn, days):
    candles.upsert_candles(conn, [
        Candle(SEG, SEC, Interval.D1, datetime(d.year, d.month, d.day, tzinfo=IST), 100.0 + i % 7, 103.0 + i % 7,
               97.0 + i % 7, 101.0 + i % 7, 1000, None, "yfinance")
        for i, d in enumerate(days)])


def ev(*, confirmed, anchor, pattern="breakout", invalidated=None):
    return PatternEvent(pattern, "bullish", BREAKOUT_RETEST_V1.name, BREAKOUT_RETEST_V1.version, anchor, confirmed,
                        100.0, 95.0, "a close below 95", {"level": 100.0}, invalidated)


def seed_events(conn, events):
    return sync_events(conn, "yfinance", SEG, SEC, Interval.D1, BREAKOUT_RETEST_V1, events)


def scan(conn, watch, inst, now=NOW):
    return alert_scan.scan_watch(conn, watch, inst, calendar=CAL, now=now, detect=no_detect)


def alert_count(conn):
    return conn.execute("SELECT count(*) FROM ops.alert").fetchone()[0]


def one_line(text: str) -> str:
    return " ".join(text.split())


def use_db(monkeypatch, conn, now=NOW):
    monkeypatch.setattr(m, "_db_connect", lambda: nullcontext(conn))
    monkeypatch.setattr(m, "_utc_now", lambda: now)


def test_watchlist_add_is_idempotent_and_remove_counts(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    assert watchlist.add(migrated, "yfinance", inst, Interval.D1) is True
    assert watchlist.add(migrated, "yfinance", inst, Interval.D1) is False
    assert [w.timeframe for w in watchlist.watches(migrated)] == [Interval.D1]
    assert watchlist.remove(migrated, "yfinance", inst, [Interval.D1]) == 1
    assert watchlist.remove(migrated, "yfinance", inst) == 0


def test_scan_raises_each_event_once(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watch = watch_daily(migrated, inst)
    seed_candles(migrated, trading_days(date(2026, 10, 1), date(2026, 11, 16)))
    seed_events(migrated, [ev(confirmed=MON_CLOSE, anchor=FRI),
                           ev(confirmed=MON_CLOSE, anchor=THU, pattern="retest")])
    first = scan(migrated, watch, inst)
    assert first.ok and len(first.raised) == 2
    assert alert_count(migrated) == 2
    second = scan(migrated, watch, inst)
    assert second.raised == () and alert_count(migrated) == 2


def test_invalidation_closes_the_open_alert(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watch = watch_daily(migrated, inst)
    seed_candles(migrated, trading_days(date(2026, 10, 1), date(2026, 11, 16)))
    seed_events(migrated, [ev(confirmed=MON_CLOSE, anchor=FRI)])
    assert len(scan(migrated, watch, inst).raised) == 1
    seed_events(migrated, [ev(confirmed=MON_CLOSE, anchor=FRI, invalidated=TUE_10)])
    result = scan(migrated, watch, inst)
    assert result.invalidated == 1
    row = alert_store.listed(migrated, rules.INVALIDATED, 10)[0]
    assert row.status_at == TUE_10 and row.pattern == "breakout"


def test_an_event_that_disappears_is_withdrawn_and_not_raised_again(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watch = watch_daily(migrated, inst)
    seed_candles(migrated, trading_days(date(2026, 10, 1), date(2026, 11, 16)))
    kept = ev(confirmed=MON_CLOSE, anchor=FRI)
    gone = ev(confirmed=MON_CLOSE, anchor=THU, pattern="retest")
    seed_events(migrated, [kept, gone])
    assert len(scan(migrated, watch, inst).raised) == 2
    seed_events(migrated, [kept])
    result = scan(migrated, watch, inst)
    assert result.withdrawn == 1
    assert alert_store.listed(migrated, rules.WITHDRAWN, 10)[0].status_at == NOW
    seed_events(migrated, [kept, gone])
    assert scan(migrated, watch, inst).raised == ()


def test_stale_candles_fail_the_check(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watch = watch_daily(migrated, inst)
    seed_candles(migrated, trading_days(date(2026, 10, 1), date(2026, 11, 13)))
    result = scan(migrated, watch, inst)
    assert result.freshness.state == rules.STALE and not result.ok


def test_missing_candles_report_no_data(migrated):  # noqa: F811
    inst = seed_nifty(migrated)
    watch = watch_daily(migrated, inst)
    result = scan(migrated, watch, inst)
    assert result.freshness.state == rules.NO_DATA and not result.ok


def test_a_watch_that_left_the_master_is_reported_not_raised(migrated):  # noqa: F811
    seed_nifty(migrated)
    gone = instruments.current_instrument(migrated, SEG, "999")
    assert gone is None
    ghost = Instrument("999", SEG, "INDEX", "GHOST", "GHOST", "Ghost", 1, None, None, None)
    watchlist.add(migrated, "yfinance", ghost, Interval.D1)
    results = alert_scan.scan_all(migrated, calendar=CAL, now=NOW, detect=no_detect)
    assert len(results) == 1 and results[0].error and not results[0].ok


def test_cli_watchlist_add_show_and_remove(migrated, monkeypatch):  # noqa: F811
    seed_nifty(migrated)
    use_db(monkeypatch, migrated)
    added = runner.invoke(m.app, ["watchlist-add", "NIFTY", "--provider", "yfinance"])
    assert added.exit_code == 0, added.output
    assert "added 1d, 60m, 15m; already watched none" in one_line(added.output)
    again = runner.invoke(m.app, ["watchlist-add", "NIFTY", "--provider", "yfinance", "--timeframes", "15m,5m"])
    assert "added 5m; already watched 15m" in one_line(again.output)
    shown = runner.invoke(m.app, ["watchlist-show"])
    assert shown.exit_code == 0 and "Nifty 50" in shown.output and "5m" in shown.output
    removed = runner.invoke(m.app, ["watchlist-remove", "NIFTY", "--provider", "yfinance", "--timeframes", "15m"])
    assert "Removed 1 watch(es)" in one_line(removed.output)
    missing = runner.invoke(m.app, ["watchlist-remove", "NIFTY", "--provider", "yfinance", "--timeframes", "15m"])
    assert "is not on the watchlist" in one_line(missing.output)


def test_cli_watchlist_add_refuses_bad_input(migrated, monkeypatch):  # noqa: F811
    seed_nifty(migrated)
    use_db(monkeypatch, migrated)
    bad_tf = runner.invoke(m.app, ["watchlist-add", "NIFTY", "--timeframes", "2m"])
    assert bad_tf.exit_code == 1 and "not a fetchable timeframe" in one_line(bad_tf.output)
    unknown = runner.invoke(m.app, ["watchlist-add", "NOPE"])
    assert unknown.exit_code == 1 and "No current instrument" in one_line(unknown.output)


def test_cli_alerts_scan_exit_codes(migrated, monkeypatch):  # noqa: F811
    inst = seed_nifty(migrated)
    watchlist.add(migrated, "yfinance", inst, Interval.D1)
    seed_candles(migrated, trading_days(date(2026, 10, 1), date(2026, 11, 16)))
    use_db(monkeypatch, migrated)
    fresh = runner.invoke(m.app, ["alerts-scan"])
    assert fresh.exit_code == 0, fresh.output
    assert "fresh" in fresh.output and "Stored data only" in one_line(fresh.output)
    use_db(monkeypatch, migrated, now=datetime(2026, 11, 18, 12, 0, tzinfo=IST))
    stale = runner.invoke(m.app, ["alerts-scan"])
    assert stale.exit_code == 1 and "stale" in stale.output


def test_cli_alerts_show_lists_open_alerts(migrated, monkeypatch):  # noqa: F811
    inst = seed_nifty(migrated)
    watch = watch_daily(migrated, inst)
    seed_candles(migrated, trading_days(date(2026, 10, 1), date(2026, 11, 16)))
    seed_events(migrated, [ev(confirmed=MON_CLOSE, anchor=FRI)])
    scan(migrated, watch, inst)
    use_db(monkeypatch, migrated)
    shown = runner.invoke(m.app, ["alerts-show"])
    assert shown.exit_code == 0 and "Watchlist alerts (open)" in shown.output
    none = runner.invoke(m.app, ["alerts-show", "--status", "withdrawn"])
    assert "No withdrawn alerts." in one_line(none.output)
    bad = runner.invoke(m.app, ["alerts-show", "--status", "nope"])
    assert bad.exit_code == 1
