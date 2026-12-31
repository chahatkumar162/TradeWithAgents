"""Store detectors and the pattern events they emit in ``analysis``."""

from __future__ import annotations

import json
from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

from tradingagents.analysis.patterns.events import PatternEvent
from tradingagents.analysis.patterns.registry import DetectorSpec
from tradingagents.market.models import Interval

_COLUMNS = ("source, exchange_segment, security_id, timeframe, detector, detector_version, pattern, direction,"
            " anchor_ts, confirmed_at, price, invalidation_price, invalidation_rule, invalidated_at, evidence")
_KEY = ("source, exchange_segment, security_id, timeframe, detector, detector_version, pattern, direction, anchor_ts")

_UPSERT = f"""
INSERT INTO analysis.pattern_event ({_COLUMNS})
SELECT {_COLUMNS} FROM event_in
ON CONFLICT ({_KEY}) DO UPDATE
   SET confirmed_at = EXCLUDED.confirmed_at, price = EXCLUDED.price,
       invalidation_price = EXCLUDED.invalidation_price, invalidation_rule = EXCLUDED.invalidation_rule,
       invalidated_at = EXCLUDED.invalidated_at, evidence = EXCLUDED.evidence, computed_at = now()
 WHERE (analysis.pattern_event.confirmed_at, analysis.pattern_event.price, analysis.pattern_event.invalidation_price,
        analysis.pattern_event.invalidation_rule, analysis.pattern_event.invalidated_at,
        analysis.pattern_event.evidence)
       IS DISTINCT FROM (EXCLUDED.confirmed_at, EXCLUDED.price, EXCLUDED.invalidation_price,
                         EXCLUDED.invalidation_rule, EXCLUDED.invalidated_at, EXCLUDED.evidence)
RETURNING (xmax = 0)
"""

_REMOVE = """
DELETE FROM analysis.pattern_event e
 WHERE e.source = %s AND e.exchange_segment = %s AND e.security_id = %s AND e.timeframe = %s
   AND e.detector = %s AND e.detector_version = %s
   AND NOT EXISTS (SELECT 1 FROM event_in i WHERE i.pattern = e.pattern AND i.direction = e.direction
                   AND i.anchor_ts = e.anchor_ts)
"""


class DetectorChangedError(RuntimeError):
    """A detector version was registered before with other parameters."""


def register_detector(conn: psycopg.Connection, spec: DetectorSpec) -> bool:
    """Record ``spec`` so events can refer to it; True if it was new. Refuses changed parameters."""
    created = conn.execute(
        "INSERT INTO analysis.detector_version (name, version, params, params_hash, description)"
        " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (name, version) DO NOTHING RETURNING 1",
        (spec.name, spec.version, Jsonb(dict(spec.params)), spec.params_hash, spec.description)).fetchone()
    if created:
        return True
    registered = conn.execute("SELECT params_hash FROM analysis.detector_version WHERE name = %s AND version = %s",
                              (spec.name, spec.version)).fetchone()[0]
    if registered != spec.params_hash:
        raise DetectorChangedError(
            f"{spec.name} {spec.version} was registered with other parameters; a changed detector needs a new "
            "version, so the events already stored keep their meaning.")
    return False


def sync_events(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str, timeframe: Interval,
                spec: DetectorSpec, events: list[PatternEvent]) -> tuple[int, int, int, int]:
    """Make the stored events of one instrument, timeframe and detector version equal ``events``.

    Returns (inserted, updated, unchanged, removed). The detector is registered first. An empty ``events``
    removes what is stored, which is right when the candles were read and hold no pattern.
    """
    register_detector(conn, spec)
    latest = {(e.pattern, e.direction, e.anchor_start): e for e in events}
    with conn.transaction():
        conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS event_in ON COMMIT DROP AS"
                     f" SELECT {_COLUMNS} FROM analysis.pattern_event WITH NO DATA")
        conn.execute("TRUNCATE event_in")
        with conn.cursor() as cur, cur.copy(f"COPY event_in ({_COLUMNS}) FROM STDIN") as copy:
            for e in latest.values():
                copy.write_row((source, exchange_segment, security_id, str(timeframe), e.detector, e.detector_version,
                                e.pattern, e.direction, e.anchor_start, e.confirmed_at, e.price, e.invalidation_price,
                                e.invalidation_rule, e.invalidated_at, json.dumps(e.evidence)))
        flags = [row[0] for row in conn.execute(_UPSERT)]
        removed = conn.execute(_REMOVE, (source, exchange_segment, security_id, str(timeframe), spec.name,
                                         spec.version)).rowcount
    inserted = sum(flags)
    return inserted, len(flags) - inserted, len(latest) - len(flags), removed


def read_events(conn: psycopg.Connection, source: str, exchange_segment: str, security_id: str, timeframe: Interval,
                *, detector: str | None = None, pattern: str | None = None, active_only: bool = False,
                known_by: datetime | None = None) -> list[PatternEvent]:
    """Stored events, oldest confirmation first. ``known_by`` leaves out what was not yet knowable then,
    and with ``active_only`` also what had already failed by then."""
    rows = conn.execute(
        "SELECT pattern, direction, detector, detector_version, anchor_ts, confirmed_at, price, invalidation_price,"
        "       invalidation_rule, invalidated_at, evidence FROM analysis.pattern_event"
        " WHERE source = %s AND exchange_segment = %s AND security_id = %s AND timeframe = %s"
        "   AND (%s::text IS NULL OR detector = %s) AND (%s::text IS NULL OR pattern = %s)"
        "   AND (%s::timestamptz IS NULL OR confirmed_at <= %s)"
        "   AND (NOT %s OR invalidated_at IS NULL OR (%s::timestamptz IS NOT NULL AND invalidated_at > %s))"
        " ORDER BY confirmed_at, pattern, direction",
        (source, exchange_segment, security_id, str(timeframe), detector, detector, pattern, pattern,
         known_by, known_by, active_only, known_by, known_by)).fetchall()
    return [PatternEvent(r[0], r[1], r[2], r[3], r[4], r[5], float(r[6]), float(r[7]), r[8], r[10], r[9])
            for r in rows]
