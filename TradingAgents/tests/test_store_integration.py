"""Storage against a real Postgres: migrations and instrument loads.

Run with ``-m integration`` and ``TEST_DATABASE_URL`` pointing at a server where
the user may create databases, e.g. the local `docker compose` Postgres. Each
test gets a throwaway database that is dropped afterwards.
"""

from __future__ import annotations

from datetime import date

import psycopg
import pytest

from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.dataflows.vendors.dhan_instruments import Instrument
from tradingagents.store import migrate
from tradingagents.store.instruments import current_counts, load_instruments

pytestmark = pytest.mark.integration

D1, D2, D3 = date(2026, 10, 26), date(2026, 10, 27), date(2026, 10, 28)


def inst(security_id, lot_size=75, strike=None, option_type=None, instrument="FUTIDX"):
    return Instrument(security_id=security_id, exchange_segment="NSE_FNO", instrument=instrument,
                      symbol="NIFTY", underlying_symbol="NIFTY", display_name=f"NIFTY {security_id}",
                      lot_size=lot_size, expiry=date(2026, 11, 24), strike=strike, option_type=option_type)


def rows(conn, security_id):
    return conn.execute(
        "SELECT lot_size, valid_from, valid_to FROM ref.instrument WHERE security_id = %s ORDER BY valid_from",
        (security_id,),
    ).fetchall()


def test_migrate_creates_schemas_and_is_idempotent(conn):
    first = migrate.migrate(conn)
    assert [x.version for x in first][:2] == ["0001", "0002"]
    assert migrate.migrate(conn) == []
    assert all(s.state == "applied" for s in migrate.status(conn))
    schemas = {r[0] for r in conn.execute("SELECT schema_name FROM information_schema.schemata")}
    assert {"ref", "market", "analysis", "agents", "ops"} <= schemas


def test_an_edited_applied_migration_is_refused(migrated):
    files = migrate.discover()
    edited = [migrate.Migration(files[0].version, files[0].name, files[0].sql + "\n-- edited"), *files[1:]]
    with pytest.raises(migrate.MigrationError, match="changed"):
        migrate.migrate(migrated, edited)


def test_a_failing_migration_is_rolled_back(migrated):
    broken = [*migrate.discover(), migrate.Migration("9999", "broken", "CREATE TABLE ops.half (x int); SELECT nope;")]
    with pytest.raises(psycopg.Error):
        migrate.migrate(migrated, broken)
    assert migrated.execute("SELECT to_regclass('ops.half')").fetchone()[0] is None
    assert "9999" not in migrate.applied_versions(migrated)


def test_load_then_reload_the_same_day_changes_nothing(migrated):
    master = [inst("1"), inst("2", strike=25000.0, option_type="CE", instrument="OPTIDX")]
    first = load_instruments(migrated, master, D1)
    again = load_instruments(migrated, master, D1)
    assert (first.added, first.unchanged) == (2, 0)
    assert (again.added, again.changed, again.removed, again.unchanged) == (0, 0, 0, 2)
    assert migrated.execute("SELECT count(*) FROM ref.instrument").fetchone()[0] == 2
    assert current_counts(migrated) == [("dhan", 2, D1)]


def test_a_changed_lot_size_keeps_the_old_period(migrated):
    load_instruments(migrated, [inst("1", lot_size=75)], D1)
    summary = load_instruments(migrated, [inst("1", lot_size=65)], D2)
    assert summary.changed == 1
    assert rows(migrated, "1") == [(75, D1, D2), (65, D2, None)]


def test_a_same_day_correction_rewrites_in_place(migrated):
    load_instruments(migrated, [inst("1", lot_size=75)], D1)
    load_instruments(migrated, [inst("1", lot_size=65)], D1)
    assert rows(migrated, "1") == [(65, D1, None)]


def test_a_missing_instrument_is_closed_and_can_return(migrated):
    load_instruments(migrated, [inst("1"), inst("2")], D1)
    assert load_instruments(migrated, [inst("1")], D2).removed == 1
    assert rows(migrated, "2") == [(75, D1, D2)]
    load_instruments(migrated, [inst("1"), inst("2")], D3)
    assert rows(migrated, "2") == [(75, D1, D2), (75, D3, None)]


def test_an_older_master_is_refused(migrated):
    load_instruments(migrated, [inst("1")], D2)
    with pytest.raises(ValueError, match="refusing older"):
        load_instruments(migrated, [inst("1")], D1)


def test_a_failed_load_leaves_nothing_behind(migrated):
    load_instruments(migrated, [inst("1")], D1)
    with pytest.raises(ValueError, match="twice"):
        load_instruments(migrated, [inst("2"), inst("2")], D2)
    assert rows(migrated, "1") == [(75, D1, None)]
    assert migrated.execute("SELECT count(*) FROM ops.instrument_load").fetchone()[0] == 1
