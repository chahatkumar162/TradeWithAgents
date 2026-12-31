"""Dhan live feed: packet parsing, subscriptions, reconnects and stale-tick flags.

No network: a fake connection stands in for the WebSocket and a hand-driven clock for time.
"""

from __future__ import annotations

import json
import struct
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.http11 import Response

import cli.main as m
from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors import dhan_feed as feed_module
from tradingagents.dataflows.vendors.dhan import (
    DhanDataNotSubscribedError,
    DhanNotConfiguredError,
    DhanRequestError,
)
from tradingagents.dataflows.vendors.dhan_feed import (
    DhanFeed,
    FeedDropped,
    PacketError,
    _f32,
    parse_packet,
    subscribe_messages,
)
from tradingagents.market.feed import MarketFeed
from tradingagents.market.models import FeedNotice, Instrument, OpenInterest, PrevClose, Tick

pytestmark = pytest.mark.unit

TOKEN = "secret-token-value"
BASE = datetime(2026, 11, 9, 5, 0, tzinfo=UTC)  # 10:30 in India
EPOCH = int(BASE.timestamp())


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("DHAN_CLIENT_ID", "1000000001")


def packet(code, segment, security, body=b""):
    return struct.pack("<BHBI", code, 8 + len(body), segment, security) + body


def ticker(ltp=22936.55, ltt=EPOCH, segment=0, security=13):
    return packet(2, segment, security, struct.pack("<fi", ltp, ltt))


def quote(ltp=4012.55, ltt=EPOCH):
    body = struct.pack("<fHifiiiffff", ltp, 25, ltt, 4010.0, 123456, 900, 800, 4000.0, 3990.0, 4020.0, 3985.0)
    return packet(4, 1, 11536, body)


def full(bid=4012.5, ask=4012.6, ltt=EPOCH):
    body = struct.pack("<fHifiiiiiiffff", 4012.55, 25, ltt, 4010.0, 123456, 900, 800, 55000, 60000, 50000,
                       4000.0, 3990.0, 4020.0, 3985.0)
    body += struct.pack("<iihhff", 100, 200, 3, 4, bid, ask) + bytes(80)
    return packet(8, 2, 4001, body)


def disconnect(code):
    return packet(50, 0, 0, struct.pack("<h", code))


def inst(security="13", segment="IDX_I", symbol="NIFTY"):
    return Instrument(security, segment, "INDEX", symbol, symbol, symbol, 1, None, None, None)


# --- packets --------------------------------------------------------------

def test_a_ticker_packet_is_a_tick():
    tick = parse_packet(ticker(), BASE)

    assert tick == Tick("IDX_I", "13", BASE, BASE, 22936.55, "dhan")


def test_a_quote_packet_carries_quantity_and_volume():
    tick = parse_packet(quote(), BASE)

    assert (tick.exchange_segment, tick.security_id, tick.ltp) == ("NSE_EQ", "11536", 4012.55)
    assert (tick.last_quantity, tick.volume, tick.oi) == (25, 123456, None)


def test_a_full_packet_adds_open_interest_and_the_best_bid_and_ask():
    tick = parse_packet(full(), BASE)

    assert tick.exchange_segment == "NSE_FNO"
    assert (tick.oi, tick.bid, tick.bid_quantity, tick.ask, tick.ask_quantity) == (55000, 4012.5, 100, 4012.6, 200)


def test_an_empty_side_of_the_book_is_none_not_zero():
    tick = parse_packet(full(bid=0.0), BASE)

    assert (tick.bid, tick.bid_quantity) == (None, None)
    assert tick.ask == 4012.6


def test_oi_and_previous_close_packets():
    assert parse_packet(packet(5, 2, 4001, struct.pack("<i", 61000)), BASE) == OpenInterest(
        "NSE_FNO", "4001", BASE, 61000, "dhan")
    assert parse_packet(packet(6, 1, 11536, struct.pack("<fi", 3999.95, 0)), BASE) == PrevClose(
        "NSE_EQ", "11536", BASE, 3999.95, 0, "dhan")


def test_market_status_is_ignored_on_purpose():
    assert parse_packet(packet(7, 1, 0, b"\x01"), BASE) is None


