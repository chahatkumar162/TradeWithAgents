"""One-off: build the demo payload of the derivatives page by running the real analysis code on a synthetic chain.

Run from TradingAgents/: python scripts/make_fno_sample.py. The output is sample data and is labelled so in the UI.
"""

from __future__ import annotations

import math
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tradingagents.analysis.fno import participants as pt, verdict as vd  # noqa: E402
from tradingagents.analysis.fno.meta import daily_meta  # noqa: E402
from tradingagents.market.models import ChainSnapshot, Instrument, OptionQuote  # noqa: E402
from tradingagents.market.participants import CashRow, OiReport, OiRow  # noqa: E402
from tradingagents.services import chains, fno  # noqa: E402

IST = fno.IST
NOW = datetime(2026, 12, 4, 10, 20, tzinfo=IST).astimezone(UTC)
EXPIRY = date(2026, 12, 29)
NIFTY = Instrument("IDX_I", "13", "INDEX", "NIFTY", "NIFTY", "Nifty 50", 1, None, None, None)


def chain(at: datetime, spot: float, shift: float) -> ChainSnapshot:
    quotes = []
    for k in range(24000, 27050, 50):
        strike = float(k)
        dist = (strike - spot) / 100
        call_oi = int(180000 + 900000 * math.exp(-((strike - 26000) / 220) ** 2) + 420000 * math.exp(-((strike - 26500) / 200) ** 2))
        put_oi = int(180000 + 1000000 * math.exp(-((strike - 25500) / 220) ** 2) + 520000 * math.exp(-((strike - 25000) / 200) ** 2))
        call_prev, put_prev = call_oi, put_oi
        call_px = max(2.0, 140 * math.exp(-max(dist, 0) / 3.2) + max(-dist * 100, 0))
        put_px = max(2.0, 140 * math.exp(-max(-dist, 0) / 3.2) + max(dist * 100, 0))
        call_before, put_before = call_px, put_px
        if strike == 25500.0:
            put_oi, put_px = int(put_oi * (1.34 + shift)), put_px * 0.78
        if strike == 25400.0:
            put_oi, put_px = int(put_oi * 1.22), put_px * 0.85
        if strike == 26000.0:
            call_oi, call_px = int(call_oi * (1.26 + shift)), call_px * 0.8
        if strike == 25700.0:
            call_oi, call_px = int(call_oi * 0.78), call_px * 1.12
        if strike == 25000.0:
            put_oi, put_px = int(put_oi * 0.88), put_px * 1.1
        iv = 13.2 + abs(dist) * 0.55 + (0.8 if dist < 0 else 0)
        quotes.append(OptionQuote(strike, "CE", None, round(call_px, 2), None, round(call_px * 0.985, 2), 240,
                                  round(call_px * 1.015, 2), 190, int(call_oi * 0.6),
                                  0, call_oi, call_prev, round(call_before, 2), round(iv, 2),
                                  0.25 if strike == 25900.0 else None, None, None, None))
        quotes.append(OptionQuote(strike, "PE", None, round(put_px, 2), None, round(put_px * 0.985, 2), 210,
                                  round(put_px * 1.015, 2), 175, int(put_oi * 0.6),
                                  0, put_oi, put_prev, round(put_before, 2), round(iv + 0.6, 2),
                                  -0.25 if strike == 25400.0 else None, None, None, None))
    return ChainSnapshot("IDX_I", "13", EXPIRY, spot, at, tuple(quotes), "sample")


def oi_report(day: date, fii_long: int, fii_short: int) -> OiReport:
    rows = []
    for category in ("Client", "DII", "FII", "Pro"):
        for bucket in ("future_index", "future_stock", "option_index_call", "option_index_put", "option_stock_call",
                       "option_stock_put"):
            long_, short = 90000, 80000
            if bucket == "future_index" and category == "FII":
                long_, short = fii_long, fii_short
            if bucket == "future_index" and category == "Client":
                long_, short = 150000, 90000
            if bucket == "future_index" and category == "Pro":
                long_, short = 70000, 120000
            if bucket == "option_index_call" and category == "FII":
                long_, short = 310000, 260000
            if bucket == "option_index_put" and category == "FII":
                long_, short = 280000, 340000
            rows.append(OiRow(category, bucket, long_, short))
    return OiReport(day, tuple(rows))


