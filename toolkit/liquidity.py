"""Liquidity pools, sweeps and the M15 change of character, for the
`liquidity-sweep` method. Facts only (rule 3 of CLAUDE.md): nothing here
decides whether to trade.

Shared by the live snapshot and by the mechanical replay
(`scripts/research/liquidity_sweep.py`), so both see the same events.

Everything is computed in "SHORT orientation": a pool is a high, a sweep
pokes above it and closes back below, the trade would be SHORT. LONG uses
the same code on negated prices (`oriented`), so both sides are symmetric by
construction.

Time: every frame has a `ts` column (bar OPEN time, ms). A bar is usable
only after it closed: H4 bar i at ts[i] + 4h, H1 at ts + 1h, M15 at ts + 15m.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

H1_MS = 3_600_000
H4_MS = 14_400_000
M15_MS = 900_000
DAY_MS = 86_400_000
WEEK_MS = 7 * DAY_MS
_MONDAY = 4 * DAY_MS  # 1970-01-01 was a Thursday: weeks counted from Monday 00:00 UTC


def _atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder ATR on arrays — the same formula as toolkit.indicators.atr."""
    prev = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    tr[0] = h[0] - l[0]
    return pd.Series(tr).ewm(alpha=1 / period, adjust=False).mean().to_numpy()


