"""Order blocks — facts only, no trade decision.

SHORT wording (LONG is the mirror image): when a candle closes below the lows
of the `break_bars` candles before it (a break of structure), the last green
candle of that window is the supply order block, zone = its full range. It
stays valid until a candle of its own timeframe closes above it.
"""

from __future__ import annotations

import pandas as pd


def _short_space(df, direction: str):
    """(open, high, low, close) arrays; LONG is negated so one rule serves both."""
    o, h, l, c = (df[name].to_numpy(dtype=float) for name in ("open", "high", "low", "close"))
    return (-o, -l, -h, -c) if direction == "LONG" else (o, h, l, c)


def find_order_blocks(df, direction: str, break_bars: int) -> list[dict]:
    """Blocks still valid at the last bar, oldest first. `index` is the block's
    candle, `formed_index` the bar whose close confirmed it."""
    o, h, l, c = _short_space(df, direction)
    formed: dict[int, int] = {}
    for j in range(break_bars + 1, len(df)):
        first_break = c[j] < l[j - break_bars:j].min() and c[j - 1] >= l[j - 1 - break_bars:j - 1].min()
        if not first_break:
            continue
        block = next((i for i in range(j, j - break_bars - 1, -1) if c[i] > o[i]), None)
        if block is not None:
            formed.setdefault(block, j)
    return [
        {"index": i, "formed_index": j, "low": float(df["low"].iloc[i]), "high": float(df["high"].iloc[i])}
        for i, j in formed.items()
        if not (c[j + 1:] > h[i]).any()
    ]


def touched_order_block(
    frames: dict[str, pd.DataFrame], ltf_df, direction: str, bars_since_extreme: int,
    break_bars: int, max_age: dict[str, int], include_breakers: bool = False,
) -> dict | None:
    """The order block the current pullback reached: a wick of an LTF bar after
    the trend extreme entered it and no such bar closed beyond it. `frames` is
    searched in order (put the HTF first); within one, the newest block wins.
    `max_age`: bars of that timeframe since the block formed. A block on the LTF
    itself must have formed by the trend extreme, or it belongs to the pullback.
    `include_breakers`: breaker blocks (find_breaker_blocks) count too, after
    order blocks of the same age. The result's `kind` says which; `index` is
    the block candle's position in its frame."""
    if bars_since_extreme < 1:
        return None
    _, high, _, close = _short_space(ltf_df.iloc[-bars_since_extreme:], direction)
    reach, highest_close = high.max(), close.max()
    for timeframe, df in frames.items():
        last = len(df) - 1
        newest_allowed = last - bars_since_extreme if df is ltf_df else last
        blocks = [dict(b, kind="order_block") for b in find_order_blocks(df, direction, break_bars)]
        if include_breakers:
            blocks = sorted(blocks + find_breaker_blocks(df, direction, break_bars), key=lambda b: b["formed_index"])
        for block in reversed(blocks):
            if not last - max_age[timeframe] <= block["formed_index"] <= newest_allowed:
                continue
            near, far = (-block["high"], -block["low"]) if direction == "LONG" else (block["low"], block["high"])
            if reach >= near and highest_close <= far:
                return {
                    "timeframe": timeframe, "low": block["low"], "high": block["high"],
                    "candle_ts": int(df["timestamp"].iloc[block["index"]].timestamp()),
                    "kind": block["kind"], "index": block["index"], "formed_index": block["formed_index"],
                }
    return None


# ------------------------------------------------- docs/strategies-review.md

def find_breaker_blocks(df, direction: str, break_bars: int) -> list[dict]:
    """Breaker blocks for a `direction` trade, oldest first: order blocks of the
    OPPOSITE side that price closed through (their own invalidation), now
    retested from the other side. LONG: a supply block (last green candle
    before a down-break) that a later candle closed above becomes support.
    Valid until a candle closes back through it (below its low for LONG).
    `formed_index` = the bar whose close broke through it."""
    other = "SHORT" if direction == "LONG" else "LONG"
    o, h, l, c = _short_space(df, other)
    out = []
    seen: set[int] = set()
    for j in range(break_bars + 1, len(df)):
        first_break = c[j] < l[j - break_bars:j].min() and c[j - 1] >= l[j - 1 - break_bars:j - 1].min()
        if not first_break:
            continue
        block = next((i for i in range(j, j - break_bars - 1, -1) if c[i] > o[i]), None)
        if block is None or block in seen:
            continue
        seen.add(block)
        broken = [k for k in range(j + 1, len(df)) if c[k] > h[block]]
        if not broken:
            continue
        b = broken[0]
        # In the trade's own orientation the block's far edge is its other side.
        if (c[b + 1:] < l[block]).any():
            continue
        out.append({"index": block, "formed_index": b, "low": float(df["low"].iloc[block]),
                    "high": float(df["high"].iloc[block]), "kind": "breaker"})
    return out


