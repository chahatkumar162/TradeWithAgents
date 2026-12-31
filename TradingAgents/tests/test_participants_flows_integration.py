"""Participant flows read from a real Postgres: the newest report known by a close, and that day's cash (``-m integration``)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date

import pytest

from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.dataflows.vendors import postgres
from tradingagents.market.participants import BUCKETS, CATEGORIES, CashReport, CashRow, OiReport, OiRow
from tradingagents.store import participants as stored

pytestmark = pytest.mark.integration

DAY = date(2026, 11, 19)
PREVIOUS = date(2026, 11, 18)
AFTER = date(2026, 11, 20)
CASH = CashReport(
    DAY, (CashRow("DII", 1000.5, 900.25, 100.25), CashRow("FII", 2000.0, 2500.0, -500.0))
)


def _report(day: date, longs: int = 10, shorts: int = 4) -> OiReport:
    return OiReport(day, tuple(OiRow(c, b, longs, shorts) for c in CATEGORIES for b in BUCKETS))


@pytest.fixture
def flows_db(migrated, monkeypatch):
    stored.load_oi(migrated, _report(PREVIOUS, 6, 4), source="nse", reference="doc")
    stored.load_oi(migrated, _report(DAY, 10, 4), source="nse", reference="doc")
    stored.load_oi(migrated, _report(AFTER, 99, 1), source="nse", reference="doc")
    stored.load_cash(migrated, CASH, source="nse", reference="doc")
    monkeypatch.setattr(postgres, "_connect", lambda: nullcontext(migrated))
    return migrated


def test_the_newest_report_known_by_the_close_is_read_from_the_store(flows_db):
    out = postgres.get_participant_flows("2026-11-19")

    assert "Trading day 2026-11-19. Change in net is against 2026-11-18." in out
    assert "| FII | future index | 10 | 4 | +6 | +4 |" in out
    assert "| DII | 1,000.50 | 900.25 | +100.25 |" in out
    assert "| 99 |" not in out


def test_a_later_report_is_used_once_its_day_has_closed(flows_db):
    out = postgres.get_participant_flows("2026-11-20")

    assert "Trading day 2026-11-20. Change in net is against 2026-11-19." in out
    assert "| 99 |" in out
    assert "No cash activity is stored for 2026-11-20." in out


def test_nothing_known_by_an_earlier_close_is_reported(flows_db):
    out = postgres.get_participant_flows("2026-11-17")

    assert out.startswith(
        "No participant open interest for a trading day on or before 2026-11-17 is stored."
    )
