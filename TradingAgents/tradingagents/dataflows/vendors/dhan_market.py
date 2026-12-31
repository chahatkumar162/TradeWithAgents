"""Dhan adapter for the market data provider interface.

Fetches candles (``/charts/intraday`` and ``/charts/historical``), option
expiries and option chains, and returns the provider-neutral models in
``tradingagents.market.models``. All calls are read-only.

Request and response formats follow Dhan's v2 docs (historical data and option
chain pages). Dhan reads request dates as India time and answers with epoch
seconds; every returned timestamp is converted to UTC.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import requests

from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors import dhan, dhan_instruments
from tradingagents.market.models import Candle, ChainSnapshot, Instrument, Interval, OptionQuote

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # India has no daylight saving
SOURCE = "dhan"

_INTRADAY_MINUTES = {Interval.M1: "1", Interval.M5: "5", Interval.M15: "15",
                     Interval.M25: "25", Interval.M60: "60"}
# Dhan serves at most 90 days per intraday request; stay a day inside that.
INTRADAY_SPAN = timedelta(days=89)
DATA_MIN_GAP = 0.2         # Data APIs: 5 requests per second
CHAIN_MIN_GAP = 3.0        # option chain: one unique request every 3 seconds


class _Throttle:
    """Spaces out calls that share a key by at least ``gap`` seconds."""

    def __init__(self, clock: Callable[[], float], sleep: Callable[[float], None]):
        self._clock, self._sleep = clock, sleep
        self._last: dict[object, float] = {}

    def wait(self, key: object, gap: float) -> None:
        last = self._last.get(key)
        if last is not None:
            remaining = gap - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        self._last[key] = self._clock()


def _require_aware(name: str, value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware, got {value!r}")


def _float(value) -> float | None:
    return None if value is None else float(value)


def _int(value) -> int | None:
    return None if value is None else int(value)


class DhanProvider:
    name = SOURCE

    def __init__(self, cache_dir: str | Path | None = None, *,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._cache_dir = cache_dir
        self._now = now
        self._throttle = _Throttle(clock, sleep)

    # -- instruments -------------------------------------------------------

    def instruments(self, day: date) -> list[Instrument]:
        if self._cache_dir is None:
            from tradingagents.default_config import DEFAULT_CONFIG
            self._cache_dir = DEFAULT_CONFIG["data_cache_dir"]
        path = dhan_instruments.cached_master_path(self._cache_dir, day)
        if not path.exists() and day != self._now().astimezone(IST).date():
            raise dhan.DhanRequestError(
                f"Dhan publishes only the current instrument master; none is cached for {day}."
            )
        return dhan_instruments.get_master(self._cache_dir, day).instruments

    # -- candles -----------------------------------------------------------

    def candles(self, instrument: Instrument, interval: Interval,
                start: datetime, end: datetime) -> list[Candle]:
        _require_aware("start", start)
        _require_aware("end", end)
        if start >= end:
            return []
        interval = Interval(interval)
        if interval == Interval.D1:
            raw = self._daily(instrument, start, end)
        elif interval in _INTRADAY_MINUTES:
            raw = self._intraday(instrument, interval, start, end)
        else:
            raise dhan.DhanRequestError(f"Dhan does not serve {interval} candles; aggregate them instead.")
        by_start: dict[datetime, Candle] = {}
        for candle in raw:
            if start <= candle.start < end:
                by_start.setdefault(candle.start, candle)
        return [by_start[k] for k in sorted(by_start)]

    def _base_body(self, instrument: Instrument) -> dict:
        return {
            "securityId": instrument.security_id,
            "exchangeSegment": instrument.exchange_segment,
            "instrument": instrument.instrument,
            "oi": instrument.is_derivative,
        }

    def _daily(self, instrument: Instrument, start: datetime, end: datetime) -> list[Candle]:
        # toDate is exclusive and date-only, so ask one day past the end and filter.
        body = {
            **self._base_body(instrument),
            "fromDate": start.astimezone(IST).date().isoformat(),
            "toDate": (end.astimezone(IST).date() + timedelta(days=1)).isoformat(),
        }
        payload = self._post("/charts/historical", body, symbol=instrument.symbol)
        return self._parse_candles(payload, instrument, Interval.D1)

    def _intraday(self, instrument: Instrument, interval: Interval,
                  start: datetime, end: datetime) -> list[Candle]:
        candles: list[Candle] = []
        chunk_start = start
        while chunk_start < end:
            chunk_end = min(chunk_start + INTRADAY_SPAN, end)
            body = {
                **self._base_body(instrument),
                "interval": _INTRADAY_MINUTES[interval],
                "fromDate": chunk_start.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                "toDate": chunk_end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
            }
            payload = self._post("/charts/intraday", body, symbol=instrument.symbol)
            candles += self._parse_candles(payload, instrument, interval)
            chunk_start = chunk_end
        return candles

    def _parse_candles(self, payload, instrument: Instrument, interval: Interval) -> list[Candle]:
        if not isinstance(payload, dict):
            raise VendorUnavailableError("Dhan returned an unexpected candle response.")
        columns = ("timestamp", "open", "high", "low", "close", "volume")
        arrays = [payload.get(c) or [] for c in columns]
        oi = payload.get("open_interest") or []
        lengths = {len(a) for a in arrays}
        if len(lengths) != 1 or (oi and len(oi) != len(arrays[0])):
            raise VendorUnavailableError("Dhan returned candle arrays of different lengths.")
        with_oi = instrument.is_derivative and bool(oi)
        return [
            Candle(
                exchange_segment=instrument.exchange_segment,
                security_id=instrument.security_id,
                interval=interval,
                start=datetime.fromtimestamp(int(ts), UTC),
                open=float(o), high=float(h), low=float(lo), close=float(c),
                volume=int(v),
                oi=int(oi[i]) if with_oi else None,
                source=SOURCE,
            )
            for i, (ts, o, h, lo, c, v) in enumerate(zip(*arrays, strict=True))
        ]

    # -- options -----------------------------------------------------------

    def _chain_body(self, underlying: Instrument) -> dict:
        return {"UnderlyingScrip": int(underlying.security_id), "UnderlyingSeg": underlying.exchange_segment}

    def expiries(self, underlying: Instrument) -> list[date]:
        body = self._chain_body(underlying)
        payload = self._post("/optionchain/expirylist", body, symbol=underlying.symbol,
                             client_id=True, gap=CHAIN_MIN_GAP)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise VendorUnavailableError("Dhan returned an unexpected expiry list.")
        return sorted(date.fromisoformat(str(d)[:10]) for d in data)

    def option_chain(self, underlying: Instrument, expiry: date) -> ChainSnapshot:
        body = {**self._chain_body(underlying), "Expiry": expiry.isoformat()}
        payload = self._post("/optionchain", body, symbol=underlying.symbol,
                             client_id=True, gap=CHAIN_MIN_GAP)
        captured_at = self._now()
        data = payload.get("data") if isinstance(payload, dict) else None
        oc = (data.get("oc") or {}) if isinstance(data, dict) else None
        if not isinstance(oc, dict):
            raise VendorUnavailableError("Dhan returned an unexpected option chain.")
        quotes = []
        for strike_text, sides in oc.items():
            strike = float(strike_text)
            for side, option_type in (("ce", "CE"), ("pe", "PE")):
                leg = (sides or {}).get(side)
                if leg:
                    quotes.append(self._quote(strike, option_type, leg))
        quotes.sort(key=lambda q: (q.strike, q.option_type))
        return ChainSnapshot(
            underlying_segment=underlying.exchange_segment,
            underlying_security_id=underlying.security_id,
            expiry=expiry,
            spot=_float(data.get("last_price")),
            captured_at=captured_at,
            quotes=tuple(quotes),
            source=SOURCE,
        )

    @staticmethod
    def _quote(strike: float, option_type: str, leg: dict) -> OptionQuote:
        greeks = leg.get("greeks") or {}
        security_id = leg.get("security_id")
        return OptionQuote(
            strike=strike,
            option_type=option_type,
            security_id=None if security_id is None else str(security_id),
            ltp=_float(leg.get("last_price")),
            average_price=_float(leg.get("average_price")),
            bid=_float(leg.get("top_bid_price")),
            bid_quantity=_int(leg.get("top_bid_quantity")),
            ask=_float(leg.get("top_ask_price")),
            ask_quantity=_int(leg.get("top_ask_quantity")),
            volume=_int(leg.get("volume")),
            previous_volume=_int(leg.get("previous_volume")),
            oi=_int(leg.get("oi")),
            previous_oi=_int(leg.get("previous_oi")),
            previous_close=_float(leg.get("previous_close_price")),
            iv=_float(leg.get("implied_volatility")),
            delta=_float(greeks.get("delta")),
            gamma=_float(greeks.get("gamma")),
            theta=_float(greeks.get("theta")),
            vega=_float(greeks.get("vega")),
        )

    # -- HTTP --------------------------------------------------------------

    def _post(self, path: str, body: dict, *, symbol: str, client_id: bool = False,
              gap: float = DATA_MIN_GAP):
        token = dhan.get_access_token()
        headers = {"access-token": token, "Accept": "application/json", "Content-Type": "application/json"}
        if client_id:
            headers["client-id"] = dhan.get_client_id()
        key = (path, tuple(sorted(body.items()))) if gap == CHAIN_MIN_GAP else "data"
        self._throttle.wait(key, gap)
        try:
            response = requests.post(f"{dhan.DHAN_API_BASE}{path}", json=body, headers=headers,
                                     timeout=dhan.REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            raise VendorUnavailableError(f"Dhan could not be reached ({type(exc).__name__}).") from None
        dhan._raise_for_failure(response, token, symbol=symbol)
        try:
            return response.json()
        except ValueError:
            raise VendorUnavailableError(f"Dhan returned a non-JSON response for {path}.") from None
