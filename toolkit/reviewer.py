"""Facts for the Trade Reviewer (scripts/trade_review.py).

The reviewer is a reasoning agent independent from the scanner SKILLs: it
does not re-check their criteria (no review.checks / scorecard / high_q). It
reads the market across timeframes and perspectives — structure, levels,
liquidity, derivatives positioning, market context, trade geometry, entry zone,
momentum, volume profile —
from the facts here (docs/superpowers/specs/2026-12-19-trade-reviewer-design.md).

Facts only (CLAUDE.md rule 3): nothing here decides; every function returns
measured values. Closed candles only (fetch_ohlcv default). Pure functions
take DataFrames; the `fetch_*` / `*_facts` functions take an `exchange` so
tests never touch the network.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from shared.config import BreakoutConfig
from toolkit.breakout import break_quality, strong_candle, structure_break
from toolkit.indicators import atr as atr_series
from toolkit.indicators import ema, rsi, swing_highs, swing_lows

ATR_PERIOD = 14
_BREAK_LOOKBACK = 150   # bars searched for the latest break of structure
_SWINGS_SHOWN = 4


def _r(x, nd: int = 4):
    if x is None:
        return None
    x = float(x)
    return None if not np.isfinite(x) else round(x, nd)


def _price(x):
    """Round a price to 6 significant digits (coins span 1e-5 .. 1e5)."""
    if x is None or not np.isfinite(x):
        return None
    return float(f"{float(x):.6g}")


def _swing_points(df: pd.DataFrame, swing: int) -> tuple[list[int], list[int]]:
    """Indices of confirmed swing highs / lows (fractal ±swing bars)."""
    hi = np.flatnonzero(swing_highs(df["high"], swing).to_numpy())
    lo = np.flatnonzero(swing_lows(df["low"], swing).to_numpy())
    return hi.tolist(), lo.tolist()


def _sequence(values: list[float], up: str, down: str) -> list[str]:
    return [up if b > a else down for a, b in zip(values, values[1:])]


def _last_break(df: pd.DataFrame, highs: list[int], lows: list[int], swing: int) -> dict | None:
    """Latest close beyond the latest confirmed swing (a swing at j is known
    from bar j + swing on). Up = close above a swing high, down = below a low."""
    close, high, low = df["close"].to_numpy(), df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    last = None
    hi_ptr = lo_ptr = 0
    cur_hi = cur_lo = None
    for i in range(max(1, n - _BREAK_LOOKBACK), n):
        while hi_ptr < len(highs) and highs[hi_ptr] + swing < i:
            cur_hi = high[highs[hi_ptr]]
            hi_ptr += 1
        while lo_ptr < len(lows) and lows[lo_ptr] + swing < i:
            cur_lo = low[lows[lo_ptr]]
            lo_ptr += 1
        if cur_hi is not None and close[i] > cur_hi >= close[i - 1]:
            last = {"direction": "up", "level": _price(cur_hi), "bars_ago": n - 1 - i}
        if cur_lo is not None and close[i] < cur_lo <= close[i - 1]:
            last = {"direction": "down", "level": _price(cur_lo), "bars_ago": n - 1 - i}
    return last


def _ema_fact(close: pd.Series, period: int, atr_now: float) -> dict | None:
    if len(close) < period:
        return None
    e = ema(close, period)
    slope_ref = e.iloc[-11] if len(e) > 10 else e.iloc[0]
    return {
        "value": _price(e.iloc[-1]),
        "dist_atr": _r((close.iloc[-1] - e.iloc[-1]) / atr_now, 2),
        "slope_pct_10": _r((e.iloc[-1] / slope_ref - 1) * 100, 3),
    }


def timeframe_view(df: pd.DataFrame, swing: int) -> dict:
    """One timeframe, as a trader would read it: trend (EMA 20/50/200 position
    and slope), momentum (RSI), volatility (ATR and its percentile), structure
    (last swings, HH/HL/LH/LL sequence, latest break), where price sits in its
    50-bar range, and relative volume."""
    close = df["close"]
    a = atr_series(df, ATR_PERIOD)
    atr_now = float(a.iloc[-1])
    hist = a.dropna().iloc[-200:]
    highs, lows = _swing_points(df, swing)
    n = len(df)
    hi_vals = [float(df["high"].iloc[i]) for i in highs[-_SWINGS_SHOWN:]]
    lo_vals = [float(df["low"].iloc[i]) for i in lows[-_SWINGS_SHOWN:]]
    window = df.iloc[-50:]
    rng_hi, rng_lo = float(window["high"].max()), float(window["low"].min())
    vol = df["volume"]
    base_vol = vol.iloc[-53:-3].mean() if n > 10 else float("nan")
    return {
        "last_closed": df["timestamp"].iloc[-1].isoformat(),
        "close": _price(close.iloc[-1]),
        "change_pct_10": _r((close.iloc[-1] / close.iloc[max(0, n - 11)] - 1) * 100, 2),
        "ema": {str(p): _ema_fact(close, p, atr_now) for p in (20, 50, 200)},
        "rsi14": _r(rsi(close, 14).iloc[-1], 1),
        "atr": _price(atr_now),
        "atr_pct": _r(atr_now / close.iloc[-1] * 100, 3),
        "atr_percentile": _r((hist <= atr_now).mean() * 100, 0) if len(hist) else None,
        "structure": {
            "swing_highs": [{"price": _price(df["high"].iloc[i]), "bars_ago": n - 1 - i}
                            for i in highs[-_SWINGS_SHOWN:]],
            "swing_lows": [{"price": _price(df["low"].iloc[i]), "bars_ago": n - 1 - i}
                           for i in lows[-_SWINGS_SHOWN:]],
            "highs_sequence": _sequence(hi_vals, "HH", "LH"),
            "lows_sequence": _sequence(lo_vals, "HL", "LL"),
            "last_break": _last_break(df, highs, lows, swing),
        },
        "range_50": {"high": _price(rng_hi), "low": _price(rng_lo)},
        "range_position_50": _r((close.iloc[-1] - rng_lo) / (rng_hi - rng_lo), 3) if rng_hi > rng_lo else None,
        "rel_volume_3": _r(vol.iloc[-3:].mean() / base_vol, 2) if base_vol and base_vol > 0 else None,
    }


def key_levels(frames: dict[str, pd.DataFrame], price: float, atr: float, swing: int,
               merge_atr: float, count: int = 5) -> dict:
    """Swing highs and lows of every frame, grouped into zones no wider than
    merge_atr × atr: its mean price, how many swings formed it
    and on which timeframes. Nearest `count` above and below `price`."""
    points: list[tuple[float, str]] = []
    for tf, df in frames.items():
        highs, lows = _swing_points(df, swing)
        points += [(float(df["high"].iloc[i]), tf) for i in highs]
        points += [(float(df["low"].iloc[i]), tf) for i in lows]
    points.sort()
    clusters: list[list[tuple[float, str]]] = []
    for p, tf in points:
        if clusters and p - clusters[-1][0][0] <= merge_atr * atr:  # zone width, not a chain
            clusters[-1].append((p, tf))
        else:
            clusters.append([(p, tf)])

    def fact(c):
        level = float(np.mean([p for p, _ in c]))
        return {
            "price": _price(level),
            "touches": len(c),
            "timeframes": sorted({tf for _, tf in c}, key=list(frames).index),
            "dist_pct": _r((level - price) / price * 100, 3),
            "dist_atr": _r((level - price) / atr, 2),
        }

    levels = [fact(c) for c in clusters]
    above = sorted((lv for lv in levels if lv["price"] > price), key=lambda lv: lv["price"])
    below = sorted((lv for lv in levels if lv["price"] <= price), key=lambda lv: -lv["price"])
    return {"above": above[:count], "below": below[:count]}


def period_levels(d1: pd.DataFrame) -> dict:
    """Previous day's and previous full week's high/low (UTC), from closed
    daily candles: the last closed day is "yesterday"."""
    last = d1.iloc[-1]
    today = last["timestamp"].normalize() + timedelta(days=1)
    week_start = today - timedelta(days=today.weekday())
    prev = d1[(d1["timestamp"] >= week_start - timedelta(days=7)) & (d1["timestamp"] < week_start)]
    return {
        "prev_day_high": _price(last["high"]),
        "prev_day_low": _price(last["low"]),
        "prev_week_high": _price(prev["high"].max()) if len(prev) else None,
        "prev_week_low": _price(prev["low"].min()) if len(prev) else None,
    }


def trade_geometry(trade: dict, atrs: dict[str, float], levels: dict, live_price: float | None,
                   near_sl_atr: float = 0.5) -> dict:
    """The proposed trade measured against the market: stop and targets in
    ATR of each timeframe, zones between entry and stop or just beyond it
    (within near_sl_atr × the lowest-timeframe ATR), live price in R."""
    sign = 1 if trade["direction"] == "LONG" else -1
    entry, sl = float(trade["entry"]), float(trade["stop_loss"])
    tps = [float(t) for t in trade["take_profits"]]
    risk = abs(entry - sl)

    def r_of(px: float) -> float:
        return _r((px - entry) * sign / risk, 2)

    all_levels = list(levels.get("above", [])) + list(levels.get("below", []))
    fine_atr = atrs[list(atrs)[-1]] if atrs else 0.0
    near_sl = []
    for lv in all_levels:
        beyond = (sl - lv["price"]) * sign  # > 0: past the stop
        if 0 < (entry - lv["price"]) * sign <= risk:
            near_sl.append(dict(lv, r=r_of(lv["price"]), side="between_entry_sl"))
        elif 0 < beyond <= near_sl_atr * fine_atr:
            near_sl.append(dict(lv, r=r_of(lv["price"]), side="beyond_sl"))
    return {
        "direction": trade["direction"],
        "risk": _price(risk),
        "risk_pct": _r(risk / entry * 100, 3),
        "sl_atr": {tf: _r(risk / a, 2) for tf, a in atrs.items() if a},
        "targets": [{"price": _price(tp), "r": r_of(tp),
                     "dist_atr": {tf: _r(abs(tp - entry) / a, 2) for tf, a in atrs.items() if a}}
                    for tp in tps],
        "levels_near_sl": near_sl,
        "live": None if live_price is None else {"price": _price(live_price), "r_from_entry": r_of(live_price)},
    }


def equal_levels(df: pd.DataFrame, swing: int, tol_atr: float) -> list[dict]:
    """Equal highs / equal lows — two or more swings within tol_atr × ATR —
    that price has not traded through since the last of them: resting stop
    liquidity. `price` is the outermost swing of the group."""
    a = float(atr_series(df, ATR_PERIOD).iloc[-1])
    highs, lows = _swing_points(df, swing)
    n = len(df)
    out = []
    for side, idx, col in (("high", highs, "high"), ("low", lows, "low")):
        pts = sorted(((float(df[col].iloc[i]), i) for i in idx))
        groups: list[list[tuple[float, int]]] = []
        for p, i in pts:
            if groups and p - groups[-1][0][0] <= tol_atr * a:
                groups[-1].append((p, i))
            else:
                groups.append([(p, i)])
        for g in groups:
            if len(g) < 2:
                continue
            level = max(p for p, _ in g) if side == "high" else min(p for p, _ in g)
            last_i = max(i for _, i in g)
            after = df[col].iloc[last_i + 1:]
            swept = bool((after > level).any()) if side == "high" else bool((after < level).any())
            if swept:
                continue
            out.append({"side": side, "price": _price(level), "count": len(g),
                        "first_bars_ago": n - 1 - min(i for _, i in g), "last_bars_ago": n - 1 - last_i})
    return out


def orderbook_walls(order_book: dict, band_pct: float, top: int = 3) -> dict:
    """Largest resting orders within ±band_pct% of mid, per side, and the
    total quote value inside the band."""
    bids, asks = order_book.get("bids") or [], order_book.get("asks") or []
    if not bids or not asks:
        return {"bids": [], "asks": [], "bid_usd": None, "ask_usd": None, "imbalance": None}
    mid = (bids[0][0] + asks[0][0]) / 2
    band = band_pct / 100

    def side(levels):
        inside = [(px, px * q) for px, q, *_ in levels if abs(px - mid) / mid <= band]
        walls = sorted(inside, key=lambda x: -x[1])[:top]
        return ([{"price": _price(px), "usd": round(usd), "dist_pct": _r((px - mid) / mid * 100, 3)}
                 for px, usd in walls], sum(usd for _, usd in inside))

    bid_walls, bid_usd = side(bids)
    ask_walls, ask_usd = side(asks)
    return {"band_pct": band_pct, "bids": bid_walls, "asks": ask_walls, "bid_usd": round(bid_usd, 2),
            "ask_usd": round(ask_usd, 2), "imbalance": _r(bid_usd / ask_usd, 3) if ask_usd else None}


def _oriented(df: pd.DataFrame, direction: str):
    """(high, low, close) arrays in the trade's orientation: for SHORT prices
    are negated, so "up" always means "with the trade"."""
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    return (h, l, c) if direction == "LONG" else (-l, -h, -c)


def _visits(df: pd.DataFrame, direction: str, zone_near: float, start: int) -> int:
    """Separate times price wicked into a zone from bar `start` on (a visit
    ends when a bar stays clear of it). `zone_near`: the zone's near edge in
    trade orientation (LONG: its high, negated space for SHORT)."""
    _, low, _ = _oriented(df, direction)
    inside = low[start:] <= zone_near
    return int(inside[0]) + int(((~inside[:-1]) & inside[1:]).sum()) if len(inside) else 0


def pullback_fib(h1: pd.DataFrame, trade: dict, leg_bars: int, impulse_bars: int) -> dict | None:
    """Fibonacci depth of the pullback the trade enters on (H1), the scanner's
    own definition (toolkit/setup_zones.py::pullback_fib): trend extreme of the
    last `leg_bars` bars, impulse from the opposite extreme of the
    `impulse_bars` bars before it."""
    from toolkit.market import pullback_leg
    from toolkit.setup_zones import pullback_fib as fib

    leg = pullback_leg(h1, trade["direction"], leg_bars)
    return fib(h1, trade["direction"], leg, impulse_bars, float(trade["entry"]))


def entry_zones(frames: dict[str, pd.DataFrame], trade: dict, break_bars: int, max_dist_atr: float,
                levels: dict | None = None, count: int = 4, rules=None) -> list[dict]:
    """Order and breaker blocks (toolkit/order_blocks.py) of each frame that
    would back the trade: demand for LONG, supply for SHORT, not beyond the
    stop, their nearest edge within max_dist_atr × the frame's ATR of entry.
    Per zone: `entry_pos` = where entry sits across it (0 = at the far edge,
    the deepest fill; 1 = at the near edge; > 1 = entry is outside it, before
    it; < 0 = past it), `dist_atr` from entry to the zone (0 inside), `visits`
    = times price wicked into it since it formed (this pullback included),
    the block candle's body (ATR) and volume (× median of the 20 bars before),
    and key levels (`levels`, get_key_levels) inside it ± 0.25 ATR."""
    from toolkit.order_blocks import BlockRules, find_breaker_blocks, find_order_blocks

    rules = rules or BlockRules()

    direction = trade["direction"]
    sign = 1 if direction == "LONG" else -1
    entry, sl = float(trade["entry"]), float(trade["stop_loss"])
    all_levels = list((levels or {}).get("above", [])) + list((levels or {}).get("below", []))
    out = []
    for tf, df in frames.items():
        a = float(atr_series(df, ATR_PERIOD).iloc[-1])
        if not a > 0:
            continue
        blocks = ([dict(b, kind="order_block") for b in find_order_blocks(df, direction, break_bars, rules)]
                  + find_breaker_blocks(df, direction, break_bars, rules))
        vol = df["volume"].to_numpy(float)
        o, c = df["open"].to_numpy(float), df["close"].to_numpy(float)
        for blk in blocks:
            lo, hi = blk["low"], blk["high"]
            near, far = (hi, lo) if direction == "LONG" else (lo, hi)
            if (far - sl) * sign < 0 and (near - sl) * sign <= 0:
                continue  # wholly beyond the stop
            gap = max(0.0, (entry - near) * sign, (far - entry) * sign)
            if gap > max_dist_atr * a:
                continue
            i = blk["index"]
            prior = vol[max(0, i - 20):i]
            med = float(np.median(prior)) if len(prior) else float("nan")
            width = abs(near - far)
            pos = (entry - far) * sign / width if width > 0 else None
            near_oriented = near * sign
            inside = [{"price": lv["price"], "touches": lv["touches"], "timeframes": lv["timeframes"]}
                      for lv in all_levels if lo - 0.25 * a <= lv["price"] <= hi + 0.25 * a]
            out.append({
                "timeframe": tf, "kind": blk["kind"], "low": _price(lo), "high": _price(hi),
                "dist_atr": _r(gap / a, 2), "entry_pos": _r(pos, 2),
                "age_bars": len(df) - 1 - blk["formed_index"],
                "visits": _visits(df, direction, near_oriented, blk["formed_index"] + 1),
                "body_atr": _r(abs(c[i] - o[i]) / a, 2),
                "volume_ratio": _r(vol[i] / med, 2) if med and med > 0 else None,
                "levels_inside": inside,
            })
    out.sort(key=lambda z: (z["dist_atr"], z["timeframe"] != list(frames)[0]))
    return out[:count]


def _recent_structure_break(h1: pd.DataFrame, direction: str, p: BreakoutConfig) -> dict | None:
    """The latest of the last 3 closes that broke the H1 structure level the way
    breakout-volume requires (size, volume and candle body: a plain bounce past
    the last swing is not a breakout entry; the H4 trend is not checked)."""
    o, hi, lo, c, v = (h1[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    a = atr_series(h1, ATR_PERIOD).to_numpy()
    for k in range(1, 4):
        i = len(h1) - k
        if i < max(p.sideway_bars + 1, p.volume_mean_bars, p.squeeze_bars + p.squeeze_ref_bars):
            break
        found = structure_break(hi, lo, c, i, a[i], p)
        if (found and found["direction"] == direction and found["break_atr"] >= p.min_break_atr
                and v[i] >= p.min_rel_volume * v[i - p.volume_mean_bars:i].mean()
                and strong_candle(break_quality(o, hi, lo, c, i, a[i - 1], direction, found["level"], p), p)):
            return {"bars_ago": k - 1, "level": _price(found["level"]),
                    "close_beyond_atr": _r(found["break_atr"], 2), "level_type": found["level_type"]}
    return None


def trade_type_facts(h1: pd.DataFrame, direction: str, range_bars: int = 55, sweep_bars: int = 48,
                     recent: int = 12, breakout: BreakoutConfig | None = None) -> dict:
    """What kind of entry this is, from the 1h chart in the trade's direction:
    - `recent_range_break`: one of the last 3 closes went beyond the extreme of
      the `range_bars` bars before it, or (given `breakout`) was a structure
      break the breakout-volume rule accepts: `level_type` "range" | "wave" |
      "sideway" (a breakout entry);
    - `recent_sweep`: within the last `recent` bars a wick went beyond the
      opposite extreme of the `sweep_bars` before it and the bar closed back
      inside (a liquidity sweep, reversal entry);
    - `from_extreme_atr`: how far price is below (LONG) the highest high of
      the last `sweep_bars` bars, in ATR (a pullback entry when > 0)."""
    h, l, c = _oriented(h1, direction)
    sign = 1 if direction == "LONG" else -1
    a = float(atr_series(h1, ATR_PERIOD).iloc[-1])
    n = len(h1)
    brk = None
    for k in range(1, 4):
        i = n - k
        if i - range_bars < 0:
            break
        level = h[i - range_bars:i].max()
        if c[i] > level:
            brk = {"bars_ago": k - 1, "level": _price(level * sign), "close_beyond_atr": _r((c[i] - level) / a, 2),
                   "level_type": "range"}
            break
    if brk is None and breakout is not None:
        brk = _recent_structure_break(h1, direction, breakout)
    sweep = None
    for k in range(1, recent + 1):
        i = n - k
        if i - sweep_bars < 0:
            break
        level = l[i - sweep_bars:i].min()
        if l[i] < level and c[i] > level:
            sweep = {"bars_ago": k - 1, "level": _price(level * sign), "wick_beyond_atr": _r((level - l[i]) / a, 2)}
            break
    top = h[max(0, n - sweep_bars):].max()
    return {"recent_range_break": brk, "recent_sweep": sweep,
            "from_extreme_atr": _r((top - c[-1]) / a, 2) if a > 0 else None}


def reaction_facts(df: pd.DataFrame, direction: str, bars: int = 3) -> dict:
    """The last `bars` closed candles read in the trade's direction: `with` =
    closed with the trade, body and rejection wick (the wick on the stop side)
    in ATR, `close_pos` (0 = closed at the stop-side extreme, 1 = at the
    target-side one), volume × median of the 20 bars before, and whether it
    engulfed the previous candle's body."""
    o = df["open"].to_numpy(float)
    h, l, c = _oriented(df, direction)
    o = o if direction == "LONG" else -o
    vol = df["volume"].to_numpy(float)
    a = float(atr_series(df, ATR_PERIOD).iloc[-1])
    n = len(df)
    out = []
    for k in range(bars, 0, -1):
        i = n - k
        rng = h[i] - l[i]
        prior = vol[max(0, i - 20):i]
        med = float(np.median(prior)) if len(prior) else float("nan")
        engulf = bool(c[i] > o[i] and c[i - 1] < o[i - 1] and c[i] >= o[i - 1] and o[i] <= c[i - 1]) if i else False
        out.append({
            "bars_ago": k - 1, "with": bool(c[i] > o[i]),
            "body_atr": _r(abs(c[i] - o[i]) / a, 2),
            "rejection_wick_atr": _r((min(o[i], c[i]) - l[i]) / a, 2),
            "close_pos": _r((c[i] - l[i]) / rng, 2) if rng > 0 else None,
            "rel_volume": _r(vol[i] / med, 2) if med and med > 0 else None,
            "engulfs_prev": engulf,
        })
    streak = 0
    for i in range(n - 1, 0, -1):
        if c[i] > o[i]:
            streak += 1
        else:
            break
    return {"candles": out, "closes_with_streak": streak}