@pytest.mark.parametrize("data, message", [
    (b"\x02\x00", "shorter than the 8-byte header"),
    (packet(1, 0, 13, bytes(8)), "layout is not documented"),
    (packet(99, 0, 13, bytes(8)), "unknown packet code 99"),
    (packet(2, 6, 13, struct.pack("<fi", 1.0, EPOCH)), "unknown exchange segment code 6"),
    (packet(2, 0, 13, b"\x00\x00"), "expected at least 8"),
    (ticker(ltt=0), "no last-trade time"),
    (ticker(ltp=0.0), "not a price"),
    (ticker(ltp=float("nan")), "not a price"),
])
def test_a_frame_that_cannot_be_read_is_a_packet_error(data, message):
    with pytest.raises(PacketError, match=message):
        parse_packet(data, BASE)


@pytest.mark.parametrize("code, error", [
    (806, DhanDataNotSubscribedError),
    (807, DhanNotConfiguredError),
    (810, DhanNotConfiguredError),
    (804, DhanRequestError),
    (805, VendorUnavailableError),
    (800, FeedDropped),
    (999, FeedDropped),
])
def test_a_disconnect_packet_raises_the_matching_error(code, error):
    with pytest.raises(error, match=str(code)):
        parse_packet(disconnect(code), BASE)


@pytest.mark.parametrize("value", [22936.55, 4012.55, 0.05, 1234.5, 99999.95, 3999.95])
def test_float32_prices_read_as_the_decimal_that_was_meant(value):
    assert _f32(struct.unpack("<f", struct.pack("<f", value))[0]) == value


# --- subscriptions --------------------------------------------------------

def test_subscribe_messages_batch_at_100_and_drop_duplicates():
    stocks = [inst(str(n), "NSE_EQ", f"S{n}") for n in range(250)]

    messages = [json.loads(x) for x in subscribe_messages([*stocks, stocks[0]], "quote")]

    assert [x["InstrumentCount"] for x in messages] == [100, 100, 50]
    assert {x["RequestCode"] for x in messages} == {17}
    assert messages[0]["InstrumentList"][0] == {"ExchangeSegment": "NSE_EQ", "SecurityId": "0"}


@pytest.mark.parametrize("instruments, mode, message", [
    ([], "ticker", "no instruments"),
    ([inst()], "depth", "mode must be one of"),
    ([inst(segment="NSE_FNO_X")], "ticker", "no segment"),
    ([inst(security="abc")], "ticker", "not a number"),
    ([inst(str(n), "NSE_EQ", f"S{n}") for n in range(5001)], "ticker", "exceed the 5000"),
])
def test_bad_subscriptions_are_refused_before_connecting(instruments, mode, message):
    with pytest.raises(ValueError, match=message):
        subscribe_messages(instruments, mode)


# --- the feed -------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = BASE + timedelta(seconds=0.5)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += timedelta(seconds=seconds)


class FakeConn:
    """Frames in order; a callable runs and is skipped, an exception is raised; then idle."""

    def __init__(self, frames=(), on_idle=lambda: None):
        self.frames, self.on_idle, self.sent, self.closed = list(frames), on_idle, [], False

    def send(self, message):
        self.sent.append(message)

    def recv(self, timeout=None):
        while self.frames and callable(self.frames[0]):
            self.frames.pop(0)()
        if not self.frames:
            self.on_idle()
            raise TimeoutError
        item = self.frames.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


def make_feed(connections, **kw):
    clock, queue, urls, sleeps = Clock(), list(connections), [], []

    def connect(url):
        urls.append(url)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def sleep(seconds):
        sleeps.append(seconds)
        clock.advance(seconds)

    feed = DhanFeed(connect=connect, now=clock, sleep=sleep, rng=lambda: 0.0, **kw)
    return feed, urls, sleeps, clock


def take(feed, count, instruments=None):
    stream = feed.stream(instruments or [inst()])
    try:
        return [next(stream) for _ in range(count)]
    finally:
        stream.close()


def refused(status):
    return InvalidStatus(Response(status, "refused", Headers(), b""))


def test_the_feed_connects_subscribes_and_yields_ticks():
    conn = FakeConn([ticker()])
    feed, urls, _, _ = make_feed([conn])

    notice, tick = take(feed, 2)

    assert notice.kind == "connected" and "1 instruments in ticker mode" in notice.detail
    assert tick.ltp == 22936.55
    assert json.loads(conn.sent[0]) == {"RequestCode": 15, "InstrumentCount": 1,
                                        "InstrumentList": [{"ExchangeSegment": "IDX_I", "SecurityId": "13"}]}
    assert {"version=2", "clientId=1000000001", "authType=2", f"token={TOKEN}"} <= set(urls[0].split("?")[1].split("&"))
    assert conn.closed


