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
    end_ts = p.confirmed_ts + max_age_h4 * H4_MS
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
    """The first M15 close below the last M15 swing low before the sweep's
    extreme: the up-leg's structure broke, the sweep has failed."""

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
) -> Choch | None:
    """Walk M15 bars that open at or after `sweep_end_ts` (the close of the
    sweep H1 bar) for at most `window` bars. Cancel when a completed hour
    closes back above the pool (breakout). New highs above the extreme are
    allowed (the sweep is still running) and raise the extreme.

    `pool_level` and `extreme` are in SHORT orientation (as Pool/Sweep hold them;
    negated for LONG), and so are the returned prices."""
    _, h, l, c = oriented(m15, direction)
    ts = m15["ts"].to_numpy(np.int64)
    s = int(np.searchsorted(ts, sweep_end_ts))
    if s == 0 or s >= len(h):
        return None
    # last swing low confirmed before the sweep hour ended
    lo = max(fractal, s - lookback)
    level = None
    for i in range(s - 1 - fractal, lo - 1, -1):
        if l[i] == l[i - fractal:i + fractal + 1].min():
            level = float(l[i])
            break
    if level is None:
        return None
    for j in range(s, min(s + window, len(h))):
        extreme = max(extreme, h[j])
        if (ts[j] + M15_MS) % H1_MS == 0 and c[j] > pool_level:
            return None
        if c[j] < level:
            return Choch(m15=j, level=level, extreme=float(extreme), bars=j - s + 1)
    return None


def opposite_levels(h4: pd.DataFrame, direction: str, before_ts: int, swing: int = 5, count: int = 3) -> list[float]:
    """Confirmed H4 swing lows (SHORT orientation) known at `before_ts`, nearest
    first below the last confirmed close: the liquidity on the other side,
    where targets go. Returned in SHORT orientation."""
    _, h, l, c = oriented(h4, direction)
    ts = h4["ts"].to_numpy(np.int64)
    last = int(np.searchsorted(ts, before_ts - H4_MS, side="right")) - 1  # last H4 bar closed by then
    if last < 2 * swing:
        return []
    out = []
    for i in range(last - swing, max(swing, last - 200) - 1, -1):
        if l[i] == l[i - swing:i + swing + 1].min():
            out.append(float(l[i]))
    price = c[last]
    below = sorted({x for x in out if x < price}, reverse=True)
    return below[:count]
