"""Market snapshot — a fact-only JSON bundle for one symbol.

Candles, indicator values, nearest swing high/low, funding rate, and
top-of-book, assembled for the agent to reason over. Returns facts only;
no trade decision is made here.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

from shared.config import AppConfig, ResolvedMethod, load_config
from toolkit.indicators import atr, ema, rsi, swing_highs, swing_lows
from toolkit.order_blocks import touched_order_block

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


def setup_geometry(
    direction: str, entry: float, atr: float, leg: dict | None, htf_levels: list[float], buffer_atr: float,
) -> dict:
    """Facts only — SL by the configured formula and the RR each HTF level
    would give. Whether those numbers make a setup is SKILL.md's call."""
    long = direction == "LONG"
    stop_loss = None
    if leg is not None:
        candidate = leg["pullback_extreme"] - buffer_atr * atr if long else leg["pullback_extreme"] + buffer_atr * atr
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


def _snapshot_geometry(htf: dict, ltf: dict, htf_df, ltf_df, cfg: AppConfig) -> dict | None:
    """Geometry for the direction the HTF EMA order points to (null when it
    points nowhere — no trend, nothing to compute)."""
    if htf["last_close"] > htf["ema_fast"] > htf["ema_slow"]:
        direction = "LONG"
    elif htf["last_close"] < htf["ema_fast"] < htf["ema_slow"]:
        direction = "SHORT"
    else:
        return None
    params = cfg.setup_geometry
    leg = pullback_leg(ltf_df, direction, params.leg_lookback_bars)
    levels = htf["resistance_levels"] if direction == "LONG" else htf["support_levels"]
    geometry = setup_geometry(direction, ltf["last_close"], ltf["atr"], leg, levels, params.sl_buffer_atr)
    geometry["tp_plan"] = take_profit_plan(
        geometry["targets"], cfg.risk.min_rr, cfg.risk.min_rr_tp2, cfg.risk.max_rr,
        trend_extreme=geometry["trend_extreme_target"],
    )
    geometry["pullback_reaction"] = pullback_reaction(
        ltf_df, direction, ltf["atr"], leg["bars_since_trend_extreme"],
        params.small_body_atr, params.long_wick_ratio,
    ) if leg is not None else None
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    geometry["order_block_touch"] = touched_order_block(
        {preset.htf: htf_df, preset.ltf: ltf_df}, ltf_df, direction, leg["bars_since_trend_extreme"],
        params.order_block_break_bars,
        {preset.htf: params.order_block_max_age_htf, preset.ltf: params.order_block_max_age_ltf},
    ) if leg is not None else None
    close = ltf_df["close"]
    geometry.update(pullback_zone_touch(
        ltf_df, ema(close, cfg.screener.ema_fast), ema(close, cfg.screener.ema_slow),
        atr(ltf_df, cfg.risk.atr_period), direction, params.leg_lookback_bars,
    ))
    geometry["params"] = {
        "leg_lookback_bars": params.leg_lookback_bars,
        "sl_buffer_atr": params.sl_buffer_atr,
        "min_pullback_bars": params.min_pullback_bars,
    }
    return geometry


METHOD = "trend-pullback"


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

    preset = (method or cfg.resolve_method(METHOD)).preset
    htf_df = fetch_ohlcv(exchange, symbol, preset.htf, preset.htf_bars, now=now)
    ltf_df = fetch_ohlcv(exchange, symbol, preset.ltf, preset.ltf_bars, now=now)

    funding_rate = exchange.fetch_funding_rate(symbol)["fundingRate"]
    order_book = exchange.fetch_order_book(symbol, limit=5)

    htf = _summarize_timeframe(
        htf_df, cfg, level_reference=float(ltf_df["close"].iloc[-1]),
        level_lookback=cfg.setup_geometry.htf_level_swing_lookback,
    )
    ltf = _summarize_timeframe(ltf_df, cfg)
    return {
        "symbol": symbol,
        "timeframes": {"htf": htf, "ltf": ltf},
        "setup_geometry": _snapshot_geometry(htf, ltf, htf_df, ltf_df, cfg),
        "funding_rate": funding_rate,
        "orderbook": {
            "best_bid": float(order_book["bids"][0][0]),
            "best_ask": float(order_book["asks"][0][0]),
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
