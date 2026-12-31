"""Yahoo Finance as a candle provider for Indian indices and stocks.

A free source for testing the candle pipeline on real data. It has no futures,
options, open interest or instrument list, and keeps intraday history for a
short window only. Instruments keep their Dhan identity (segment and security
ID); only ``source`` differs from Dhan's candles.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import yfinance as yf

from tradingagents.dataflows.vendors.yahoo.common import yf_retry
from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle, ChainSnapshot, Instrument, Interval
from tradingagents.market.provider import NotSupportedByProvider

SOURCE = "yfinance"

INDEX_TICKERS = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN", "INDIA VIX": "^INDIAVIX"}
_INTERVALS = {Interval.M1: "1m", Interval.M5: "5m", Interval.M15: "15m", Interval.M60: "60m", Interval.D1: "1d"}
# Yahoo's intraday limits as observed, not documented: how far back, and how much per request.
_LOOKBACK = {Interval.M1: timedelta(days=29), Interval.M5: timedelta(days=59),
             Interval.M15: timedelta(days=59), Interval.M60: timedelta(days=729)}
_PER_REQUEST = {Interval.M1: timedelta(days=7)}


def yahoo_ticker(instrument: Instrument) -> str:
    if instrument.exchange_segment == "IDX_I":
        for name in (instrument.underlying_symbol, instrument.symbol):
            if name.upper() in INDEX_TICKERS:
                return INDEX_TICKERS[name.upper()]
        raise NotSupportedByProvider(
            f"No Yahoo ticker is mapped for index {instrument.symbol!r}; mapped: {', '.join(INDEX_TICKERS)}."
        )
    suffix = {"NSE_EQ": ".NS", "BSE_EQ": ".BO"}.get(instrument.exchange_segment)
    if suffix is None or not instrument.underlying_symbol:
        raise NotSupportedByProvider(
            f"Yahoo has no data for {instrument.exchange_segment} {instrument.symbol!r}; "
            "only Indian indices and NSE/BSE stocks are supported."
        )
    return instrument.underlying_symbol + suffix


class YahooProvider:
    name = SOURCE

    def __init__(self, now=lambda: datetime.now(UTC)):
        self._now = now

    def instruments(self, day: date) -> list[Instrument]:
        raise NotSupportedByProvider("Yahoo has no instrument list; use the Dhan instrument master.")

    def expiries(self, underlying: Instrument) -> list[date]:
        raise NotSupportedByProvider("Yahoo has no Indian option expiries.")

    def option_chain(self, underlying: Instrument, expiry: date) -> ChainSnapshot:
        raise NotSupportedByProvider("Yahoo has no Indian option chains.")

    def candles(self, instrument: Instrument, interval: Interval,
                start: datetime, end: datetime) -> list[Candle]:
        for name, value in (("start", start), ("end", end)):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware, got {value!r}")
        interval = Interval(interval)
        if interval not in _INTERVALS:
            raise NotSupportedByProvider(f"Yahoo does not serve {interval} candles.")
        ticker = yahoo_ticker(instrument)
        if start >= end:
            return []
        if interval in _LOOKBACK:
            earliest = self._now() - _LOOKBACK[interval]
            if start < earliest:
                raise NotSupportedByProvider(
                    f"Yahoo keeps {interval} candles for about {_LOOKBACK[interval].days} days; "
                    f"start on or after {earliest.astimezone(IST):%Y-%m-%d %H:%M} IST, or use daily candles."
                )
        by_start: dict[datetime, Candle] = {}
        for chunk_start, chunk_end in self._chunks(interval, start, end):
            for candle in self._fetch(instrument, ticker, interval, chunk_start, chunk_end):
                if start <= candle.start < end:
                    by_start.setdefault(candle.start, candle)
        return [by_start[k] for k in sorted(by_start)]

    @staticmethod
    def _chunks(interval: Interval, start: datetime, end: datetime):
        step = _PER_REQUEST.get(interval)
        if step is None:
            yield start, end
            return
        while start < end:
            yield start, min(start + step, end)
            start += step

    def _fetch(self, instrument: Instrument, ticker: str, interval: Interval,
               start: datetime, end: datetime) -> list[Candle]:
        if interval == Interval.D1:
            first = start.astimezone(IST).date()
            last = end.astimezone(IST).date() + timedelta(days=1)
            args = {"start": first.isoformat(), "end": last.isoformat()}
        else:
            args = {"start": start, "end": end}
        frame = yf_retry(lambda: yf.Ticker(ticker).history(
            interval=_INTERVALS[interval], auto_adjust=False, actions=False, **args))
        if frame is None or frame.empty:
            return []
        candles = []
        for ts, row in frame.iterrows():
            values = [row.get(k) for k in ("Open", "High", "Low", "Close", "Volume")]
            if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in values):
                continue
            moment = ts.to_pydatetime()
            if interval == Interval.D1:
                begins = datetime.combine(moment.astimezone(IST).date(), datetime.min.time(), IST)
            else:
                begins = moment.astimezone(UTC)
            o, h, lo, c, v = values
            candles.append(Candle(
                exchange_segment=instrument.exchange_segment, security_id=instrument.security_id,
                interval=interval, start=begins.astimezone(UTC),
                open=float(o), high=float(h), low=float(lo), close=float(c), volume=int(v),
                oi=None, source=SOURCE,
            ))
        return candles
