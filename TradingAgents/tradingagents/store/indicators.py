"""Store technical indicator values in ``analysis.indicator`` and read them back."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

import psycopg

from tradingagents.analysis.technical import IndicatorValue
from tradingagents.market.models import Interval

_COLUMNS = "source, exchange_segment, security_id, timeframe, start_ts, name, value, bars_used, rule_version"

_UPSERT = f"""
INSERT INTO analysis.indicator ({_COLUMNS})
SELECT {_COLUMNS} FROM indicator_in
ON CONFLICT (source, exchange_segment, security_id, timeframe, start_ts, name) DO UPDATE
   SET value = EXCLUDED.value, bars_used = EXCLUDED.bars_used, rule_version = EXCLUDED.rule_version,
       computed_at = now()
 WHERE (analysis.indicator.value, analysis.indicator.bars_used, analysis.indicator.rule_version)
       IS DISTINCT FROM (EXCLUDED.value, EXCLUDED.bars_used, EXCLUDED.rule_version)
RETURNING (xmax = 0)
"""


def upsert_indicators(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str,
                      timeframe: Interval, values: Iterable[IndicatorValue]) -> tuple[int, int, int]:
    """Insert new values and update changed ones; returns (inserted, updated, unchanged)."""
    latest = {(v.start, v.name): v for v in values}
    if not latest:
        return 0, 0, 0
    with conn.transaction():
        conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS indicator_in ON COMMIT DROP AS"
                     f" SELECT {_COLUMNS} FROM analysis.indicator WITH NO DATA")
        conn.execute("TRUNCATE indicator_in")
        with conn.cursor() as cur, cur.copy(f"COPY indicator_in ({_COLUMNS}) FROM STDIN") as copy:
            for v in latest.values():
                copy.write_row((source, exchange_segment, security_id, str(timeframe), v.start, v.name, v.value,
                                v.bars_used, v.rule_version))
        flags = [row[0] for row in conn.execute(_UPSERT)]
    inserted = sum(flags)
    return inserted, len(flags) - inserted, len(latest) - len(flags)


def read_table(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str,
               timeframe: Interval, limit: int) -> list[tuple[datetime, dict[str, tuple[float, int]]]]:
    """The newest ``limit`` bars that have any indicator, oldest first, each with {name: (value, bars_used)}."""
    rows = conn.execute(
        "SELECT start_ts, name, value, bars_used FROM analysis.indicator"
        " WHERE source = %s AND exchange_segment = %s AND security_id = %s AND timeframe = %s AND start_ts IN ("
        "   SELECT DISTINCT start_ts FROM analysis.indicator"
        "    WHERE source = %s AND exchange_segment = %s AND security_id = %s AND timeframe = %s"
        "    ORDER BY start_ts DESC LIMIT %s) ORDER BY start_ts, name",
        (source, exchange_segment, security_id, str(timeframe), source, exchange_segment, security_id,
         str(timeframe), limit)).fetchall()
    table: dict[datetime, dict[str, tuple[float, int]]] = {}
    for start, name, value, used in rows:
        table.setdefault(start, {})[name] = (float(value), int(used))
    return list(table.items())


def read_series(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str,
                timeframe: Interval, name: str, start: datetime, end: datetime) -> list[tuple[datetime, float]]:
    """One indicator's values for bars starting in ``[start, end)``, oldest first."""
    return [(r[0], float(r[1])) for r in conn.execute(
        "SELECT start_ts, value FROM analysis.indicator WHERE source = %s AND exchange_segment = %s"
        " AND security_id = %s AND timeframe = %s AND name = %s AND start_ts >= %s AND start_ts < %s"
        " ORDER BY start_ts", (source, exchange_segment, security_id, str(timeframe), name, start, end)).fetchall()]
