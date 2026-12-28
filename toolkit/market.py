"""Market snapshot — a fact-only JSON bundle for one symbol.

Candles, indicator values, nearest swing high/low, funding rate, and
top-of-book, assembled for the agent to reason over. Returns facts only;
no trade decision is made here.
"""

from __future__ import annotations

import json
import logging
import sys

import pandas as pd
from datetime import datetime

from shared.config import AppConfig, ResolvedMethod, load_config
from toolkit import scorecard
from toolkit.indicators import atr, ema, rsi, swing_highs, swing_lows
from toolkit.htf_zones import d1_zone_facts
from toolkit.filters import crowding, oi_change, session, volatility
from toolkit.order_blocks import BlockRules, score_order_block, touched_order_block
from toolkit.setup_zones import confirmation_candle, impulse_poc, pullback_break, setup_zone_facts, wait_zone

# Descriptive context only (not a trading guardrail) — how many bars on each
# side define a swing point for the S/R summary. Not promoted to config.yaml
# because it doesn't affect any trading decision, only presentation.
_SWING_LOOKBACK = 5
# How many structural levels to list on each side — enough for a TP1 plus a
# real (structural) TP2 without the agent having to pull raw candles.
_LEVELS_PER_SIDE = 3
# Bars in recent_range: the window SKILL.md reads a pullback's extreme from.
_RECENT_RANGE_BARS = 10
# A bar "touches" the pullback zone when its range meets the EMA fast–slow
# band or comes within this many ATR of ema_fast — the same tolerance
# SKILL.md uses for its pullback check.
_ZONE_TOUCH_BAND_ATR = 0.25


def _nearest_swing(df, mask_series, last_close: float, side: str) -> float | None:
    """Nearest-in-PRICE swing high above (side='above') or low below (side='below')
    the last close — not the most recent in time. An agent placing a take-profit
    at the "nearest resistance" needs the closest price level, regardless of
    whether a farther, more recent swing exists."""
    points = df["close"][mask_series]
    if side == "above":
        candidates = points[points > last_close]
        return float(candidates.min()) if not candidates.empty else None
    candidates = points[points < last_close]
    return float(candidates.max()) if not candidates.empty else None


def _swing_levels(df, last_close: float, side: str, count: int, lookback: int = _SWING_LOOKBACK) -> list[float]:
    """Wick-based swing levels: swing-high `high`s above (side='above') or
    swing-low `low`s below (side='below') the last close, nearest in price
    first, at most `count` distinct values."""
    if side == "above":
        points = df["high"][swing_highs(df["high"], lookback)]
        levels = sorted({float(p) for p in points if p > last_close})
    else:
        points = df["low"][swing_lows(df["low"], lookback)]
        levels = sorted({float(p) for p in points if p < last_close}, reverse=True)
    return levels[:count]


def _summarize_timeframe(
    df, cfg: AppConfig, level_reference: float | None = None, level_lookback: int = _SWING_LOOKBACK,
) -> dict:
    """`level_reference`: price that resistance_levels/support_levels are
    split around (default: this timeframe's own last close). The HTF summary
    passes the LTF close — entry is taken there, and the last HTF close can
    be hours stale, so a swing between the two would land on the wrong side.
    `level_lookback`: ±bars defining a swing for those levels (the HTF passes
    setup_geometry.htf_level_swing_lookback — they are the TP candidates)."""
    close = df["close"]
    last_close = float(close.iloc[-1])
    ema_fast = float(ema(close, cfg.screener.ema_fast).iloc[-1])
    ema_slow = float(ema(close, cfg.screener.ema_slow).iloc[-1])
    atr_value = float(atr(df, cfg.risk.atr_period).iloc[-1])
    rsi_value = float(rsi(close, 14).iloc[-1])

    highs_mask = swing_highs(close, _SWING_LOOKBACK)
    lows_mask = swing_lows(close, _SWING_LOOKBACK)
    nearest_resistance = _nearest_swing(df, highs_mask, last_close, side="above")
    nearest_support = _nearest_swing(df, lows_mask, last_close, side="below")

    # The deterministic source for SignalPayload.candle_ts — without this,
    # nothing in the snapshot tells the agent which closed candle it's
    # looking at, and a jittered scheduled run (CLAUDE.md rule 4) has
    # nothing but the wall clock to derive an idempotency key from.
    last_closed_ts = int(df["timestamp"].iloc[-1].timestamp())
    recent = df.iloc[-_RECENT_RANGE_BARS:]
    reference = last_close if level_reference is None else level_reference

    return {
        "last_close": last_close,
        "ema_fast": ema_fast,
        "ema_slow": ema_slow,
        "atr": atr_value,
        "rsi": rsi_value,
        "nearest_resistance": nearest_resistance,
        "nearest_support": nearest_support,
        # Wick-based (high/low), several per side — candidates for TP1/TP2.
        "resistance_levels": _swing_levels(df, reference, "above", _LEVELS_PER_SIDE, level_lookback),
        "support_levels": _swing_levels(df, reference, "below", _LEVELS_PER_SIDE, level_lookback),
        # Signed, in ATR units of this timeframe — precomputed so the model
        # doesn't do this arithmetic itself.
        "ema_gap_atr": (ema_fast - ema_slow) / atr_value,
        "close_to_ema_fast_atr": (last_close - ema_fast) / atr_value,
        "recent_range": {
            "bars": len(recent),
            "high": float(recent["high"].max()),
            "low": float(recent["low"].min()),
        },
        "last_closed_ts": last_closed_ts,
    }


