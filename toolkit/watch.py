"""Watch facts for trend-pullback, two kinds, both worth a look at the chart:
- `reversal`: a reversal pattern printed at a zone while price is still on the wrong
  side of the LTF EMA50 — too early for the entry rules (docs/research/trend-ema50.md;
  STRK 2026-12-22 20:00 VN);
- `break`: the first close beyond the pullback's newest high (SHORT: low) when every
  entry condition holds except the candle pattern (docs/research/pause-engulf.md).
  Funding/OI is not looked at.

Facts only. Not a setup: no entry, stop or target leaves this module, and taken as
trades these lose (~-0.08R). `facts` returns None when there is nothing to watch.
"""

from __future__ import annotations

import pandas as pd

from shared.config import AppConfig, TimeframePreset
from toolkit.indicators import atr, ema
from toolkit.market import MAX_SL_ATR, pullback_leg, setup_geometry, stop_buffer
from toolkit.order_blocks import BlockRules, touched_order_block
from toolkit.setup_zones import confirmation_candle, pullback_break, setup_zone_facts, wait_zone

MIN_HTF_BARS = 200


def facts(symbol: str, htf_df: pd.DataFrame, ltf_df: pd.DataFrame, cfg: AppConfig, preset: TimeframePreset) -> dict | None:
    """Both frames hold closed bars only; the last LTF bar is the pattern candle."""
    p, w, sc = cfg.setup_geometry, cfg.trend_watch, cfg.screener
    if len(htf_df) < MIN_HTF_BARS or len(ltf_df) < MIN_HTF_BARS:
        return None
    period = cfg.risk.atr_period
    h_close, close = float(htf_df["close"].iloc[-1]), float(ltf_df["close"].iloc[-1])
    h_fast, h_slow = (float(ema(htf_df["close"], n).iloc[-1]) for n in (sc.ema_fast, sc.ema_slow))
    h_atr = float(atr(htf_df, period).iloc[-1])
    slow_s, atr_s = ema(ltf_df["close"], sc.ema_slow), atr(ltf_df, period)
    slow, a = float(slow_s.iloc[-1]), float(atr_s.iloc[-1])
    if not (h_atr > 0 and a > 0):
        return None

    sign = 1 if h_fast > h_slow else -1
    side = "LONG" if sign > 0 else "SHORT"
    htf_beyond_fast = sign * (h_close - h_fast) > 0
    # HTF trend: the entry rule also wants the last HTF close beyond EMA20; a deep
    # pullback usually loses it for a bar or two (allow_htf_pullback).
    trend = sign * (close - h_slow) > 0 if w.allow_htf_pullback else htf_beyond_fast
    lo_pct, hi_pct = cfg.filters.atr_pct_h1
    if not (trend
            and sign * (h_fast - h_slow) / h_atr >= p.min_htf_ema_gap_atr
            and sign * (close - h_fast) / h_atr <= p.max_htf_close_to_ema_atr
            and lo_pct <= a / close * 100 <= hi_pct
            and abs(close - slow) / a <= sc.max_distance_to_ema_atr):
        return None
    candle = confirmation_candle(ltf_df, side, a, slow, p)
    if candle["pattern"] is not None:
        if candle["close_beyond_ema_slow"]:  # the entry rules' job
            return None
    elif not (w.pullback_break and htf_beyond_fast and candle["volume_ok"] and candle["close_beyond_ema_slow"]):
        return None
    leg = pullback_leg(ltf_df, side, p.leg_lookback_bars)
    if leg is None or leg["bars_since_trend_extreme"] < p.min_pullback_bars:
        return None
    brk = None
    if candle["pattern"] is None:
        brk = pullback_break(ltf_df, side, leg["bars_since_trend_extreme"])
        if brk is None or not brk["first"]:
            return None
    block = touched_order_block(
        {preset.htf: htf_df, preset.ltf: ltf_df}, ltf_df, side, leg["bars_since_trend_extreme"],
        p.order_block_break_bars, {preset.htf: p.order_block_max_age_htf, preset.ltf: p.order_block_max_age_ltf},
        include_breakers=p.order_block_breakers, rules=BlockRules.from_config(p, period),
        reaction_bars=p.zone_reaction_bars)
    zone = setup_zone_facts(ltf_df, side, leg, None, slow_s, atr_s.to_numpy(float), p, reacted_block=block)
    fib = zone["pullback_fib"]
    reacted = [z for z in zone["zones"] if z["at_reaction"]]
    if w.zones == "htf_order_block" and brk is None:
        reacted = [z for z in reacted if z["type"] == "order_block" and z["timeframe"] == preset.htf]
    if (not reacted or fib is None or fib["pullback_depth"] < p.min_pullback_fib
            or zone["entry_to_zone_atr"] > p.max_entry_to_zone_atr):
        return None
    buffer, floor = stop_buffer(close, a, leg, p)
    stop = setup_geometry(side, close, a, leg, [], p.sl_buffer_atr, buffer_price=buffer, min_distance=floor)
    if stop["sl_distance_atr"] is None or stop["sl_distance_atr"] > MAX_SL_ATR:
        return None
    main = reacted[0]
    return {
        "kind": "reversal" if brk is None else "break", "break": brk,
        "wait_zone": None if brk is None else wait_zone(ltf_df, side, close),
        "pause_bars": candle["pause_bars"],
        "symbol": symbol, "direction": side, "candle_ts": int(ltf_df["timestamp"].iloc[-1].timestamp()),
        "htf": preset.htf, "ltf": preset.ltf, "close": close, "pattern": candle["pattern"],
        "zone": {k: main.get(k) for k in ("type", "timeframe", "kind", "low", "high")},
        "pullback_depth": fib["pullback_depth"], "pullback_extreme": fib["pullback_extreme"],
        "volume_ratio": candle["volume_ratio"], "volume_ok": candle["volume_ok"], "min_volume": p.reaction_volume,
        "ema_slow": slow, "ema_distance_pct": abs(slow - close) / close * 100,
        "htf_beyond_ema_fast": htf_beyond_fast,
        # a close beyond the zone's far edge breaks it (touched_order_block); a one-price zone: the pullback extreme
        "drop_level": (main["low"] if sign > 0 else main["high"]) if main["low"] != main["high"] else fib["pullback_extreme"],
    }
