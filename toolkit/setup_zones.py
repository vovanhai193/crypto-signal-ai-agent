"""trend-pullback: where the pullback may end and whether the last closed LTF
candle confirms it. Facts only, no trade decision (SKILL.md decides).

Three kinds of setup zone (LONG wording; SHORT is the mirror image):
- `order_block`: a valid H1/H4 order or breaker block (toolkit/order_blocks.py);
- `ema50`: the LTF EMA50 (`screener.ema_slow`);
- `prior_high`: the high of an earlier swing inside the impulse, broken by a
  clean close on the way up — old resistance retested as support.
A zone counts for the setup only when the confirmation candle, or one of the
few candles before it (`zone_reaction_bars`), wicked into it: the reaction
must happen AT the zone, not anywhere after the pullback once passed by it.

The confirmation candle needs all three: a pattern (engulfing or pinbar),
volume above the recent median, and a close beyond the LTF EMA50.

`pullback_fib`: how deep the pullback went on its impulse (0 = at the trend
extreme, 1 = back at the impulse start). Shared with the Trade Reviewer.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from toolkit.indicators import swing_highs

ZONE_ORDER = ("order_block", "prior_high", "ema50")  # zone_type lists them in this order


def _long_space(df: pd.DataFrame, direction: str):
    """(open, high, low, close) arrays oriented so LONG logic serves both
    sides: SHORT prices are negated (its highs become lows)."""
    o, h, l, c = (df[x].to_numpy(dtype=float) for x in ("open", "high", "low", "close"))
    return (o, h, l, c) if direction == "LONG" else (-o, -l, -h, -c)


def pullback_fib(ltf_df: pd.DataFrame, direction: str, leg: dict | None, impulse_bars: int,
                 entry: float) -> dict | None:
    """Fibonacci depth of the pullback: the impulse runs from the lowest low
    (LONG) / highest high (SHORT) of the `impulse_bars` bars before the trend
    extreme to that extreme. `pullback_depth` = where the pullback's own
    extreme sits, `entry_fib` = where entry sits; `levels` = prices of the
    usual ratios. None when there is no pullback or the impulse is flat.
    The pullback's extreme is taken over the candles AFTER the trend extreme:
    the extreme candle's own wick belongs to the impulse (a long impulse
    candle would otherwise read as a deep pullback)."""
    if leg is None:
        return None
    long = direction == "LONG"
    peak = len(ltf_df) - 1 - leg["bars_since_trend_extreme"]
    after = ltf_df.iloc[peak + 1:]
    if after.empty:
        return None
    pullback_extreme = float(after["low"].min() if long else after["high"].max())
    window = ltf_df.iloc[max(0, peak - impulse_bars):peak + 1]
    start = float(window["low"].min() if long else window["high"].max())
    extreme = float(leg["trend_extreme"])
    size = extreme - start if long else start - extreme
    if size <= 0:
        return None

    def frac(price: float) -> float:
        return round((extreme - price) / size if long else (price - extreme) / size, 3)

    def price_at(f: float) -> float:
        return extreme - f * size if long else extreme + f * size

    return {
        "impulse_start": start,
        "trend_extreme": extreme,
        "pullback_extreme": pullback_extreme,
        "pullback_depth": frac(pullback_extreme),
        "entry_fib": frac(float(entry)),
        "levels": {str(f): price_at(f) for f in (0.382, 0.5, 0.618, 0.786)},
    }


def _volume_poc(low: np.ndarray, high: np.ndarray, volume: np.ndarray, step: float) -> float:
    """Middle of the price bin (`step` wide) that traded the most, each
    candle's volume spread evenly over the bins its range covers."""
    base = low.min()
    first, last = ((low - base) / step).astype(int), ((high - base) / step).astype(int)
    share = volume / (last - first + 1)
    edges = np.zeros(last.max() + 2)
    np.add.at(edges, first, share)
    np.add.at(edges, last + 1, -share)
    return float(base + (int(np.cumsum(edges)[:-1].argmax()) + 0.5) * step)


_MIN_POC_CANDLES = 8