def pullback_leg(df, direction: str, window: int) -> dict | None:
    """The pullback the latest bar sits in: the trend extreme of the last
    `window` bars (highest high for LONG, lowest low for SHORT) and the
    opposite extreme from that bar to now — the pullback's low (LONG) / high
    (SHORT). None when the latest bar IS the window extreme: nothing has
    pulled back yet."""
    recent = df.iloc[-window:].reset_index(drop=True)
    long = direction == "LONG"
    peak = int(recent["high"].idxmax() if long else recent["low"].idxmin())
    if peak == len(recent) - 1:
        return None
    since_peak = recent.iloc[peak:]
    return {
        "trend_extreme": float(recent["high"].iloc[peak] if long else recent["low"].iloc[peak]),
        "trend_extreme_ts": int(recent["timestamp"].iloc[peak].timestamp()),
        "pullback_extreme": float(since_peak["low"].min() if long else since_peak["high"].max()),
        "bars_since_trend_extreme": len(recent) - 1 - peak,
    }


def pullback_reaction(
    df, direction: str, atr: float, bars_since_extreme: int, small_body_atr: float, long_wick_ratio: float,
) -> str | None:
    """Sign on the latest closed bars that the pullback is giving way.

    "swallow50": the last candle closes with the trend and beyond the middle
    of the full range (wicks included) of the latest real pullback candle: one
    closing against the trade, body above `small_body_atr`, no older than the
    trend extreme. Indecisive candles in between are skipped — swallowing half
    of a doji says nothing.
    "small_bodies": the last three candles, all after the trend extreme, have
    a small body, or a wick against the trade (upper for SHORT, lower for LONG)
    of at least `long_wick_ratio` of the range. None: neither."""
    long = direction == "LONG"
    sign = 1 if long else -1
    last = df.iloc[-1]
    if (last["close"] - last["open"]) * sign > 0:
        for i in range(2, min(bars_since_extreme + 1, len(df)) + 1):
            bar = df.iloc[-i]
            if (bar["open"] - bar["close"]) * sign > small_body_atr * atr:
                if (last["close"] - (bar["high"] + bar["low"]) / 2) * sign > 0:
                    return "swallow50"
                break

    def small(bar) -> bool:
        body_low, body_high = min(bar["open"], bar["close"]), max(bar["open"], bar["close"])
        wick = body_low - bar["low"] if long else bar["high"] - body_high
        size = bar["high"] - bar["low"]
        return body_high - body_low <= small_body_atr * atr or (size > 0 and wick / size >= long_wick_ratio)

    if bars_since_extreme >= 3 and all(small(df.iloc[i]) for i in (-1, -2, -3)):
        return "small_bodies"
    return None


