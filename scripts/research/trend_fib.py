"""trend-pullback replay of 2026-12-19 (docs/research/trend-fib.md), 2y / 64 coins:
the EMA-gap gate (`trend_strength`) at 0.7 vs lower, and whether a lower gate works
if the touched block must also sit at fib 0.5-0.618 of the impulse
(toolkit.market.ob_fib, the live fact) or on an old swing high/low (S/R flip).

Events = review_replay.trend_events, plus the gate's value and these facts.
Mechanical, no LLM; same data, splits and statistics as review_replay.

  uv run python -m scripts.research.trend_fib events   # ~8 min, cached per coin
  uv run python -m scripts.research.trend_fib report
"""
import sys
from pathlib import Path
from multiprocessing import Pool
import numpy as np, pandas as pd
import scripts.research.review_replay as rr
from toolkit.indicators import swing_highs, swing_lows
from toolkit.market import ob_fib

OUT = rr.OUT / "trend_fib_parts"
_orig = rr._trend_at
IMPULSE = (24, 48, 96)  # H1 bars before the trend extreme to find the impulse start
TOL = 0.25              # ATR H1 tolerance around the OB for an old level

def facts(side, ltf_df, htf_df, g):
    ob, leg = g.get("order_block_touch"), g.get("pullback_leg")
    if ob is None or leg is None:
        return {}
    long = side == "LONG"
    peak = len(ltf_df) - 1 - leg["bars_since_trend_extreme"]
    ext = leg["trend_extreme"]
    a = float((ltf_df.high - ltf_df.low).iloc[-14:].mean())  # rough ATR H1, tolerance only
    out = {}
    for n in IMPULSE:
        w = ltf_df.iloc[max(0, peak - n):peak + 1]
        start = float(w.low.min() if long else w.high.max())
        f = ob_fib(ltf_df, side, leg, ob, n, (0.5, 0.618))
        if f is None:
            continue
        out[f"fib_ok_{n}"] = f["in_zone"]
        out[f"ob_fib_mid_{n}"] = (f["ob_fib_near"] + f["ob_fib_far"]) / 2
        out[f"depth_{n}"] = f["pullback_depth"]
        out[f"impulse_atr_{n}"] = abs(ext - start) / a if a else np.nan
    lo, hi = ob["low"] - TOL * a, ob["high"] + TOL * a
    for name, df, k, end in (("h1", ltf_df, 5, peak - 5), ("h4", htf_df, 3, None)):
        col = df.high if long else df.low
        mask = (swing_highs if long else swing_lows)(col, k)
        pts = col[mask]
        if end is not None:
            pts = pts[pts.index < df.index[max(end, 0)]]
        else:
            peak_ts = pd.Timestamp(leg["trend_extreme_ts"], unit="s", tz="UTC")
            pts = pts[df.timestamp[pts.index] + pd.Timedelta(hours=4 * k) < peak_ts]
        pts = pts[(pts < ext) if long else (pts > ext)]
        out[f"flip_{name}"] = bool(((pts >= lo) & (pts <= hi)).any())
    return out

def _trend_at(*a):
    a = list(a); cap = {}
    rf, snap = a[12], a[11]
    def wrap(*x, **k):
        r = rf(*x, **k); cap["ts"] = r["trend_strength"]; return r
    def wsnap(*x, **k):
        r = snap(*x, **k); cap["g"] = r; return r   # last call = new CFG
    a[12], a[11] = wrap, wsnap
    rows = _orig(*a)
    for r in rows:
        r["gap"] = cap["ts"]["htf_ema_gap_atr"]; r["from_ema"] = cap["ts"]["close_to_htf_ema_fast_atr"]
        r.update(facts(a[2], a[5], a[4], cap["g"]))
    return rows
rr._trend_at = _trend_at

def one(coin):
    p = OUT / f"{coin}.pkl"
    if p.exists():
        return pd.read_pickle(p)
    df = pd.DataFrame(rr.trend_events(coin))
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_pickle(p)
    return df

