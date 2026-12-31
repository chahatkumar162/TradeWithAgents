"""Dhan market adapter: candles, expiries, option chain and error mapping.

HTTP is mocked with payloads shaped like Dhan's documented examples; no token
or network is used.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import requests

from tests import provider_conformance as conformance
from tradingagents.dataflows.errors import NoMarketDataError, VendorUnavailableError
from tradingagents.dataflows.vendors import dhan, dhan_market
from tradingagents.dataflows.vendors.dhan_market import IST, DhanProvider
from tradingagents.market.models import Candle, Instrument, Interval, Tick

TOKEN = "eyJ-secret-token"

NIFTY = Instrument("13", "IDX_I", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)
NIFTY_FUT = Instrument("48704", "NSE_FNO", "FUTIDX", "NIFTY", "NIFTY", "NIFTY OCT FUT", 65,
                       date(2026, 10, 27), None, None)


def ist(*args) -> datetime:
    return datetime(*args, tzinfo=IST)


def epoch(dt: datetime) -> int:
    return int(dt.timestamp())


def candle_payload(starts, oi=None):
    n = len(starts)
    payload = {
        "timestamp": [epoch(s) for s in starts],
        "open": [100.0 + i for i in range(n)],
        "high": [101.0 + i for i in range(n)],
        "low": [99.0 + i for i in range(n)],
        "close": [100.5 + i for i in range(n)],
        "volume": [1000 + i for i in range(n)],
    }
    if oi is not None:
        payload["open_interest"] = oi
    return payload


class _Response:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


@pytest.fixture
def creds(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("DHAN_CLIENT_ID", "1100003626")


@pytest.fixture
def http(monkeypatch):
    """Queue responses; record (url, json, headers) of every POST."""
    calls, queue = [], []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json, headers))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(dhan_market.requests, "post", fake_post)
    return calls, queue


class _Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(round(seconds, 3))
        self.t += seconds


@pytest.fixture
def clock():
    return _Clock()


@pytest.fixture
def provider(clock):
    return DhanProvider(clock=clock, sleep=clock.sleep, now=lambda: datetime(2026, 10, 26, 6, 0, tzinfo=UTC))


@pytest.mark.unit
def test_provider_meets_the_interface(provider):
    conformance.check_provider(provider)


@pytest.mark.unit
def test_intraday_request_and_parsed_candles(creds, http, provider):
    calls, queue = http
    starts = [ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 9, 16)]
    queue.append(_Response(candle_payload(starts, oi=[10, 20])))
    start, end = ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 15, 30)
    candles = provider.candles(NIFTY_FUT, Interval.M1, start, end)

    url, body, headers = calls[0]
    assert url.endswith("/charts/intraday")
    assert body == {"securityId": "48704", "exchangeSegment": "NSE_FNO", "instrument": "FUTIDX",
                    "oi": True, "interval": "1",
                    "fromDate": "2026-10-23 09:15:00", "toDate": "2026-10-23 15:30:00"}
    assert headers["access-token"] == TOKEN
    assert "client-id" not in headers
    assert [c.start for c in candles] == [s.astimezone(UTC) for s in starts]
    assert candles[0] == Candle("NSE_FNO", "48704", Interval.M1, starts[0].astimezone(UTC),
                                100.0, 101.0, 99.0, 100.5, 1000, 10, "dhan")
    conformance.check_candles(provider, candles, Interval.M1, start, end)


@pytest.mark.unit
def test_index_candles_ask_without_oi_and_drop_its_zeros(creds, http, provider):
    calls, queue = http
    queue.append(_Response(candle_payload([ist(2026, 10, 23, 9, 15)], oi=[0])))
    candles = provider.candles(NIFTY, Interval.M5, ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 9, 20))
    assert calls[0][1]["oi"] is False
    assert calls[0][1]["interval"] == "5"
    assert candles[0].oi is None


@pytest.mark.unit
def test_long_intraday_ranges_are_split_and_overlaps_deduplicated(creds, http, provider):
    calls, queue = http
    start, end = ist(2026, 1, 1, 9, 15), ist(2026, 7, 1, 9, 15)  # 181 days -> 3 requests
    boundary = start + dhan_market.INTRADAY_SPAN
    queue += [_Response(candle_payload([start, boundary])),
              _Response(candle_payload([boundary, boundary + timedelta(minutes=1)])),
              _Response(candle_payload([]))]
    candles = provider.candles(NIFTY, Interval.M1, start, end)
    assert len(calls) == 3
    spans = [(datetime.fromisoformat(b["fromDate"]), datetime.fromisoformat(b["toDate"])) for _, b, _ in calls]
    assert all(t - f <= timedelta(days=89) for f, t in spans)
    assert spans[0][0] == start.replace(tzinfo=None)
    assert spans[-1][1] == end.replace(tzinfo=None)
    assert [c.start for c in candles] == [x.astimezone(UTC) for x in
                                          (start, boundary, boundary + timedelta(minutes=1))]
    conformance.check_candles(provider, candles, Interval.M1, start, end)


@pytest.mark.unit
def test_daily_candles_use_an_exclusive_to_date_and_ist_midnights(creds, http, provider):
    calls, queue = http
    days = [ist(2026, 10, 22), ist(2026, 10, 23), ist(2026, 10, 26)]
    queue.append(_Response(candle_payload(days)))
    start, end = ist(2026, 10, 22), ist(2026, 10, 26)
    candles = provider.candles(NIFTY, Interval.D1, start, end)
    assert calls[0][0].endswith("/charts/historical")
    assert (calls[0][1]["fromDate"], calls[0][1]["toDate"]) == ("2026-10-22", "2026-10-27")
    assert "interval" not in calls[0][1]
    assert [c.start for c in candles] == [days[0].astimezone(UTC), days[1].astimezone(UTC)]


@pytest.mark.unit
def test_unsupported_interval_and_naive_times_are_refused(creds, provider):
    with pytest.raises(ValueError, match="timezone-aware"):
        provider.candles(NIFTY, Interval.M1, datetime(2026, 10, 23, 9, 15), ist(2026, 10, 23, 10))
    with pytest.raises(ValueError):
        provider.candles(NIFTY, "1w", ist(2026, 10, 23), ist(2026, 10, 30))


@pytest.mark.unit
def test_an_empty_range_makes_no_request(creds, http, provider):
    assert provider.candles(NIFTY, Interval.M1, ist(2026, 10, 23, 10), ist(2026, 10, 23, 10)) == []
    assert http[0] == []


@pytest.mark.unit
def test_ragged_candle_arrays_are_rejected(creds, http, provider):
    payload = candle_payload([ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 9, 16)])
    payload["close"] = payload["close"][:1]
    http[1].append(_Response(payload))
    with pytest.raises(VendorUnavailableError, match="different lengths"):
        provider.candles(NIFTY, Interval.M1, ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 10))


CHAIN = {
    "data": {
        "last_price": 25642.8,
        "oc": {
            "25700.000000": {"ce": {"last_price": 100, "security_id": 42530, "oi": 5}},
            "25650.000000": {
                "ce": {"average_price": 146.99, "greeks": {"delta": 0.53871, "theta": -15.1539,
                                                            "gamma": 0.00132, "vega": 12.18593},
                       "implied_volatility": 9.789, "last_price": 134, "oi": 3786445,
                       "previous_close_price": 244.85, "previous_oi": 402220,
                       "previous_volume": 31931705, "security_id": 42528, "top_ask_price": 134,
                       "top_ask_quantity": 1365, "top_bid_price": 133.55, "top_bid_quantity": 1625,
                       "volume": 117567970},
                "pe": {"last_price": 132.8, "security_id": 42529, "oi": 3096145,
                       "greeks": {"delta": -0.46732}},
            },
        },
    },
    "status": "success",
}


@pytest.mark.unit
def test_option_chain_request_and_parsing(creds, http, provider):
    calls, queue = http
    queue.append(_Response(CHAIN))
    chain = provider.option_chain(NIFTY, date(2026, 10, 27))
    url, body, headers = calls[0]
    assert url.endswith("/optionchain")
    assert body == {"UnderlyingScrip": 13, "UnderlyingSeg": "IDX_I", "Expiry": "2026-10-27"}
    assert headers["client-id"] == "1100003626"
    assert chain.spot == 25642.8
    assert [(q.strike, q.option_type) for q in chain.quotes] == [
        (25650.0, "CE"), (25650.0, "PE"), (25700.0, "CE")]
    ce = chain.quotes[0]
    assert (ce.security_id, ce.ltp, ce.bid, ce.ask, ce.oi, ce.iv, ce.delta, ce.vega) == (
        "42528", 134.0, 133.55, 134.0, 3786445, 9.789, 0.53871, 12.18593)
    assert chain.quotes[2].delta is None
    conformance.check_chain(provider, chain)


@pytest.mark.unit
@pytest.mark.parametrize("payload", [{"status": "failure"}, {"data": None}, {"data": {"oc": ["x"]}}, []])
def test_a_malformed_chain_is_unavailable(creds, http, provider, payload):
    http[1].append(_Response(payload))
    with pytest.raises(VendorUnavailableError, match="unexpected option chain"):
        provider.option_chain(NIFTY, date(2026, 10, 27))


@pytest.mark.unit
@pytest.mark.parametrize("oc", [None, [], {}])
def test_a_chain_without_strikes_is_empty(creds, http, provider, oc):
    http[1].append(_Response({"data": {"last_price": 25000.0, "oc": oc}}))
    assert provider.option_chain(NIFTY, date(2026, 10, 27)).quotes == ()


@pytest.mark.unit
def test_expiries_are_sorted_dates(creds, http, provider):
    calls, queue = http
    queue.append(_Response({"data": ["2026-11-24", "2026-10-27", "2026-11-03"], "status": "success"}))
    assert provider.expiries(NIFTY) == [date(2026, 10, 27), date(2026, 11, 3), date(2026, 11, 24)]
    assert calls[0][1] == {"UnderlyingScrip": 13, "UnderlyingSeg": "IDX_I"}


@pytest.mark.unit
def test_the_same_chain_request_waits_three_seconds(creds, http, clock, provider):
    _, queue = http
    queue += [_Response(CHAIN), _Response(CHAIN), _Response(CHAIN)]
    provider.option_chain(NIFTY, date(2026, 10, 27))
    provider.option_chain(NIFTY, date(2026, 11, 3))   # a different request: no wait
    provider.option_chain(NIFTY, date(2026, 10, 27))  # a repeat: waits out the 3 seconds
    assert clock.slept == [3.0]


@pytest.mark.unit
def test_data_calls_are_spaced_for_the_rate_limit(creds, http, clock, provider):
    _, queue = http
    queue += [_Response(candle_payload([])), _Response(candle_payload([]))]
    provider.candles(NIFTY, Interval.M1, ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 10))
    provider.candles(NIFTY, Interval.M1, ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 10))
    assert clock.slept == [0.2]


@pytest.mark.unit
def test_chain_needs_a_client_id(monkeypatch, provider):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", TOKEN)
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)
    with pytest.raises(dhan.DhanNotConfiguredError, match="DHAN_CLIENT_ID"):
        provider.option_chain(NIFTY, date(2026, 10, 27))


@pytest.mark.unit
@pytest.mark.parametrize(("status", "body", "error"), [
    (400, {"errorCode": "806", "errorMessage": "Data APIs not subscribed"}, dhan.DhanDataNotSubscribedError),
    (401, {"errorCode": "807", "errorMessage": f"expired {TOKEN}"}, dhan.DhanNotConfiguredError),
    (400, {"errorCode": "805", "errorMessage": "Too many requests"}, VendorUnavailableError),
    (400, {"errorCode": "813", "errorMessage": "Invalid SecurityId"}, dhan.DhanRequestError),
    (400, {"errorCode": "DH-907", "errorMessage": "no data"}, NoMarketDataError),
    (500, None, VendorUnavailableError),
])
def test_dhan_errors_map_to_typed_errors_without_the_token(creds, http, provider, status, body, error):
    http[1].append(_Response(body, status))
    with pytest.raises(error) as excinfo:
        provider.candles(NIFTY, Interval.M1, ist(2026, 10, 23, 9, 15), ist(2026, 10, 23, 10))
    assert TOKEN not in str(excinfo.value)


@pytest.mark.unit
def test_not_subscribed_is_still_a_configuration_error(creds, http, provider):
    http[1].append(_Response({"errorCode": "806", "errorMessage": "Data APIs not subscribed"}, 400))
    with pytest.raises(dhan.DhanNotConfiguredError):
        provider.expiries(NIFTY)


@pytest.mark.unit
def test_network_failure_is_unavailable(creds, http, provider):
    http[1].append(requests.ConnectionError(f"down {TOKEN}"))
    with pytest.raises(VendorUnavailableError) as excinfo:
        provider.expiries(NIFTY)
    assert TOKEN not in str(excinfo.value)


@pytest.mark.unit
def test_instruments_refuses_a_past_day_that_was_never_cached(tmp_path):
    provider = DhanProvider(tmp_path, now=lambda: datetime(2026, 10, 26, 6, 0, tzinfo=UTC))
    with pytest.raises(dhan.DhanRequestError, match="only the current"):
        provider.instruments(date(2026, 10, 1))


@pytest.mark.unit
def test_models_refuse_naive_times():
    with pytest.raises(ValueError, match="timezone-aware"):
        Candle("IDX_I", "13", Interval.M1, datetime(2026, 10, 23, 9, 15), 1.0, 1.0, 1.0, 1.0, 0, None, "x")
    now = datetime.now(UTC)
    tick = Tick("IDX_I", "13", now - timedelta(seconds=2), now, 25000.0, "dhan")
    assert tick.age_seconds == pytest.approx(2.0)