def impulse_poc(ltf_df: pd.DataFrame, m15_df: pd.DataFrame | None, direction: str, leg: dict | None, atr: float,
                entry: float, params) -> dict | None:
    """The volume point of control of the impulse that made the trend extreme
    (the impulse of `pullback_fib`, from M15 candles). `at_poc`: one of the
    last `zone_reaction_bars` pullback candles wicked to within `poc_tol_atr` ATR of
    it (or through it) and `entry` is past it by at most `max_entry_to_zone_atr`
    ATR. A fact for the label and forward stats only (docs/research/trend-poc.md).
    None without a pullback or M15 candles covering the whole impulse."""
    if leg is None or m15_df is None or m15_df.empty or not atr > 0 or len(ltf_df) < 2:
        return None
    _, h, l, _ = _long_space(ltf_df, direction)
    sign, times = 1 if direction == "LONG" else -1, ltf_df["timestamp"]
    peak = len(ltf_df) - 1 - leg["bars_since_trend_extreme"]
    begin = max(0, peak - params.fib_impulse_bars)
    start = times.iloc[begin + int(l[begin:peak + 1].argmin())]
    end = times.iloc[peak] + (times.iloc[-1] - times.iloc[-2])
    ts = m15_df["timestamp"]
    if ts.iloc[0] > start or ts.iloc[-1] + pd.Timedelta(minutes=15) < end:
        return None
    part = m15_df[(ts >= start) & (ts < end)]
    if len(part) < _MIN_POC_CANDLES:
        return None
    level = _volume_poc(part["low"].to_numpy(float), part["high"].to_numpy(float), part["volume"].to_numpy(float),
                        params.poc_bin_atr * atr)
    past = sign * (entry - level) / atr
    # The extreme candle belongs to the impulse: only the pullback can react.
    touched = l[max(peak + 1, len(l) - params.zone_reaction_bars):].min() - sign * level <= params.poc_tol_atr * atr
    return {"level": level, "impulse_ts": int(start.timestamp()), "entry_to_poc_atr": round(past, 3),
            "at_poc": bool(touched and 0 < past <= params.max_entry_to_zone_atr)}


def ema_touch(ltf_df: pd.DataFrame, ema_series: pd.Series, atr: float, direction: str,
              bars_since_extreme: int, params) -> dict | None:
    """The LTF EMA50 as the zone: a wick of one of the last `zone_reaction_bars`
    candles (after the trend extreme) came within `ema_touch_tol_atr` ATR of
    that candle's own EMA, and the trend extreme was at least
    `order_block_leave_atr` ATR beyond it (price left the EMA first)."""
    if bars_since_extreme < 1 or not atr > 0:
        return None
    o, h, l, c = _long_space(ltf_df, direction)
    e = ema_series.to_numpy(dtype=float) * (1 if direction == "LONG" else -1)
    n = len(ltf_df)
    peak = n - 1 - bars_since_extreme
    first = max(peak + 1, n - params.zone_reaction_bars)
    for k in range(n - 1, first - 1, -1):
        if l[k] <= e[k] + params.ema_touch_tol_atr * atr and h[peak] - e[k] >= params.order_block_leave_atr * atr:
            return {"level": float(ema_series.iloc[k]), "bars_ago": n - 1 - k}
    return None