def _waves(h: np.ndarray, l: np.ndarray, vol: np.ndarray, w0: int, top: int, a: float,
           swing: int, min_atr: float) -> list[dict]:
    """Pushes with the trade (oriented arrays) ending in [w0, top]: each
    confirmed swing high before `top`, and `top` itself, is the end of a push
    that starts at the latest lowest low since the previous end. Pushes
    smaller than `min_atr` ATR are noise and merge into the next one."""
    hs = pd.Series(h)
    ends = [int(i) for i in np.flatnonzero(swing_highs(hs, swing).to_numpy()) if w0 <= i < top] + [top]
    out, prev = [], w0
    for e in ends:
        seg = l[prev:e + 1]
        if len(seg) < 2:
            continue
        st = prev + int(np.flatnonzero(seg == seg.min())[-1])
        size = h[e] - l[st]
        if e <= st or size < min_atr * a:
            continue  # noise: keep `prev`, so the next push starts from the same base
        out.append({"start": st, "end": e, "size_atr": _r(size / a, 2), "bars": e - st,
                    "speed_atr_per_bar": _r(size / a / (e - st), 3), "mean_volume": _r(vol[st + 1:e + 1].mean(), 2),
                    "extreme": float(h[e])})
        prev = e
    return out


def momentum_facts(df: pd.DataFrame, direction: str, lookback: int, swing: int = 3,
                   min_wave_atr: float = 1.0) -> dict | None:
    """The latest impulse in the trade's direction and the correction after
    it, within the last `lookback` bars.

    - impulse: size (ATR), bars, speed (ATR/bar), mean volume.
    - correction: from the impulse's extreme to the correction's extreme
      only (size, bars, speed, volume, retrace of the impulse); `bounce`:
      the move back with the trade since then (size, bars, share of the
      correction recovered), null while the correction is still making new
      extremes. Speeds are not diluted by the bounce.
    - waves: the last two pushes with the trade (swing to swing, ≥
      `min_wave_atr` ATR): size, bars, speed, volume, and the last vs the
      previous push (ratios < 1 = weaker push); `new_extreme` = the last push
      went beyond the previous one.
    - RSI divergence at the impulse's extreme (new extreme vs the previous
      swing extreme of the window's first half, RSI lower = momentum fading).

    When the window holds no impulse with the trade (its best price is its
    first bar), `impulse` is null and `against_trade_whole_window` true."""
    if len(df) < lookback + 15:
        return None
    h, l, c = _oriented(df, direction)
    vol = df["volume"].to_numpy(float)
    a = float(atr_series(df, ATR_PERIOD).iloc[-1])
    closes = pd.Series(c if direction == "LONG" else -c)
    r = rsi(closes, 14).to_numpy(float)
    r = r if direction == "LONG" else 100 - r
    n = len(df)
    w0 = n - lookback
    top = w0 + int(np.argmax(h[w0:]))
    seg = l[w0:top + 1]
    start = w0 + int(np.flatnonzero(seg == seg.min())[-1])  # the latest low: where the impulse began
    if not a > 0:
        return None
    if top <= start:
        # The window's best price for the trade is its first bar: no impulse
        # with the trade at all, price went against it the whole window.
        worst = l[w0:].min()
        return {"impulse": None, "against_trade_whole_window": True,
                "move_against_atr": _r((h[w0] - worst) / a, 2), "bars": n - w0,
                "rsi_now": _r(r[-1], 1)}
    imp_size, imp_bars = h[top] - l[start], top - start

    def mean_vol(i, j):
        return float(vol[i:j].mean()) if j > i else None

    iv = mean_vol(start + 1, top + 1)
    if top < n - 1:
        after = l[top + 1:]
        low_i = top + 1 + int(np.flatnonzero(after == after.min())[-1])  # deepest point of the correction
        corr_size, corr_bars = h[top] - l[low_i], low_i - top
    else:
        low_i, corr_size, corr_bars = top, 0.0, 0
    cv = mean_vol(top + 1, low_i + 1)
    bounce = None
    if low_i < n - 1 and corr_size > 0:
        b_size = h[low_i + 1:].max() - l[low_i]
        bounce = {"size_atr": _r(b_size / a, 2), "bars": n - 1 - low_i,
                  "recovered_of_correction": _r(b_size / corr_size, 3)}
    first_half = slice(w0, start) if start > w0 else None
    divergence = None
    if first_half is not None and start - w0 >= 3:
        prev = w0 + int(np.argmax(h[first_half]))
        if h[top] > h[prev] and np.isfinite(r[prev]) and np.isfinite(r[top]):
            divergence = bool(r[top] < r[prev])
    waves = None
    pushes = _waves(h, l, vol, w0, top, a, swing, min_wave_atr)
    if len(pushes) >= 2:
        last, prev_w = pushes[-1], pushes[-2]

        def ratio(k):
            return _r(last[k] / prev_w[k], 2) if last[k] and prev_w[k] else None

        def public(w):
            return {k: w[k] for k in ("size_atr", "bars", "speed_atr_per_bar", "mean_volume")}

        waves = {"last": public(last), "previous": public(prev_w), "size_ratio": ratio("size_atr"),
                 "speed_ratio": ratio("speed_atr_per_bar"), "volume_ratio": ratio("mean_volume"),
                 "new_extreme": bool(last["extreme"] > prev_w["extreme"])}
    return {
        "impulse": {"size_atr": _r(imp_size / a, 2), "bars": imp_bars, "speed_atr_per_bar": _r(imp_size / a / imp_bars, 3),
                    "mean_volume": _r(iv, 2)},
        "correction": {"size_atr": _r(corr_size / a, 2), "bars": corr_bars,
                       "speed_atr_per_bar": _r(corr_size / a / corr_bars, 3) if corr_bars else None,
                       "mean_volume": _r(cv, 2), "retrace_of_impulse": _r(corr_size / imp_size, 3),
                       "bounce": bounce},
        "correction_vs_impulse_volume": _r(cv / iv, 2) if cv and iv else None,
        "waves": waves,
        "rsi_now": _r(r[-1], 1),
        "rsi_divergence_at_impulse_top": divergence,
    }


