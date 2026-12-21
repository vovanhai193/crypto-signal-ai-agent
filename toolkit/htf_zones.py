"""D1 zone facts: is D1 running against the trade, and does entry already sit at a
strong D1 zone? Pure function over closed D1 bars (no network, so a replay can call
it exactly like the live snapshot). Facts only: the SKILL decides what to do.

Written for LONG; SHORT is the exact mirror (peaks <-> troughs, resistance <->
support), done by negating prices and running the LONG logic.
"""

from __future__ import annotations

import pandas as pd

from shared.config import D1ZonesConfig
from toolkit.indicators import atr, ema, swing_highs, swing_lows

_EMA_PERIOD = 50


def _empty() -> dict:
    return {
        "counter_trend": None,
        "counter_reasons": [],
        "atr_d1": None,
        "zones": [],
        "nearest": None,
        "at_zone": False,
        "blocked": False,
    }


def d1_zone_facts(
    d1: pd.DataFrame | None,
    direction: str,
    entry: float,
    cfg: D1ZonesConfig,
    atr_period: int,
) -> dict:
    """`d1`: closed bars (timestamp, open, high, low, close, volume). Missing or
    too short history -> counter_trend None, never blocked."""
    if d1 is None or len(d1) < max(_EMA_PERIOD, atr_period + 1):
        return _empty()

    sign = 1.0 if direction.upper() == "LONG" else -1.0
    # Work in LONG space: for SHORT negate prices (highs <-> lows).
    high = (d1["high"] if sign > 0 else -d1["low"]).reset_index(drop=True).astype(float)
    low = (d1["low"] if sign > 0 else -d1["high"]).reset_index(drop=True).astype(float)
    close = (d1["close"] * sign).reset_index(drop=True).astype(float)
    entry_s = entry * sign

    atr_val = atr(pd.DataFrame({"high": high, "low": low, "close": close}), atr_period).iloc[-1]
    if pd.isna(atr_val) or atr_val <= 0:
        return _empty()
    atr_val = float(atr_val)

    n = len(close)
    start = max(0, n - cfg.lookback_days)
    # Confirmed fractals only: swing_* never flags the last `swing` bars.
    sh = [i for i in swing_highs(high, cfg.swing).to_numpy().nonzero()[0] if i >= start]
    sl = [i for i in swing_lows(low, cfg.swing).to_numpy().nonzero()[0] if i >= start]

    ema50 = float(ema(close, _EMA_PERIOD).iloc[-1])

    reasons: list[str] = []
    if close.iloc[-1] < ema50:
        reasons.append("below_ema50")
    if (
        len(sh) >= 2
        and len(sl) >= 2
        and high[sh[-1]] < high[sh[-2]]
        and low[sl[-1]] < low[sl[-2]]
    ):
        reasons.append("lh_ll")
    use = {"ema50": {"below_ema50"}, "structure": {"lh_ll"}, "any": {"below_ema50", "lh_ll"}}
    counter = bool(set(reasons) & use[cfg.counter_trend])

    tol = cfg.above_tol_atr * atr_val

    def alive(level: float, formed_at: int) -> bool:
        # Broken: a D1 close after the level formed sits beyond it by more than the tolerance.
        later = close.iloc[formed_at + 1 :]
        return not bool(((later - level) > tol).any())

    raw: list[tuple[str, float]] = []
    if len(sh) >= 2 and high[sh[-1]] < high[sh[-2]] and alive(high[sh[-1]], sh[-1]):
        raw.append(("lower_high", float(high[sh[-1]])))
    for i in sl:
        level = float(low[i])
        # Reclaimed = a close back beyond it AFTER the break (earlier closes above it are
        # normal: the level was support under price before it broke).
        below = (low.iloc[i + 1 :] < level).to_numpy().nonzero()[0]
        if len(below) and alive(level, i + 1 + int(below[0])):
            raw.append(("broken_support", level))
    # EMA50 is one-sided: a zone only while entry has not passed it.
    if ema50 >= entry_s:
        raw.append(("ema50", ema50))

    zones = [
        {"type": t, "level": round(lv * sign, 10), "distance_atr": round((lv - entry_s) / atr_val, 4)}
        for t, lv in raw
        if t in cfg.zone_types
    ]
    at_zone = any(-cfg.above_tol_atr <= z["distance_atr"] <= cfg.below_tol_atr for z in zones)
    ahead = [z for z in zones if z["distance_atr"] >= -cfg.above_tol_atr]
    nearest = min(ahead, key=lambda z: z["distance_atr"]) if ahead else None

    return {
        "counter_trend": counter,
        "counter_reasons": reasons,
        "atr_d1": atr_val,
        "zones": zones,
        "nearest": nearest,
        "at_zone": at_zone,
        "blocked": counter and at_zone,
    }
