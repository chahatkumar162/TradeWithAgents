"""Dhan Live Market Feed: binary packets over a WebSocket, read-only.

Layouts follow Dhan's Live Market Feed and Annexure pages (checked 2026-11-09);
none of this has run against the live feed yet. Open points to settle at the first
live run, because the pages do not say:

* whether the last-trade time is plain UTC epoch seconds (read as such here; a
  wrong offset shows up at once as ``stale_tick`` or ``future_tick`` notices);
* whether one frame can carry more than one packet (read as one, using no length);
* the layout of the index packet (code 1), which is reported as ``unparsed``.

The access token travels in the connection URL, so the URL is never logged or
put in an error message.
"""

from __future__ import annotations

import json
import math
import random
import struct
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from urllib.parse import urlencode

from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

from tradingagents.dataflows.errors import VendorError, VendorUnavailableError
from tradingagents.dataflows.vendors.dhan import (
    DhanDataNotSubscribedError,
    DhanNotConfiguredError,
    DhanRequestError,
    get_access_token,
    get_client_id,
)
from tradingagents.market.models import FeedEvent, FeedNotice, Instrument, OpenInterest, PrevClose, Tick

SOURCE = "dhan"
FEED_URL = "wss://api-feed.dhan.co"
OPEN_TIMEOUT = 15
MAX_FRAME = 64 * 1024  # the largest documented packet, the full packet, is 162 bytes
MAX_INSTRUMENTS = 5000  # per connection
PER_MESSAGE = 100  # instruments in one subscribe message
POLL_SECONDS = 1.0  # how long one read waits, so close() is noticed promptly

# Annexure: exchange segment codes (6 is not assigned) and feed request codes.
SEGMENTS = {0: "IDX_I", 1: "NSE_EQ", 2: "NSE_FNO", 3: "NSE_CURRENCY", 4: "BSE_EQ",
            5: "MCX_COMM", 7: "BSE_CURRENCY", 8: "BSE_FNO"}
MODES = {"ticker": 15, "quote": 17, "full": 21}

# Annexure: feed response codes.
_INDEX, _TICKER, _QUOTE, _OI, _PREV_CLOSE, _STATUS, _FULL, _DISCONNECT = 1, 2, 4, 5, 6, 7, 8, 50

_HEADER = struct.Struct("<BHBI")  # code, message length, segment, security ID
_TICKER_BODY = struct.Struct("<fi")  # last price, last-trade time
_QUOTE_BODY = struct.Struct("<fHifiiiffff")  # + qty, ATP, volume, sell/buy qty, open, close, high, low
_FULL_BODY = struct.Struct("<fHifiiiiiiffff")  # + OI, the day's highest and lowest OI, then open, close, high, low
_PREV_BODY = struct.Struct("<fi")
_OI_BODY = struct.Struct("<i")
_DISCONNECT_BODY = struct.Struct("<h")
_DEPTH = struct.Struct("<iihhff")  # bid qty, ask qty, bid orders, ask orders, bid price, ask price

_DISCONNECT_TEXT = {
    800: "internal server error", 804: "instrument limit exceeded",
    805: "too many requests or connections", 806: "Data API not subscribed",
    807: "access token expired", 808: "authentication failed", 809: "access token invalid",
    810: "client ID invalid",
}


class PacketError(ValueError):
    """A frame that is not a packet this module can read."""


class FeedDropped(OSError):
    """Dhan closed the feed in a way that reconnecting can fix."""


def _f32(value: float) -> float:
    """The shortest decimal that is the same float32, so a price of 22936.55 stays 22936.55."""
    if not math.isfinite(value):
        return value
    for digits in range(6, 10):
        text = f"{value:.{digits}g}"
        if struct.unpack("<f", struct.pack("<f", float(text)))[0] == value:
            return float(text)
    return value


