"""Store raw live-feed records in ``market`` and the recorder's bookkeeping in ``ops``.

Ticks and open-interest updates go into daily partitions (India days, by receive
time) that ``ensure_partitions`` creates before a batch is written. A batch is one
transaction, so a failed write leaves nothing behind and can be retried whole.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date, datetime, time, timedelta

import psycopg
from psycopg import sql

from tradingagents.market.calendar import IST
from tradingagents.market.models import FeedNotice, OpenInterest, PrevClose, Tick

PARTITIONED = ("tick", "oi_update")
RUN_TOTALS = ("ticks", "oi_updates", "prev_closes", "notices", "dropped", "flushes", "db_errors")
SAMPLE_FIELDS = ("ticks", "oi_updates", "notices", "dropped", "backlog", "max_age_seconds", "flush_seconds")

Key = tuple[str, str]

_TICK_COLUMNS = ("source, exchange_segment, security_id, exchange_time, received_time, ltp, last_quantity,"
                 " volume, oi, bid, bid_quantity, ask, ask_quantity")
_OI_COLUMNS = "source, exchange_segment, security_id, received_time, oi"


def ist_day(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(), IST)
    return start, start + timedelta(days=1)


def partition_name(table: str, day: date) -> str:
    return f"{table}_{day:%Y%m%d}"


def ensure_partitions(conn: psycopg.Connection, days: Iterable[date]) -> list[str]:
    """Create the missing daily partitions for ``days``; returns the names created."""
    created: list[str] = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('market.partitions'))")
        for day in sorted(set(days)):
            start, end = day_bounds(day)
            for table in PARTITIONED:
                name = partition_name(table, day)
                if conn.execute("SELECT to_regclass(%s)", (f"market.{name}",)).fetchone()[0] is not None:
                    continue
                conn.execute(sql.SQL("CREATE TABLE market.{} PARTITION OF market.{} FOR VALUES FROM ({}) TO ({})")
                             .format(sql.Identifier(name), sql.Identifier(table),
                                     sql.Literal(start.isoformat()), sql.Literal(end.isoformat())))
                created.append(name)
    return created


def write_batch(conn: psycopg.Connection, *, ticks: Iterable[Tick] = (), oi_updates: Iterable[OpenInterest] = (),
                prev_closes: Iterable[PrevClose] = (), notices: Iterable[FeedNotice] = (),
                run_id: int | None = None, known_days: set[date] | None = None) -> None:
    """Store one batch atomically. ``known_days`` skips the partition check for days already prepared."""
    ticks, oi_updates, prev_closes, notices = list(ticks), list(oi_updates), list(prev_closes), list(notices)
    days = {ist_day(r.received_time) for r in (*ticks, *oi_updates)}
    if known_days is not None:
        days -= known_days
    if days:
        ensure_partitions(conn, days)
        if known_days is not None:
            known_days |= days
    with conn.transaction():
        if ticks:
            with conn.cursor() as cur, cur.copy(f"COPY market.tick ({_TICK_COLUMNS}) FROM STDIN") as copy:
                for t in ticks:
                    copy.write_row((t.source, t.exchange_segment, t.security_id, t.exchange_time, t.received_time,
                                    t.ltp, t.last_quantity, t.volume, t.oi, t.bid, t.bid_quantity,
                                    t.ask, t.ask_quantity))
        if oi_updates:
            with conn.cursor() as cur, cur.copy(f"COPY market.oi_update ({_OI_COLUMNS}) FROM STDIN") as copy:
                for o in oi_updates:
                    copy.write_row((o.source, o.exchange_segment, o.security_id, o.received_time, o.oi))
        if prev_closes:
            conn.cursor().executemany(
                "INSERT INTO market.prev_close (source, exchange_segment, security_id, received_time, price, oi)"
                " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                [(p.source, p.exchange_segment, p.security_id, p.received_time, p.price, p.oi) for p in prev_closes])
        if notices:
            conn.cursor().executemany(
                "INSERT INTO ops.feed_notice (run_id, source, kind, noticed_at, detail, since,"
                " exchange_segment, security_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [(run_id, n.source, n.kind, n.at, n.detail, n.since, n.exchange_segment, n.security_id)
                 for n in notices])


def _keys(keys: Iterable[Key]) -> tuple[str, list[str]]:
    keys = list(keys)
    if not keys:
        raise ValueError("no instruments given")
    clause = " OR ".join("(exchange_segment = %s AND security_id = %s)" for _ in keys)
    return f"({clause})", [part for key in keys for part in key]


def read_ticks(conn: psycopg.Connection, keys: Iterable[Key], start: datetime, end: datetime,
               source: str = "dhan") -> list[Tick]:
    """Ticks received in ``[start, end)``, oldest first."""
    where, params = _keys(keys)
    rows = conn.execute(
        f"SELECT {_TICK_COLUMNS} FROM market.tick WHERE source = %s AND {where}"
        " AND received_time >= %s AND received_time < %s ORDER BY received_time, exchange_time",
        [source, *params, start, end]).fetchall()
    return [Tick(r[1], r[2], r[3], r[4], float(r[5]), r[0], *(None if v is None else _num(v) for v in r[6:]))
            for r in rows]


def _num(value):
    return int(value) if isinstance(value, int) else float(value)


def read_oi(conn: psycopg.Connection, keys: Iterable[Key], start: datetime, end: datetime,
            source: str = "dhan") -> list[OpenInterest]:
    where, params = _keys(keys)
    rows = conn.execute(
        f"SELECT {_OI_COLUMNS} FROM market.oi_update WHERE source = %s AND {where}"
        " AND received_time >= %s AND received_time < %s ORDER BY received_time",
        [source, *params, start, end]).fetchall()
    return [OpenInterest(r[1], r[2], r[3], int(r[4]), r[0]) for r in rows]


def read_prev_closes(conn: psycopg.Connection, keys: Iterable[Key], start: datetime, end: datetime,
                     source: str = "dhan") -> list[PrevClose]:
    where, params = _keys(keys)
    rows = conn.execute(
        "SELECT source, exchange_segment, security_id, received_time, price, oi FROM market.prev_close"
        f" WHERE source = %s AND {where} AND received_time >= %s AND received_time < %s ORDER BY received_time",
        [source, *params, start, end]).fetchall()
    return [PrevClose(r[1], r[2], r[3], float(r[4]), None if r[5] is None else int(r[5]), r[0]) for r in rows]


def read_notices(conn: psycopg.Connection, start: datetime, end: datetime, source: str = "dhan") -> list[FeedNotice]:
    rows = conn.execute(
        "SELECT kind, noticed_at, detail, source, since, exchange_segment, security_id FROM ops.feed_notice"
        " WHERE source = %s AND noticed_at >= %s AND noticed_at < %s ORDER BY noticed_at, id",
        (source, start, end)).fetchall()
    return [FeedNotice(*r) for r in rows]


def iter_windows(start: datetime, end: datetime, step: timedelta) -> Iterator[tuple[datetime, datetime]]:
    while start < end:
        yield start, min(start + step, end)
        start += step


def start_run(conn: psycopg.Connection, source: str, mode: str, instruments: int, started: datetime) -> int:
    return conn.execute(
        "INSERT INTO ops.recorder_run (source, mode, instruments, started_at) VALUES (%s, %s, %s, %s) RETURNING id",
        (source, mode, instruments, started)).fetchone()[0]


def finish_run(conn: psycopg.Connection, run_id: int, *, status: str, finished: datetime,
               totals: dict[str, int], max_age_seconds: float | None, error: str | None) -> None:
    assignments = ", ".join(f"{name} = %s" for name in RUN_TOTALS)
    conn.execute(
        f"UPDATE ops.recorder_run SET status = %s, finished_at = %s, max_age_seconds = %s, error = %s,"
        f" {assignments} WHERE id = %s",
        [status, finished, max_age_seconds, error, *(totals.get(name, 0) for name in RUN_TOTALS), run_id])


def add_sample(conn: psycopg.Connection, run_id: int, sampled_at: datetime, sample: dict) -> None:
    conn.execute(
        f"INSERT INTO ops.recorder_sample (run_id, sampled_at, {', '.join(SAMPLE_FIELDS)})"
        f" VALUES (%s, %s, {', '.join(['%s'] * len(SAMPLE_FIELDS))})",
        [run_id, sampled_at, *(sample.get(name) for name in SAMPLE_FIELDS)])


def partitions(conn: psycopg.Connection) -> list[tuple[str, str, date]]:
    """Every daily partition as (table, partition name, day), oldest first."""
    rows = conn.execute(
        "SELECT p.relname, c.relname FROM pg_inherits i"
        " JOIN pg_class c ON c.oid = i.inhrelid JOIN pg_class p ON p.oid = i.inhparent"
        " JOIN pg_namespace n ON n.oid = p.relnamespace WHERE n.nspname = 'market' AND p.relname = ANY(%s)",
        (list(PARTITIONED),)).fetchall()
    found = []
    for table, name in rows:
        try:
            found.append((table, name, date(int(name[-8:-4]), int(name[-4:-2]), int(name[-2:]))))
        except ValueError:
            continue
    return sorted(found, key=lambda r: (r[2], r[0]))


def partition_stats(conn: psycopg.Connection) -> list[tuple[str, date, int, int]]:
    """(partition, day, exact row count, total size in bytes) for every daily partition."""
    stats = []
    for _table, name, day in partitions(conn):
        ident = sql.Identifier("market", name)
        rows = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(ident)).fetchone()[0]
        size = conn.execute("SELECT pg_total_relation_size(%s::regclass)", (f"market.{name}",)).fetchone()[0]
        stats.append((name, day, rows, size))
    return stats


def prune(conn: psycopg.Connection, keep_days: int, today: date) -> list[str]:
    """Drop partitions older than the last ``keep_days`` India days (today included) and their old samples."""
    if keep_days < 1:
        raise ValueError("keep_days must be at least 1")
    cutoff = today - timedelta(days=keep_days - 1)
    dropped = []
    with conn.transaction():
        for _table, name, day in partitions(conn):
            if day < cutoff:
                conn.execute(sql.SQL("DROP TABLE market.{}").format(sql.Identifier(name)))
                dropped.append(name)
        conn.execute("DELETE FROM ops.recorder_sample WHERE sampled_at < %s", (day_bounds(cutoff)[0],))
    return dropped