def volume_profile(df: pd.DataFrame, trade: dict, bins: int) -> dict:
    """Volume by price over `df` (each bar's volume spread evenly over its
    high-low range): POC (busiest price), value area (70% of volume around the
    POC), and the trade's prices against it — `density` = volume at that price
    ÷ the mean bin (> 1.5 high-volume node, < 0.5 thin), whether entry is in
    the value area, and the path from entry to the first target: share of it
    through thin bins and its densest bin."""
    lo, hi = float(df["low"].min()), float(df["high"].max())
    if not hi > lo:
        return {"error": "range rỗng"}
    edges = np.linspace(lo, hi, bins + 1)
    hist = np.zeros(bins)
    for bl, bh, v in zip(df["low"].to_numpy(float), df["high"].to_numpy(float), df["volume"].to_numpy(float)):
        i0 = min(bins - 1, int(np.searchsorted(edges, bl, side="right") - 1))
        i1 = min(bins - 1, max(i0, int(np.searchsorted(edges, bh, side="left") - 1)))  # a high on an edge stays below it
        hist[i0:i1 + 1] += v / (i1 - i0 + 1)
    centres = (edges[:-1] + edges[1:]) / 2
    med = float(hist.mean())  # reference: the volume spread evenly over the range
    poc = int(np.argmax(hist))
    lo_i = hi_i = poc
    total, acc = hist.sum(), hist[poc]
    while acc < 0.7 * total and (lo_i > 0 or hi_i < bins - 1):
        down = hist[lo_i - 1] if lo_i > 0 else -1
        up = hist[hi_i + 1] if hi_i < bins - 1 else -1
        if up >= down:
            hi_i += 1
            acc += hist[hi_i]
        else:
            lo_i -= 1
            acc += hist[lo_i]

    def at(px: float) -> dict:
        if not lo <= px <= hi:
            return {"price": _price(px), "density": None, "outside_profile": True}
        i = min(bins - 1, int(np.searchsorted(edges, px, side="right") - 1))
        return {"price": _price(px), "density": _r(hist[i] / med, 2) if med else None}

    entry, tp = float(trade["entry"]), float(trade["take_profits"][0])
    a_i, b_i = sorted(int(np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)) for p in (entry, tp))
    path = hist[a_i:b_i + 1] / med if med else np.array([])
    densest = a_i + int(np.argmax(hist[a_i:b_i + 1])) if b_i >= a_i else None
    return {
        "bars": len(df), "poc": _price(centres[poc]), "value_area": {"low": _price(edges[lo_i]), "high": _price(edges[hi_i + 1])},
        "entry": dict(at(entry), in_value_area=bool(edges[lo_i] <= entry <= edges[hi_i + 1])),
        "stop_loss": at(float(trade["stop_loss"])),
        "first_target": at(tp),
        "path_to_first_target": {
            "thin_share": _r(float((path < 0.5).mean()), 2) if len(path) else None,
            "densest_price": _price(centres[densest]) if densest is not None else None,
            "densest_density": _r(hist[densest] / med, 2) if densest is not None and med else None,
        },
    }


