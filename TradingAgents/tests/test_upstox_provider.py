from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import requests

from tradingagents.dataflows.errors import VendorNotConfiguredError, VendorUnavailableError
from tradingagents.dataflows.vendors.upstox import UpstoxProvider
from tradingagents.market.models import Instrument, Interval


class FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, *, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        return self.responses.pop(0)


def index(name: str = "NIFTY") -> Instrument:
    return Instrument("13", "IDX_I", "INDEX", name, name, name, 0, None, None, None)


def test_index_candles_use_v3_payload_and_preserve_identity():
    session = FakeSession([
        FakeResponse(200, {
            "status": "success",
            "data": {"candles": [[
                "2026-04-10T09:15:00+05:30", 23100, 23125, 23090, 23110, 12500, 0
            ]]},
        })
    ])
    provider = UpstoxProvider(token="secret", session=session, now=lambda: datetime(2026, 4, 10, tzinfo=UTC))

    candles = provider.candles(
        index(), Interval.M5,
        datetime(2026, 4, 10, 3, 30, tzinfo=UTC),
        datetime(2026, 4, 10, 4, 0, tzinfo=UTC),
    )

    assert len(candles) == 1
    assert candles[0].start == datetime(2026, 4, 10, 3, 45, tzinfo=UTC)
    assert candles[0].close == 23110
    assert candles[0].security_id == "13"
    assert candles[0].source == "upstox"
    assert session.calls[0]["url"].endswith(
        "/v3/historical-candle/intraday/NSE_INDEX%7CNifty%2050/minutes/5"
    )
    assert session.calls[0]["headers"]["Authorization"] == "Bearer secret"


def test_equity_instrument_search_resolves_exact_symbol_and_caches_it():
    session = FakeSession([
        FakeResponse(200, {
            "status": "success",
            "data": [{
                "instrument_key": "NSE_EQ|INE002A01018",
                "trading_symbol": "RELIANCE",
                "underlying_symbol": "RELIANCE",
                "instrument_type": "EQ",
                "exchange": "NSE",
                "segment": "EQ",
            }],
        }),
    ])
    provider = UpstoxProvider(token="token", session=session)
    instrument = Instrument("2885", "NSE_EQ", "EQUITY", "RELIANCE", "RELIANCE", "Reliance", 1,
                            None, None, None)

    assert provider.instrument_key(instrument) == "NSE_EQ|INE002A01018"
    assert provider.instrument_key(instrument) == "NSE_EQ|INE002A01018"
    assert len(session.calls) == 1
    assert session.calls[0]["params"] == {
        "query": "RELIANCE", "records": 30, "exchanges": "NSE",
        "segments": "EQ", "instrument_types": "EQ",
    }


def test_option_chain_maps_market_data_and_greeks_to_neutral_model():
    session = FakeSession([
        FakeResponse(200, {
            "status": "success",
            "data": [{
                "strike_price": 23000,
                "underlying_spot_price": 23100.25,
                "call_options": {
                    "instrument_key": "NSE_FO|55123",
                    "market_data": {
                        "ltp": 212.5, "volume": 84000, "oi": 125000,
                        "close_price": 218.4, "bid_price": 212.4, "bid_qty": 300,
                        "ask_price": 212.8, "ask_qty": 450, "prev_oi": 120000,
                    },
                    "option_greeks": {
                        "iv": 0.1432, "delta": 0.51, "gamma": 0.0008,
                        "theta": -7.1, "vega": 19.3,
                    },
                },
                "put_options": {
                    "instrument_key": "NSE_FO|55124",
                    "market_data": {"ltp": 114.2, "volume": 71000, "oi": 98000},
                    "option_greeks": {"iv": 0.151, "delta": -0.49},
                },
            }],
        })
    ])
    provider = UpstoxProvider(token="token", session=session)

    chain = provider.option_chain(index(), date(2026, 4, 16))

    assert chain.spot == 23100.25
    assert chain.source == "upstox"
    call, put = chain.quotes
    assert (call.option_type, call.security_id) == ("CE", "55123")
    assert call.bid == 212.4
    assert call.bid_quantity == 300
    assert call.previous_oi == 120000
    assert call.previous_close == 218.4
    assert call.iv == pytest.approx(14.32)
    assert call.delta == 0.51
    assert (put.option_type, put.security_id, put.iv) == ("PE", "55124", pytest.approx(15.1))


def test_expiries_are_unique_and_sorted():
    session = FakeSession([
        FakeResponse(200, {"status": "success", "data": [
            {"expiry": "2026-05-28"}, {"expiry": "2026-04-16"}, {"expiry": "2026-04-16"},
        ]})
    ])
    provider = UpstoxProvider(token="token", session=session)

    assert provider.expiries(index()) == [date(2026, 4, 16), date(2026, 5, 28)]


def test_missing_token_is_reported_as_not_configured(monkeypatch):
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("UPSTOX_ANALYTICS_TOKEN", raising=False)
    provider = UpstoxProvider(session=FakeSession([]))

    with pytest.raises(VendorNotConfiguredError, match="UPSTOX_ACCESS_TOKEN"):
        provider.ltp("NSE_INDEX|Nifty 50")


def test_rate_limit_is_retried_before_raising():
    session = FakeSession([
        FakeResponse(429, {"status": "error", "message": "rate limited"}),
        FakeResponse(429, {"status": "error", "message": "rate limited"}),
        FakeResponse(429, {"status": "error", "message": "rate limited"}),
    ])
    sleeps = []
    provider = UpstoxProvider(token="token", session=session, sleep=sleeps.append)

    with pytest.raises(VendorUnavailableError, match="rate limited"):
        provider.ltp("NSE_INDEX|Nifty 50")
    assert len(session.calls) == 3
    assert sleeps == [0.5, 1.0]


def test_network_failure_does_not_leak_request_headers(monkeypatch):
    class BrokenSession:
        def get(self, *args, **kwargs):
            raise requests.ConnectionError("network failed")

    provider = UpstoxProvider(token="super-secret", session=BrokenSession())
    with pytest.raises(VendorUnavailableError) as exc:
        provider.full_quotes("NSE_INDEX|Nifty 50")
    assert "super-secret" not in str(exc.value)
