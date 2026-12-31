"""Replay recorded feed records as a ``MarketFeed``.

Anything built on the feed (the recorder, live agents, later the alert rules) can
be run again on a recorded session, deterministically and offline. Records come
back in the order they were received, ticks, open-interest updates, previous
closes and the feed's own notices (gaps included) merged into one stream, so a
replay shows the holes the live feed had.
"""

from __future__ import annotations

import heapq
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

import psycopg

from tradingagents.market.models import FeedEvent, FeedNotice, Instrument
from tradingagents.store import ticks as stored

MAX_PAUSE_SECONDS = 5.0  # a pause longer than this in the recording (overnight, a gap) is not waited out


def _when(event: FeedEvent) -> datetime:
    return event.at if isinstance(event, FeedNotice) else event.received_time


class ReplayFeed:
    """Replays records received in ``[start, end)``.

    ``speed`` 0 replays as fast as possible; 1 at the original pace; 2 twice as fast.
    """

    name = "replay"

    def __init__(self, conn: psycopg.Connection, start: datetime, end: datetime, *, source: str = "dhan",
                 speed: float = 0.0, window: timedelta = timedelta(minutes=5),
                 sleep: Callable[[float], object] = time.sleep):
        if start >= end:
            raise ValueError("start must be before end")
        if speed < 0:
            raise ValueError("speed cannot be negative")
        self._conn, self._start, self._end, self._source = conn, start, end, source
        self._speed, self._window, self._sleep = speed, window, sleep
        self._stop = threading.Event()

    def close(self) -> None:
        self._stop.set()

    def stream(self, instruments: list[Instrument]) -> Iterator[FeedEvent]:
        keys = {i.key for i in instruments}
        previous: datetime | None = None
        for first, last in stored.iter_windows(self._start, self._end, self._window):
            for event in self._read(keys, first, last):
                if self._stop.is_set():
                    return
                moment = _when(event)
                if self._speed and previous is not None:
                    self._sleep(min((moment - previous).total_seconds() / self._speed, MAX_PAUSE_SECONDS))
                previous = moment
                yield event

    def _read(self, keys: set[tuple[str, str]], first: datetime, last: datetime) -> list[FeedEvent]:
        ticks = stored.read_ticks(self._conn, keys, first, last, self._source)
        oi = stored.read_oi(self._conn, keys, first, last, self._source)
        previous_closes = stored.read_prev_closes(self._conn, keys, first, last, self._source)
        notices = [n for n in stored.read_notices(self._conn, first, last, self._source)
                   if n.security_id is None or (n.exchange_segment, n.security_id) in keys]
        return list(heapq.merge(ticks, oi, previous_closes, notices, key=_when))