def return_correlation(a: pd.Series, b: pd.Series) -> dict:
    """Correlation and beta of a's log returns on b's (same index)."""
    ra, rb = np.log(a).diff().dropna(), np.log(b).diff().dropna()
    ra, rb = ra.align(rb, join="inner")
    if len(ra) < 10 or rb.var() == 0:
        return {"corr": None, "beta": None, "bars": len(ra)}
    return {"corr": _r(ra.corr(rb), 3), "beta": _r(ra.cov(rb) / rb.var(), 3), "bars": len(ra)}


# ---------------------------------------------------------------- with exchange

def fetch_frames(exchange, symbol: str, timeframes: list[str], bars: int) -> dict[str, pd.DataFrame]:
    from toolkit.binance_client import fetch_ohlcv

    return {tf: fetch_ohlcv(exchange, symbol, tf, bars) for tf in timeframes}


def mtf_facts(frames: dict[str, pd.DataFrame], swing: int) -> dict:
    return {tf: timeframe_view(df, swing) for tf, df in frames.items()}


def levels_facts(frames: dict[str, pd.DataFrame], cfg) -> dict:
    """Zones from the higher frames (all but the finest), merged on the 4h ATR
    when present, plus previous day/week high/low."""
    rc = cfg.reviewer
    tfs = list(frames)
    htf = {tf: frames[tf] for tf in tfs[:-1]} or frames
    ref = frames.get("4h", frames[tfs[0]])
    a = float(atr_series(ref, ATR_PERIOD).iloc[-1])
    price = float(frames[tfs[-1]]["close"].iloc[-1])
    out = key_levels(htf, price, a, rc.swing, rc.level_merge_atr)
    out["merge_atr_ref"] = {"timeframe": "4h" if "4h" in frames else tfs[0], "atr": _price(a)}
    # The finest frame's own zones (support/resistance just around entry), on its own ATR.
    fine = frames[tfs[-1]]
    if len(tfs) > 1:
        fa = float(atr_series(fine, ATR_PERIOD).iloc[-1])
        out[f"ltf_{tfs[-1]}"] = key_levels({tfs[-1]: fine}, price, fa, rc.swing, rc.level_merge_atr, count=3)
    if "1d" in frames:
        out["period"] = period_levels(frames["1d"])
    return out


