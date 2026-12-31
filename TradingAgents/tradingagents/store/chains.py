"""Store option-chain snapshots in ``market.chain_snapshot`` and ``market.chain_quote``.

A snapshot is kept whole, as the provider served it at one moment, so it can be
read back exactly. Snapshots of the same chain at the same capture time are stored once.
"""

from __future__ import annotations

from datetime import date, datetime

import psycopg

from tradingagents.market.models import ChainSnapshot, OptionQuote

_QUOTE_COLUMNS = ("strike, option_type, security_id, ltp, average_price, bid, bid_quantity, ask, ask_quantity,"
                  " volume, previous_volume, oi, previous_oi, previous_close, iv, delta, gamma, theta, vega")
_INTEGER_FIELDS = {"bid_quantity", "ask_quantity", "volume", "previous_volume", "oi", "previous_oi"}


def insert_chain(conn: psycopg.Connection, snapshot: ChainSnapshot) -> int | None:
    """Store ``snapshot``; returns its id, or ``None`` if this exact capture is already stored."""
    with conn.transaction():
        row = conn.execute(
            "INSERT INTO market.chain_snapshot (source, underlying_segment, underlying_security_id, expiry, spot,"
            " captured_at) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
            (snapshot.source, snapshot.underlying_segment, snapshot.underlying_security_id, snapshot.expiry,
             snapshot.spot, snapshot.captured_at)).fetchone()
        if row is None:
            return None
        with conn.cursor() as cur, cur.copy(
                f"COPY market.chain_quote (snapshot_id, {_QUOTE_COLUMNS}) FROM STDIN") as copy:
            for q in snapshot.quotes:
                copy.write_row((row[0], q.strike, q.option_type, q.security_id, q.ltp, q.average_price, q.bid,
                                q.bid_quantity, q.ask, q.ask_quantity, q.volume, q.previous_volume, q.oi,
                                q.previous_oi, q.previous_close, q.iv, q.delta, q.gamma, q.theta, q.vega))
    return row[0]


def _value(name: str, value):
    if value is None:
        return None
    return int(value) if name in _INTEGER_FIELDS else float(value)


def read_chain(conn: psycopg.Connection, source: str, segment: str, security_id: str, expiry: date,
               at: datetime) -> ChainSnapshot | None:
    """The latest stored snapshot of this chain captured at or before ``at``."""
    head = conn.execute(
        "SELECT id, spot, captured_at FROM market.chain_snapshot WHERE source = %s AND underlying_segment = %s"
        " AND underlying_security_id = %s AND expiry = %s AND captured_at <= %s ORDER BY captured_at DESC LIMIT 1",
        (source, segment, security_id, expiry, at)).fetchone()
    if head is None:
        return None
    names = [c.strip() for c in _QUOTE_COLUMNS.split(",")]
    rows = conn.execute(
        f"SELECT {_QUOTE_COLUMNS} FROM market.chain_quote WHERE snapshot_id = %s ORDER BY strike, option_type",
        (head[0],)).fetchall()
    quotes = tuple(
        OptionQuote(**{name: (value if name in ("option_type", "security_id") else _value(name, value))
                       for name, value in zip(names, row, strict=True)})
        for row in rows)
    return ChainSnapshot(segment, security_id, expiry, None if head[1] is None else float(head[1]), head[2],
                         quotes, source)


def chain_times(conn: psycopg.Connection, source: str, segment: str, security_id: str, expiry: date,
                start: datetime, end: datetime) -> list[datetime]:
    """Capture times of this chain in ``[start, end)``, oldest first."""
    return [r[0] for r in conn.execute(
        "SELECT captured_at FROM market.chain_snapshot WHERE source = %s AND underlying_segment = %s"
        " AND underlying_security_id = %s AND expiry = %s AND captured_at >= %s AND captured_at < %s"
        " ORDER BY captured_at", (source, segment, security_id, expiry, start, end)).fetchall()]
