"""Dhan instrument resolver: parsing, segment mapping and contract lookups.

Uses a small inline CSV in the documented detailed-file layout; no network.
"""

from __future__ import annotations

from datetime import date

import pytest
import requests
from typer.testing import CliRunner

import cli.main as m
from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors import dhan_instruments as di

HEADER = ("EXCH_ID,SEGMENT,SECURITY_ID,INSTRUMENT,UNDERLYING_SYMBOL,SYMBOL_NAME,DISPLAY_NAME,"
          "LOT_SIZE,SM_EXPIRY_DATE,STRIKE_PRICE,OPTION_TYPE")
ROWS = [
    "NSE,I,13,INDEX,NIFTY,NIFTY,Nifty 50,1,,,",
    "BSE,I,51,INDEX,SENSEX,SENSEX,Sensex,1,,,",
    "NSE,I,21,INDEX,INDIAVIX,INDIA VIX,India VIX,1,,,",
    "NSE,D,1001,FUTIDX,NIFTY,NIFTY,NIFTY OCT FUT,75,2026-10-27 14:30:00,-0.01,",
    "NSE,D,1002,FUTIDX,NIFTY,NIFTY,NIFTY NOV FUT,75,2026-11-24 14:30:00,-0.01,",
    "NSE,D,1000,FUTIDX,NIFTY,NIFTY,NIFTY SEP FUT,75,2026-09-29 14:30:00,-0.01,",
    "BSE,D,2001,FUTIDX,SENSEX,SENSEX,SENSEX OCT FUT,20,2026-10-29 14:30:00,-0.01,",
    "NSE,D,3001,OPTIDX,NIFTY,NIFTY,NIFTY 27 OCT 25000 CALL,75,2026-10-27 14:30:00,25000.0,CE",
    "NSE,D,3002,OPTIDX,NIFTY,NIFTY,NIFTY 27 OCT 25000 PUT,75,2026-10-27 14:30:00,25000.0,PE",
    "NSE,D,3003,OPTIDX,NIFTY,NIFTY,NIFTY 27 OCT 25050 CALL,75,2026-10-27 14:30:00,25050.0,CE",
    "NSE,E,11536,EQUITY,,TCS,TCS,1,,,",
    "NSE,X,999,EQUITY,,ODD,ODD,1,,,",
    "NSE,D,4001,FUTSTK,TCS,TCS,TCS OCT FUT,175,not-a-date,,",
]
CSV = "\n".join([HEADER, *ROWS]) + "\n"
TODAY = date(2026, 10, 26)


@pytest.fixture
def master():
    return di.parse_master(CSV)


@pytest.mark.unit
def test_rows_are_mapped_to_dhan_segments_and_bad_rows_are_counted(master):
    assert master.find_index("NIFTY").exchange_segment == "IDX_I"
    assert master.future("NIFTY", TODAY).exchange_segment == "NSE_FNO"
    assert master.future("SENSEX", TODAY).exchange_segment == "BSE_FNO"
    assert master.skipped == 2  # an unmapped segment and an unparseable expiry
    assert len(master) == len(ROWS) - 2


@pytest.mark.unit
@pytest.mark.parametrize("name", ["nifty", "Nifty 50", " NIFTY "])
def test_index_matches_symbol_or_display_name_ignoring_case(master, name):
    assert master.find_index(name).security_id == "13"


@pytest.mark.unit
def test_index_symbol_with_a_space(master):
    assert master.find_index("india vix").security_id == "21"


@pytest.mark.unit
def test_a_stock_is_found_by_name_and_nse_wins_over_bse():
    rows = [HEADER,
            "BSE,E,500570,EQUITY,,TATAMOTORS,TATAMOTORS,1,,,",
            "NSE,E,3456,EQUITY,,TATAMOTORS,TATAMOTORS,1,,,",
            "BSE,E,532540,EQUITY,,TCS,TCS,1,,,"]
    master = di.parse_master("\n".join(rows))
    assert master.find_equity("tatamotors").exchange_segment == "NSE_EQ"
    assert master.find_equity("TATAMOTORS", "BSE_EQ").security_id == "500570"
    assert master.find_equity("TCS").exchange_segment == "BSE_EQ"  # the only listing
    with pytest.raises(di.InstrumentResolutionError, match="stock"):
        master.find_equity("NOPE")


