"""Store swing levels in ``analysis.swing_level`` and read them back."""

from __future__ import annotations

from datetime import datetime

import psycopg

from tradingagents.analysis.levels import SwingLevel
from tradingagents.market.models import Interval

_COLUMNS = ("source, exchange_segment, security_id, timeframe, swing_window, kind, pivot_ts, price, confirmed_at,"
            " broken_at, rule_version")
_KEY = "source, exchange_segment, security_id, timeframe, swing_window, kind, pivot_ts"

_UPSERT = f"""
INSERT INTO analysis.swing_level ({_COLUMNS})
SELECT {_COLUMNS} FROM level_in
ON CONFLICT ({_KEY}) DO UPDATE
   SET price = EXCLUDED.price, confirmed_at = EXCLUDED.confirmed_at, broken_at = EXCLUDED.broken_at,
       rule_version = EXCLUDED.rule_version, computed_at = now()
 WHERE (analysis.swing_level.price, analysis.swing_level.confirmed_at, analysis.swing_level.broken_at,
        analysis.swing_level.rule_version)
       IS DISTINCT FROM (EXCLUDED.price, EXCLUDED.confirmed_at, EXCLUDED.broken_at, EXCLUDED.rule_version)
RETURNING (xmax = 0)
"""

_REMOVE = """
DELETE FROM analysis.swing_level s
 WHERE s.source = %s AND s.exchange_segment = %s AND s.security_id = %s AND s.timeframe = %s
   AND s.swing_window = %s
   AND NOT EXISTS (SELECT 1 FROM level_in i WHERE i.kind = s.kind AND i.pivot_ts = s.pivot_ts)
"""


def sync_levels(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str, timeframe: Interval,
                window: int, levels: list[SwingLevel]) -> tuple[int, int, int, int]:
    """Make the stored levels of one instrument, timeframe and window equal ``levels``.

    Returns (inserted, updated, unchanged, removed). An empty ``levels`` removes what is stored, which is right
    when the candles were read and hold no swings, and wrong when they were not read: callers check that first.
    """
    latest = {(lv.kind, lv.pivot_start): lv for lv in levels}
    with conn.transaction():
        conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS level_in ON COMMIT DROP AS"
                     f" SELECT {_COLUMNS} FROM analysis.swing_level WITH NO DATA")
        conn.execute("TRUNCATE level_in")
        with conn.cursor() as cur, cur.copy(f"COPY level_in ({_COLUMNS}) FROM STDIN") as copy:
            for lv in latest.values():
                copy.write_row((source, exchange_segment, security_id, str(timeframe), window, lv.kind, lv.pivot_start,
                                lv.price, lv.confirmed_at, lv.broken_at, lv.rule_version))
        flags = [row[0] for row in conn.execute(_UPSERT)]
        removed = conn.execute(_REMOVE, (source, exchange_segment, security_id, str(timeframe), window)).rowcount
    inserted = sum(flags)
    return inserted, len(flags) - inserted, len(latest) - len(flags), removed


def read_levels(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str, timeframe: Interval,
                window: int | None = None) -> list[SwingLevel]:
    """Stored levels, oldest pivot first; one window, or all of them."""
    rows = conn.execute(
        "SELECT kind, swing_window, pivot_ts, price, confirmed_at, broken_at, rule_version FROM analysis.swing_level"
        " WHERE source = %s AND exchange_segment = %s AND security_id = %s AND timeframe = %s"
        "   AND (%s::int IS NULL OR swing_window = %s) ORDER BY pivot_ts, swing_window, kind",
        (source, exchange_segment, security_id, str(timeframe), window, window)).fetchall()
    return [SwingLevel(r[0], r[1], r[2], float(r[3]), r[4], r[5], r[6]) for r in rows]
