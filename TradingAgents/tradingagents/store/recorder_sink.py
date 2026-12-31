"""The recorder's Postgres sink: writes batches, health samples and run rows.

Holds one connection, opens it on first use and again after any failure, so a
database restart costs the batches written during the outage a retry, not the run.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

import psycopg

from tradingagents.market.recorder import Batch
from tradingagents.store import db, ticks


class StorageError(RuntimeError):
    """A storage failure, with the connection string and password removed."""


class PostgresSink:
    def __init__(self, connect: Callable[[], psycopg.Connection] = db.connect):
        self._connect = connect
        self._conn: psycopg.Connection | None = None
        self._known_days: set[date] = set()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _call(self, action: Callable[[psycopg.Connection], object]):
        try:
            if self._conn is None or self._conn.closed:
                self._conn = self._connect()
            return action(self._conn)
        except psycopg.errors.UndefinedTable:
            self.close()
            raise StorageError("the feed tables are missing; run `tradingagents db-migrate`") from None
        except (psycopg.Error, db.DatabaseNotConfiguredError) as exc:
            self.close()
            raise StorageError(db.scrub(str(exc))) from None

    def start_run(self, source: str, mode: str, instruments: int, started: datetime) -> int:
        return self._call(lambda c: ticks.start_run(c, source, mode, instruments, started))

    def write(self, run_id: int, batch: Batch) -> None:
        self._call(lambda c: ticks.write_batch(
            c, ticks=batch.ticks, oi_updates=batch.oi_updates, prev_closes=batch.prev_closes,
            notices=batch.notices, run_id=run_id, known_days=self._known_days))

    def sample(self, run_id: int, at: datetime, sample: dict) -> None:
        self._call(lambda c: ticks.add_sample(c, run_id, at, sample))

    def finish_run(self, run_id: int, *, status: str, finished: datetime, totals: dict[str, int],
                   max_age_seconds: float | None, error: str | None) -> None:
        self._call(lambda c: ticks.finish_run(c, run_id, status=status, finished=finished, totals=totals,
                                              max_age_seconds=max_age_seconds, error=error))
