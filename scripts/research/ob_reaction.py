"""Mechanical (no-LLM) replay: enter when H1 rejects price at a real order block.

Rules and thresholds: docs/superpowers/plans/2026-12-16-trend-pullback-h4-ob.md. `live`
replays the rules deployed on 2026-12-16 (f6c52f6) on the same engine, for comparison.

Only data closed at bar t is used. Outcomes are scanned on 15m bars for 24 h, stop
first, with the deployed trade management and a 0.1% round-trip fee.

  RESEARCH_DIR=<dir with data.pkl (1h, 4h per symbol) and m15.pkl> \\
    uv run python -m scripts.research.ob_reaction
"""

from __future__ import annotations

import os
import pickle
from dataclasses import dataclass, replace
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from toolkit.indicators import atr, ema, swing_highs, swing_lows

HOUR, H4_MS = 3_600_000, 14_400_000
FEE = 0.001
HOLD_M15 = 96
SWING = 8  # bars each side of an H4 swing
WARM = 200  # higher-timeframe bars before the first setup
ATR_PCT = (0.8, 8)


@dataclass(frozen=True)
class Rules:
    live: bool = False
    engulf: bool = True         # plan rule 5 as of the evening of 2026-12-16; False: pullback_reaction + push
    swallow: float = 0.6        # of the long candle's body, by the last candle's low
    by_close: bool = False      # measure the swallow by the close instead
    long_body: float = 0.5
    wick: float | None = 0.3    # shorter wick: a later high must exceed the long candle's (None: off)
    window: int = 60            # H1 bars searched for the trend extreme
    min_age: int = 1            # H1 bars since the extreme
    ob_body: float = 0.2        # min body of the order block candle, ATR of its timeframe
    gap: float | None = 0.15    # reaction to the block, ATR H1 (None: block not required)
    push: float | None = 0.5    # long body against the trade in the 6 bars before the last
    reach: float | None = 1.0   # entry to the block, ATR H1
    flat: bool = True           # drop: EMA20/50 H1 within 0.2 ATR and older than 24 bars
    flat_age: int = 24          # ... the age in that rule; 0 drops every flat-EMA setup
    weak: bool = True           # drop an H1 block whose rejections get shallow
    visits: int | None = 3
    one_loss: bool = True       # one open trade and one loss per block
    below_ema: bool = False     # wait for close < EMA20 < EMA50 on H1
    between: bool = False       # price must not be beyond EMA50 H1
    frames: tuple = ("4h", "1h")
    sl_far: bool = True         # first visit: stop beyond max(block, wick)
    tp_close: bool = True       # targets at candle closes, not wicks
    min_rr: float = 1.0
    single_ok: bool = True      # keep the trade when there is no TP2
    max_sl: float = 2.5
    fixed_rr: float | None = None  # stop = far edge of the block in use + 0.5 ATR, one target at this many R
    manage: bool = True            # False: never take a partial or move the stop


def blocks(o, h, l, c, a, body, n=10):
    """(candle, confirmed_at, died_at, near, far), SHORT wording."""
    out = {}
    for j in range(n + 1, len(c)):
        if not (c[j] < l[j - n:j].min() and c[j - 1] >= l[j - 1 - n:j - 1].min()):
            continue
        i = next((i for i in range(j, j - n - 1, -1) if c[i] > o[i] and (not body or c[i] - o[i] >= body * a[i])), None)
        if i is not None and i not in out:
            dead = np.flatnonzero(c[j + 1:] > h[i])
            out[i] = (i, j, j + 1 + dead[0] if len(dead) else 10**9, l[i], h[i])
    return list(out.values())


def reaction(o, h, l, c, t, a, age):
    """toolkit.market.pullback_reaction, SHORT wording, on arrays."""
    if c[t] < o[t]:
        for q in range(t - 1, t - min(age + 1, t + 1), -1):
            if c[q] - o[q] > 0.3 * a:
                if c[t] < (h[q] + l[q]) / 2:
                    return True
                break

    def small(q):
        size = h[q] - l[q]
        return abs(c[q] - o[q]) <= 0.3 * a or (size > 0 and (h[q] - max(o[q], c[q])) / size >= 0.5)
    return age >= 3 and small(t) and small(t - 1) and small(t - 2)