def report():
    ev = pd.concat([pd.read_pickle(p) for p in OUT.glob("*.pkl")], ignore_index=True)
    ev = rr._recompute_crowding(ev)
    ok = lambda *cs: np.logical_and.reduce([ev[c].fillna(False).astype(bool) for c in cs])
    base = ev.touched_new.astype(bool).to_numpy() & ok("c_reaction", "c_volatility", "c_not_crowded") \
        & (ev.new_sl_atr <= 3.5).to_numpy() & (ev.from_ema <= 2.2).to_numpy()
    col = "new_review"
    go = lambda name, m: rr.line(name, rr.dedupe(ev[m], col, hours=rr.CFG.signals.dedupe_hours), col)
    g7, g4 = (ev.gap >= 0.7).to_numpy(), (ev.gap >= 0.4).to_numpy()
    band = ev.gap.between(0.4, 0.7, inclusive="left").to_numpy()
    b = lambda c: ev[c].fillna(False).astype(bool).to_numpy()
    print(f"share of base events: fib48 {b('fib_ok_48')[base].mean():.0%}, flip_h1 {b('flip_h1')[base].mean():.0%}, "
          f"flip_h4 {b('flip_h4')[base].mean():.0%}")
    print("\ntrend-pullback CHOSEN rules, H1 close entry, fee 0.1%, R/trade ± SE by day")
    go("A. live: gap >= 0.7", base & g7)
    go("B. gap >= 0.4", base & g4)
    for n in IMPULSE:
        go(f"C. gap >= 0.4 + OB in fib 0.5-0.618 (impulse {n} H1)", base & g4 & b(f"fib_ok_{n}"))
    go("D. gap >= 0.4 + OB on old H1 swing", base & g4 & b("flip_h1"))
    go("E. gap >= 0.4 + OB on old H4 swing", base & g4 & b("flip_h4"))
    go("F. gap >= 0.4 + (fib48 OR old H1/H4 swing)", base & g4 & (b("fib_ok_48") | b("flip_h1") | b("flip_h4")))
    go("G. gap >= 0.4 + fib48 AND old H1/H4 swing", base & g4 & b("fib_ok_48") & (b("flip_h1") | b("flip_h4")))
    print("\nSplit: gap >= 0.7 kept as is, gap 0.4-0.7 only with the extra filter")
    go("H. 0.7, OR 0.4-0.7 + fib48", base & (g7 | band & b("fib_ok_48")))
    go("I. 0.7, OR 0.4-0.7 + old H1/H4 swing", base & (g7 | band & (b("flip_h1") | b("flip_h4"))))
    go("J. 0.7, OR 0.4-0.7 + (fib48 OR swing)", base & (g7 | band & (b("fib_ok_48") | b("flip_h1") | b("flip_h4"))))
    print("\nThe filter alone, on top of the live 0.7 gate")
    go("K. 0.7 + fib48", base & g7 & b("fib_ok_48"))
    go("L. 0.7 + old H1/H4 swing", base & g7 & (b("flip_h1") | b("flip_h4")))
    print("\nOnly the added band (gap 0.4-0.7)")
    go("  band, all", base & band)
    go("  band + fib48", base & band & b("fib_ok_48"))
    go("  band, NOT fib48", base & band & ~b("fib_ok_48"))
    go("  band + old swing", base & band & (b("flip_h1") | b("flip_h4")))
    go("  band, NOT old swing", base & band & ~(b("flip_h1") | b("flip_h4")))
    print("\nPullback depth (impulse 48), gap >= 0.4")
    d = ev.depth_48
    for lo, hi in ((0, .382), (.382, .5), (.5, .618), (.618, .786), (.786, 10)):
        go(f"  depth {lo:.3f}-{hi:.3f}", base & g4 & d.between(lo, hi, inclusive="left").fillna(False).to_numpy())

if __name__ == "__main__":
    if sys.argv[1] == "one":
        print(pd.DataFrame(one(sys.argv[2])).filter(regex="fib|flip|depth|gap").describe().T.round(2)); sys.exit()
    if sys.argv[1] == "events":
        with Pool(maxtasksperchild=4) as P:
            for i, _ in enumerate(P.imap_unordered(one, rr._coins()), 1): print(i, flush=True)
        sys.exit()
    report()