def main() -> None:
    latest = chain(NOW - timedelta(seconds=25), 25650.0, 0.0)
    before = {5: chain(NOW - timedelta(minutes=5, seconds=20), 25636.0, -0.04),
              15: chain(NOW - timedelta(minutes=15, seconds=40), 25612.0, -0.12),
              30: chain(NOW - timedelta(minutes=29, seconds=30), 25590.0, -0.2)}
    times = [snap.captured_at for snap in before.values()]
    by_time = {snap.captured_at: snap for snap in before.values()}
    fno.chains.oi_inputs = lambda *a, **k: chains.OiInputs(chains.StoredChain(NIFTY, latest), None, 65, [])
    fno.chain_times = lambda *a, **k: sorted(times)
    fno.read_chain = lambda conn, src, seg, sid, expiry, at: by_time.get(at)
    last_close = datetime(2026, 12, 3, 15, 30, tzinfo=IST).astimezone(UTC)
    chain_section, monitor = fno._chain_section(None, NIFTY, "NIFTY", EXPIRY, NOW, NOW.astimezone(IST).date(), True, last_close)

    expected = date(2026, 12, 3)
    spot_meta = daily_meta("sample", expected, expected, note="Sample daily close; no live quote.")
    spot = fno.SpotSection(True, "", spot_meta, expected, 25688.0, 25702.0, 25604.0, 25648.5, 25670.0, -21.5, -0.08,
                           z_score=-0.12, move_score=0)
    fut_meta = daily_meta("sample", expected, expected, note="Sample futures candle.")
    futures = fno.FuturesSection(True, "", fut_meta, "NIFTY-Dec2026-FUT", EXPIRY, 25712.0, 63.5, 0.248, 3.7, 0.4, 25,
                                 0.31, 11200000, 640000, 6.06, 18.0, "long_buildup", "NIFTY-Jan2027-FUT")
    prev, today = oi_report(date(2026, 12, 2), 118000, 154000), oi_report(date(2026, 12, 3), 124000, 149000)
    cash = (CashRow("DII", 11250.0, 8540.0, 2710.0), CashRow("FII", 9620.0, 11980.0, -2360.0))
    view = pt.view(today, prev, cash, pt.INDEX)
    participants = fno.ParticipantsSection(True, "", daily_meta("sample", expected, expected, note="Sample participant report."),
                                           daily_meta("sample", expected, expected, note="Sample cash activity."), view, "")
    vol = fno.VolatilitySection(True, "", daily_meta("sample", expected, expected, note="India VIX daily close."), 16.1,
                                2.1, 0.5, expected)
    acts = [a for row in chain_section.strikes for a in (row.call, row.put) if a is not None]
    comps = fno._components(futures, chain_section, participants, vol, acts, spot)
    support = chain_section.levels.nearest_support.strike
    resistance = chain_section.levels.nearest_resistance.strike
    verdict = vd.compose(comps, support=support, resistance=resistance, max_pain=chain_section.max_pain.strike)
    expiries = (fno.ExpiryInfo(date(2026, 12, 8), "weekly", 4, False), fno.ExpiryInfo(date(2026, 12, 15), "weekly", 11, False),
                fno.ExpiryInfo(date(2026, 12, 22), "weekly", 18, False), fno.ExpiryInfo(EXPIRY, "monthly", 25, True))
    info = fno.InstrumentInfo("NIFTY", "Nifty 50", "index", "IDX_I", "13", 65, EXPIRY, 25, expiries, 259, (50.0,))
    health = tuple(fno.HealthRow(n, "eod" if "Spot" in n or "Futures" in n or "Participants" in n or "VIX" in n else "live",
                                 "sample", None, "Sample data for layout review.")
                   for n in ("Spot (daily)", "Futures", "Option chain", "Change monitor", "Participants OI",
                             "Participants cash", "India VIX", "Instrument master"))
    result = fno.FnoAnalysis(NOW.astimezone(IST), info, spot, futures, chain_section, monitor, participants, vol, verdict,
                             health, {"verdict": vd.RULE_VERSION}, caveat="Sample data for layout review. Not live values. " + fno.CAVEAT)
    out = ROOT / "web" / "src" / "data" / "fnoSample.json"
    out.write_bytes(TypeAdapter(fno.FnoAnalysis).dump_json(result))
    print("wrote", out, out.stat().st_size, "bytes;", verdict.label, verdict.score, verdict.confidence)
    print(verdict.summary)


if __name__ == "__main__":
    main()