def live_price(exchange, symbol: str) -> float | None:
    try:
        t = exchange.fetch_ticker(symbol)
        return float(t.get("last") or t.get("close"))
    except Exception:
        return None


def derivatives_facts(exchange, symbol: str) -> dict:
    """Funding, open interest, account long/short ratio, taker buy/sell —
    Binance public futures data. Each part null when unavailable."""
    out: dict = {}
    try:
        hist = exchange.fetch_funding_rate_history(symbol, limit=9)
        rates = [float(h["fundingRate"]) for h in hist]
        out["funding"] = {"last": rates[-1], "avg_3d": _r(np.mean(rates), 6),
                          "max_3d": max(rates), "min_3d": min(rates)}
    except Exception:
        out["funding"] = None
    try:
        rows = exchange.fetch_open_interest_history(symbol, "1h", limit=25)
        oi = [float(r["openInterestAmount"]) for r in rows]
        val = rows[-1].get("openInterestValue")
        out["open_interest"] = {
            "change_pct": {"1h": _r((oi[-1] / oi[-2] - 1) * 100, 3), "4h": _r((oi[-1] / oi[-5] - 1) * 100, 3),
                           "24h": _r((oi[-1] / oi[0] - 1) * 100, 3)},
            "value_usd": round(float(val)) if val else None,
        }
    except Exception:
        out["open_interest"] = None
    market_id = None
    try:
        market_id = exchange.market(symbol)["id"]
    except Exception:
        pass

    def ratio(method: str, key: str):
        rows = getattr(exchange, method)({"symbol": market_id, "period": "1h", "limit": 24})
        vals = [float(r[key]) for r in rows]
        return {"last": _r(vals[-1], 3), "24h_ago": _r(vals[0], 3)}

    for name, method, key in (
        ("long_short_accounts", "fapiDataGetGlobalLongShortAccountRatio", "longShortRatio"),
        ("top_trader_positions", "fapiDataGetTopLongShortPositionRatio", "longShortRatio"),
        ("taker_buy_sell", "fapiDataGetTakerlongshortRatio", "buySellRatio"),
    ):
        try:
            out[name] = ratio(method, key) if market_id else None
        except Exception:
            out[name] = None
    return out