def test_the_token_never_appears_in_an_event_or_a_stored_error():
    errors = [OSError(f"cannot reach wss://api-feed.dhan.co?token={TOKEN}"), FakeConn([ticker()])]
    feed, _, _, _ = make_feed(errors)

    events = take(feed, 2)

    assert TOKEN not in repr(events) and TOKEN not in feed.last_error
    assert "***" in feed.last_error


def test_a_dropped_connection_reconnects_and_reports_the_gap():
    first = FakeConn([ticker(), ConnectionClosedError(None, None)])
    second = FakeConn([ticker(ltt=EPOCH + 1)])
    feed, _, sleeps, _ = make_feed([first, second])

    events = take(feed, 5)

    assert [e.kind if isinstance(e, FeedNotice) else "tick" for e in events] == [
        "connected", "tick", "connected", "gap", "tick"]
    gap = events[3]
    assert gap.since == BASE + timedelta(seconds=0.5)
    assert gap.at == BASE + timedelta(seconds=1.5)
    assert "nothing was filled in" in gap.detail
    assert sleeps == [1.0]
    assert (feed.stats["reconnects"], feed.stats["dropped"]) == (1, 1)
    assert first.closed


def test_a_feed_that_cannot_connect_backs_off_then_recovers():
    down = [OSError("unreachable")] * 3
    feed, _, sleeps, _ = make_feed([*down, FakeConn([ticker()])], backoff=(1.0, 3.0))

    events = take(feed, 2)

    assert sleeps == [1.0, 2.0, 3.0]  # doubles, capped at the maximum
    assert events[0].kind == "connected"  # nothing was lost before the first connection: no gap
    assert feed.stats["dropped"] == 3


def test_a_server_error_at_connect_is_retried_but_a_rejected_token_is_not():
    feed, _, sleeps, _ = make_feed([refused(503), FakeConn([ticker()])])
    take(feed, 2)
    assert (sleeps, feed.last_error) == ([1.0], "HTTP 503 at connect")

    feed, urls, sleeps, _ = make_feed([refused(401), FakeConn()])
    with pytest.raises(DhanNotConfiguredError, match="HTTP 401"):
        list(feed.stream([inst()]))
    assert len(urls) == 1 and sleeps == []


@pytest.mark.parametrize("code, error", [(805, VendorUnavailableError), (806, DhanDataNotSubscribedError),
                                         (808, DhanNotConfiguredError)])
def test_a_disconnect_that_retrying_cannot_fix_ends_the_stream(code, error):
    conn = FakeConn([ticker(), disconnect(code)])
    feed, urls, sleeps, _ = make_feed([conn, FakeConn()])

    with pytest.raises(error):
        list(feed.stream([inst()]))

    assert len(urls) == 1 and sleeps == [] and conn.closed


def test_a_disconnect_that_retrying_can_fix_reconnects():
    feed, urls, sleeps, _ = make_feed([FakeConn([disconnect(800)]), FakeConn([ticker()])])

    take(feed, 4)

    assert len(urls) == 2 and sleeps == [1.0]
    assert "800 internal server error" in feed.last_error


def test_a_stale_tick_is_flagged_once_a_minute_per_instrument():
    clock_holder = {}
    stale = lambda seconds: ticker(ltt=EPOCH - seconds)  # noqa: E731
    conn = FakeConn([stale(30), stale(31), lambda: clock_holder["c"].advance(61), ticker(ltt=EPOCH + 30)])
    feed, _, _, clock = make_feed([conn])
    clock_holder["c"] = clock

    events = take(feed, 6)

    kinds = [e.kind if isinstance(e, FeedNotice) else "tick" for e in events]
    assert kinds == ["connected", "stale_tick", "tick", "tick", "stale_tick", "tick"]
    assert events[1].security_id == "13" and "30.5 s" in events[1].detail
    assert feed.stats["stale_tick"] == 3 and feed.stats["ticks"] == 3  # the late ticks are kept, and counted


def test_a_tick_from_the_future_is_flagged_and_a_slightly_late_one_is_not():
    feed, _, _, _ = make_feed([FakeConn([ticker(ltt=EPOCH - 3), ticker(ltt=EPOCH + 60)])])

    events = take(feed, 4)

    assert [e.kind if isinstance(e, FeedNotice) else "tick" for e in events] == [
        "connected", "tick", "future_tick", "tick"]
    assert "clocks or time zone differ" in events[2].detail