def engulfing(r: Rules, o, h, l, c, t, a, pk):
    """Plan rule 5, SHORT wording: a red candle swallowing the latest long green one,
    with at most 3 short candles between. (green index, details) or None."""
    if not c[t] < o[t]:
        return None
    q = t - 1
    while q > t - 4 and abs(c[q] - o[q]) <= 0.3 * a:
        q -= 1
    body = c[q] - o[q]
    if q < pk or body < r.long_body * a:
        return None
    level = c[q] - r.swallow * body
    if (c[t] if r.by_close else l[t]) >= level:
        return None
    long_wick = (h[q] - c[q]) / (h[q] - l[q]) >= (0.3 if r.wick is None else r.wick)
    higher = bool(h[q + 1:t + 1].max() > h[q])
    if r.wick is not None and not long_wick and not higher:
        return None
    return q, dict(closed=bool(c[t] < level), case="long wick" if long_wick else "higher high" if higher else "neither", middle=t - q - 1)


def simulate(e, risk, tps, h, l, c, s, manage=True):
    """Deployed management (service/sizing.py): half at TP1 (or 3R for a far single
    TP) and stop to entry; stop to entry at 2R when the first target is beyond it."""
    stop, half, bank, final, moved = -1.0, False, 0.0, tps[-1], False
    part = tps[0] if len(tps) > 1 else (3.0 if final > 3 else None)
    be = 2.0 if tps[0] > 2 else None
    if not manage:
        part = be = None
    mfe = mae = 0.0
    for j in range(s, s + HOLD_M15):
        fav, adv, w = (e - l[j]) / risk, (e - h[j]) / risk, 0.5 if half else 1.0
        mae = max(mae, -adv)
        if adv <= stop:
            return bank + w * stop, j, "partial_then_entry" if half else "breakeven" if moved else "stop", mfe, mae
        mfe = max(mfe, fav)
        new = stop
        if part and not half and fav >= part:
            half, bank, w, new = True, 0.5 * part, 0.5, 0.0
        if be and fav >= be:
            new = 0.0
        if fav >= final:
            return bank + w * final, j, "target", mfe, mae
        moved = moved or new > stop
        stop = max(stop, new)
    end = s + HOLD_M15 - 1
    return bank + (0.5 if half else 1.0) * (e - c[end]) / risk, end, "partial_then_expired" if half else "expired", mfe, mae