def pullback_zone_touch(df, ema_fast, ema_slow, atr_series, direction: str, window: int) -> dict:
    """Did price come back to the EMA pullback zone AFTER the trend extreme?

    The extreme is the same one pullback_leg uses (lowest low for SHORT,
    highest high for LONG, over the last `window` bars). A pullback is the
    sequence push → back to the zone → resume, so only bars strictly after
    the extreme count: bars that cut THROUGH the zone on the way to the
    extreme are the push itself, not a pullback. Each bar is compared with
    its own EMA/ATR values (series aligned with `df`), not today's.

    `bars_since_zone_touch`: closed bars between the latest such touch and
    the last bar (0 = the last bar touched).
    `zone_gap_atr`: how close the closest bar after the extreme came to the
    zone, in that bar's ATR (0 = touched; null = no bar after the extreme) —
    a continuous version of the touch flag, so a near miss is visible.
    Facts only."""
    n = min(window, len(df))
    recent = df.iloc[-n:].reset_index(drop=True)
    fast = ema_fast.iloc[-n:].reset_index(drop=True)
    slow = ema_slow.iloc[-n:].reset_index(drop=True)
    band = atr_series.iloc[-n:].reset_index(drop=True) * _ZONE_TOUCH_BAND_ATR
    peak = int(recent["high"].idxmax() if direction == "LONG" else recent["low"].idxmin())
    last_touch = None
    best_gap = None
    for i in range(peak + 1, n):
        zone_low = min(fast[i], slow[i], fast[i] - band[i])
        zone_high = max(fast[i], slow[i], fast[i] + band[i])
        gap = max(0.0, zone_low - recent["high"][i], recent["low"][i] - zone_high)
        if gap == 0.0:
            last_touch = i
        bar_atr = band[i] / _ZONE_TOUCH_BAND_ATR
        if not bar_atr > 0:  # NaN (ATR warm-up) or a dead-flat market: no ATR scale
            continue
        gap_atr = gap / bar_atr
        best_gap = gap_atr if best_gap is None else min(best_gap, gap_atr)
    return {
        "pullback_touch_after_extreme": last_touch is not None,
        "bars_since_zone_touch": None if last_touch is None else n - 1 - last_touch,
        "zone_gap_atr": None if best_gap is None else float(best_gap),
    }


def stop_buffer(entry: float, atr: float, leg: dict | None, params) -> tuple[float, float]:
    """(buffer beyond the pullback extreme, minimum stop distance), in price.
    `params` (SetupGeometryConfig): with `sl_regime` set (docs/strategies-review.md)
    the buffer is max(regime ATR multiple by ATR% of the LTF close,
    sl_leg_share × |entry − pullback extreme|) and the stop is at least
    sl_min_atr ATR away; without it, the fixed sl_buffer_atr."""
    if not params.sl_regime or leg is None:
        return params.sl_buffer_atr * atr, params.sl_min_atr * atr
    atr_pct = atr / entry * 100 if entry else 0.0
    multiple = next((m for below, m in params.sl_regime if atr_pct < below), params.sl_regime[-1][1])
    leg_part = params.sl_leg_share * abs(entry - leg["pullback_extreme"])
    return max(multiple * atr, leg_part), params.sl_min_atr * atr


def setup_geometry(
    direction: str, entry: float, atr: float, leg: dict | None, htf_levels: list[float], buffer_atr: float,
    *, buffer_price: float | None = None, min_distance: float = 0.0,
) -> dict:
    """Facts only — SL by the configured formula and the RR each HTF level
    would give. Whether those numbers make a setup is SKILL.md's call.
    `buffer_price` (stop_buffer) replaces buffer_atr × atr when given;
    `min_distance` pushes a closer stop out to that distance from entry."""
    long = direction == "LONG"
    stop_loss = None
    buffer = buffer_atr * atr if buffer_price is None else buffer_price
    if leg is not None:
        candidate = leg["pullback_extreme"] - buffer if long else leg["pullback_extreme"] + buffer
        if min_distance > 0 and abs(entry - candidate) < min_distance and ((long and candidate < entry) or (not long and candidate > entry)):
            candidate = entry - min_distance if long else entry + min_distance
        if (long and candidate < entry) or (not long and candidate > entry):
            stop_loss = candidate
    risk = abs(entry - stop_loss) if stop_loss is not None else None

    def priced(level: float) -> dict | None:
        if not (level > entry if long else level < entry):
            return None
        return {"level": level, "rr": abs(level - entry) / risk if risk else None}

    targets = [t for t in map(priced, htf_levels) if t is not None]
    return {
        "direction": direction,
        "entry_reference": entry,
        "atr": atr,
        "pullback_leg": leg,
        "stop_loss": stop_loss,
        "sl_distance_atr": risk / atr if risk and atr else None,
        "targets": targets,
        # Where the pullback started. An HTF swing needs bars on both sides to
        # count, so the latest extreme of a trend is never among `targets`.
        "trend_extreme_target": priced(leg["trend_extreme"]) if leg is not None else None,
    }