def test_unreadable_frames_are_reported_once_and_counted():
    index = packet(1, 0, 13, bytes(8))
    feed, _, _, _ = make_feed([FakeConn([index, "a text frame", index, ticker()])])

    events = take(feed, 4)

    notices = [e for e in events if isinstance(e, FeedNotice) and e.kind == "unparsed"]
    assert len(notices) == 2  # the second index packet is not announced again
    assert isinstance(events[-1], Tick)
    assert feed.stats["unparsed"] == 3


def test_a_silent_connection_is_reported_without_dropping_it():
    clock_holder = {}
    conn = FakeConn(on_idle=lambda: clock_holder["c"].advance(10))
    feed, urls, _, clock = make_feed([conn], silence=30.0)
    clock_holder["c"] = clock

    events = take(feed, 2)

    assert events[1].kind == "silent" and "no frame for 30 s" in events[1].detail
    assert len(urls) == 1


def test_close_stops_the_stream_and_closes_the_connection():
    holder = {}
    conn = FakeConn([ticker()], on_idle=lambda: holder["feed"].close())
    feed, _, sleeps, _ = make_feed([conn])
    holder["feed"] = feed

    events = list(feed.stream([inst()]))

    assert [type(e).__name__ for e in events] == ["FeedNotice", "Tick"]
    assert conn.closed and sleeps == []


def test_the_feed_is_a_market_feed():
    assert isinstance(DhanFeed(), MarketFeed)
    with pytest.raises(ValueError, match="mode must be one of"):
        DhanFeed("depth")


def test_the_module_ships_the_documented_limits():
    assert (feed_module.MAX_INSTRUMENTS, feed_module.PER_MESSAGE) == (5000, 100)


# --- the command ----------------------------------------------------------

MASTER = (
    "EXCH_ID,SEGMENT,SECURITY_ID,INSTRUMENT,UNDERLYING_SYMBOL,SYMBOL_NAME,DISPLAY_NAME,"
    "LOT_SIZE,SM_EXPIRY_DATE,STRIKE_PRICE,OPTION_TYPE\n"
    "NSE,I,13,INDEX,NIFTY,NIFTY,Nifty 50,1,,,\n"
    "NSE,E,11536,EQUITY,,TCS,TCS,1,,,\n"
)


class FakeFeed:
    fail = None

    def __init__(self, mode, **kwargs):
        self.mode, self.kwargs, self.stats = mode, kwargs, Counter(ticks=1, stale_tick=1)

    def stream(self, instruments):
        self.instruments = instruments
        yield Tick("IDX_I", "13", BASE, BASE + timedelta(seconds=0.5), 22936.55, "dhan", volume=7)
        yield FeedNotice("stale_tick", BASE, "last trade 30.5 s before it was received", "dhan",
                         exchange_segment="IDX_I", security_id="13")
        if self.fail:
            raise self.fail

    def close(self):
        pass


@pytest.fixture
def watch(monkeypatch, tmp_path):
    FakeFeed.fail = None
    monkeypatch.setattr(feed_module, "DhanFeed", FakeFeed)
    path = tmp_path / "master.csv"
    path.write_text(MASTER, encoding="utf-8")
    return lambda *args: CliRunner().invoke(m.app, ["feed-watch", *args, "--file", str(path)])


def test_feed_watch_prints_ticks_notices_and_a_summary(watch):
    result = watch("NIFTY", "TCS", "--mode", "quote", "--max-age", "3")

    assert result.exit_code == 0, result.output
    assert "Watching Nifty 50, TCS" in result.output
    assert "10:30:00.500 Nifty 50 22936.55" in result.output.replace("\n", " ")  # IST
    assert "vol 7" in result.output
    assert "NOTICE stale_tick Nifty 50" in result.output
    assert "Summary: stale_tick 1, ticks 1" in result.output


def test_feed_watch_reports_a_feed_failure_after_the_summary(watch):
    FakeFeed.fail = DhanDataNotSubscribedError("Data API not subscribed")

    result = watch("NIFTY")

    assert result.exit_code == 1
    assert "Summary:" in result.output and "Data API not subscribed" in result.output


def test_feed_watch_names_a_symbol_it_cannot_find(watch):
    result = watch("NOSUCH")

    assert result.exit_code == 1 and "NOSUCH" in result.output
