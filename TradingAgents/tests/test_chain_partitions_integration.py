"""Chain tables are partitioned by capture time, and chains stored before that keep their ids and quotes (``-m integration``)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from tests.db_fixtures import conn, migrated  # noqa: F401  (pytest fixtures)
from tradingagents.market.models import ChainSnapshot, OptionQuote
from tradingagents.store import migrate, ticks
from tradingagents.store.chains import insert_chain, read_chain

pytestmark = pytest.mark.integration

EXPIRY = date(2099, 1, 28)  # far ahead, so "today" never passes it
CAPTURED = datetime(2026, 11, 9, 4, 30, tzinfo=UTC)  # 10:00 IST
NEXT_DAY = CAPTURED + timedelta(days=1)  # 10:00 IST the next day


def quote(strike, option_type, ltp, oi):
    return OptionQuote(strike=strike, option_type=option_type, security_id=f"{strike:g}{option_type}", ltp=ltp,
                       average_price=None, bid=None, bid_quantity=None, ask=None, ask_quantity=None, volume=None,
                       previous_volume=None, oi=oi, previous_oi=None, previous_close=None, iv=12.5, delta=None,
                       gamma=None, theta=None, vega=None)


QUOTES = (quote(25600.0, "CE", 150.0, 1000), quote(25650.0, "PE", 98.0, 2000))


def chain(captured):
    return ChainSnapshot("IDX_I", "13", EXPIRY, 25642.8, captured, QUOTES, "dhan")


def partitions(conn, table):
    return [r[0] for r in conn.execute(
        "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid"
        " WHERE i.inhparent = %s::regclass ORDER BY c.relname", (f"market.{table}",)).fetchall()]


def is_partitioned(conn, table):
    return conn.execute("SELECT count(*) FROM pg_partitioned_table WHERE partrelid = %s::regclass",
                        (f"market.{table}",)).fetchone()[0] == 1


def seed_old_chain(conn, captured):
    """Store one snapshot the way migrations 0001 to 0008 left the tables: plain, with no captured_at on quotes."""
    snapshot_id = conn.execute(
        "INSERT INTO market.chain_snapshot (source, underlying_segment, underlying_security_id, expiry, spot,"
        " captured_at) VALUES ('dhan', 'IDX_I', '13', %s, 25642.8, %s) RETURNING id",
        (EXPIRY, captured)).fetchone()[0]
    for q in QUOTES:
        conn.execute("INSERT INTO market.chain_quote (snapshot_id, strike, option_type, ltp, oi)"
                     " VALUES (%s, %s, %s, %s, %s)", (snapshot_id, q.strike, q.option_type, q.ltp, q.oi))
    return snapshot_id


def test_each_capture_day_gets_its_own_partitions_and_ticks_are_untouched(migrated):
    assert is_partitioned(migrated, "chain_snapshot")
    assert is_partitioned(migrated, "chain_quote")

    assert insert_chain(migrated, chain(CAPTURED)) is not None
    assert insert_chain(migrated, chain(CAPTURED)) is None  # the same capture is still stored once
    insert_chain(migrated, chain(NEXT_DAY))

    assert partitions(migrated, "chain_snapshot") == ["chain_snapshot_20261109", "chain_snapshot_20261110"]
    assert partitions(migrated, "chain_quote") == ["chain_quote_20261109", "chain_quote_20261110"]
    assert ticks.partitions(migrated) == []  # chain partitions are not part of the tick feed prune

    later = read_chain(migrated, "dhan", "IDX_I", "13", EXPIRY, NEXT_DAY + timedelta(hours=1))
    assert later.captured_at == NEXT_DAY
    assert [(q.strike, q.oi) for q in later.quotes] == [(25600.0, 1000), (25650.0, 2000)]


def test_same_chain_from_another_provider_is_not_duplicated(migrated):
    assert insert_chain(migrated, chain(CAPTURED)) is not None
    upstox_quotes = tuple(
        OptionQuote(**{**q.__dict__, "security_id": f"upstox-{q.security_id}"}) for q in QUOTES
    )
    duplicate = ChainSnapshot(
        "IDX_I", "13", EXPIRY, 25642.8, CAPTURED + timedelta(minutes=1), upstox_quotes, "upstox"
    )

    assert insert_chain(migrated, duplicate) is None
    assert migrated.execute("SELECT count(*) FROM market.chain_snapshot").fetchone()[0] == 1


def test_chains_stored_before_the_partitioning_keep_their_ids_and_quotes(conn):
    migrate.migrate(conn, [m for m in migrate.discover() if m.version < "0009"])
    first = seed_old_chain(conn, CAPTURED)
    second = seed_old_chain(conn, NEXT_DAY)

    applied = migrate.migrate(conn, [m for m in migrate.discover() if m.version <= "0009"])

    assert [m.version for m in applied] == ["0009"]
    assert is_partitioned(conn, "chain_snapshot")
    assert is_partitioned(conn, "chain_quote")
    assert partitions(conn, "chain_snapshot") == ["chain_snapshot_20261109", "chain_snapshot_20261110"]
    assert partitions(conn, "chain_quote") == ["chain_quote_20261109", "chain_quote_20261110"]
    ids = [r[0] for r in conn.execute("SELECT id FROM market.chain_snapshot ORDER BY id").fetchall()]
    assert ids == [first, second]
    linked = conn.execute(
        "SELECT count(*) FROM market.chain_quote q JOIN market.chain_snapshot s"
        " ON s.id = q.snapshot_id AND s.captured_at = q.captured_at").fetchone()[0]
    assert linked == 2 * len(QUOTES)
    leftovers = conn.execute("SELECT count(*) FROM pg_class WHERE relname LIKE 'chain_%_keep'").fetchone()[0]
    assert leftovers == 0

    old = read_chain(conn, "dhan", "IDX_I", "13", EXPIRY, CAPTURED + timedelta(hours=1))
    assert [(q.strike, q.option_type, q.ltp, q.oi) for q in old.quotes] == [
        (25600.0, "CE", 150.0, 1000), (25650.0, "PE", 98.0, 2000)]

    migrate.migrate(conn, list(migrate.discover()))
    assert insert_chain(conn, chain(CAPTURED + timedelta(days=2))) > second