def take_profit_plan(
    targets: list[dict], min_rr: float, min_rr_tp2: float, max_rr: float, trend_extreme: dict | None = None,
) -> dict | None:
    """Take-profits by the configured formula. TP1 = nearest level worth at
    least `min_rr`; TP2 = the nearest level beyond it worth at least
    `min_rr_tp2`, left out when there is none within `max_rr`. None when no
    level can be TP1 (all below `min_rr`, or the first one above `max_rr`).
    `rr` is the final TP's. service/validate.py enforces the same minimums.

    `trend_extreme` (same {level, rr} shape) takes over as TP1 when it is worth
    `min_rr`, nearer than that TP1, and a level beyond it can be TP2. It never
    creates a plan where the levels alone give none: replayed, those extra
    setups lose (docs/research/trade-management.md)."""
    priced = [t for t in targets if t["rr"] is not None]
    first = next((i for i, t in enumerate(priced) if t["rr"] >= min_rr), None)
    if first is None or priced[first]["rr"] > max_rr:
        return None
    second = next((t for t in priced[first + 1:] if min_rr_tp2 <= t["rr"] <= max_rr), None)
    chosen = [priced[first]] + ([second] if second else [])
    from_extreme = False
    if trend_extreme and trend_extreme["rr"] is not None and min_rr <= trend_extreme["rr"] < priced[first]["rr"]:
        behind = next((t for t in priced[first:] if min_rr_tp2 <= t["rr"] <= max_rr), None)
        if behind is not None:
            chosen, from_extreme = [trend_extreme, behind], True
    return {
        "take_profits": [t["level"] for t in chosen],
        "rr": chosen[-1]["rr"],
        "tp1_is_trend_extreme": from_extreme,
    }


def reaction_quality(df, direction: str, atr: float, ema_fast_last: float, bars_since_extreme: int, params) -> dict:
    """The review's stronger reaction (docs/strategies-review.md), three facts on
    the latest closed LTF bar:
    - `close_beyond_ema_engulf`: it closes beyond the LTF EMA20 (above for
      LONG) and takes back at least `reaction_engulf` of the body of the latest
      real pullback candle (body > small_body_atr, dojis skipped);
    - `volume_ratio` vs the median of the `reaction_volume_bars` bars before;
    - `pattern`: "engulfing" (its body covers the previous candle's, which went
      against the trade) or "pinbar" (wick against the pullback at least
      `reaction_pin_wick_body` × its body), else None.
    `count` = how many of the three hold."""
    long = direction == "LONG"
    sign = 1 if long else -1
    last = df.iloc[-1]
    body = (last["close"] - last["open"]) * sign
    prev = None
    for i in range(2, min(bars_since_extreme + 1, len(df)) + 1):
        bar = df.iloc[-i]
        if (bar["open"] - bar["close"]) * sign > params.small_body_atr * atr:
            prev = bar
            break
    taken = None
    if prev is not None:
        prev_body = (prev["open"] - prev["close"]) * sign
        taken = (last["close"] - prev["close"]) * sign / prev_body
    beyond_ema = (last["close"] - ema_fast_last) * sign > 0
    cond_a = bool(beyond_ema and body > 0 and taken is not None and taken >= params.reaction_engulf)

    vol = df["volume"].to_numpy(float)
    window = vol[-1 - params.reaction_volume_bars:-1]
    med = float(pd.Series(window).median()) if len(window) else float("nan")
    ratio = vol[-1] / med if med and med > 0 else float("nan")
    cond_b = bool(ratio >= params.reaction_volume)

    p1 = df.iloc[-2]
    p1_against = (p1["open"] - p1["close"]) * sign > 0
    engulfing = bool(body > 0 and p1_against and max(last["open"], last["close"]) >= max(p1["open"], p1["close"])
                     and min(last["open"], last["close"]) <= min(p1["open"], p1["close"]))
    body_size = abs(last["close"] - last["open"])
    wick = (min(last["open"], last["close"]) - last["low"]) if long else (last["high"] - max(last["open"], last["close"]))
    pinbar = bool(wick > 0 and wick >= params.reaction_pin_wick_body * body_size)
    pattern = "engulfing" if engulfing else "pinbar" if pinbar else None
    return {
        "close_beyond_ema_engulf": cond_a,
        "engulfed_share": None if taken is None else round(float(taken), 3),
        "volume_ratio": None if ratio != ratio else round(float(ratio), 3),
        "volume_ok": cond_b,
        "pattern": pattern,
        "count": int(cond_a) + int(cond_b) + int(pattern is not None),
    }


def volume_swing_levels(df, direction: str, fractal: int, ratio: float) -> list[float]:
    """Confirmed LTF swing highs (LONG; lows for SHORT) whose candle traded at
    least `ratio` × the median volume of the 20 candles before it — the
    "đỉnh có volume cao" TP1 candidates of the review."""
    side = "high" if direction == "LONG" else "low"
    mask = (swing_highs if direction == "LONG" else swing_lows)(df[side], fractal)
    vol = df["volume"].to_numpy(float)
    med = pd.Series(vol).shift(1).rolling(20, min_periods=5).median().to_numpy()
    out = []
    for i in [int(x) for x in mask.to_numpy().nonzero()[0]]:
        if i + fractal >= len(df) or not med[i] > 0:
            continue
        if vol[i] >= ratio * med[i]:
            out.append(float(df[side].iloc[i]))
    return out


