"""Record a live feed into storage without ever slowing the feed down.

The feed is read on its own thread into a bounded buffer; this thread writes the
buffer out in batches. If the database is slow or away, the buffer grows, the
write is retried whole, and only past ``max_backlog`` are the oldest records
dropped, counted and reported as a ``dropped`` notice. Nothing is lost silently.
Gaps the feed itself reports are stored as notices alongside the ticks.
"""

from __future__ import annotations

import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from tradingagents.market.feed import MarketFeed
from tradingagents.market.models import FeedEvent, FeedNotice, Instrument, OpenInterest, PrevClose, Tick


@dataclass
class Batch:
    ticks: list[Tick] = field(default_factory=list)
    oi_updates: list[OpenInterest] = field(default_factory=list)
    prev_closes: list[PrevClose] = field(default_factory=list)
    notices: list[FeedNotice] = field(default_factory=list)

    @classmethod
    def of(cls, events: list[FeedEvent]) -> Batch:
        batch = cls()
        for event in events:
            {Tick: batch.ticks, OpenInterest: batch.oi_updates, PrevClose: batch.prev_closes,
             FeedNotice: batch.notices}[type(event)].append(event)
        return batch

    def __len__(self) -> int:
        return len(self.ticks) + len(self.oi_updates) + len(self.prev_closes) + len(self.notices)


class Sink(Protocol):
    """Where a recorder writes. ``write`` raises on failure; the batch is then retried whole."""

    def start_run(self, source: str, mode: str, instruments: int, started: datetime) -> int: ...

    def write(self, run_id: int, batch: Batch) -> None: ...

    def sample(self, run_id: int, at: datetime, sample: dict) -> None: ...

    def finish_run(self, run_id: int, *, status: str, finished: datetime, totals: dict[str, int],
                   max_age_seconds: float | None, error: str | None) -> None: ...


@dataclass
class RunSummary:
    run_id: int
    status: str
    started: datetime
    finished: datetime
    totals: Counter
    per_instrument: Counter
    max_age_seconds: float | None
    error: str | None = None
    feed_error: Exception | None = None  # why the feed stopped, when it stopped with an error

    @property
    def seconds(self) -> float:
        return (self.finished - self.started).total_seconds()

    @property
    def ticks_per_second(self) -> float:
        return self.totals["ticks"] / self.seconds if self.seconds > 0 else 0.0