def oriented(df: pd.DataFrame, direction: str) -> tuple[np.ndarray, ...]:
    """(open, high, low, close) in SHORT orientation. LONG negates prices and
    swaps high/low, so a sweep of a low becomes a sweep of a high."""
    o, h, l, c = (df[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    if direction == "SHORT":
        return o, h, l, c
    if direction == "LONG":
        return -o, -l, -h, -c
    raise ValueError(f"direction must be LONG or SHORT, got {direction!r}")


def real_price(x: float, direction: str) -> float:
    return x if direction == "SHORT" else -x


@dataclass(frozen=True)
class Pool:
    """An H4 swing high (SHORT orientation) that price may come back to sweep."""

    bar: int            # H4 index of the swing bar
    level: float        # its high
    formed_ts: int      # ms: open time of the swing bar
    confirmed_ts: int   # ms: first moment it is known (close of bar + swing)
    touches: int        # earlier swing highs within the tolerance: "equal highs"
    kind: str = "swing"  # "swing" (H4), "day" / "week" (previous period's high: PDH/PWH, PDL/PWL)
    max_age_h4: int | None = None  # lifetime override (a period level lives one period)


def find_pools(h4: pd.DataFrame, direction: str, swing: int = 5, eq_tol_atr: float = 0.1) -> list[Pool]:
    """Every H4 swing extreme, known only `swing` bars after it formed (a
    swing high needs `swing` lower highs on its right, which takes time)."""
    _, h, l, c = oriented(h4, direction)
    a = _atr(h, l, c)
    ts = h4["ts"].to_numpy(np.int64)
    out: list[Pool] = []
    for i in range(swing, len(h) - swing):
        if h[i] < h[i - swing:i + swing + 1].max() or (h[i - swing:i] == h[i]).any():
            continue
        tol = eq_tol_atr * a[i]
        touches = sum(1 for p in out if abs(p.level - h[i]) <= tol and p.bar >= i - 60)
        out.append(Pool(bar=i, level=float(h[i]), formed_ts=int(ts[i]), confirmed_ts=int(ts[i + swing] + H4_MS), touches=touches))
    return out


@dataclass(frozen=True)
class Sweep:
    """An H1 bar whose wick went above a live pool and that closed back below it."""

    h1: int             # H1 index of the sweep bar (decision possible at its close)
    pool: Pool
    depth_atr: float    # wick beyond the level, in H1 ATR
    number: int         # 1 = first sweep of this pool, 2+ = repeated
    extreme: float      # highest high over all sweeps of this pool so far
    pools_swept: int    # live pools this bar swept at once (the highest is kept)
    pool_age_h4: float  # H4 bars from the swing bar to the sweep


def _walk_pool(p: Pool, h, c, ts, max_age_h4: int, upto: int | None = None):
    """H1 bars after `p` is known, up to `upto` (exclusive): its sweeps as
    (index, number, extreme so far), and its state at the end: "intact",
    "swept", "broken" (an H1 close beyond it) or "expired"."""
    start = int(np.searchsorted(ts, p.confirmed_ts))  # first H1 bar opening after confirmation
    end_ts = p.confirmed_ts + (p.max_age_h4 or max_age_h4) * H4_MS
    stop = len(h) if upto is None else upto
    events, extreme, number = [], -np.inf, 0
    for j in range(start, stop):
        if ts[j] >= end_ts:
            return events, "expired"
        if c[j] > p.level:
            return events, "broken"
        if h[j] > p.level:
            number += 1
            extreme = max(extreme, h[j])
            events.append((j, number, float(extreme)))
    return events, "swept" if events else "intact"


def find_sweeps(
    h1: pd.DataFrame,
    pools: list[Pool],
    direction: str,
    max_age_h4: int = 60,
) -> list[Sweep]:
    """Sweeps in time order. A pool dies when an H1 bar CLOSES above it (that
    is acceptance, a breakout, not a sweep) or after `max_age_h4` H4 bars."""
    _, h, l, c = oriented(h1, direction)
    a = _atr(h, l, c)
    ts = h1["ts"].to_numpy(np.int64)
    found: dict[int, list[tuple[Pool, int, float]]] = {}
    for p in pools:
        for j, number, extreme in _walk_pool(p, h, c, ts, max_age_h4)[0]:
            found.setdefault(j, []).append((p, number, extreme))
    out = []
    for j in sorted(found):
        p, number, extreme = max(found[j], key=lambda x: x[0].level)
        out.append(Sweep(
            h1=j, pool=p, depth_atr=float((h[j] - p.level) / a[j]), number=number, extreme=float(extreme),
            pools_swept=len(found[j]), pool_age_h4=float((ts[j] - p.formed_ts) / H4_MS),
        ))
    return out


def pool_states(h1: pd.DataFrame, pools: list[Pool], direction: str, max_age_h4: int = 60) -> list[dict]:
    """Pools still in play after the last H1 bar: intact or swept (never
    closed through, not expired), with how often they were swept."""
    _, h, _, c = oriented(h1, direction)
    ts = h1["ts"].to_numpy(np.int64)
    out = []
    for p in pools:
        if p.confirmed_ts > ts[-1] + H1_MS:
            continue
        events, state = _walk_pool(p, h, c, ts, max_age_h4)
        if state in ("intact", "swept"):
            out.append({"pool": p, "status": state, "sweeps": len(events)})
    return out


@dataclass(frozen=True)
class Choch:
    """The first M15 close below an M15 swing low (which one: find_choch): the
    up-leg's structure broke, the sweep has failed."""

    m15: int            # M15 index of the confirming close (entry possible at its close)
    level: float        # the swing low that was broken
    extreme: float      # highest high from the sweep to the CHoCH (the stop goes beyond it)
    bars: int           # M15 bars from the end of the sweep hour to the CHoCH


def find_choch(
    m15: pd.DataFrame,
    sweep_end_ts: int,
    pool_level: float,
    extreme: float,
    direction: str,
    fractal: int = 2,
    window: int = 16,
    lookback: int = 48,
    break_atr: float | None = None,
    break_wick: bool = False,
) -> Choch | None:
    """Walk M15 bars that open at or after `sweep_end_ts` (the close of the
    sweep H1 bar) for at most `window` bars. Cancel when a completed hour
    closes back above the pool (breakout). New highs above the extreme are
    allowed (the sweep is still running) and raise the extreme.

    `break_atr` (live: liquidity.choch_break_atr): the swing low is made of candle
    BODIES, it is the newest one confirmed before the closing bar (also one formed
    after the sweep), and the close must lie `break_atr` x ATR M15 below it.
    None = the rule until 2026-12-24, kept for the older replays: the last WICK
    low confirmed before the sweep hour ended, any close below it.
    `break_wick` (live since STRK #102, 2026-12-30; needs `break_atr`): the closing
    bar's wick must also go below the lowest wick of the swing's 2 x fractal + 1
    bars. Body breaks body, wick breaks wick; the close may stay above the old wick.

    `pool_level` and `extreme` are in SHORT orientation (as Pool/Sweep hold them;
    negated for LONG), and so are the returned prices."""
    o, h, l, c = oriented(m15, direction)
    ts = m15["ts"].to_numpy(np.int64)
    s = int(np.searchsorted(ts, sweep_end_ts))
    if s == 0 or s >= len(h):
        return None
    early = break_atr is not None
    low = np.minimum(o, c) if early else l
    margin = break_atr * _atr(h, l, c) if early else np.zeros(len(h))
    lo = max(fractal, s - lookback)

    def last_swing(before: int) -> tuple[float, float] | None:  # (level, lowest wick around it), confirmed by the close of bar `before` - 1
        for i in range(before - 1 - fractal, lo - 1, -1):
            if low[i] == low[i - fractal:i + fractal + 1].min():
                return float(low[i]), float(l[i - fractal:i + fractal + 1].min())
        return None

    swing = last_swing(s)
    for j in range(s, min(s + window, len(h))):
        extreme = max(extreme, h[j])
        if (ts[j] + M15_MS) % H1_MS == 0 and c[j] > pool_level:
            return None
        if early:
            swing = last_swing(j)
        if swing is not None and c[j] < swing[0] - margin[j] and (not (early and break_wick) or l[j] < swing[1]):
            return Choch(m15=j, level=swing[0], extreme=float(extreme), bars=j - s + 1)
    return None


def opposite_levels(h4: pd.DataFrame, direction: str, before_ts: int, swing: int = 5, count: int = 3,
                    standing_only: bool = False) -> list[float]:
    """Confirmed H4 swing lows (SHORT orientation) known at `before_ts`, nearest
    first below the last confirmed close: the liquidity on the other side,
    where targets go. `standing_only`: leave out a low that a later H4 bar
    closed below — its liquidity is gone (DOGE 2026-12-24,
    docs/research/sweep-broken-levels.md). Returned in SHORT orientation."""
    _, h, l, c = oriented(h4, direction)
    ts = h4["ts"].to_numpy(np.int64)
    last = int(np.searchsorted(ts, before_ts - H4_MS, side="right")) - 1  # last H4 bar closed by then
    if last < 2 * swing:
        return []
    out = []
    for i in range(last - swing, max(swing, last - 200) - 1, -1):
        if l[i] == l[i - swing:i + swing + 1].min() and not (standing_only and c[i + 1:last + 1].min() < l[i]):
            out.append(float(l[i]))
    price = c[last]
    below = sorted({x for x in out if x < price}, reverse=True)
    return below[:count]


# ------------------------------------------------- docs/strategies-review.md

def period_pools(h1: pd.DataFrame, direction: str) -> list[Pool]:
    """Previous day's and week's high (SHORT orientation; lows for LONG), UTC
    days and Monday weeks, as pools: known when the period closes, live for
    the next period. Periods the frame does not cover from their start are
    skipped (their high would be partial)."""
    _, h, _, _ = oriented(h1, direction)
    ts = h1["ts"].to_numpy(np.int64)
    out: list[Pool] = []
    for kind, span, offset, life in (("day", DAY_MS, 0, 6), ("week", WEEK_MS, _MONDAY, 42)):
        key = (ts - offset) // span
        for k in np.unique(key):
            idx = np.nonzero(key == k)[0]
            start, end = int(k) * span + offset, (int(k) + 1) * span + offset
            if ts[idx[0]] > start or ts[idx[-1]] + H1_MS < end:
                continue
            i = int(idx[np.argmax(h[idx])])
            out.append(Pool(bar=i, level=float(h[i]), formed_ts=int(ts[i]), confirmed_ts=end, touches=0,
                            kind=kind, max_age_h4=life))
    return out


def _h4_last_closed(h4_ts: np.ndarray, at_ts: int) -> int:
    return int(np.searchsorted(h4_ts, at_ts - H4_MS, side="right")) - 1


def volume_poc(h1: pd.DataFrame, direction: str, start_ts: int, end_ts: int, bin_size: float) -> float | None:
    """Point of control of the H1 volume profile between two times (closed
    bars only), SHORT orientation: each bar's volume at its typical price,
    in bins of `bin_size`."""
    _, h, l, c = oriented(h1, direction)
    ts = h1["ts"].to_numpy(np.int64)
    mask = (ts >= start_ts) & (ts + H1_MS <= end_ts)
    if not mask.any() or bin_size <= 0:
        return None
    typical = (h[mask] + l[mask] + c[mask]) / 3
    vol = h1["volume"].to_numpy(float)[mask]
    bins = np.floor(typical / bin_size).astype(np.int64)
    uniq, inv = np.unique(bins, return_inverse=True)
    weights = np.bincount(inv, weights=vol)
    return float((uniq[int(np.argmax(weights))] + 0.5) * bin_size)


def pool_score(pool: Pool, pools: list[Pool], h4: pd.DataFrame, h1: pd.DataFrame, at_ts: int, direction: str, cfg) -> dict:
    """The review's pool score, known at `at_ts` (SHORT orientation in, real
    prices out). `pools`: every pool (swing and period) to compare with.
    +1 another swing within score_equal_atr ATR H4 (+0.5 more within
    score_tight_atr); +1 at least score_tests H4 bars of the last
    score_test_bars reached the zone; +1.5 a previous day/week level (or a
    swing on one); +1 the H1 volume-profile POC of the last score_poc_bars
    H4 bars within score_poc_atr ATR. `cfg`: LiquidityConfig."""
    _, h, l, c = oriented(h4, direction)
    ts4 = h4["ts"].to_numpy(np.int64)
    last = _h4_last_closed(ts4, at_ts)
    a4 = float(_atr(h, l, c)[last]) if last >= 0 else float("nan")
    parts = {"equal": 0.0, "tight": 0.0, "tests": 0.0, "period": 0.0, "poc": 0.0}
    if not a4 > 0:
        return {"score": 0.0, "parts": parts, "tests": 0, "poc": None, "atr_h4": None}
    known = [p for p in pools if p is not pool and p.confirmed_ts <= at_ts
             and at_ts < p.confirmed_ts + (p.max_age_h4 or cfg.pool_max_age_htf) * H4_MS]
    swings = [abs(p.level - pool.level) / a4 for p in known if p.kind == "swing"]
    if any(d <= cfg.score_equal_atr for d in swings):
        parts["equal"] = 1.0
        if any(d <= cfg.score_tight_atr for d in swings):
            parts["tight"] = 0.5
    window = h[max(0, last - cfg.score_test_bars + 1):last + 1]
    tests = int((window >= pool.level - cfg.score_equal_atr * a4).sum())
    if tests >= cfg.score_tests:
        parts["tests"] = 1.0
    if pool.kind != "swing" or any(p.kind != "swing" and abs(p.level - pool.level) <= cfg.score_period_atr * a4
                                   for p in known):
        parts["period"] = 1.5
    poc = volume_poc(h1, direction, at_ts - cfg.score_poc_bars * H4_MS, at_ts, 0.1 * a4)
    if poc is not None and abs(poc - pool.level) <= cfg.score_poc_atr * a4:
        parts["poc"] = 1.0
    return {"score": sum(parts.values()), "parts": parts, "tests": tests,
            "poc": None if poc is None else real_price(poc, direction), "atr_h4": a4}


def sweep_quality(h1: pd.DataFrame, sw: Sweep, direction: str, taker_buy_ratio: float | None, cfg) -> dict:
    """The sweep candle (H1 index sw.h1): wick beyond the pool and its whole
    upper wick (lower for LONG) in H1 ATR and as a share of the candle, volume vs the median of the 20
    bars before, where it closed in its range (0 = at the far end from the
    wick: absorption), and whether aggressive buyers (sellers for LONG) were
    absorbed: taker share >= taker_absorbed yet the close in the lower half."""
    o, h, l, c = oriented(h1, direction)
    a = _atr(h, l, c)
    j = sw.h1
    vol = h1["volume"].to_numpy(float)
    med = float(np.median(vol[max(0, j - 20):j])) if j > 0 else float("nan")
    rng = h[j] - l[j]
    close_pos = float((c[j] - l[j]) / rng) if rng > 0 else None
    aggressive = None
    if taker_buy_ratio is not None:
        aggressive = taker_buy_ratio if direction == "SHORT" else 1 - taker_buy_ratio
    return {
        "wick_beyond_pool_atr": round(float(sw.depth_atr), 3),
        "wick_atr": round(float((h[j] - max(o[j], c[j])) / a[j]), 3),
        "wick_ratio": round(float((h[j] - max(o[j], c[j])) / rng), 3) if rng > 0 else 0.0,
        "wick": float(h[j] - max(o[j], c[j])),
        "atr_h1": float(a[j]),
        "rel_volume": round(float(vol[j] / med), 3) if med > 0 else None,
        "close_position": None if close_pos is None else round(close_pos, 3),
        "taker_aggressor_share": None if aggressive is None else round(float(aggressive), 3),
        "absorbed": None if aggressive is None or close_pos is None
        else bool(aggressive >= cfg.taker_absorbed and close_pos <= 0.5),
    }


def old_d1_level(d1: pd.DataFrame | None, direction: str, extreme: float, near_atr: float, swing: int = 2) -> dict | None:
    """The old D1 high (SHORT; low for LONG) still standing: the newest daily
    swing (±`swing` bars) no later daily close has passed. `extreme`: the
    sweep's furthest wick, SHORT orientation; `reached` = it came within
    `near_atr` ATR D1 of the level, or beyond. Closed daily bars only.
    {level (real price), reached}, or None without history or such a level."""
    if d1 is None or len(d1) < 2 * swing + 1:
        return None
    _, h, l, c = oriented(d1, direction)
    for i in range(len(h) - 1 - swing, swing - 1, -1):
        if h[i] == h[i - swing:i + swing + 1].max() and not (c[i + 1:] > h[i]).any():
            return {"level": real_price(float(h[i]), direction),
                    "reached": bool(extreme >= h[i] - near_atr * _atr(h, l, c)[-1])}
    return None


def leg_fvg(m15: pd.DataFrame, sweep_ts: int, choch_bar: int, direction: str, after: int = 0) -> dict | None:
    """Widest fair value gap left by the move from the sweep's extreme to the
    CHoCH bar (displacement): three candles whose first and third do not
    overlap, the third at or before `choch_bar` + `after`. `after=1`: also the gap
    the CHoCH bar itself makes, known when the next bar closes. Real prices; size in M15 ATR.
    `sweep_ts`: open of the sweep hour. A fact about the move's strength, NOT an
    entry: waiting for price to return to it keeps the losers and misses the
    winners (docs/research/sweep-smc.md)."""
    _, h, l, c = oriented(m15, direction)
    start = max(2, int(np.searchsorted(m15["ts"].to_numpy(np.int64), sweep_ts)))
    if start > choch_bar:
        return None
    top = start + int(np.argmax(h[start:choch_bar + 1]))
    gaps = [(l[i - 2] - h[i], h[i], l[i - 2]) for i in range(max(2, top + 1), min(choch_bar + after, len(h) - 1) + 1) if l[i - 2] > h[i]]
    if not gaps:
        return None
    size, a, b = max(gaps)
    low, high = sorted((real_price(float(a), direction), real_price(float(b), direction)))
    return {"low": low, "high": high, "size_atr": round(float(size / _atr(h, l, c)[choch_bar]), 3)}


def is_weekend(ts: int) -> bool:
    """Saturday or Sunday, UTC (`ts` in ms)."""
    return (ts - _MONDAY) // DAY_MS % 7 >= 5


def oi_change_pct(oi_ts: np.ndarray, oi: np.ndarray, start_ts: int, end_ts: int) -> float | None:
    """Open interest change, %, from the last value at or before `start_ts` to
    the last at or before `end_ts`. None without data on both ends."""
    i = int(np.searchsorted(oi_ts, start_ts, side="right")) - 1
    k = int(np.searchsorted(oi_ts, end_ts, side="right")) - 1
    if i < 0 or k <= i or not oi[i] > 0:
        return None
    if start_ts - oi_ts[i] > H1_MS or end_ts - oi_ts[k] > H1_MS:
        return None
    return float((oi[k] / oi[i] - 1) * 100)


def sweep_confidence(direction: str, fvg_atr: float | None, quality: dict, oi_after_pct: float | None,
                     funding_rate: float | None, cfg, filters, room_r: float | None = None) -> dict:
    """The review's confidence (docs/strategies-review.md): conf_base, plus
    bonuses (a fair value gap in the move to the CHoCH, sweep volume, close at the far end, OI flushed after
    the sweep), minus penalties for signs of a real breakout (OI building after
    the sweep, funding extreme in the breakout's direction, extreme volume with
    OI up) and for an opposite pool closer than conf_room_r (`room_r`: R to it).
    Clipped to 0..1. A number for the trader, not a decision.
    `cfg`: LiquidityConfig, `filters`: FiltersConfig."""
    parts: dict[str, float] = {}
    if fvg_atr is not None and fvg_atr >= cfg.conf_fvg_atr:
        parts["displacement_fvg"] = cfg.conf_fvg_bonus
    vol = quality.get("rel_volume")
    if vol is not None and vol >= cfg.conf_volume:
        parts["sweep_volume"] = cfg.conf_volume_bonus
    pos = quality.get("close_position")
    if pos is not None and pos <= cfg.conf_close_extreme:
        parts["close_extreme"] = cfg.conf_close_bonus
    if oi_after_pct is not None and oi_after_pct <= -cfg.conf_oi_drop_pct:
        parts["oi_flushed"] = cfg.conf_oi_bonus
    oi_up = oi_after_pct is not None and oi_after_pct >= filters.oi_up_pct
    if oi_up:
        parts["oi_building"] = -cfg.conf_oi_up_penalty
    # The sweep broke up (SHORT setup): crowded longs = funding above the long cap.
    if funding_rate is not None and (
        (direction == "SHORT" and funding_rate > filters.funding_long_max)
        or (direction == "LONG" and funding_rate < filters.funding_short_min)
    ):
        parts["funding_with_breakout"] = -cfg.conf_funding_penalty
    if oi_up and vol is not None and vol >= cfg.conf_extreme_volume:
        parts["extreme_volume_oi_up"] = -cfg.conf_extreme_volume_penalty
    if room_r is not None and room_r < cfg.conf_room_r:
        parts["near_obstacle"] = -cfg.conf_room_penalty
    score = min(1.0, max(0.0, cfg.conf_base + sum(parts.values())))
    return {"score": round(score, 3), "base": cfg.conf_base, "parts": parts}


def review_stop(extreme: float, quality: dict, cfg) -> float:
    """Stop beyond the cluster extreme (SHORT orientation): max(sl_min_atr ATR
    H1, sl_wick_share × the sweep candle's wick), + sl_long_wick_extra_atr ATR
    when that wick is longer than sl_long_wick_atr ATR. The old fixed
    sl_buffer_atr when sl_min_atr is None."""
    a1 = quality["atr_h1"]
    if cfg.sl_min_atr is None:
        return extreme + cfg.sl_buffer_atr * a1
    buffer = max(cfg.sl_min_atr * a1, cfg.sl_wick_share * quality["wick"])
    if quality["wick_atr"] > cfg.sl_long_wick_atr:
        buffer += cfg.sl_long_wick_extra_atr * a1
    return extreme + buffer


def review_targets(entry: float, stop: float, opposite: list[float], cfg, min_rr: float, max_rr: float) -> dict | None:
    """SHORT orientation (levels below entry). TP1 at tp1_r; TP2 = the nearest
    opposite pool at least tp2_min_r away (≤ max_rr); without one, the single
    TP is TP1. `room_r` = RR to the nearest opposite pool (the review skips a
    setup with less room than min_room_r)."""
    risk = stop - entry
    if risk <= 0:
        return None
    rr = [(entry - x) / risk for x in opposite if x < entry]
    room = min(rr) if rr else None
    tp1 = entry - cfg.tp1_r * risk
    tp2 = next((entry - r * risk for r in sorted(rr) if cfg.tp2_min_r <= r <= max_rr and r > cfg.tp1_r), None)
    tps = [tp1] if tp2 is None else [tp1, tp2]
    return {"take_profits": tps, "rr": (entry - tps[-1]) / risk, "rr1": cfg.tp1_r,
            "room_r": None if room is None else round(room, 3)}