def review_tp_plan(direction: str, entry: float, stop_loss: float | None, htf_levels: list[float],
                   volume_levels: list[float], params, min_rr: float, max_rr: float) -> dict | None:
    """Targets by docs/strategies-review.md: TP1 = the nearest high-volume LTF
    swing worth between min_rr and tp1_volume_max_r, else a fixed tp1_r; TP2 =
    the nearest HTF level at least tp2_min_r away (≤ max_rr). Without a TP2, or
    with a TP1 nearer than two_tp_min_rr1 (nothing left to run once 1R is
    banked there), one TP: at one_tp_r, or at TP1 when that is None."""
    if stop_loss is None:
        return None
    long = direction == "LONG"
    risk = abs(entry - stop_loss)
    if risk <= 0:
        return None

    def rr(x: float) -> float:
        return (x - entry) / risk if long else (entry - x) / risk

    def at(r: float) -> float:
        return entry + r * risk if long else entry - r * risk

    vols = sorted((x for x in volume_levels if min_rr <= rr(x) < params.tp1_volume_max_r), key=rr)
    tp1, source = (vols[0], "volume_swing") if vols else (at(params.tp1_r), "fixed_r")
    tp2 = next((x for x in sorted(htf_levels, key=rr) if params.tp2_min_r <= rr(x) <= max_rr and rr(x) > rr(tp1)), None)
    if tp2 is not None and rr(tp1) >= params.two_tp_min_rr1:
        return {"take_profits": [tp1, tp2], "rr": rr(tp2), "rr1": rr(tp1), "tp1_source": source, "one_tp": False}
    if params.one_tp_r is None:
        return {"take_profits": [tp1], "rr": rr(tp1), "rr1": rr(tp1), "tp1_source": source, "one_tp": True}
    one = at(params.one_tp_r)
    return {"take_profits": [one], "rr": params.one_tp_r, "rr1": params.one_tp_r, "tp1_source": "one_tp", "one_tp": True}


def _snapshot_geometry(htf: dict, ltf: dict, htf_df, ltf_df, cfg: AppConfig, preset,
                       live_price: float | None = None) -> dict | None:
    """Geometry for the direction the HTF EMA order points to (null when it
    points nowhere — no trend, nothing to compute). `live_price`: the entry,
    when given; without it (replay) the entry is the last closed bar's close.
    The candle and the zones are always judged on closed bars."""
    if htf["last_close"] > htf["ema_fast"] > htf["ema_slow"]:
        direction = "LONG"
    elif htf["last_close"] < htf["ema_fast"] < htf["ema_slow"]:
        direction = "SHORT"
    else:
        return None
    params = cfg.setup_geometry
    entry = ltf["last_close"] if live_price is None else live_price
    sign = 1 if direction == "LONG" else -1
    leg = pullback_leg(ltf_df, direction, params.leg_lookback_bars)
    levels = htf["resistance_levels"] if direction == "LONG" else htf["support_levels"]
    buffer, floor = stop_buffer(entry, ltf["atr"], leg, params)
    geometry = setup_geometry(direction, entry, ltf["atr"], leg, levels, params.sl_buffer_atr,
                              buffer_price=buffer, min_distance=floor)
    geometry["entry_source"] = "close" if live_price is None else "orderbook_mid"
    # How far price already ran in the trade's direction since the close (ATR LTF).
    geometry["move_since_close_atr"] = round(sign * (entry - ltf["last_close"]) / ltf["atr"], 3) if ltf["atr"] else None
    if params.tp1_r is None:
        geometry["tp_plan"] = take_profit_plan(
            geometry["targets"], cfg.risk.min_rr, cfg.risk.min_rr_tp2, cfg.risk.max_rr,
            trend_extreme=geometry["trend_extreme_target"],
        )
    else:
        geometry["tp_plan"] = review_tp_plan(
            direction, entry, geometry["stop_loss"], levels,
            volume_swing_levels(ltf_df, direction, params.tp1_swing_fractal, params.tp1_volume_ratio),
            params, cfg.risk.min_rr, cfg.risk.max_rr,
        )
    # docs/research/trend-confirmation.md: a cautious entry the trader may take
    # instead — a stop order beyond the reaction (last closed) bar. Shown in the
    # signal's reasons only, and only while price has not passed it yet.
    last = ltf_df.iloc[-1]
    level = float(last["high"] if direction == "LONG" else last["low"])
    geometry["stop_entry"] = {
        "level": level,
        "valid_bars": params.stop_entry_valid_bars,
        "distance_atr": abs(level - entry) / ltf["atr"] if ltf["atr"] else None,
    } if sign * (level - entry) >= 0 else None
    geometry["order_block_touch"] = touched_order_block(
        {preset.htf: htf_df, preset.ltf: ltf_df}, ltf_df, direction, leg["bars_since_trend_extreme"],
        params.order_block_break_bars,
        {preset.htf: params.order_block_max_age_htf, preset.ltf: params.order_block_max_age_ltf},
        include_breakers=params.order_block_breakers,
        rules=BlockRules.from_config(params, cfg.risk.atr_period),
    ) if leg is not None else None
    # Where the pullback may end (OB / prior swing / EMA50) and how deep it went:
    # toolkit/setup_zones.py. The EMA20 "pullback zone" facts are retired (2026-12-20).
    reacted_block = touched_order_block(
        {preset.htf: htf_df, preset.ltf: ltf_df}, ltf_df, direction, leg["bars_since_trend_extreme"],
        params.order_block_break_bars,
        {preset.htf: params.order_block_max_age_htf, preset.ltf: params.order_block_max_age_ltf},
        include_breakers=params.order_block_breakers,
        rules=BlockRules.from_config(params, cfg.risk.atr_period), reaction_bars=params.zone_reaction_bars,
    ) if leg is not None else None
    geometry["setup_zone"] = setup_zone_facts(
        ltf_df, direction, leg, geometry["order_block_touch"], ema(ltf_df["close"], cfg.screener.ema_slow),
        atr(ltf_df, cfg.risk.atr_period).to_numpy(float), params, reacted_block=reacted_block, entry=entry,
    )
    geometry["params"] = {
        "leg_lookback_bars": params.leg_lookback_bars,
        "sl_buffer_atr": params.sl_buffer_atr,
        "sl_buffer_used_atr": round(buffer / ltf["atr"], 3) if ltf["atr"] else None,
        "min_pullback_bars": params.min_pullback_bars,
        "min_ob_score": params.min_ob_score,
        "min_pullback_fib": params.min_pullback_fib,
        "max_entry_to_zone_atr": params.max_entry_to_zone_atr,
        "reaction_volume": params.reaction_volume,
    }
    return geometry


