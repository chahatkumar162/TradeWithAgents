"""Dhan instrument master: resolve an index, future or option to its security ID.

Dhan identifies every tradable contract by a security ID that is only found in
its public instrument CSV, which is republished daily. Contracts are looked up
by underlying, expiry, strike and option type and never hardcoded: IDs, expiries
and lot sizes change as contracts list and expire.

Columns follow the "detailed" file described in Dhan's instrument docs; the
compact file's ``SEM_*`` names are accepted where the two files share a column.
The security-ID header is not in the docs' extracted table, so a file missing a
required column fails loudly with the header it did find.
"""

from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import requests

from tradingagents.dataflows.errors import VendorError, VendorUnavailableError
from tradingagents.market.models import Instrument

MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"
REQUEST_TIMEOUT = 120

# field -> accepted header names, preferred first
_COLUMNS = {
    "security_id": ("SECURITY_ID", "SEM_SMST_SECURITY_ID"),
    "exchange": ("EXCH_ID", "SEM_EXM_EXCH_ID"),
    "segment": ("SEGMENT", "SEM_SEGMENT"),
    "instrument": ("INSTRUMENT", "SEM_INSTRUMENT_NAME"),
    "underlying_symbol": ("UNDERLYING_SYMBOL",),
    "symbol": ("SYMBOL_NAME", "SM_SYMBOL_NAME"),
    "lot_size": ("LOT_SIZE", "SEM_LOT_UNITS"),
    "expiry": ("SM_EXPIRY_DATE", "SEM_EXPIRY_DATE"),
    "strike": ("STRIKE_PRICE", "SEM_STRIKE_PRICE"),
    "option_type": ("OPTION_TYPE", "SEM_OPTION_TYPE"),
}
_OPTIONAL = {"display_name": ("DISPLAY_NAME", "SEM_CUSTOM_SYMBOL")}

# (exchange, segment letter) -> the exchangeSegment value Dhan's APIs take.
# Index rows use segment "I", which the docs' column table does not list.
_SEGMENTS = {
    ("NSE", "E"): "NSE_EQ",
    ("NSE", "D"): "NSE_FNO",
    ("NSE", "C"): "NSE_CURRENCY",
    ("BSE", "E"): "BSE_EQ",
    ("BSE", "D"): "BSE_FNO",
    ("BSE", "C"): "BSE_CURRENCY",
    ("MCX", "M"): "MCX_COMM",
    ("NSE", "I"): "IDX_I",
    ("BSE", "I"): "IDX_I",
}

_FUTURES = {"FUTIDX", "FUTSTK"}
_OPTIONS = {"OPTIDX", "OPTSTK"}


class InstrumentResolutionError(VendorError, ValueError):
    """No instrument, or more than one, matches the request."""


def _expiry(value: str) -> date | None:
    value = value.strip()
    return datetime.strptime(value[:10], "%Y-%m-%d").date() if value else None


def _build(row: dict, headers: dict[str, str]) -> Instrument | None:
    def cell(field):
        return (row.get(headers[field]) or "").strip() if field in headers else ""

    segment = _SEGMENTS.get((cell("exchange").upper(), cell("segment").upper()))
    if segment is None:
        return None
    instrument = cell("instrument").upper()
    is_option = instrument.startswith("OPT")
    option_type = cell("option_type").upper()
    return Instrument(
        security_id=cell("security_id"),
        exchange_segment=segment,
        instrument=instrument,
        symbol=cell("symbol"),
        underlying_symbol=cell("underlying_symbol"),
        display_name=cell("display_name"),
        lot_size=int(float(cell("lot_size") or 0)),
        expiry=_expiry(cell("expiry")) if instrument.startswith(("FUT", "OPT")) else None,
        strike=float(cell("strike")) if is_option else None,
        option_type=option_type if is_option and option_type in ("CE", "PE") else None,
    )