def prior_high_retest(ltf_df: pd.DataFrame, atr_values: np.ndarray, direction: str, bars_since_extreme: int,
                      params) -> dict | None:
    """An earlier swing high (LONG; low for SHORT) inside the impulse, broken
    on the way to the trend extreme by a close at least `prior_high_break_atr`
    ATR beyond it, left by at least `order_block_leave_atr` ATR, and retested:
    a wick of one of the last `zone_reaction_bars` candles within
    `prior_high_tol_atr` ATR of it, with no close since the extreme more than
    that far through it. The nearest such level to the extreme wins."""
    if bars_since_extreme < 1:
        return None
    o, h, l, c = _long_space(ltf_df, direction)
    n = len(ltf_df)
    peak = n - 1 - bars_since_extreme
    a_now = float(atr_values[-1])
    if not a_now > 0:
        return None
    lo = max(0, peak - params.fib_impulse_bars)
    start = lo + int(np.argmin(l[lo:peak + 1]))            # the impulse start
    f = params.prior_high_fractal
    swings = swing_highs(pd.Series(h[:peak + 1]), f).to_numpy()  # confirmed by `f` bars before the extreme
    tol = params.prior_high_tol_atr * a_now
    best = None
    for i in range(start + 1, peak):
        if not swings[i]:
            continue
        level = h[i]
        broke = any(c[j] >= level + params.prior_high_break_atr * atr_values[j] for j in range(i + 1, peak + 1))
        if not broke or h[peak] - level < params.order_block_leave_atr * a_now:
            continue
        if (c[peak + 1:] < level - tol).any():                # closed through it: the level failed
            continue
        first = max(peak + 1, n - params.zone_reaction_bars)
        bars = [k for k in range(first, n) if l[k] <= level + tol]
        if bars and (best is None or level > best[0]):
            best = (level, i, n - 1 - bars[-1])
    if best is None:
        return None
    level, i, ago = best
    sign = 1 if direction == "LONG" else -1
    return {"level": float(level * sign), "swing_ts": int(ltf_df["timestamp"].iloc[i].timestamp()), "bars_ago": ago}


def block_at_reaction(block: dict | None, ltf_df: pd.DataFrame, direction: str, bars_since_extreme: int,
                      zone_reaction_bars: int) -> int | None:
    """Bars ago that one of the last `zone_reaction_bars` candles (after the
    trend extreme) wicked into the touched block; None if none did."""
    if block is None or bars_since_extreme < 1:
        return None
    o, h, l, c = _long_space(ltf_df, direction)
    near = block["high"] if direction == "LONG" else -block["low"]
    n = len(ltf_df)
    first = max(n - bars_since_extreme, n - zone_reaction_bars)
    for k in range(n - 1, first - 1, -1):
        if l[k] <= near:
            return n - 1 - k
    return None


def confirmation_candle(ltf_df: pd.DataFrame, direction: str, atr: float, ema_slow_last: float, params) -> dict:
    """The last closed LTF candle as confirmation, three facts (all needed):
    - `pattern`: "engulfing" — a candle with the trade whose body covers the
      bodies of the run of candles against the trade right before it (up to
      `engulf_max_bars`, nearest first), the run together a real move (from
      its highest open to its last close > `small_body_atr` ATR): a small red
      just before is looked past to the red before it (`engulfed_bars` = how
      many were covered, 0 when not engulfing); or "morning_star" (LONG) /
      "evening_star" (SHORT) — three candles: a real one against the trade
      (body > `small_body_atr` ATR), a small one (body ≤ that, any colour)
      sitting in the lower half of the first body, then this candle with the
      trade, a real body too, closing past the first body's midpoint;
      or "engulfing_after_pause" — engulfing with up to `engulf_max_pause`
      small candles (`pause_candles`) in between; only when none of the others;
      or "pinbar" — a wick against the
      pullback at least `pin_wick_body` × the body and `pin_wick_range` of the
      range, closing in the third of the range toward the trade; else None;
    - `volume_ratio` ≥ `reaction_volume` × the median of the
      `reaction_volume_bars` candles before;
    - `close_beyond_ema_slow`: the close is beyond the LTF EMA50."""
    o, h, l, c = _long_space(ltf_df, direction)
    sign = 1 if direction == "LONG" else -1
    body = c[-1] - o[-1]
    engulfed_bars = 0
    if body > 0 and len(ltf_df) > 1 and o[-1] <= c[-2]:
        top = -np.inf
        for k in range(1, min(params.engulf_max_bars, len(ltf_df) - 1) + 1):
            if o[-1 - k] <= c[-1 - k]:          # not against the trade: the run ends
                break
            top = max(top, o[-1 - k])
            if c[-1] < top:                     # this candle's body is not covered
                break
            if top - c[-2] > params.small_body_atr * atr:
                engulfed_bars = k
                break
    engulfing = engulfed_bars > 0
    small = params.small_body_atr * atr
    mid = (o[-3] + c[-3]) / 2 if len(ltf_df) > 2 else np.inf
    star = bool(len(ltf_df) > 2 and body > small and o[-3] - c[-3] > small and abs(c[-2] - o[-2]) <= small
                and max(o[-2], c[-2]) <= mid and c[-1] > mid)
    rng = h[-1] - l[-1]
    wick = min(o[-1], c[-1]) - l[-1]
    pinbar = bool(rng > 0 and wick >= params.pin_wick_body * abs(body) and wick >= params.pin_wick_range * rng
                  and c[-1] >= l[-1] + rng * 2 / 3)
    star_name = "morning_star" if direction == "LONG" else "evening_star"
    pattern = "engulfing" if engulfing else star_name if star else "pinbar" if pinbar else None
    pause = 0 if pattern else pause_candles(o, c, small, 0.1 * atr, params)
    if pause:
        pattern = "engulfing_after_pause"

    vol = ltf_df["volume"].to_numpy(float)
    window = vol[-1 - params.reaction_volume_bars:-1]
    med = float(np.median(window)) if len(window) else float("nan")
    ratio = vol[-1] / med if med > 0 else float("nan")
    volume_ok = bool(ratio >= params.reaction_volume)
    beyond = bool(c[-1] > ema_slow_last * sign)
    return {
        "pattern": pattern,
        "engulfed_bars": engulfed_bars,
        "pause_bars": pause,
        "volume_ratio": None if ratio != ratio else round(float(ratio), 3),
        "volume_ok": volume_ok,
        "close_beyond_ema_slow": beyond,
        "ok": bool(pattern is not None and volume_ok and beyond),
    }


