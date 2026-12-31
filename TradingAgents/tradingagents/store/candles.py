"""Store candles in ``market.candle`` and log each fetch in ``ops.candle_fetch``."""

from __future__ import annotations

import json
from datetime import datetime

import psycopg

from tradingagents.market.models import Candle, Interval

_COLUMNS = "source, exchange_segment, security_id, timeframe, start_ts, open, high, low, close, volume, oi"

_UPSERT = f"""
INSERT INTO market.candle ({_COLUMNS})
SELECT {_COLUMNS} FROM candle_in
ON CONFLICT (source, exchange_segment, security_id, timeframe, start_ts) DO UPDATE
   SET open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low, close = EXCLUDED.close,
       volume = EXCLUDED.volume, oi = EXCLUDED.oi, fetched_at = now()
 WHERE (market.candle.open, market.candle.high, market.candle.low, market.candle.close,
        market.candle.volume, market.candle.oi)
       IS DISTINCT FROM (EXCLUDED.open, EXCLUDED.high, EXCLUDED.low, EXCLUDED.close,
                         EXCLUDED.volume, EXCLUDED.oi)
RETURNING (xmax = 0)
"""


def upsert_candles(conn: psycopg.Connection, candles: list[Candle]) -> tuple[int, int, int]:
    """Insert new candles and update changed ones; returns (inserted, updated, unchanged)."""
    latest = {(c.source, c.exchange_segment, c.security_id, str(c.interval), c.start): c for c in candles}
    if not latest:
        return 0, 0, 0
    with conn.transaction():
        conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS candle_in ON COMMIT DROP AS"
                     f" SELECT {_COLUMNS} FROM market.candle WITH NO DATA")
        conn.execute("TRUNCATE candle_in")
        with conn.cursor() as cur, cur.copy(f"COPY candle_in ({_COLUMNS}) FROM STDIN") as copy:
            for c in latest.values():
                copy.write_row((c.source, c.exchange_segment, c.security_id, str(c.interval), c.start,
                                c.open, c.high, c.low, c.close, c.volume, c.oi))
        flags = [row[0] for row in conn.execute(_UPSERT)]
    inserted = sum(flags)
    updated = len(flags) - inserted
    return inserted, updated, len(latest) - len(flags)


def last_start(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str,
               interval: Interval) -> datetime | None:
    return conn.execute(
        "SELECT max(start_ts) FROM market.candle"
        " WHERE source = %s AND exchange_segment = %s AND security_id = %s AND timeframe = %s",
        (source, exchange_segment, security_id, str(interval)),
    ).fetchone()[0]


def read_candles(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str,
                 interval: Interval, start: datetime, end: datetime) -> list[Candle]:
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM market.candle"
        " WHERE source = %s AND exchange_segment = %s AND security_id = %s AND timeframe = %s"
        "   AND start_ts >= %s AND start_ts < %s ORDER BY start_ts",
        (source, exchange_segment, security_id, str(interval), start, end),
    ).fetchall()
    return [
        Candle(exchange_segment=r[1], security_id=r[2], interval=Interval(r[3]), start=r[4],
               open=float(r[5]), high=float(r[6]), low=float(r[7]), close=float(r[8]),
               volume=int(r[9]), oi=None if r[10] is None else int(r[10]), source=r[0])
        for r in rows
    ]


def log_fetch(conn: psycopg.Connection, *, source: str, exchange_segment: str, security_id: str,
              interval: Interval, range_start: datetime, range_end: datetime, fetched: int,
              inserted: int, updated: int, unchanged: int, rejected: int, missing: int,
              issues: list[dict]) -> None:
    conn.execute(
        "INSERT INTO ops.candle_fetch (source, exchange_segment, security_id, timeframe, range_start,"
        " range_end, fetched, inserted, updated, unchanged, rejected, missing, issues)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (source, exchange_segment, security_id, str(interval), range_start, range_end, fetched,
         inserted, updated, unchanged, rejected, missing, json.dumps(issues)),
    )
