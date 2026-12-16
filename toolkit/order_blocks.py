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
    break_bars: int, max_age: dict[str, int],
) -> dict | None:
    """The order block the current pullback reached: a wick of an LTF bar after
    the trend extreme entered it and no such bar closed beyond it. `frames` is
    searched in order (put the HTF first); within one, the newest block wins.
    `max_age`: bars of that timeframe since the block formed. A block on the LTF
    itself must have formed by the trend extreme, or it belongs to the pullback."""
    if bars_since_extreme < 1:
        return None
    _, high, _, close = _short_space(ltf_df.iloc[-bars_since_extreme:], direction)
    reach, highest_close = high.max(), close.max()
    for timeframe, df in frames.items():
        last = len(df) - 1
        newest_allowed = last - bars_since_extreme if df is ltf_df else last
        for block in reversed(find_order_blocks(df, direction, break_bars)):
            if not last - max_age[timeframe] <= block["formed_index"] <= newest_allowed:
                continue
            near, far = (-block["high"], -block["low"]) if direction == "LONG" else (block["low"], block["high"])
            if reach >= near and highest_close <= far:
                return {
                    "timeframe": timeframe, "low": block["low"], "high": block["high"],
                    "candle_ts": int(df["timestamp"].iloc[block["index"]].timestamp()),
                }
    return None
