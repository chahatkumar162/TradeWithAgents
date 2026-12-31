"""News scope and Indian macro read from the migrated database through the vendor (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime

import psycopg
import pytest

from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.context import news
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.constituents import Constituent
from tradingagents.market.macro import MacroRelease
from tradingagents.store import constituents as weights_store
from tradingagents.store import macro as stored_macro
from tradingagents.store import news as stored

pytestmark = pytest.mark.integration

AS_OF = "2026-11-20"
TCS_Q2 = ("TCS shares rise after Q2 results", "https://example.com/news/tcs-q2",
          "Wed, 18 Nov 2026 10:00:00 +0530")
TCS_LATE = ("TCS shares fall on guidance cut", "https://example.com/news/tcs-late",
            "Fri, 20 Nov 2026 09:00:00 +0530")
TCS_OLD = ("TCS shares slide on margin worry", "https://example.com/news/tcs-old",
           "Tue, 10 Nov 2026 10:00:00 +0530")
TCS_DEAL = ("TCS wins large deal", "https://example.com/news/tcs-deal", "Wed, 18 Nov 2026 12:00:00 +0530")


def _rss(entry: tuple[str, str, str]) -> bytes:
    title, link, pub = entry
    body = f"<item><title>{title}</title><link>{link}</link><pubDate>{pub}</pubDate></item>"
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>{body}</channel></rss>'.encode()


def _store(conn: psycopg.Connection, entry: tuple[str, str, str], *, retrieved_at: datetime,
           region: str = "india", source: str = "PIB") -> None:
    report = news.parse_feed(_rss(entry), source=source, region=region, retrieved_at=retrieved_at)
    stored.store_items(conn, report.items)


@pytest.fixture
def headlines(migrated, monkeypatch):
    _store(migrated, TCS_Q2, retrieved_at=datetime(2026, 11, 18, 21, 0, tzinfo=UTC))
    _store(migrated, TCS_OLD, retrieved_at=datetime(2026, 11, 10, 5, 0, tzinfo=UTC))
    _store(migrated, TCS_LATE, retrieved_at=datetime(2026, 11, 20, 6, 0, tzinfo=UTC))
    _store(migrated, TCS_DEAL, retrieved_at=datetime(2026, 11, 20, 6, 0, tzinfo=UTC))
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))
    return migrated


@pytest.fixture
def macro_db(migrated, monkeypatch):
    stored_macro.load_macro(migrated, [
        MacroRelease("repo_rate", date(2026, 10, 1), date(2026, 10, 1), 5.25, "RBI", "Policy"),
        MacroRelease("cpi_headline_yoy", date(2026, 9, 30), date(2026, 10, 12), 1.54, "MoSPI", "CPI release"),
        MacroRelease("cpi_headline_yoy", date(2026, 9, 30), date(2026, 11, 12), 1.60, "MoSPI", "CPI release"),
        MacroRelease("gsec_10y_yield", date(2026, 11, 19), date(2026, 11, 19), 6.55, "CCIL", "Daily"),
        MacroRelease("gsec_10y_yield", date(2026, 11, 20), date(2026, 11, 20), 6.80, "CCIL", "Daily"),
    ])
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))
    return migrated


def test_only_headlines_published_and_retrieved_before_the_session_are_in_the_scope(headlines):
    out = postgres.get_news_scope("TCS", "stock", None, None, AS_OF)

    assert "TCS shares rise after Q2 results" in out
    assert "guidance cut" not in out
    assert "wins large deal" not in out
    assert "margin worry" not in out


def test_index_constituents_are_read_from_the_weights_in_force_on_the_day(headlines):
    weights_store.load_weights(
        headlines, "NIFTY", date(2026, 10, 1),
        (Constituent("HDFCBANK", 40.0), Constituent("TCS", 30.0), Constituent("INFY", 30.0)),
        source="test factsheet",
    )
    weights_store.load_weights(
        headlines, "NIFTY", date(2026, 12, 1),
        (Constituent("HDFCBANK", 40.0), Constituent("SBIN", 30.0), Constituent("ITC", 30.0)),
        source="test factsheet",
    )

    out = postgres.get_news_scope("NIFTY", "index", None, None, AS_OF)

    assert "| TCS | constituent" in out
    assert "| SBIN |" not in out


def test_the_latest_stored_reading_of_each_series_is_shown_with_its_revisions(macro_db):
    out = postgres.get_indian_macro(AS_OF)

    assert "| 2026-09-30 | 1.60 | 2026-11-12 | 8 | 2 | MoSPI CPI release |" in out
    assert "1.54" not in out


def test_a_release_made_on_the_session_day_is_not_used(macro_db):
    out = postgres.get_indian_macro(AS_OF)

    assert "| 10-year G-sec yield (percent) | 2026-11-19 | 6.55 | 2026-11-19 | 1 | 1 |" in out
    assert "6.80" not in out
    assert "No release known by then for: gdp_growth_yoy." in out
