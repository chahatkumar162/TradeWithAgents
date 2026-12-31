"""Normalised market data models shared by every provider and consumer.

Every timestamp is timezone-aware (UTC), and every record carries ``source``, so
data from two providers never mixes silently. Ticks keep both the exchange's
time and our receive time, which is how stale data is detected.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum


class Interval(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M25 = "25m"
    M60 = "60m"
    D1 = "1d"
    # Built from daily candles by aggregation; no provider serves these.
    W1 = "1w"
    MO1 = "1mo"
    Q1 = "1q"
    Y1 = "1y"
    MAX = "max"


FETCHABLE = frozenset({Interval.M1, Interval.M5, Interval.M15, Interval.M25, Interval.M60, Interval.D1})


def _require_aware(name: str, value: datetime | None) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError(f"{name} must be timezone-aware, got {value!r}")


@dataclass(frozen=True)
class Instrument:
    security_id: str
    exchange_segment: str
    instrument: str
    symbol: str
    underlying_symbol: str
    display_name: str
    lot_size: int
    expiry: date | None
    strike: float | None
    option_type: str | None

    @property
    def key(self) -> tuple[str, str]:
        return (self.exchange_segment, self.security_id)

    @property
    def is_derivative(self) -> bool:
        return self.instrument.startswith(("FUT", "OPT"))


@dataclass(frozen=True)
class Candle:
    exchange_segment: str
    security_id: str
    interval: Interval
    start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int
    oi: int | None
    source: str

    def __post_init__(self):
        _require_aware("start", self.start)


@dataclass(frozen=True)
class Tick:
    exchange_segment: str
    security_id: str
    exchange_time: datetime
    received_time: datetime
    ltp: float
    source: str
    last_quantity: int | None = None
    volume: int | None = None
    oi: int | None = None
    bid: float | None = None
    bid_quantity: int | None = None
    ask: float | None = None
    ask_quantity: int | None = None

    def __post_init__(self):
        _require_aware("exchange_time", self.exchange_time)
        _require_aware("received_time", self.received_time)

    @property
    def age_seconds(self) -> float:
        return (self.received_time - self.exchange_time).total_seconds()


@dataclass(frozen=True)
class PrevClose:
    """The previous session's close and open interest, sent when an instrument is subscribed."""
    exchange_segment: str
    security_id: str
    received_time: datetime
    price: float
    oi: int | None
    source: str

    def __post_init__(self):
        _require_aware("received_time", self.received_time)


@dataclass(frozen=True)
class OpenInterest:
    exchange_segment: str
    security_id: str
    received_time: datetime
    oi: int
    source: str

    def __post_init__(self):
        _require_aware("received_time", self.received_time)


@dataclass(frozen=True)
class FeedNotice:
    """Something about the feed itself, not a price: a gap, a stale tick, a reconnect.

    Gaps are reported, never filled. ``kind`` is one of ``connected``, ``gap``,
    ``stale_tick``, ``future_tick``, ``silent`` or ``unparsed``; ``gap`` carries the
    time the previous connection was last heard from in ``since``.
    """
    kind: str
    at: datetime
    detail: str
    source: str
    since: datetime | None = None
    exchange_segment: str | None = None
    security_id: str | None = None

    def __post_init__(self):
        _require_aware("at", self.at)
        _require_aware("since", self.since)


FeedEvent = Tick | PrevClose | OpenInterest | FeedNotice


@dataclass(frozen=True)
class OptionQuote:
    strike: float
    option_type: str  # CE or PE
    security_id: str | None
    ltp: float | None
    average_price: float | None
    bid: float | None
    bid_quantity: int | None
    ask: float | None
    ask_quantity: int | None
    volume: int | None
    previous_volume: int | None
    oi: int | None
    previous_oi: int | None
    previous_close: float | None
    iv: float | None
    delta: float | None
    gamma: float | None
    theta: float | None
    vega: float | None


@dataclass(frozen=True)
class ChainSnapshot:
    underlying_segment: str
    underlying_security_id: str
    expiry: date
    spot: float | None
    captured_at: datetime  # our receive time; the provider sends no exchange time for the chain
    quotes: tuple[OptionQuote, ...]
    source: str

    def __post_init__(self):
        _require_aware("captured_at", self.captured_at)