@pytest.mark.unit
def test_unknown_index_is_a_resolution_error(master):
    with pytest.raises(di.InstrumentResolutionError, match="No instrument found"):
        master.find_index("BANKNIFTY")


@pytest.mark.unit
def test_nearest_future_skips_expired_and_picks_the_earliest_live(master):
    future = master.future("NIFTY", TODAY)
    assert (future.security_id, future.expiry, future.lot_size) == ("1001", date(2026, 10, 27), 75)


@pytest.mark.unit
def test_a_future_is_still_live_on_its_expiry_day_and_gone_after(master):
    assert master.future("NIFTY", date(2026, 10, 27)).security_id == "1001"
    assert master.future("NIFTY", date(2026, 10, 28)).security_id == "1002"
    with pytest.raises(di.InstrumentResolutionError, match="unexpired"):
        master.future("NIFTY", date(2026, 12, 1))


@pytest.mark.unit
def test_a_future_by_expiry_and_an_expired_one_is_refused(master):
    assert master.future("NIFTY", TODAY, expiry=date(2026, 11, 24)).security_id == "1002"
    with pytest.raises(di.InstrumentResolutionError):
        master.future("NIFTY", TODAY, expiry=date(2026, 9, 29))


@pytest.mark.unit
def test_expiries_are_sorted_unique_and_unexpired(master):
    assert master.expiries("NIFTY", "future", TODAY) == [date(2026, 10, 27), date(2026, 11, 24)]
    assert master.expiries("NIFTY", "option", TODAY) == [date(2026, 10, 27)]


@pytest.mark.unit
def test_option_resolves_by_strike_expiry_and_type(master):
    call = master.option("NIFTY", date(2026, 10, 27), 25000, "ce", TODAY)
    put = master.option("NIFTY", date(2026, 10, 27), 25000, "PE", TODAY)
    assert (call.security_id, put.security_id) == ("3001", "3002")
    assert (call.strike, call.option_type, call.lot_size) == (25000.0, "CE", 75)


@pytest.mark.unit
def test_missing_strike_and_bad_option_type_are_errors(master):
    with pytest.raises(di.InstrumentResolutionError, match="No instrument found"):
        master.option("NIFTY", date(2026, 10, 27), 99999, "CE", TODAY)
    with pytest.raises(di.InstrumentResolutionError, match="CE or PE"):
        master.option("NIFTY", date(2026, 10, 27), 25000, "CALL", TODAY)


@pytest.mark.unit
def test_an_expired_option_is_not_resolved(master):
    with pytest.raises(di.InstrumentResolutionError):
        master.option("NIFTY", date(2026, 10, 27), 25000, "CE", date(2026, 10, 28))


@pytest.mark.unit
def test_nse_is_preferred_and_the_other_exchange_is_chosen_by_segment():
    rows = [HEADER,
            "NSE,D,1,FUTIDX,DUAL,DUAL,A,10,2026-10-27,-0.01,",
            "BSE,D,2,FUTIDX,DUAL,DUAL,B,20,2026-10-29,-0.01,"]
    master = di.parse_master("\n".join(rows))
    assert master.future("DUAL", TODAY).security_id == "1"
    assert master.expiries("DUAL", "future", TODAY) == [date(2026, 10, 27)]
    assert master.future("DUAL", TODAY, exchange_segment="BSE_FNO").security_id == "2"


@pytest.mark.unit
def test_a_bse_only_underlying_falls_back_to_bse(master):
    assert master.future("SENSEX", TODAY).exchange_segment == "BSE_FNO"