def ob_fib(ltf_df, direction: str, leg: dict | None, block: dict | None, impulse_bars: int,
           zone: tuple[float, float]) -> dict | None:
    """Where the touched block sits on the impulse that made the trend extreme,
    as Fibonacci retracement (0 = the extreme, 1 = the impulse start). The
    impulse starts at the lowest low (LONG) / highest high (SHORT) of the
    `impulse_bars` LTF bars before the trend extreme. `in_zone`: the block
    overlaps `zone` (0.5-0.618). `pullback_depth`: how far the pullback itself
    went. A fact for the label and forward stats only — the 2026-12-19 replay
    (docs/research/trend-fib.md) did not show it steadily better."""
    if leg is None or block is None:
        return None
    long = direction == "LONG"
    peak = len(ltf_df) - 1 - leg["bars_since_trend_extreme"]
    window = ltf_df.iloc[max(0, peak - impulse_bars):peak + 1]
    start = float(window["low"].min() if long else window["high"].max())
    extreme = leg["trend_extreme"]
    size = extreme - start if long else start - extreme
    if size <= 0:
        return None

    def frac(price: float) -> float:
        return (extreme - price) / size if long else (price - extreme) / size

    near, far = sorted((frac(block["low"]), frac(block["high"])))
    return {
        "impulse_start": start,
        "trend_extreme": extreme,
        "ob_fib_near": round(near, 3),
        "ob_fib_far": round(far, 3),
        "pullback_depth": round(frac(leg["pullback_extreme"]), 3),
        "zone": list(zone),
        "in_zone": bool(near <= zone[1] and far >= zone[0]),
    }


