"""Spot against futures: the basis, days to expiry, and how price and open interest moved together.

Two kinds of output, kept apart on purpose:

* **Observations** are arithmetic on stored candles: ``basis = future close - spot close`` of the bar with the same
  start, ``basis_pct = basis / spot * 100``, ``annualised_pct = basis_pct * 365 / days to expiry`` (calendar days from
  the bar's India date to the expiry date; None on the expiry day itself), a z-score of ``basis_pct`` against the
  previous ``z_window`` bars (needs ``z_min``; the bar itself is not in its own yardstick), price and open interest
  changes over ``lookback`` bars, and the share of open interest already in the next contract. They are facts about
  the candles, not about anyone's intent. No fair value is computed: that needs a funding rate and dividends, which
  are assumptions.
* **The label** is a heuristic, the usual convention for reading price and OI together: price up with OI up is a long
  build-up, price down with OI up a short build-up, price up with OI down short covering, price down with OI down long
  unwinding. It says nothing observed about who holds what: OI counts open contracts, and every contract has a buyer
  and a seller. A move smaller than ``min_price_pct`` or ``min_oi_pct`` is ``unclear``. Near expiry the near contract's
  OI falls as positions roll, so when the next contract is not available and the bar is within ``roll_days`` of
  expiry the label is ``roll_distorted``; with the next contract the OI of both is added, which removes most of it.

Every value at bar ``i`` uses bars up to ``i`` only (tests check this), so appending bars never changes an earlier one.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from tradingagents.market.calendar import IST
from tradingagents.market.models import Candle

RULE_VERSION = "v1"

CAVEAT = ("Open interest counts open contracts, not who opened them. The labels are the usual convention for reading "
          "price and OI together, not observed positioning.")

LONG_BUILDUP, SHORT_BUILDUP = "long_buildup", "short_buildup"
SHORT_COVERING, LONG_UNWINDING = "short_covering", "long_unwinding"
UNCLEAR, ROLL_DISTORTED, NO_OI = "unclear", "roll_distorted", "no_oi"


@dataclass(frozen=True)
class BasisPoint:
    start: datetime
    end: datetime  # when the bar was final
    spot: float
    future: float
    basis: float
    basis_pct: float
    days_to_expiry: int
    annualised_pct: float | None
    zscore: float | None


@dataclass(frozen=True)
class OiMove:
    start: datetime
    end: datetime
    price: float  # the near future's close
    price_change: float
    price_change_pct: float
    oi: int | None  # near, or near plus next when ``oi_basis`` says so
    oi_change: int | None
    oi_change_pct: float | None
    oi_basis: str  # "near" or "near+next"
    roll_share: float | None  # next contract's share of near plus next OI, in percent
    label: str  # the heuristic; see the module text


def _day(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def basis_series(spot_bars: Sequence[Candle], future_bars: Sequence[Candle], expiry: date,
                 bar_end: Callable[[Candle], datetime], *, z_window: int = 20, z_min: int = 10) -> list[BasisPoint]:
    """Basis at every futures bar that has a spot bar with the same start, oldest first."""
    spot_by_start = {b.start: b for b in spot_bars}
    out: list[BasisPoint] = []
    history: list[float] = []
    for fut in future_bars:
        spot = spot_by_start.get(fut.start)
        if spot is None or spot.close <= 0:
            continue
        basis = fut.close - spot.close
        pct = basis / spot.close * 100
        days = (expiry - _day(fut.start)).days
        recent = history[-z_window:]
        z = None
        if len(recent) >= z_min:
            spread = statistics.stdev(recent)
            z = (pct - statistics.fmean(recent)) / spread if spread > 0 else None
        out.append(BasisPoint(fut.start, bar_end(fut), spot.close, fut.close, basis, pct, days,
                              pct * 365 / days if days >= 1 else None, z))
        history.append(pct)
    return out


def classify(price_change_pct: float, oi_change_pct: float | None, min_price_pct: float, min_oi_pct: float) -> str:
    """The heuristic label for one price move and one OI move."""
    if oi_change_pct is None:
        return NO_OI
    if abs(price_change_pct) < min_price_pct or abs(oi_change_pct) < min_oi_pct:
        return UNCLEAR
    if price_change_pct > 0:
        return LONG_BUILDUP if oi_change_pct > 0 else SHORT_COVERING
    return SHORT_BUILDUP if oi_change_pct > 0 else LONG_UNWINDING


def _oi(bar: Candle | None) -> int | None:
    return None if bar is None else bar.oi


def oi_moves(near_bars: Sequence[Candle], expiry: date, bar_end: Callable[[Candle], datetime], *,
             next_bars: Sequence[Candle] = (), lookback: int = 1, min_price_pct: float = 0.1,
             min_oi_pct: float = 0.5, roll_days: int = 3) -> list[OiMove]:
    """Price and OI change of each near-future bar against the bar ``lookback`` places earlier, oldest first."""
    if lookback < 1:
        raise ValueError(f"lookback must be at least 1, got {lookback}")
    next_by_start = {b.start: b for b in next_bars}
    out: list[OiMove] = []
    for i in range(lookback, len(near_bars)):
        now, before = near_bars[i], near_bars[i - lookback]
        if before.close <= 0:
            continue
        n_now, n_before = next_by_start.get(now.start), next_by_start.get(before.start)
        both = None not in (_oi(now), _oi(before), _oi(n_now), _oi(n_before))
        if both:
            oi, oi0, basis = now.oi + n_now.oi, before.oi + n_before.oi, "near+next"  # type: ignore[operator]
        else:
            oi, oi0, basis = _oi(now), _oi(before), "near"
        change = None if oi is None or oi0 is None else oi - oi0
        change_pct = None if change is None or not oi0 else change / oi0 * 100
        price_pct = (now.close - before.close) / before.close * 100
        label = classify(price_pct, change_pct, min_price_pct, min_oi_pct)
        if basis == "near" and label not in (NO_OI, UNCLEAR) and (expiry - _day(now.start)).days <= roll_days:
            label = ROLL_DISTORTED
        share = None
        if _oi(now) is not None and _oi(n_now) is not None and now.oi + n_now.oi > 0:  # type: ignore[operator]
            share = n_now.oi / (now.oi + n_now.oi) * 100  # type: ignore[union-attr,operator]
        out.append(OiMove(now.start, bar_end(now), now.close, now.close - before.close, price_pct, oi, change,
                          change_pct, basis, share, label))
    return out
