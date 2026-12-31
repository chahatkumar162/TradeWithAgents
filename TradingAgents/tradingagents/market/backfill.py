"""Fetch candles from a provider, validate them, and store them chunk by chunk.

Each chunk is validated, stored and logged before the next is fetched, so an
interrupted run loses at most one chunk. A rerun resumes after the latest
stored candle unless ``full`` is set, which refetches the whole range and fills
gaps left by earlier runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import psycopg

from tradingagents.market.calendar import MarketCalendar
from tradingagents.market.models import FETCHABLE, Instrument, Interval
from tradingagents.market.provider import MarketDataProvider
from tradingagents.market.validate import DURATION, validate_candles
from tradingagents.store import candles as store

CHUNK = {Interval.D1: timedelta(days=365)}
INTRADAY_CHUNK = timedelta(days=30)
MAX_LOGGED_ISSUES = 50


@dataclass
class BackfillSummary:
    start: datetime
    end: datetime
    resumed: bool = False
    chunks: int = 0
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    rejected: int = 0
    missing: int = 0
    unchecked_years: set[int] = field(default_factory=set)
    issue_counts: dict[str, int] = field(default_factory=dict)


def backfill(conn: psycopg.Connection, provider: MarketDataProvider, instrument: Instrument,
             interval: Interval, start: datetime, end: datetime, *, calendar: MarketCalendar,
             now: datetime | None = None, full: bool = False) -> BackfillSummary:
    interval = Interval(interval)
    if interval not in FETCHABLE:
        raise ValueError(f"{interval} candles are built by aggregation, not fetched; backfill 1m or 1d instead.")
    now = now or datetime.now(UTC)
    end = min(end, now)
    summary = BackfillSummary(start, end)
    if not full:
        last = store.last_start(conn, provider.name, instrument.exchange_segment, instrument.security_id, interval)
        if last is not None and last + DURATION[interval] > start:
            start = last + DURATION[interval]
            summary.start, summary.resumed = start, True
    step = CHUNK.get(interval, INTRADAY_CHUNK)
    chunk_start = start
    while chunk_start < end:
        chunk_end = min(chunk_start + step, end)
        raw = provider.candles(instrument, interval, chunk_start, chunk_end)
        result = validate_candles(raw, instrument.exchange_segment, interval, calendar,
                                  chunk_start, chunk_end, now)
        with conn.transaction():
            inserted, updated, unchanged = store.upsert_candles(conn, result.accepted)
            store.log_fetch(
                conn, source=provider.name, exchange_segment=instrument.exchange_segment,
                security_id=instrument.security_id, interval=interval, range_start=chunk_start,
                range_end=chunk_end, fetched=len(raw), inserted=inserted, updated=updated,
                unchanged=unchanged, rejected=result.rejected, missing=result.missing,
                issues=[i.as_json() for i in result.issues[:MAX_LOGGED_ISSUES]],
            )
        summary.chunks += 1
        summary.fetched += len(raw)
        summary.inserted += inserted
        summary.updated += updated
        summary.unchanged += unchanged
        summary.rejected += result.rejected
        summary.missing += result.missing
        summary.unchecked_years |= result.unchecked_years
        for issue in result.issues:
            summary.issue_counts[issue.kind] = summary.issue_counts.get(issue.kind, 0) + 1
        chunk_start = chunk_end
    return summary