def review_facts(htf: dict, ltf: dict, htf_df, ltf_df, geometry: dict | None, cfg: AppConfig, preset,
                 funding_rate: float | None, oi: dict | None,
                 *, d1: pd.DataFrame | None = None, d1_zone_check: bool = True,
                 m15: pd.DataFrame | None = None) -> dict | None:
    """docs/strategies-review.md facts for the trend-pullback snapshot: the
    order-block score, the reaction quality, the shared filters, the HTF
    trend strength, which of the review's mandatory conditions hold
    (`checks`) and the High-Q label. Facts: SKILL.md decides."""
    if geometry is None:
        return None
    params, f = cfg.setup_geometry, cfg.filters
    direction = geometry["direction"]
    sign = 1 if direction == "LONG" else -1
    leg = geometry["pullback_leg"]
    ltf_close, entry = ltf["last_close"], geometry["entry_reference"]
    out: dict = {}

    gap = sign * htf["ema_gap_atr"]
    from_ema = sign * (ltf_close - htf["ema_fast"]) / htf["atr"] if htf["atr"] else float("nan")
    out["trend_strength"] = {
        "htf_ema_gap_atr": round(gap, 3), "min": params.min_htf_ema_gap_atr,
        "close_to_htf_ema_fast_atr": round(from_ema, 3), "max": params.max_htf_close_to_ema_atr,
        "ok": bool(gap >= params.min_htf_ema_gap_atr and from_ema <= params.max_htf_close_to_ema_atr),
    }

    block = geometry.get("order_block_touch")
    if block is not None and leg is not None:
        frame = htf_df if block["timeframe"] == preset.htf else ltf_df
        frame_atr = float(atr(frame, cfg.risk.atr_period).iloc[block["index"]])
        out["ob_score"] = score_order_block(
            frame, block["index"], frame_atr, direction, ltf_df,
            len(ltf_df) - 1 - leg["bars_since_trend_extreme"], ltf["atr"], ltf["ema_fast"],
            leg["trend_extreme"], params, formed_index=block["formed_index"],
        )
    else:
        out["ob_score"] = None
    out["ob_fib"] = ob_fib(ltf_df, direction, leg, block, params.fib_impulse_bars, params.fib_zone)
    out["poc"] = impulse_poc(ltf_df, m15, direction, leg, ltf["atr"], entry, params)
    out["confirmation"] = confirmation_candle(ltf_df, direction, ltf["atr"], ltf["ema_slow"], params)
    out["pullback_break"] = pullback_break(ltf_df, direction, leg["bars_since_trend_extreme"]) if leg else None
    # Only where the trader asked for it: price has run by the time this pattern is complete.
    out["wait_zone"] = wait_zone(ltf_df, direction, entry) \
        if out["confirmation"]["pattern"] == "engulfing_after_pause" else None
    zone = geometry.get("setup_zone")

    close_ms = int(ltf_df["timestamp"].iloc[-1].timestamp() * 1000) + _bar_ms(ltf_df)
    oi4 = oi.get("4h") if oi else None
    out["filters"] = {
        "volatility": volatility(ltf["atr"], ltf_close, f.atr_pct_h1),
        "session": session(close_ms, f.session_prime_utc7, f.session_thin_utc7),
        "crowding": crowding(direction, funding_rate, oi4, f),
        "open_interest_change": oi,
    }
    crowded = out["filters"]["crowding"]["crowded"]
    fib = (zone or {}).get("pullback_fib")
    to_zone = (zone or {}).get("entry_to_zone_atr")
    # Mandatory bars (2026-12-20), in SKILL.md's shadow order. The OB score is
    # not one (docs/research/strategies-review-replay.md): a fact only.
    out["checks"] = {
        "trend_strength": out["trend_strength"]["ok"],
        "pullback_age": leg is not None and leg["bars_since_trend_extreme"] >= params.min_pullback_bars,
        "setup_zone": bool(zone and zone["zone_type"]),
        "pullback_depth": fib is not None and fib["pullback_depth"] >= params.min_pullback_fib,
        "confirmation": out["confirmation"]["ok"],
        # The entry (live price) is still near the zone and has not fallen back across EMA50.
        "near_zone": bool(to_zone is not None and to_zone <= params.max_entry_to_zone_atr
                          and sign * (entry - ltf["ema_slow"]) > 0),
        "volatility": out["filters"]["volatility"]["ok"],
        "not_crowded": crowded is not True,
    }
    # D1 zone (2026-12-21): the trade is a pullback that runs into a strong D1
    # zone against it. Facts always computed; the per-method switch only mutes the check.
    out["d1_zone"] = d1_zone_facts(d1, direction, entry, cfg.d1_zones, cfg.risk.atr_period)
    out["checks"]["clear_of_d1_zone"] = not (d1_zone_check and out["d1_zone"]["blocked"])
    plan = geometry.get("tp_plan")
    rr1 = plan.get("rr1", plan["rr"]) if plan else None
    extreme_funding = funding_rate is not None and not f.funding_short_min <= funding_rate <= f.funding_long_max
    hq = {
        "confluence": bool(zone) and zone["confluence"] >= params.high_q_min_confluence,
        "rr1": rr1 is not None and rr1 >= params.high_q_min_rr1 - 1e-9,
        "volatility": out["filters"]["volatility"]["ok"],
        "funding_not_extreme": not extreme_funding,
        # Not measured = no ⭐ (docs/research/trend-poc.md; asked for by the trader, 2026-12-29).
        "poc": bool(out["poc"] and out["poc"]["at_poc"]),
    }
    hq["passed"] = all(hq.values()) and all(out["checks"].values())
    out["high_q"] = hq
    return out


