"""The registry of detectors and their exact parameters.

Every event names the detector and version that made it. A version is a promise that its parameters
never change: to tune a detector, add a new version beside the old one, so events already stored
keep meaning what they meant. ``params_hash`` fingerprints the parameters so that promise can be checked
against what was registered in the database.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class DetectorSpec:
    name: str
    version: str
    params: Mapping[str, float | int | str]
    description: str

    @property
    def params_hash(self) -> str:
        canonical = json.dumps(dict(self.params), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]


BREAKOUT_RETEST_V1 = DetectorSpec(
    name="breakout_retest",
    version="v1",
    params={
        "level_window": 8,    # swing levels: a pivot beats this many bars each side (analysis/levels.py)
        "atr_period": 14,     # Wilder ATR, the yardstick for every distance below
        "break_atr": 0.1,     # a breakout closes beyond the level by at least this much ATR
        "touch_atr": 0.25,    # a retest comes within this much ATR of the level
        "retest_window": 10,  # the retest must come within this many bars of the breakout
        "hold_window": 20,    # a close back through the level within this many bars of the breakout fails it
    },
    description="A close beyond a swing level, and the first later return to it that holds.",
)

DETECTORS: dict[tuple[str, str], DetectorSpec] = {}

CANDLESTICKS_V1 = DetectorSpec(
    name="candlesticks",
    version="v1",
    params={
        "atr_period": 14,         # the ATR before the pattern's first bar is the yardstick for "large" and "small"
        "trend_lookback": 5,      # the prior trend is the close change over this many bars before the pattern
        "trend_atr": 1.0,         # a prior trend moved at least this much ATR
        "min_range_atr": 0.3,     # a single-bar pattern's range is at least this much ATR
        "doji_body": 0.1,         # a doji's body is at most this share of its range
        "shadow_ratio": 2.0,      # a hammer's long shadow is at least this many bodies
        "long_shadow": 0.6,       # ... and at least this share of the range
        "small_shadow": 0.1,      # the opposite shadow is at most this share of the range
        "long_body_atr": 0.8,     # a long body is at least this much ATR
        "small_body": 0.3,        # a star's body is at most this share of the first bar's body
        "marubozu_body": 0.95,    # a marubozu's body is at least this share of its range
        "marubozu_atr": 1.0,      # ... and its range at least this much ATR
        "soldier_body_atr": 0.5,  # each bar of three soldiers or crows has a body of at least this much ATR
        "soldier_shadow": 0.3,    # ... and a shadow at the far end of at most this share of its body
        "tweezer_tol_atr": 0.05,  # tweezer extremes are within this much ATR
        "gap_atr": 0.3,           # a gap leaves at least this much ATR between one bar's range and the next
        "hold_window": 5,         # a close beyond the pattern's far extreme within this many bars fails it
    },
    description="Single and multi-bar candlestick patterns, read with the prior trend, and price gaps.",
)

REVERSALS_V1 = DetectorSpec(
    name="reversals",
    version="v1",
    params={
        "pivot_window": 3,        # swing points: a pivot beats this many bars each side
        "atr_period": 14,
        "tol_atr": 0.6,           # tops (or bottoms) of a double or triple pattern are within this much ATR
        "depth_atr": 1.0,         # the neckline is at least this much ATR below the lower top
        "min_sep": 5,             # bars between two tops
        "max_span": 60,           # bars from the first to the last pivot of the pattern
        "head_atr": 0.5,          # the head stands at least this much ATR above each shoulder
        "shoulder_tol_atr": 1.5,  # the shoulders are within this much ATR of each other
        "break_atr": 0.1,         # a neckline break closes beyond it by at least this much ATR
        "trigger_window": 15,     # the break comes within this many bars after the last pivot
        "hold_window": 10,        # a close back through the neckline within this many bars of the break fails it
    },
    description="Double and triple tops and bottoms, head and shoulders and its inverse, confirmed by a neckline break.",
)

TRIANGLES_V1 = DetectorSpec(
    name="triangles",
    version="v1",
    params={
        "pivot_window": 3,
        "atr_period": 14,
        "lookback": 60,           # the four pivots lie within this many bars
        "min_touch_sep": 4,       # bars between the two pivots of one line
        "touch_tol_atr": 0.3,     # closes stay inside the two lines, give or take this much ATR
        "flat_slope_atr": 0.03,   # a line is flat when it moves at most this much ATR per bar
        "min_width_atr": 1.0,     # the lines are at least this much ATR apart at the last pivot
        "break_atr": 0.1,         # a break closes beyond a line by at least this much ATR
        "trigger_window": 20,     # the break comes within this many bars after the last pivot
        "hold_window": 10,        # a close back inside within this many bars of the break fails it
    },
    description="Rectangles, triangles, wedges and channels from two trendlines through swing points, confirmed by a close beyond a line.",
)

TRENDLINE_BREAK_V1 = DetectorSpec(
    name="trendline_break",
    version="v1",
    params={
        "pivot_window": 3,
        "atr_period": 14,
        "min_sep": 5,             # bars between the two pivots the line passes through
        "max_span": 60,
        "min_slope_atr": 0.02,    # the line moves at least this much ATR per bar (a flat line is a level)
        "break_atr": 0.2,         # a break closes beyond the line by at least this much ATR
        "trigger_window": 40,     # the break comes within this many bars after the second pivot
        "hold_window": 10,        # a close back through the line within this many bars of the break fails it
    },
    description="A close through a falling line over swing highs or a rising line under swing lows.",
)

FLAGS_V1 = DetectorSpec(
    name="flags",
    version="v1",
    params={
        "pivot_window": 3,
        "atr_period": 14,
        "pole_max": 10,           # the pole is the move into a swing point over at most this many bars
        "pole_atr": 4.0,          # ... of at least this much ATR
        "flag_min": 4,            # the pause lasts at least this many bars (not less than pivot_window)
        "flag_max": 20,
        "retrace_max": 0.5,       # the pause gives back at most this share of the pole
        "flag_height_max": 0.6,   # the pause's range is at most this share of the pole
        "converge": 0.7,          # a pennant: the later half's range is at most this share of the earlier half's
        "break_atr": 0.1,         # the break closes beyond the pole's end by at least this much ATR
        "hold_window": 10,
    },
    description="A sharp move, a short pause that gives back little, and a close beyond the pole's end: flag or pennant.",
)

DIVERGENCE_V1 = DetectorSpec(
    name="divergence",
    version="v1",
    params={
        "pivot_window": 3,
        "atr_period": 14,
        "rsi_period": 14,
        "macd_fast": 12,
        "macd_slow": 26,
        "min_sep": 5,             # bars between the two swing points compared
        "max_span": 60,
        "min_move_atr": 0.1,      # price must differ by at least this much ATR between the two points
        "min_rsi_diff": 3.0,      # RSI must differ by at least this many points
        "min_macd_diff_atr": 0.1, # the MACD line must differ by at least this much ATR
        "hold_window": 10,        # a close beyond the second swing point within this many bars fails it
    },
    description="Regular and hidden RSI and MACD divergence between consecutive swing points.",
)

CUP_HANDLE_V1 = DetectorSpec(
    name="cup_handle",
    version="v1",
    params={
        "pivot_window": 3,
        "atr_period": 14,
        "rim_tol_atr": 1.0,       # the two rims are within this much ATR of each other
        "min_cup": 15,            # bars from the left rim to the right rim
        "max_cup": 80,
        "depth_atr": 3.0,         # the cup is at least this much ATR deep
        "roundness": 0.6,         # at least this share of the cup's closes are in its lower half (a V has half)
        "handle_min": 3,          # the handle lasts at least this many bars
        "handle_max": 15,
        "handle_depth": 0.5,      # the handle gives back at most this share of the cup's depth
        "break_atr": 0.1,         # the break closes beyond the higher rim by at least this much ATR
        "hold_window": 10,        # a close back below the rim within this many bars of the break fails it
    },
    description="A rounded base between two level rims, a short pullback, and a close above the rims; and the inverted form.",
)

HARMONICS_V1 = DetectorSpec(
    name="harmonics",
    version="v1",
    params={
        "pivot_window": 3,
        "atr_period": 14,
        "tol": 0.05,              # a ratio may miss its target or range by this much
        "min_leg_atr": 1.0,       # every leg of the pattern is at least this much ATR
        "max_span": 120,          # bars from X to D
        "hold_window": 10,        # a close beyond D within this many bars of its confirmation fails it
    },
    description="Gartley, bat, butterfly and crab: five alternating swing points whose leg ratios fit the pattern.",
)

DETECTORS.update({(s.name, s.version): s for s in (
    BREAKOUT_RETEST_V1, CANDLESTICKS_V1, REVERSALS_V1, TRIANGLES_V1, TRENDLINE_BREAK_V1, FLAGS_V1, DIVERGENCE_V1,
    CUP_HANDLE_V1, HARMONICS_V1)})


def current(name: str) -> DetectorSpec:
    """The newest registered version of ``name`` (versions compare as v1 < v2 < ... < v10)."""
    versions = [s for (n, _), s in DETECTORS.items() if n == name]
    if not versions:
        raise KeyError(f"no detector named {name!r}; known: {sorted({n for n, _ in DETECTORS})}")
    return max(versions, key=lambda s: int(s.version.lstrip("v")))