def breadth(tickers: dict, quote: str = "USDT") -> dict:
    """Share of USDT-M perpetuals up over 24h, and the median change."""
    suffix = f"/{quote}:{quote}"
    ch = [float(t["percentage"]) for s, t in tickers.items()
          if s.endswith(suffix) and t.get("percentage") is not None]
    if not ch:
        return {"symbols": 0, "pct_up_24h": None, "median_change_24h": None}
    return {"symbols": len(ch), "pct_up_24h": _r(np.mean([c > 0 for c in ch]) * 100, 1),
            "median_change_24h": _r(np.median(ch), 2)}


def market_context_facts(exchange, symbol: str, cfg) -> dict:
    """BTC and ETH on 4h and 1d, the coin's correlation/beta to BTC (1h, 7
    days), relative strength vs BTC, and market breadth."""
    from toolkit.binance_client import fetch_ohlcv

    swing = cfg.reviewer.swing
    out: dict = {}
    for name, sym in (("BTC", "BTC/USDT:USDT"), ("ETH", "ETH/USDT:USDT")):
        try:
            out[name] = {tf: timeframe_view(fetch_ohlcv(exchange, sym, tf, 250), swing) for tf in ("1d", "4h")}
        except Exception as exc:
            out[name] = {"error": str(exc)}
    try:
        coin = fetch_ohlcv(exchange, symbol, "1h", 170).set_index("timestamp")["close"]
        btc = fetch_ohlcv(exchange, "BTC/USDT:USDT", "1h", 170).set_index("timestamp")["close"]
        out["correlation_btc_1h_7d"] = return_correlation(coin, btc)
        coin, btc = coin.align(btc, join="inner")
        out["relative_strength_vs_btc_pct"] = {
            "24h": _r(((coin.iloc[-1] / coin.iloc[-25]) - (btc.iloc[-1] / btc.iloc[-25])) * 100, 2),
            "7d": _r(((coin.iloc[-1] / coin.iloc[0]) - (btc.iloc[-1] / btc.iloc[0])) * 100, 2),
        }
    except Exception as exc:
        out["correlation_btc_1h_7d"] = {"error": str(exc)}
    try:
        out["breadth"] = breadth(exchange.fetch_tickers(), cfg.universe.quote)
    except Exception as exc:
        out["breadth"] = {"error": str(exc)}
    return out
