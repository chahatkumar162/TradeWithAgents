"""Is the recorder keeping up? Compares the newest recorded tick with the clock while a session is open.

Outside a session there is nothing to record, so the answer is healthy. The check is
for a person or a scheduler (``feed-health`` exits non-zero when it fails); it
changes nothing.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import psycopg

from tradingagents.market.calendar import MarketCalendar
from tradingagents.market.models import Instrument

Key = tuple[str, str]


@dataclass(frozen=True)
class Health:
    ok: bool
    state: str  # closed, ok, stale or no_data
    detail: str
    ages: dict[Key, float | None] = field(default_factory=dict)  # seconds since each instrument's newest tick


def check_feed_health(conn: psycopg.Connection, calendar: MarketCalendar, instruments: Iterable[Instrument],
                      now: datetime, *, max_silence: timedelta = timedelta(seconds=60),
                      source: str = "dhan") -> Health:
    """Healthy when no session is open, or when at least one instrument ticked within ``max_silence``.

    One live instrument is enough because a quiet contract is normal; the feed is judged by its busiest.
    A session counts as open only once it has been open for ``max_silence``, so the first minute is not a failure.
    """
    instruments = list(instruments)
    if not any(calendar.is_open(seg, now - max_silence) for seg in {i.exchange_segment for i in instruments}):
        return Health(True, "closed", "no session has been open long enough to expect ticks")
    ages: dict[Key, float | None] = {}
    for inst in instruments:
        newest = conn.execute(
            "SELECT max(received_time) FROM market.tick WHERE source = %s AND exchange_segment = %s"
            " AND security_id = %s AND received_time >= %s",
            (source, inst.exchange_segment, inst.security_id, now - timedelta(days=1))).fetchone()[0]
        ages[inst.key] = None if newest is None else (now - newest).total_seconds()
    seen = [age for age in ages.values() if age is not None]
    if not seen:
        return Health(False, "no_data", "a session is open and no tick has been recorded in the last day", ages)
    best = min(seen)
    if best > max_silence.total_seconds():
        return Health(False, "stale", f"a session is open and the newest tick is {best:.0f} s old "
                      f"(limit {max_silence.total_seconds():.0f} s)", ages)
    return Health(True, "ok", f"newest tick {best:.0f} s old", ages)
