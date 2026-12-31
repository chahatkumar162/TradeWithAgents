"""Cross-market closes read from a real Postgres: the newest close known by a session (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date

import pytest

from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.analysis.cross_market import DailyClose
from tradingagents.dataflows.vendors import postgres
from tradingagents.store.cross_market import load_closes

pytestmark = pytest.mark.integration

NASDAQ = "nasdaq_composite"
WTI = "crude_wti"


@pytest.fixture
def closes_db(migrated, monkeypatch):
    load_closes(
        migrated,
        [
            DailyClose(NASDAQ, date(2026, 11, 17), 23_800.0, "yahoo"),
            DailyClose(NASDAQ, date(2026, 11, 18), 23_900.0, "yahoo"),
            DailyClose(NASDAQ, date(2026, 11, 19), 24_000.0, "yahoo"),
            DailyClose(WTI, date(2026, 11, 18), 80.0, "yahoo"),
        ],
    )
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))
    return migrated


def test_the_newest_close_known_by_the_session_is_read_from_the_store(closes_db):
    out = postgres.get_cross_market("2026-11-19")

    assert (
        "| Nasdaq Composite (index points) | United States | current | 2026-11-18 | 23,900.00 | +0.42% | 1 "
        "| unverified | yahoo |"
    ) in out
    assert (
        "| WTI crude, front month (US dollars per barrel) | NYMEX | current | 2026-11-18 | 80.00 | - | 1 "
        "| unverified | yahoo |"
    ) in out
    assert "24,000" not in out


def test_a_later_session_sees_the_close_once_its_day_has_passed(closes_db):
    out = postgres.get_cross_market("2026-11-20")

    assert (
        "| Nasdaq Composite (index points) | United States | current | 2026-11-19 | 24,000.00 | +0.42% | 1 "
        "| unverified | yahoo |"
    ) in out
    assert (
        "| WTI crude, front month (US dollars per barrel) | NYMEX | current | 2026-11-18 | 80.00 | - | 2 "
        "| unverified | yahoo |"
    ) in out


def test_nothing_known_before_an_earlier_session_says_so(closes_db):
    out = postgres.get_cross_market("2026-11-17")

    assert out.startswith(
        "No cross-market close for a trading day before 2026-11-17 is stored."
    )