def _bar_ms(df) -> int:
    ts = df["timestamp"]
    return int((ts.iloc[-1] - ts.iloc[-2]).total_seconds() * 1000) if len(ts) > 1 else 0


METHOD = "trend-pullback"


MAX_SL_ATR = 3.5  # SKILL.md: a wider stop is no setup


def computed_setup(snapshot: dict, cfg: AppConfig) -> dict | None:
    """toolkit/strategies.py `setup`. None: no trend, price on the wrong side
    of the LTF EMA50, or no stop or target."""
    g, ltf = snapshot.get("setup_geometry"), snapshot["timeframes"]["ltf"]
    if not g or g["stop_loss"] is None or not g.get("tp_plan"):
        return None
    entry = g["entry_reference"]
    if (entry - ltf["ema_slow"]) * (1 if g["direction"] == "LONG" else -1) <= 0:
        return None
    sl = g["sl_distance_atr"]
    return {"direction": g["direction"], "entry": entry, "stop_loss": g["stop_loss"],
            "take_profits": g["tp_plan"]["take_profits"], "candle_ts": ltf["last_closed_ts"],
            "sl_in_range": sl is not None and sl <= MAX_SL_ATR, "confidence": None, "invalidation_level": None}


def build_snapshot(
    exchange,
    symbol: str,
    cfg: AppConfig,
    method: ResolvedMethod | None = None,
    now: datetime | None = None,
) -> dict:
    """The trend-pullback data contract (toolkit/strategies.py signature), on
    the method's timeframes."""
    from toolkit.binance_client import fetch_ohlcv

    resolved = method or cfg.resolve_method(METHOD)
    preset = resolved.preset
    htf_df = fetch_ohlcv(exchange, symbol, preset.htf, preset.htf_bars, now=now)
    ltf_df = fetch_ohlcv(exchange, symbol, preset.ltf, preset.ltf_bars, now=now)
    try:
        d1_df = fetch_ohlcv(exchange, symbol, "1d", cfg.d1_zones.bars, now=now)
    except Exception as e:  # missing D1 passes by design (no data, no block)
        logging.getLogger(__name__).warning("D1 fetch failed for %s: %s", symbol, e)
        d1_df = None
    try:
        geo = cfg.setup_geometry
        bars = (geo.fib_impulse_bars + geo.leg_lookback_bars + 2) * max(1, _bar_ms(ltf_df) // 900_000)
        m15_df = fetch_ohlcv(exchange, symbol, "15m", bars, now=now)
    except Exception as e:  # only the PoC label is lost
        logging.getLogger(__name__).warning("M15 fetch failed for %s: %s", symbol, e)
        m15_df = None

    funding_rate = exchange.fetch_funding_rate(symbol)["fundingRate"]
    order_book = exchange.fetch_order_book(symbol, limit=5)
    best_bid, best_ask = float(order_book["bids"][0][0]), float(order_book["asks"][0][0])
    # Live: enter at the price of the moment, so a strong confirmation candle does not end in
    # price_drift_exceeded (ENA 2026-12-23). A replay (`now`) has no order book of that time.
    live_price = (best_bid + best_ask) / 2 if now is None else None

    htf = _summarize_timeframe(
        htf_df, cfg, level_reference=float(ltf_df["close"].iloc[-1]) if live_price is None else live_price,
        level_lookback=cfg.setup_geometry.htf_level_swing_lookback,
    )
    ltf = _summarize_timeframe(ltf_df, cfg)
    geometry = _snapshot_geometry(htf, ltf, htf_df, ltf_df, cfg, preset, live_price)
    review = review_facts(htf, ltf, htf_df, ltf_df, geometry, cfg, preset, funding_rate, oi_change(exchange, symbol),
                          d1=d1_df, d1_zone_check=resolved.d1_zone_check, m15=m15_df)
    return {
        "symbol": symbol,
        "timeframes": {"htf": htf, "ltf": ltf},
        "setup_geometry": geometry,
        "review": review,
        "scorecard": scorecard.trend_pullback(review, geometry),
        "funding_rate": funding_rate,
        "orderbook": {
            "best_bid": best_bid,
            "best_ask": best_ask,
        },
    }


if __name__ == "__main__":
    from toolkit.binance_client import make_exchange

    if len(sys.argv) < 3 or sys.argv[1] != "snapshot":
        print("usage: python -m toolkit.market snapshot <symbol>", file=sys.stderr)
        sys.exit(1)

    app_cfg = load_config()
    snapshot = build_snapshot(make_exchange(), sys.argv[2], app_cfg)
    print(json.dumps(snapshot, indent=2))