class Recorder:
    def __init__(self, feed: MarketFeed, sink: Sink, *, batch_size: int = 5000, flush_every: float = 1.0,
                 sample_every: float = 60.0, max_backlog: int = 200_000, final_attempts: int = 3,
                 clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        if min(batch_size, max_backlog, final_attempts) < 1 or flush_every <= 0 or sample_every <= 0:
            raise ValueError("batch size, backlog, attempts and intervals must be positive")
        self.feed, self.sink = feed, sink
        self.batch_size, self.flush_every, self.sample_every = batch_size, flush_every, sample_every
        self.max_backlog, self.final_attempts = max_backlog, final_attempts
        self._clock, self._now = clock, now
        self._buffer: deque[FeedEvent] = deque()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._closing = threading.Event()
        self._reader_done = threading.Event()
        self._error: Exception | None = None
        self._totals: Counter = Counter()
        self._per_instrument: Counter = Counter()
        self._max_age: float | None = None
        self._interval_max_age: float | None = None
        self._drops_at_sample = 0
        self._unreported_drops, self._drop_since = 0, None
        self._last_db_error = ""

    def close(self) -> None:
        self._closing.set()
        self.feed.close()

    def run(self, instruments: list[Instrument], mode: str = "ticker") -> RunSummary:
        started = self._now()
        run_id = self.sink.start_run(self.feed.name, mode, len({i.key for i in instruments}), started)
        reader = threading.Thread(target=self._read, args=(instruments,), name="feed-reader", daemon=True)
        reader.start()
        try:
            try:
                self._write_loop(run_id)
            except KeyboardInterrupt:
                self.close()  # stop reading, then write out what is already buffered
                self._write_loop(run_id)
        finally:
            self.close()
            reader.join(timeout=10)
        return self._finish(run_id, started)

    def _read(self, instruments: list[Instrument]) -> None:
        try:
            for event in self.feed.stream(instruments):
                self._accept(event)
        except Exception as exc:  # noqa: BLE001 - reported in the summary; the buffer is still written out
            self._error = exc
        finally:
            self._reader_done.set()
            self._wake.set()

    def _accept(self, event: FeedEvent) -> None:
        with self._lock:
            if len(self._buffer) >= self.max_backlog:
                self._buffer.popleft()
                self._totals["dropped"] += 1
                self._unreported_drops += 1
                self._drop_since = self._drop_since or self._now()
            self._buffer.append(event)
            full = len(self._buffer) >= self.batch_size
        if isinstance(event, Tick):
            age = event.age_seconds
            self._max_age = age if self._max_age is None else max(self._max_age, age)
            self._interval_max_age = age if self._interval_max_age is None else max(self._interval_max_age, age)
        if full:
            self._wake.set()

    def _take(self) -> list[FeedEvent]:
        with self._lock:
            events = [self._buffer.popleft() for _ in range(min(len(self._buffer), self.batch_size))]
            if self._unreported_drops:
                events.insert(0, FeedNotice(
                    "dropped", self._now(), f"{self._unreported_drops} records dropped since "
                    f"{self._drop_since:%H:%M:%S} UTC: storage fell behind the feed", self.feed.name,
                    since=self._drop_since))
                self._unreported_drops, self._drop_since = 0, None
            return events

    def _requeue(self, events: list[FeedEvent]) -> None:
        with self._lock:
            self._buffer.extendleft(reversed(events))

    def _write_loop(self, run_id: int) -> None:
        next_sample = self._clock() + self.sample_every
        interval = Counter()
        failures = 0
        while True:
            self._wake.wait(self.flush_every)
            self._wake.clear()
            failures = 0 if self._flush(run_id, interval) else failures + 1
            if failures:
                if self._reader_done.is_set() and failures >= self.final_attempts:
                    self._abandon()
                    return
                self._closing.wait(self.flush_every)
            if self._clock() >= next_sample:
                next_sample = self._clock() + self.sample_every
                self._sample(run_id, interval)
            if self._reader_done.is_set() and not self._buffer:
                return

    def _flush(self, run_id: int, interval: Counter) -> bool:
        while True:
            events = self._take()
            if not events:
                return True
            batch = Batch.of(events)
            began = self._clock()
            try:
                self.sink.write(run_id, batch)
            except Exception as exc:  # noqa: BLE001 - any storage failure: keep the batch and retry it whole
                self._requeue(events)
                self._totals["db_errors"] += 1
                self._last_db_error = str(exc)
                return False
            interval["flush_seconds"] += self._clock() - began
            for name, rows in (("ticks", batch.ticks), ("oi_updates", batch.oi_updates),
                               ("prev_closes", batch.prev_closes), ("notices", batch.notices)):
                self._totals[name] += len(rows)
                interval[name] += len(rows)
            self._totals["flushes"] += 1
            self._per_instrument.update((t.exchange_segment, t.security_id) for t in batch.ticks)

    def _sample(self, run_id: int, interval: Counter) -> None:
        dropped = self._totals["dropped"] - self._drops_at_sample
        self._drops_at_sample = self._totals["dropped"]
        sample = {"ticks": interval["ticks"], "oi_updates": interval["oi_updates"], "notices": interval["notices"],
                  "dropped": dropped, "backlog": len(self._buffer), "max_age_seconds": self._interval_max_age,
                  "flush_seconds": round(interval["flush_seconds"], 3)}
        interval.clear()
        self._interval_max_age = None
        try:
            self.sink.sample(run_id, self._now(), sample)
        except Exception as exc:  # noqa: BLE001 - a missed health sample must not stop recording
            self._totals["db_errors"] += 1
            self._last_db_error = str(exc)

    def _abandon(self) -> None:
        with self._lock:
            left = len(self._buffer)
            self._buffer.clear()
        self._totals["dropped"] += left

    def _finish(self, run_id: int, started: datetime) -> RunSummary:
        finished = self._now()
        problems = []
        if self._error is not None:
            problems.append(f"feed stopped: {self._error}")
        if self._totals["dropped"]:
            problems.append(f"{self._totals['dropped']} records were dropped"
                            + (f" (last storage error: {self._last_db_error})" if self._last_db_error else ""))
        error = "; ".join(problems) or None
        status = "failed" if problems else "finished"
        summary = RunSummary(run_id, status, started, finished, Counter(self._totals), Counter(self._per_instrument),
                             self._max_age, error, self._error)
        try:
            self.sink.finish_run(run_id, status=status, finished=finished, totals=dict(self._totals),
                                 max_age_seconds=self._max_age, error=error)
        except Exception as exc:  # noqa: BLE001 - the run row stays 'running'; say so instead of hiding the totals
            summary.error = "; ".join(filter(None, [error, f"the run row could not be closed: {exc}"]))
        return summary