@pytest.mark.unit
def test_duplicate_contracts_in_one_segment_are_ambiguous():
    rows = [HEADER,
            "NSE,D,1,FUTIDX,DUAL,DUAL,A,10,2026-10-27,-0.01,",
            "NSE,D,2,FUTIDX,DUAL,DUAL,B,10,2026-10-27,-0.01,"]
    master = di.parse_master("\n".join(rows))
    with pytest.raises(di.InstrumentResolutionError, match="2 instruments match"):
        master.future("DUAL", TODAY)


@pytest.mark.unit
def test_future_kind_is_validated(master):
    with pytest.raises(di.InstrumentResolutionError, match="kind"):
        master.expiries("NIFTY", "swap", TODAY)


@pytest.mark.unit
def test_missing_columns_report_the_header_that_was_found():
    with pytest.raises(VendorUnavailableError) as excinfo:
        di.parse_master("A,B\n1,2\n")
    assert "security_id" in str(excinfo.value)
    assert "['A', 'B']" in str(excinfo.value)


@pytest.mark.unit
def test_compact_file_names_are_accepted_for_shared_columns():
    header = ("SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_INSTRUMENT_NAME,UNDERLYING_SYMBOL,"
              "SM_SYMBOL_NAME,SEM_LOT_UNITS,SEM_EXPIRY_DATE,SEM_STRIKE_PRICE,SEM_OPTION_TYPE")
    master = di.parse_master(header + "\nNSE,D,7,FUTIDX,NIFTY,NIFTY,75,2026-10-27,-0.01,\n")
    assert master.future("NIFTY", TODAY).security_id == "7"


class _Page:
    def __init__(self, text, status=200):
        self.text, self.status = text, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError("bad status")


@pytest.mark.unit
def test_download_saves_a_valid_file_and_the_cache_is_reused(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(di.requests, "get", lambda url, **kw: calls.append(url) or _Page(CSV))
    first = di.get_master(tmp_path, TODAY)
    second = di.get_master(tmp_path, TODAY)
    assert len(calls) == 1
    assert len(first) == len(second)
    assert di.cached_master_path(tmp_path, TODAY).exists()
    assert not list(tmp_path.rglob("*.part"))


@pytest.mark.unit
def test_a_block_page_is_never_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(di.requests, "get", lambda url, **kw: _Page("<!DOCTYPE html><html>blocked</html>"))
    with pytest.raises(VendorUnavailableError, match="missing columns"):
        di.get_master(tmp_path, TODAY)
    assert not di.cached_master_path(tmp_path, TODAY).exists()


@pytest.mark.unit
def test_a_network_failure_is_unavailable(tmp_path, monkeypatch):
    def boom(url, **kw):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(di.requests, "get", boom)
    with pytest.raises(VendorUnavailableError, match="could not be fetched"):
        di.get_master(tmp_path, TODAY)


@pytest.mark.unit
def test_cli_resolves_from_a_local_file(tmp_path):
    path = tmp_path / "master.csv"
    path.write_text(CSV, encoding="utf-8")
    result = CliRunner().invoke(m.app, ["dhan-resolve", "NIFTY", "--file", str(path), "--date", "2026-10-26"])
    assert result.exit_code == 0, result.output
    assert "IDX_I" in result.output
    assert "1001" in result.output
    assert "lot size 75" in result.output
    assert "2026-11-24" in result.output


@pytest.mark.unit
def test_cli_reports_an_unknown_underlying_without_a_traceback(tmp_path):
    path = tmp_path / "master.csv"
    path.write_text(CSV, encoding="utf-8")
    result = CliRunner().invoke(m.app, ["dhan-resolve", "NOPE", "--file", str(path), "--date", "2026-10-26"])
    assert result.exit_code == 1
    assert "Traceback" not in result.output


@pytest.mark.unit
def test_cli_rejects_a_bad_date(tmp_path):
    result = CliRunner().invoke(m.app, ["dhan-resolve", "NIFTY", "--date", "26-10-2026"])
    assert result.exit_code == 1
    assert "YYYY-MM-DD" in result.output