def _disconnect_error(code: int) -> VendorError | OSError:
    detail = f"Dhan closed the live feed: {code} {_DISCONNECT_TEXT.get(code, 'no reason given')}"
    if code == 806:
        return DhanDataNotSubscribedError(f"{detail}. Subscribe at web.dhan.co.")
    if code in (807, 808, 809, 810):
        return DhanNotConfiguredError(f"{detail}. Generate a new token.")
    if code == 804:
        return DhanRequestError(f"{detail}.")
    if code == 805:
        # Reconnecting would push another of our feeds off, so it is not retried.
        return VendorUnavailableError(f"{detail}; at most 5 feeds per account. Close the others first.")
    return FeedDropped(detail)


def _need(body: bytes, layout: struct.Struct, what: str) -> None:
    if len(body) < layout.size:
        raise PacketError(f"{what} packet has {len(body)} payload bytes, expected at least {layout.size}")


def _tick(segment: str, security_id: str, received: datetime, ltp: float, ltt: int, **fields) -> Tick:
    ltp = _f32(ltp)
    if not math.isfinite(ltp) or ltp <= 0:
        raise PacketError(f"last price {ltp!r} is not a price")
    if ltt <= 0:
        raise PacketError("no last-trade time (no trade yet)")
    return Tick(segment, security_id, datetime.fromtimestamp(ltt, UTC), received, ltp, SOURCE, **fields)


def _read_ticker(segment: str, security_id: str, received: datetime, body: bytes) -> Tick:
    _need(body, _TICKER_BODY, "ticker")
    ltp, ltt = _TICKER_BODY.unpack_from(body)
    return _tick(segment, security_id, received, ltp, ltt)


def _read_quote(segment: str, security_id: str, received: datetime, body: bytes) -> Tick:
    _need(body, _QUOTE_BODY, "quote")
    ltp, qty, ltt, _atp, volume, *_ = _QUOTE_BODY.unpack_from(body)
    return _tick(segment, security_id, received, ltp, ltt, last_quantity=qty, volume=volume)


def _read_full(segment: str, security_id: str, received: datetime, body: bytes) -> Tick:
    _need(body, _FULL_BODY, "full")
    ltp, qty, ltt, _atp, volume, _sell, _buy, oi, *_ = _FULL_BODY.unpack_from(body)
    best = {}
    depth = body[_FULL_BODY.size:]
    if len(depth) >= _DEPTH.size:  # the best of the five levels; an empty side has price 0
        bid_qty, ask_qty, _bid_orders, _ask_orders, bid, ask = _DEPTH.unpack_from(depth)
        if bid > 0:
            best.update(bid=_f32(bid), bid_quantity=bid_qty)
        if ask > 0:
            best.update(ask=_f32(ask), ask_quantity=ask_qty)
    return _tick(segment, security_id, received, ltp, ltt, last_quantity=qty, volume=volume, oi=oi, **best)


def _read_oi(segment: str, security_id: str, received: datetime, body: bytes) -> OpenInterest:
    _need(body, _OI_BODY, "OI")
    return OpenInterest(segment, security_id, received, _OI_BODY.unpack_from(body)[0], SOURCE)


def _read_prev_close(segment: str, security_id: str, received: datetime, body: bytes) -> PrevClose:
    _need(body, _PREV_BODY, "previous close")
    price, oi = _PREV_BODY.unpack_from(body)
    return PrevClose(segment, security_id, received, _f32(price), oi, SOURCE)


_READERS = {_TICKER: _read_ticker, _QUOTE: _read_quote, _FULL: _read_full,
            _OI: _read_oi, _PREV_CLOSE: _read_prev_close}


def parse_packet(data: bytes, received: datetime) -> FeedEvent | None:
    """One binary frame as an event; ``None`` for packets that are ignored on purpose.

    Raises ``PacketError`` for a frame that cannot be read, and the matching
    ``VendorError`` (or ``FeedDropped``) for a disconnect packet.
    """
    if len(data) < _HEADER.size:
        raise PacketError(f"frame of {len(data)} bytes is shorter than the 8-byte header")
    code, _length, segment_code, security = _HEADER.unpack_from(data)
    body = data[_HEADER.size:]

    if code == _DISCONNECT:
        _need(body, _DISCONNECT_BODY, "disconnect")
        raise _disconnect_error(_DISCONNECT_BODY.unpack_from(body)[0])
    if code == _STATUS:
        return None
    reader = _READERS.get(code)
    if reader is None:
        raise PacketError("index packet (code 1): its layout is not documented" if code == _INDEX
                          else f"unknown packet code {code}")
    segment = SEGMENTS.get(segment_code)
    if segment is None:
        raise PacketError(f"unknown exchange segment code {segment_code}")
    return reader(segment, str(security), received, body)