def pause_candles(o: np.ndarray, c: np.ndarray, small: float, gap: float, params) -> int:
    """LONG wording, prices from `_long_space`. How many small candles (body ≤
    `small`, any colour) stand between a run of red candles and the last one,
    a real green body covering both; 0 = no such pattern. The run is judged as
    for "engulfing": up to `engulf_max_bars`, together a real move. The last
    candle opens no more than `gap` above what it answers.
    PUMP 2026-12-27 01:00 VN; docs/research/pause-engulf.md."""
    if c[-1] - o[-1] <= small:
        return 0
    for n in range(1, params.engulf_max_pause + 1):
        if len(c) < n + 2 or abs(c[-1 - n] - o[-1 - n]) > small:
            return 0
        last = -2 - n                           # the red candle nearest to the pause
        if c[last] >= o[last]:
            continue
        pause_top = max(max(o[i], c[i]) for i in range(-1 - n, -1))
        top = -np.inf
        for i in range(last, max(last - params.engulf_max_bars, -len(c) - 1), -1):
            if o[i] <= c[i]:
                break
            top = max(top, o[i])
            if c[-1] < top:
                break
            if top - c[last] > small and c[-1] >= pause_top and o[-1] <= max(c[-2], c[last]) + gap:
                return n
    return 0


def pullback_break(ltf_df: pd.DataFrame, direction: str, bars_since_extreme: int) -> dict | None:
    """LONG: the newest high inside the pullback (higher than the candle on
    either side, both closed before the last candle) and whether the last
    candle closed above its body. `level` = its wick, `body` = its body's top,
    `beyond_wick` = closed above the wick too, `first` = the candle before had
    not closed above the body yet. None when the pullback has no such high."""
    o, h, l, c = _long_space(ltf_df, direction)
    n, sign = len(ltf_df), 1 if direction == "LONG" else -1
    peak = n - 1 - bars_since_extreme
    for i in range(n - 3, peak, -1):
        if h[i] >= h[i - 1] and h[i] > h[i + 1]:
            body = max(o[i], c[i])
            return {"level": float(h[i] * sign), "body": float(body * sign), "broken": bool(c[-1] > body),
                    "beyond_wick": bool(c[-1] > h[i]), "first": bool(c[-1] > body and c[-2] <= body)}
    return None


