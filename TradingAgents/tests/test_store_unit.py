"""Storage without a database: connection settings, migration files and load planning."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from typer.testing import CliRunner

import cli.main as m
from tradingagents.dataflows.vendors.dhan_instruments import Instrument
from tradingagents.store import db, migrate
from tradingagents.store.instruments import CurrentRow, _normalise, _values, plan_load

URL = "postgresql://tradingagents:s3cretpw@localhost:5432/tradingagents"


def inst(security_id="1", lot_size=75, strike=None, option_type=None, segment="NSE_FNO"):
    return Instrument(security_id=security_id, exchange_segment=segment, instrument="FUTIDX",
                      symbol="NIFTY", underlying_symbol="NIFTY", display_name="NIFTY FUT",
                      lot_size=lot_size, expiry=date(2026, 10, 27), strike=strike, option_type=option_type)


def stored(i: Instrument, row_id=1, valid_from=date(2026, 10, 26)) -> CurrentRow:
    return CurrentRow(row_id, valid_from, _normalise(_values(i)))


@pytest.mark.unit
def test_missing_database_url_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(db.DatabaseNotConfiguredError, match="DATABASE_URL"):
        db.database_url()


@pytest.mark.unit
def test_redact_masks_the_password():
    shown = db.redact(URL)
    assert "s3cretpw" not in shown
    assert "***" in shown
    assert "localhost" in shown


@pytest.mark.unit
def test_scrub_removes_the_url_and_password():
    text = f"failed for {URL} with password s3cretpw"
    assert "s3cretpw" not in db.scrub(text, URL)


@pytest.mark.unit
def test_migration_files_are_ordered_and_named():
    found = migrate.discover()
    assert [x.version for x in found][:2] == ["0001", "0002"]
    assert found[0].name == "schemas"


@pytest.mark.unit
def test_bad_or_duplicate_migration_names_are_refused(tmp_path):
    (tmp_path / "1_bad.sql").write_text("SELECT 1;")
    with pytest.raises(migrate.MigrationError, match="NNNN_name"):
        migrate.discover(tmp_path)
    (tmp_path / "1_bad.sql").unlink()
    (tmp_path / "0001_a.sql").write_text("SELECT 1;")
    (tmp_path / "0001_b.sql").write_text("SELECT 2;")
    with pytest.raises(migrate.MigrationError, match="share version"):
        migrate.discover(tmp_path)


@pytest.mark.unit
def test_checksum_ignores_windows_line_endings(tmp_path):
    (tmp_path / "0001_a.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    crlf = migrate.discover(tmp_path)[0].checksum
    (tmp_path / "0001_a.sql").write_bytes(b"SELECT 1;\nSELECT 2;\n")
    assert migrate.discover(tmp_path)[0].checksum == crlf


@pytest.mark.unit
def test_status_reports_pending_changed_and_unknown(monkeypatch):
    files = [migrate.Migration("0001", "a", "x"), migrate.Migration("0002", "b", "y"),
             migrate.Migration("0003", "c", "z")]
    applied = {"0001": files[0].checksum, "0002": "edited", "0009": "gone"}
    monkeypatch.setattr(migrate, "applied_versions", lambda conn: applied)
    states = {s.version: s.state for s in migrate.status(None, files)}
    assert states == {"0001": "applied", "0002": "changed", "0003": "pending", "0009": "unknown"}


@pytest.mark.unit
def test_plan_sorts_instruments_into_added_changed_removed_unchanged():
    same, moved, gone = inst("1"), inst("2"), inst("3")
    current = {("NSE_FNO", "1"): stored(same, 1), ("NSE_FNO", "2"): stored(moved, 2),
               ("NSE_FNO", "3"): stored(gone, 3)}
    plan = plan_load(current, [same, inst("2", lot_size=65), inst("4")])
    assert plan.unchanged == 1
    assert [i.security_id for i in plan.added] == ["4"]
    assert [(row.id, i.lot_size) for row, i in plan.changed] == [(2, 65)]
    assert [row.id for row in plan.removed] == [3]


@pytest.mark.unit
def test_a_stored_decimal_strike_equals_the_parsed_float():
    option = inst("5", strike=83.2575, option_type="CE")
    row = CurrentRow(5, date(2026, 10, 26), _normalise((*_values(option)[:6], Decimal("83.2575"), "CE")))
    assert plan_load({("NSE_FNO", "5"): row}, [option]).unchanged == 1


@pytest.mark.unit
def test_the_same_segment_and_id_twice_is_refused():
    with pytest.raises(ValueError, match="twice"):
        plan_load({}, [inst("1"), inst("1")])


@pytest.mark.unit
def test_db_status_without_a_url_explains_and_exits(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    result = CliRunner().invoke(m.app, ["db-status"])
    assert result.exit_code == 1
    assert "DATABASE_URL is not set" in result.output
    assert "Traceback" not in result.output


@pytest.mark.unit
def test_db_load_rejects_a_bad_date():
    result = CliRunner().invoke(m.app, ["db-load-instruments", "--file", "x.csv", "--date", "26-10-2026"])
    assert result.exit_code == 1
    assert "YYYY-MM-DD" in result.output