def subscribe_messages(instruments: list[Instrument], mode: str) -> list[str]:
    """The JSON subscribe requests, at most 100 instruments each, duplicates removed."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
    known = set(SEGMENTS.values())
    unique: dict[tuple[str, str], None] = {}
    for inst in instruments:
        if inst.exchange_segment not in known:
            raise ValueError(f"{inst.symbol}: the feed has no segment {inst.exchange_segment!r}")
        if not inst.security_id.isdigit():
            raise ValueError(f"{inst.symbol}: security ID {inst.security_id!r} is not a number")
        unique[inst.key] = None
    keys = list(unique)
    if not keys:
        raise ValueError("no instruments to subscribe to")
    if len(keys) > MAX_INSTRUMENTS:
        raise ValueError(f"{len(keys)} instruments exceed the {MAX_INSTRUMENTS} one connection allows")
    return [
        json.dumps({"RequestCode": MODES[mode], "InstrumentCount": len(chunk),
                    "InstrumentList": [{"ExchangeSegment": s, "SecurityId": i} for s, i in chunk]})
        for chunk in (keys[n:n + PER_MESSAGE] for n in range(0, len(keys), PER_MESSAGE))
    ]


def _default_connect(url: str):
    from websockets.sync.client import connect

    return connect(url, open_timeout=OPEN_TIMEOUT, max_size=MAX_FRAME)


class DhanFeed:
    """Streams ticks for a list of instruments over one connection.

    Reconnects with exponential backoff and jitter after a dropped connection and
    reports the time away as a ``gap`` notice. A tick whose exchange time is far
    behind (or ahead of) our receive time is still yielded, with a ``stale_tick``
    (``future_tick``) notice, at most once a minute per instrument.

    Single use: after ``close()`` or a raised error, build a new feed.
    """

    name = SOURCE

    def __init__(self, mode: str = "ticker", *, max_tick_age: float = 5.0, clock_tolerance: float = 2.0,
                 silence: float = 30.0, backoff: tuple[float, float] = (1.0, 60.0), notice_every: float = 60.0,
                 connect: Callable[[str], object] = _default_connect,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 sleep: Callable[[float], object] | None = None,
                 rng: Callable[[], float] = random.random):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
        self.mode = mode
        self.max_tick_age, self.clock_tolerance = max_tick_age, clock_tolerance
        self.silence, self.backoff, self.notice_every = silence, backoff, notice_every
        self.stats: Counter[str] = Counter()
        self.last_error = ""  # why the connection last dropped, with the token removed
        self._stop = threading.Event()
        self._connect, self._now, self._rng = connect, now, rng
        self._sleep = sleep or self._stop.wait
        self._noticed: dict[tuple, datetime] = {}
        self._heard: datetime | None = None  # last sign of life from Dhan, on any connection
        self._connected_before = False
        self._delivered = False  # whether the current connection received a frame

    def close(self) -> None:
        self._stop.set()

    def stream(self, instruments: list[Instrument]) -> Iterator[FeedEvent]:
        messages = subscribe_messages(instruments, self.mode)
        token, client_id = get_access_token(), get_client_id()
        url = f"{FEED_URL}?" + urlencode({"version": 2, "token": token, "clientId": client_id, "authType": 2})
        count = len({i.key for i in instruments})
        wait = self.backoff[0]
        while not self._stop.is_set():
            self._delivered = False
            try:
                yield from self._serve(url, token, messages, count)
            except InvalidStatus as exc:
                self._refused(exc.response.status_code)
            except (ConnectionClosed, InvalidHandshake, OSError) as exc:
                self.stats["dropped"] += 1
                self.last_error = str(exc).replace(token, "***")
            if self._stop.is_set():
                return
            if self._delivered:
                wait = self.backoff[0]
            self._sleep(wait * (1 + 0.2 * self._rng()))
            if not self._delivered:
                wait = min(wait * 2, self.backoff[1])

    def _refused(self, status: int) -> None:
        if status in (401, 403):
            raise DhanNotConfiguredError(
                f"Dhan refused the feed connection (HTTP {status}); the token or client ID is invalid "
                "or expired, or the Data API is not subscribed.") from None
        self.stats["dropped"] += 1
        self.last_error = f"HTTP {status} at connect"

    def _serve(self, url: str, token: str, messages: list[str], count: int) -> Iterator[FeedEvent]:
        """One connection: open, subscribe, then read until it drops or the feed is closed."""
        conn = self._open(url, token)
        try:
            for message in messages:
                conn.send(message)
            yield from self._announce(count)
            while not self._stop.is_set():
                try:
                    frame = conn.recv(timeout=POLL_SECONDS)
                except TimeoutError:
                    yield from self._quiet()
                    continue
                self._heard = received = self._now()
                self._delivered = True
                self.stats["frames"] += 1
                yield from self._handle(frame, received)
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - a connection already gone has nothing to close
                pass

    def _open(self, url: str, token: str):
        try:
            return self._connect(url)
        except (InvalidStatus, ConnectionClosed):
            raise
        except (InvalidHandshake, OSError) as exc:
            raise FeedDropped(str(exc).replace(token, "***")) from None

    def _announce(self, count: int) -> Iterator[FeedEvent]:
        now = self._now()
        yield FeedNotice("connected", now, f"subscribed to {count} instruments in {self.mode} mode", SOURCE)
        if self._connected_before:
            self.stats["reconnects"] += 1
            yield FeedNotice("gap", now, f"no data from {self._heard:%H:%M:%S} to {now:%H:%M:%S} UTC "
                             f"(after: {self.last_error or 'unknown'}); nothing was filled in",
                             SOURCE, since=self._heard)
        self._connected_before, self._heard = True, now

    def _quiet(self) -> Iterator[FeedEvent]:
        now = self._now()
        quiet = (now - self._heard).total_seconds()
        if quiet >= self.silence and self._due(("silent",), now):
            yield FeedNotice("silent", now, f"no frame for {quiet:.0f} s; the connection is open", SOURCE)

    def _due(self, key: tuple, now: datetime) -> bool:
        last = self._noticed.get(key)
        if last is not None and (now - last).total_seconds() < self.notice_every:
            return False
        self._noticed[key] = now
        return True

    def _handle(self, frame, received: datetime) -> Iterator[FeedEvent]:
        if isinstance(frame, str):
            problem = "a text frame arrived; binary packets are expected"
        else:
            try:
                event = parse_packet(frame, received)
            except PacketError as exc:
                problem = str(exc)
            else:
                yield from self._deliver(event)
                return
        self.stats["unparsed"] += 1
        if self._due(("unparsed", problem), received):
            yield FeedNotice("unparsed", received, problem, SOURCE)

    def _deliver(self, event: FeedEvent | None) -> Iterator[FeedEvent]:
        if event is None:
            self.stats["ignored"] += 1
            return
        if isinstance(event, Tick):
            self.stats["ticks"] += 1
            yield from self._check_age(event)
        elif isinstance(event, OpenInterest):
            self.stats["oi"] += 1
        else:
            self.stats["prev_close"] += 1
        yield event

    def _check_age(self, tick: Tick) -> Iterator[FeedEvent]:
        age = tick.age_seconds
        if age > self.max_tick_age:
            kind = "stale_tick"
            text = f"last trade {age:.1f} s before it was received (limit {self.max_tick_age:g} s)"
        elif age < -self.clock_tolerance:
            kind = "future_tick"
            text = f"last trade {-age:.1f} s after it was received; clocks or time zone differ"
        else:
            return
        self.stats[kind] += 1
        if self._due((kind, tick.exchange_segment, tick.security_id), tick.received_time):
            yield FeedNotice(kind, tick.received_time, text, SOURCE,
                             exchange_segment=tick.exchange_segment, security_id=tick.security_id)