def flip(df, long):
    o, h, l, c = (df[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    return (-o, -l, -h, -c) if long else (o, h, l, c)


def visits(h, l, c, pk, t, near, a, gap):
    """Separate returns to the block since the extreme and, between them, how much
    of the pullback each rejection gave back (1 = all the way to the extreme)."""
    runs, inside = [], False
    for i in range(pk + 1, t + 1):
        if h[i] >= near - gap * a:
            if not inside:
                runs.append([i, i])
            inside = True
            runs[-1][1] = i
        if inside and c[i] <= near - a:
            inside = False
    depth = []
    for (_, q), (p2, _) in zip(runs, runs[1:]):
        top = h[pk:q + 1].max()
        depth.append((top - l[q:p2 + 1].min()) / max(top - l[pk], 1e-12))
    return len(runs), depth


def targets(r: Rules, e, risk, extreme, levels):
    rr = [(e - x) / risk for x in levels if x < e]
    x = (e - extreme) / risk
    if r.live:
        i = next((i for i, q in enumerate(rr) if q >= 1), None)
        if i is None or rr[i] > 10:
            return None
        t2 = next((q for q in rr[i + 1:] if 2 <= q <= 10), None)
        behind = next((q for q in rr[i:] if 2 <= q <= 10), None)
        if 1 <= x < rr[i] and behind:
            return [x, behind]
        return [rr[i]] + ([t2] if t2 else [])
    if not r.min_rr <= x <= 10:
        return None
    t2 = next((q for q in rr if q >= 2 and q > x), None)
    if t2 is not None and t2 <= 10:
        return [x, t2]
    return [x] if r.single_ok else None


def scan(args):
    sym, (ltf, htf), m15, r = args
    ts, close4 = ltf.ts.to_numpy(), (htf.ts + H4_MS).to_numpy()
    hc = htf.close.to_numpy(float)
    f4, s4, a4 = ema(htf.close, 20).to_numpy(), ema(htf.close, 50).to_numpy(), atr(htf, 14).to_numpy()
    f1, s1, a1 = ema(ltf.close, 20).to_numpy(), ema(ltf.close, 50).to_numpy(), atr(ltf, 14).to_numpy()
    raw = ltf.close.to_numpy(float)
    mt = m15.ts.to_numpy()
    rows = []
    for long in (False, True):
        s = -1 if long else 1
        o, h, l, c = flip(ltf, long)
        o4, h4, l4, c4 = flip(htf, long)
        _, mh, ml, mc = flip(m15, long)
        body = 0 if r.live else r.ob_body
        found = {"1h": blocks(o, h, l, c, a1, body), "4h": blocks(o4, h4, l4, c4, a4, body)}
        piv = np.flatnonzero((swing_highs if long else swing_lows)(htf["high" if long else "low"], SWING).to_numpy())
        level = c4 if (r.tp_close and not r.live) else l4
        last, used = -99, {}
        for t in range(200, len(c) - 25):
            a, end = a1[t], ts[t] + HOUR
            k = np.searchsorted(close4, end, side="right") - 1
            if k < WARM or not a > 0 or not ATR_PCT[0] <= a / raw[t] * 100 <= ATR_PCT[1] or t - last < 12:
                continue
            if not (hc[k] * s < f4[k] * s < s4[k] * s) or abs(f4[k] - s4[k]) < 0.5 * a4[k] or c[t] >= s4[k] * s:
                continue
            win = 30 if r.live else r.window
            pk = t - win + 1 + int(np.argmin(l[t - win + 1:t + 1]))
            age = t - pk
            if age < (3 if r.live else r.min_age):
                continue
            start, info = max(pk + 1, t - 2), {}
            if r.engulf and not r.live:
                got = engulfing(r, o, h, l, c, t, a, pk)
                if got is None:
                    continue
                start, info = got
            elif not reaction(o, h, l, c, t, a, age):
                continue
            e = c[t]
            if r.live or r.below_ema:
                if not (e < f1[t] * s < s1[t] * s) or (r.live and abs(raw[t] - f1[t]) > a):
                    continue
            if r.between and e >= s1[t] * s:
                continue
            if not r.live:
                if r.push and not r.engulf and not (c[max(pk + 1, t - 6):t] - o[max(pk + 1, t - 6):t] >= r.push * a).any():
                    continue
                if r.flat and abs(f1[t] - s1[t]) < 0.2 * a and age > r.flat_age:
                    continue
            ext = h[pk:t + 1].max()
            live4 = [b for b in found["4h"] if k - 60 <= b[1] <= k < b[2]]
            live1 = [b for b in found["1h"] if t - 120 <= b[1] <= pk and t < b[2]]
            hit = None
            for tf in (("4h", "1h") if r.live else r.frames):
                for i, _, _, near, far in reversed(live4 if tf == "4h" else live1):
                    top = (h[pk + 1:t + 1] if r.live else h[start:t + 1]).max()
                    if c[pk + 1:t + 1].max() > far or top < near - (0 if r.live else (r.gap or 0) * a):
                        continue
                    n, depth = visits(h, l, c, pk, t, near, a, r.gap or 0)
                    edge = far
                    if not r.live:
                        if r.reach is not None and near - e > r.reach * a:
                            continue
                        if r.visits and n > r.visits:
                            continue
                        if r.weak and tf == "1h" and depth and (depth[-1] < 0.5 or (len(depth) > 1 and depth[-2] - depth[-1] >= 0.2)):
                            parent = next((b for b in live4 if b[3] <= near and far <= b[4]), None)
                            if parent is None:
                                continue
                            edge = parent[4]
                        key = (tf, i)
                        if r.one_loss and key in used and (used[key][0] <= -0.999 or end < used[key][1]):
                            continue
                    hit = (tf, i, n, depth, edge, near)
                    break
                if hit:
                    break
            if hit is None and r.gap is not None:
                continue
            tf, i, n, depth, edge, near = hit or ("-", -1, 0, [], ext, np.nan)
            first = n <= 1 or edge != (h[i] if tf == "1h" else h4[i] if tf == "4h" else edge)
            stop = (max(ext, edge) if not r.live and r.sl_far and first else ext) + 0.5 * a
            if r.fixed_rr:
                stop = edge + 0.5 * a
            risk = stop - e
            if not 0.5 <= risk / a <= r.max_sl:
                continue
            idx = piv[(piv + SWING <= k) & (piv >= k - 399)]
            lv = sorted({level[q] for q in idx if level[q] < e}, reverse=True)[:3]
            tps = [r.fixed_rr] if r.fixed_rr else targets(r, e, risk, l[pk] if r.live or not r.tp_close else c[pk], lv)
            if not tps:
                continue
            m = int(np.searchsorted(mt, end))
            if m + HOLD_M15 >= len(mt) or mt[m] != end:
                continue
            gross, out, how, mfe, mae = simulate(e, risk, tps, mh, ml, mc, m, r.manage)
            last = t
            used[(tf, i)] = (gross, mt[out])
            rows.append(dict(sym=sym, ts=int(end), side="LONG" if long else "SHORT", tf=tf, visit=n, age=age,
                             depth=depth[-1] if depth else np.nan, entry=abs(e), stop=abs(stop), sl_atr=risk / a,
                             rr1=tps[0], tps=len(tps), gross=gross, r=gross - FEE * abs(e) / risk,
                             exit_ts=int(mt[out]) + 900_000, how=how, mfe=mfe, mae=mae, atr_pct=a / raw[t] * 100,
                             tp1=abs(e - tps[0] * risk), tp2=abs(e - tps[1] * risk) if len(tps) > 1 else np.nan,
                             swept=bool(ext >= stop), near=abs(near), ema_gap=abs(f1[t] - s1[t]) / a, rr2=tps[1] if len(tps) > 1 else np.nan, **info))
    return rows


def load():
    d = Path(os.environ["RESEARCH_DIR"])
    return pickle.loads((d / "data.pkl").read_bytes()), pickle.loads((d / "m15.pkl").read_bytes())


def replay(rules, data, m15, pool):
    rows = pool.map(scan, [(s, data[s], m15[s], rules) for s in data])
    return pd.DataFrame([x for r in rows for x in r])


def summary(name, d, mid):
    if d.empty:
        return print(f"{name:34s} n=0")
    day = d.r.groupby(d.ts // 86_400_000).agg(["sum", "count"])
    se = np.sqrt(((day["sum"] - d.r.mean() * day["count"]) ** 2).sum()) / len(d)  # clustered by day
    cum = d.sort_values("ts").r.cumsum()
    a, b = d.r[d.ts < mid], d.r[d.ts >= mid]
    print(f"{name:34s} n={len(d):4d} win {(d.r > 0).mean():4.0%} net {d.r.mean():+.3f} ±{se:.3f} | halves {a.mean():+.3f} {b.mean():+.3f}"
          f" | total {d.r.sum():+6.1f} DD {(cum.cummax() - cum).max():4.1f} | SL {d.sl_atr.median():.2f} ATR", flush=True)


def main():
    data, m15 = load()
    any_ = next(iter(data.values()))[0].ts
    mid = (any_.iloc[200] + any_.iloc[-1]) / 2
    base = Rules()
    with Pool() as pool:
        def go(name, r):
            d = replay(r, data, m15, pool)
            summary(name, d, mid)
            return d
        go("LIVE rules (f6c52f6)", Rules(live=True))
        go("PLAN, previous reaction rule", Rules(engulf=False))
        new = go("PLAN, engulfing reaction", base)
        print("\nBy group")
        for col in ("side", "tf", "closed", "case", "middle", "visit", "tps"):
            for v, g in new.groupby(col):
                summary(f"  {col}={v}", g, mid)
        print("\nOne rule removed or changed")
        for name, kw in {
            "swallow measured by close": dict(by_close=True), "swallow 50%": dict(swallow=0.5), "swallow 70%": dict(swallow=0.7),
            "no wick / higher high rule": dict(wick=None), "long body >= 0.3": dict(long_body=0.3), "long body >= 0.7": dict(long_body=0.7),
            "block not required": dict(gap=None, reach=None), "sideways allowed": dict(flat=False),
            "weak H1 blocks allowed": dict(weak=False), "TP at wicks": dict(tp_close=False), "SL up to 4 ATR": dict(max_sl=4.0),
        }.items():
            go("  " + name, replace(base, **kw))


if __name__ == "__main__":
    main()