class InstrumentMaster:
    def __init__(self, instruments: list[Instrument], skipped: int = 0):
        self.instruments = instruments
        self.skipped = skipped  # rows in a segment we do not map, or that did not parse

    def __len__(self) -> int:
        return len(self.instruments)

    def find_index(self, name: str) -> Instrument:
        """The index whose symbol, display name or underlying equals ``name``."""
        wanted = name.strip().casefold()
        matches = [
            i for i in self.instruments
            if i.instrument == "INDEX"
            and wanted in (i.symbol.casefold(), i.display_name.casefold(), i.underlying_symbol.casefold())
        ]
        return self._only(matches, f"index {name!r}")

    def find_equity(self, name: str, exchange_segment: str | None = None) -> Instrument:
        """The stock whose symbol, display name or underlying equals ``name``; NSE wins over BSE."""
        wanted = name.strip().casefold()
        matches = [
            i for i in self.instruments
            if i.instrument == "EQUITY" and (exchange_segment is None or i.exchange_segment == exchange_segment)
            and wanted in (i.symbol.casefold(), i.display_name.casefold(), i.underlying_symbol.casefold())
        ]
        nse = [i for i in matches if i.exchange_segment == "NSE_EQ"]
        return self._only(nse or matches, f"stock {name!r}")

    def expiries(self, underlying: str, kind: str, as_of: date, exchange_segment: str | None = None) -> list[date]:
        """Sorted expiries on or after ``as_of`` for ``kind`` of ``future`` or ``option``."""
        rows = self._derivatives(underlying, kind, exchange_segment)
        return sorted({i.expiry for i in rows if i.expiry and i.expiry >= as_of})

    def future(self, underlying: str, as_of: date, expiry: date | None = None,
               exchange_segment: str | None = None) -> Instrument:
        """The future for ``expiry``, or the nearest unexpired one."""
        rows = self._derivatives(underlying, "future", exchange_segment)
        if expiry is None:
            live = [i.expiry for i in rows if i.expiry and i.expiry >= as_of]
            if not live:
                raise InstrumentResolutionError(f"No unexpired future for {underlying!r} on {as_of}.")
            expiry = min(live)
        return self._only([i for i in rows if i.expiry == expiry and expiry >= as_of],
                          f"future {underlying!r} expiring {expiry}")

    def option(self, underlying: str, expiry: date, strike: float, option_type: str, as_of: date,
               exchange_segment: str | None = None) -> Instrument:
        option_type = option_type.strip().upper()
        if option_type not in ("CE", "PE"):
            raise InstrumentResolutionError(f"option_type must be CE or PE, not {option_type!r}.")
        rows = self._derivatives(underlying, "option", exchange_segment)
        return self._only(
            [i for i in rows if i.expiry == expiry and expiry >= as_of
             and i.strike == strike and i.option_type == option_type],
            f"{option_type} {underlying!r} strike {strike:g} expiring {expiry}",
        )

    def _derivatives(self, underlying: str, kind: str, exchange_segment: str | None) -> list[Instrument]:
        if kind not in ("future", "option"):
            raise InstrumentResolutionError(f"kind must be 'future' or 'option', not {kind!r}.")
        names = _FUTURES if kind == "future" else _OPTIONS
        wanted = underlying.strip().casefold()
        rows = [
            i for i in self.instruments
            if i.instrument in names and i.underlying_symbol.casefold() == wanted
        ]
        if exchange_segment is not None:
            return [i for i in rows if i.exchange_segment == exchange_segment]
        # NSE first: a stock listed on both exchanges has contracts with different expiries
        nse = [i for i in rows if i.exchange_segment == "NSE_FNO"]
        return nse or rows

    @staticmethod
    def _only(matches: list[Instrument], what: str) -> Instrument:
        if not matches:
            raise InstrumentResolutionError(f"No instrument found for {what}.")
        if len(matches) > 1:
            found = ", ".join(f"{i.symbol} ({i.exchange_segment} {i.security_id})" for i in matches[:5])
            raise InstrumentResolutionError(
                f"{len(matches)} instruments match {what}: {found}. Pass exchange_segment to choose one."
            )
        return matches[0]


def parse_master(text: str) -> InstrumentMaster:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    present = {name.strip(): name for name in (reader.fieldnames or [])}
    headers = {}
    for field, aliases in {**_COLUMNS, **_OPTIONAL}.items():
        found = next((present[a] for a in aliases if a in present), None)
        if found is not None:
            headers[field] = found
    missing = [field for field in _COLUMNS if field not in headers]
    if missing:
        raise VendorUnavailableError(
            f"Dhan instrument file is missing columns for {missing}. Header found: {list(present)[:40]}"
        )
    instruments, skipped = [], 0
    for row in reader:
        try:
            built = _build(row, headers)
        except ValueError:
            built = None
        if built is None:
            skipped += 1
        else:
            instruments.append(built)
    return InstrumentMaster(instruments, skipped)


def load_master(path: str | os.PathLike) -> InstrumentMaster:
    return parse_master(Path(path).read_text(encoding="utf-8-sig"))


def cached_master_path(cache_dir: str | os.PathLike, on: date) -> Path:
    return Path(cache_dir) / "dhan" / f"instruments-{on.isoformat()}.csv"


def download_master(destination: Path, url: str = MASTER_URL) -> Path:
    """Fetch the CSV and save it only if it parses, so a block page is never cached."""
    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise VendorUnavailableError(f"Dhan instrument file could not be fetched ({type(exc).__name__}).") from None
    parse_master(response.text)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(".part")
    partial.write_text(response.text, encoding="utf-8")
    partial.replace(destination)
    return destination


def get_master(cache_dir: str | os.PathLike, today: date) -> InstrumentMaster:
    """Today's instrument master, downloaded once per day. Contracts change daily."""
    path = cached_master_path(cache_dir, today)
    if not path.exists():
        download_master(path)
    return load_master(path)