WAIT_SHARE = (0.38, 0.5)  # of the confirmation candle, measured back from its far end


def wait_zone(ltf_df: pd.DataFrame, direction: str, price: float) -> list[float] | None:
    """[low, high] where 38-50% of the last candle has been given back; None
    when `price` is already there or beyond."""
    high, low = float(ltf_df["high"].iloc[-1]), float(ltf_df["low"].iloc[-1])
    long, size = direction == "LONG", high - low
    near, far = ((high - s * size if long else low + s * size) for s in WAIT_SHARE)
    if (price <= near) if long else (price >= near):
        return None
    return sorted((near, far))


def setup_zone_facts(ltf_df: pd.DataFrame, direction: str, leg: dict | None, block: dict | None,
                     ema_slow: pd.Series, atr_values: np.ndarray, params,
                     reacted_block: dict | None = None, entry: float | None = None) -> dict | None:
    """The zones the pullback reached and which of them the confirmation
    candle reacted at. `zone_type` joins the reacted types ("order_block",
    "prior_high", "ema50") with "+"; `confluence` counts them plus one when a
    reacted zone lies in the Fibonacci band (`fib_zone`, 0.5-0.618);
    `entry_to_zone_atr` = entry to the nearest reacted zone (0 inside it).
    `entry`: the live price; None = the last close."""
    if leg is None:
        return None
    bars = leg["bars_since_trend_extreme"]
    atr = float(atr_values[-1])
    entry = float(ltf_df["close"].iloc[-1]) if entry is None else entry
    sign = 1 if direction == "LONG" else -1
    fib = pullback_fib(ltf_df, direction, leg, params.fib_impulse_bars, entry)

    zones = []
    # `reacted_block`: a valid block wicked into by the last zone_reaction_bars
    # candles (touched_order_block with reaction_bars) — may differ from
    # `block`, the first block touched anywhere in the pullback.
    if reacted_block is not None:
        block = reacted_block
    ob_ago = block_at_reaction(block, ltf_df, direction, bars, params.zone_reaction_bars)
    if block is not None:
        zones.append({"type": "order_block", "low": block["low"], "high": block["high"],
                      "timeframe": block["timeframe"], "kind": block["kind"], "at_reaction": ob_ago is not None})
    prior = prior_high_retest(ltf_df, atr_values, direction, bars, params)
    if prior is not None:
        zones.append({"type": "prior_high", "low": prior["level"], "high": prior["level"], "at_reaction": True,
                      "swing_ts": prior["swing_ts"]})
    touch = ema_touch(ltf_df, ema_slow, atr, direction, bars, params)
    if touch is not None:
        zones.append({"type": "ema50", "low": touch["level"], "high": touch["level"], "at_reaction": True})

    reacted = [z for z in zones if z["at_reaction"]]
    types = [t for t in ZONE_ORDER if any(z["type"] == t for z in reacted)]

    def distance(z: dict) -> float:
        near = z["high"] if direction == "LONG" else z["low"]
        far = z["low"] if direction == "LONG" else z["high"]
        if (entry - near) * sign > 0:
            return (entry - near) * sign
        return 0.0 if (entry - far) * sign >= 0 else (far - entry) * sign

    in_band = False
    if fib is not None:
        lo_f, hi_f = params.fib_zone
        size = abs(fib["trend_extreme"] - fib["impulse_start"])

        def frac(p: float) -> float:
            return (fib["trend_extreme"] - p) * sign / size

        in_band = any(min(frac(z["low"]), frac(z["high"])) <= hi_f and max(frac(z["low"]), frac(z["high"])) >= lo_f
                      for z in reacted)
    nearest = min((distance(z) for z in reacted), default=None)
    return {
        "zones": zones,
        "zone_type": "+".join(types) or None,
        "confluence": len(types) + int(in_band),
        "fib_band": in_band,
        "entry_to_zone_atr": None if nearest is None or not atr > 0 else round(nearest / atr, 3),
        "pullback_fib": fib,
    }