def score_order_block(
    block_df, block_index: int, block_atr: float, direction: str,
    ltf_df, trend_extreme_pos: int, ltf_atr: float, ltf_ema_fast: float, trend_extreme: float,
    cfg, formed_index: int | None = None,
) -> dict:
    """Quality of one block, 0..5.5 (docs/strategies-review.md, pseudo-code
    `score_order_block`). Facts only; SKILL.md sets the bar.

    - body: the block candle's body vs the ATR of its own timeframe;
    - volume: its volume vs the median of the 20 candles before it;
    - position: block's far edge to the trend extreme the pullback started
      from, in LTF ATR (too close = shallow, too far = away from the trend);
    - untested: no LTF wick entered the zone in the last `untested_bars`
      bars before the trend extreme, counting only bars after the block was
      confirmed (`formed_index`, the breaking bar in block_df): a block
      already visited is weaker;
    - EMA: block's far edge to the LTF EMA20, in LTF ATR.
    `trend_extreme_pos`: positional index (in ltf_df) of the trend extreme bar.
    `cfg`: SetupGeometryConfig."""
    o, h, l, c = _short_space(block_df, direction)
    long = direction == "LONG"
    sign = -1.0 if long else 1.0
    parts: dict[str, float] = {}

    body = (c[block_index] - o[block_index]) / block_atr if block_atr > 0 else 0.0
    full, half = cfg.ob_score_body_atr
    parts["body"] = 1.0 if body >= full else 0.5 if body >= half else 0.0

    vol = block_df["volume"].to_numpy(float)
    prior = vol[max(0, block_index - 20):block_index]
    med = float(pd.Series(prior).median()) if len(prior) else float("nan")
    vol_ratio = vol[block_index] / med if med and med > 0 else float("nan")
    full, half = cfg.ob_score_volume
    parts["volume"] = 1.0 if vol_ratio >= full else 0.5 if vol_ratio >= half else 0.0

    far = h[block_index]  # SHORT space: the block's far edge (LONG: its low)
    extreme = sign * trend_extreme
    from_extreme = (far - extreme) / ltf_atr if ltf_atr > 0 else float("nan")
    lo, hi, lo2, hi2 = cfg.ob_score_from_extreme_atr
    parts["position"] = 1.0 if lo <= from_extreme <= hi else 0.5 if lo2 <= from_extreme <= hi2 else 0.0

    _, lh, _, _ = _short_space(ltf_df, direction)
    near = l[block_index]
    start = max(0, trend_extreme_pos - cfg.ob_score_untested_bars)
    if formed_index is not None:
        confirmed = block_df["timestamp"].iloc[formed_index]
        start = max(start, int((ltf_df["timestamp"] > confirmed).to_numpy().argmax()))
    tested = bool((lh[start:trend_extreme_pos] >= near).any())
    parts["untested"] = 0.0 if tested else 1.5

    ema_dist = abs(far - sign * ltf_ema_fast) / ltf_atr if ltf_atr > 0 else float("nan")
    full, half = cfg.ob_score_ema_atr
    parts["ema"] = 1.0 if ema_dist <= full else 0.5 if ema_dist <= half else 0.0

    return {
        "score": round(sum(parts.values()), 2),
        "parts": parts,
        "body_atr": round(float(body), 3),
        "volume_ratio": None if vol_ratio != vol_ratio else round(float(vol_ratio), 3),
        "from_extreme_atr": None if from_extreme != from_extreme else round(float(from_extreme), 3),
        "tested_before": tested,
        "ema_atr": None if ema_dist != ema_dist else round(float(ema_dist), 3),
    }
