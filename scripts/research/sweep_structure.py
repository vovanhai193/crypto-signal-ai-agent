"""Are the liquidity-sweep building blocks right? Same live rules (volume >= 1.7x,
weekday, SL 0.5-3.5 ATR, live SL/TP/management), one block changed at a time:
which pools, which candle is the sweep, how deep, which M15 structure breaks.
`placebo`: the real pools with their level moved 0.5-1.5 ATR H4 at random, so the
location means nothing; a method that reads liquidity must beat it.

Exploratory: every period here has been looked at before.

  uv run python -m scripts.research.sweep_structure run|report
"""

from __future__ import annotations

import sys
from dataclasses import replace
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_smc as X
from toolkit import liquidity as L

OUT = X.OUT.with_name("structure_events.pkl")
CFG, LQ, METHOD = X.CFG, X.LQ, X.METHOD

# name: pools, sweep timeframe (ms), CHoCH fractal, CHoCH window (M15 bars)
BASE = dict(pools="live", tf=L.H1_MS, fractal=2, window=16)
VARIANTS = {
    "LIVE": {}, "placebo 1": {"pools": "placebo1"}, "placebo 2": {"pools": "placebo2"}, "placebo 3": {"pools": "placebo3"},
    "swing H4 ±3 only": {"pools": 3}, "swing H4 ±5 only": {"pools": 5}, "swing H4 ±10 only": {"pools": 10},
    "swing D1 ±2 only": {"pools": "d1"}, "day only": {"pools": "day"}, "week only": {"pools": "week"},
    "FVG H4 near edge": {"pools": "fvg4_near"}, "FVG H4 middle": {"pools": "fvg4_mid"}, "FVG H4 far edge": {"pools": "fvg4_far"},
    "FVG H1 near edge": {"pools": "fvg1_near"}, "FVG H1 middle": {"pools": "fvg1_mid"}, "FVG H1 far edge": {"pools": "fvg1_far"},
    "sweep candle M15": {"tf": L.M15_MS}, "sweep candle M30": {"tf": 2 * L.M15_MS}, "sweep candle H4": {"tf": L.H4_MS},
    "CHoCH swing ±4": {"fractal": 4}, "CHoCH swing ±8": {"fractal": 8}, "CHoCH swing ±4, 8h": {"fractal": 4, "window": 32},
}


def make_pools(kind, d, side, rng):
    h4, h1 = d["h4"], d["h1"]
    if isinstance(kind, int):
        return L.find_pools(h4, side, swing=kind)
    if isinstance(kind, str) and kind.startswith("fvg"):
        return fvg_pools(h4 if kind[3] == "4" else h1, side, kind[5:], L.H4_MS if kind[3] == "4" else L.H1_MS)
    if kind == "d1":
        d1 = R._agg(d["m15"], R.DAY)
        # find_pools stamps confirmation as H4 bars: restate it for daily bars
        return [replace(p, confirmed_ts=int(d1.ts.iloc[p.bar + 2] + R.DAY), max_age_h4=180, kind="d1")
                for p in L.find_pools(d1, side, swing=2)]
    period = L.period_pools(h1, side)
    if kind in ("day", "week"):
        return [p for p in period if p.kind == kind]
    pools = L.find_pools(h4, side, swing=LQ.pool_swing) + period
    if kind == "live":
        return pools
    _, h, l, c = L.oriented(h4, side)
    a, ts4 = L._atr(h, l, c), h4.ts.to_numpy(np.int64)
    out = []
    for p in pools:
        k = max(0, L._h4_last_closed(ts4, p.confirmed_ts))
        out.append(replace(p, level=p.level + float(rng.choice([-1, 1]) * rng.uniform(0.5, 1.5) * a[k])))
    return out


def fvg_pools(f, side, edge, bar_ms, min_atr=0.3):
    """Fair value gaps >= min_atr ATR of their timeframe as levels: price comes
    back into the gap (SHORT space: a bearish gap above) and an H1 bar closes
    back below the near edge / the middle / the far edge. Alive 10 days."""
    _, h, l, c = L.oriented(f, side)
    a, ts = L._atr(h, l, c), f.ts.to_numpy(np.int64)
    out = []
    for i in range(20, len(h)):
        lo, hi = h[i], l[i - 2]
        if hi - lo >= min_atr * a[i]:
            level = {"near": lo, "mid": (lo + hi) / 2, "far": hi}[edge]
            out.append(L.Pool(i, float(level), int(ts[i]), int(ts[i] + bar_ms), 0, "fvg", 60))
    return out


def one(item):
    era, coin = item
    d = X.load(era, coin)
    if d is None:
        return []
    m15, h1, h4 = d["m15"], d["h1"], d["h4"]
    arr = R._m15_arrays(m15)
    ts15, ts1, ts4 = arr["ts"], h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    frames = {L.H1_MS: h1, L.M15_MS: m15, L.H4_MS: h4, 2 * L.M15_MS: _agg30(m15)}
    rows = []
    for side in ("SHORT", "LONG"):
        _, h, l, c = L.oriented(m15, side)
        _, h1h, h1l, h1c = L.oriented(h1, side)
        a1 = L._atr(h1h, h1l, h1c)
        _, H, Lo, C = L.oriented(h4, side)
        a4 = L._atr(H, Lo, C)
        for name, change in VARIANTS.items():
            v = {**BASE, **change}
            f, tf = frames[v["tf"]], v["tf"]
            fo, fh, _, fc = L.oriented(f, side)
            fts, vol = f.ts.to_numpy(np.int64), f.volume
            rel = (vol / vol.shift(1).rolling(20).median()).to_numpy()
            pools = make_pools(v["pools"], d, side, np.random.default_rng([len(name), ord(name[-1]), *coin.encode()]))
            for sw in L.find_sweeps(f, pools, side, max_age_h4=LQ.pool_max_age_htf):
                j = sw.h1
                end = int(fts[j] + tf)
                k1 = int(np.searchsorted(ts1, end - L.H1_MS, side="right")) - 1
                if k1 < 720 or not rel[j] >= LQ.min_sweep_volume or L.is_weekend(int(fts[j])) \
                        or (era == "old" and end >= X.OLD_END):
                    continue
                depth = (fh[j] - sw.pool.level) / a1[k1]
                k4 = L._h4_last_closed(ts4, end)
                if depth > LQ.max_depth_atr or not CFG.screener.min_atr_pct <= a4[k4] / abs(C[k4]) * 100 <= CFG.screener.max_atr_pct:
                    continue
                ch = L.find_choch(m15, end, sw.pool.level, sw.extreme, side, fractal=v["fractal"], window=v["window"])
                if ch is None or ch.m15 + 5 >= len(ts15):
                    continue
                s = ch.m15 + 1
                wick = float(fh[j] - max(fo[j], fc[j]))
                stop = L.review_stop(ch.extreme, {"atr_h1": a1[k1], "wick": wick, "wick_atr": wick / a1[k1]}, LQ)
                entry = float(c[s - 1])
                if not 0.5 <= (stop - entry) / a1[k1] <= 3.5:
                    continue
                lv = L.opposite_levels(h4, side, int(ts15[s]), swing=LQ.pool_swing, count=4)
                t = L.review_targets(entry, stop, lv, LQ, CFG.risk.min_rr, CFG.risk.max_rr)
                p = lambda x: L.real_price(x, side)  # noqa: E731
                res = R.score(side, p(entry), p(stop), [p(x) for x in t["take_profits"]], METHOD.management, arr, s,
                              METHOD.expire_after_bars, p(sw.pool.level))
                rows.append(dict(v=name, era=era, sym=coin, side=side, ts=int(ts15[s]), pool_key=f"{sw.pool.kind}{sw.pool.bar}",
                                 kind=sw.pool.kind, number=sw.number, depth=float(depth), age=sw.pool_age_h4,
                                 choch_leg=float((ch.extreme - ch.level) / a1[k1]), sl=float((stop - entry) / a1[k1]),
                                 room=t["room_r"], **{f"mkt_{k}": x for k, x in res.items()}))
    return rows


def _agg30(m):
    g = m.assign(b=m.ts // (2 * L.M15_MS) * (2 * L.M15_MS)).groupby("b")
    d = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), volume=("volume", "sum"))
    return d[g.size() == 2].rename_axis("ts").reset_index()


def run() -> None:
    items = [("hist", c) for c in R._coins()] + [("old", f.stem) for f in sorted(X.OLD_RAW.glob("*.pkl"))]
    items += [("recent", k.split("/")[0]) for k in pd.read_pickle(X.RECENT)]
    with Procs(maxtasksperchild=8) as procs:
        rows = [x for r in procs.imap_unordered(one, items) for x in r]
    pd.DataFrame(rows).to_pickle(OUT)
    print(len(rows), "->", OUT)


def report() -> None:
    ev = pd.read_pickle(OUT)

    def four(d):
        yield from X.periods(d)
        yield "rec", d[d.era == "recent"]

    def dd(d):
        return pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in d.groupby("era")])

    print("R per trade after fees; setups a week")
    for name in VARIANTS:
        d = dd(ev[ev.v == name])
        cells = " | ".join(f"{p} {len(g) / w:5.1f}/wk {g.mkt_r.mean():+.3f}" for (p, g), w in zip(four(d), (52, 52, 100, 19.5)))
        fast = ((d.mkt_mfe < 0.5) & (d.mkt_how == "STOP")).mean()
        print(f"{name:20s} {cells} | all {d.mkt_r.mean():+.3f}±{R.se_by_day(d.mkt_r, d.ts):.3f} gross {d.mkt_gross.mean():+.3f} "
              f"wrong at once {fast:.0%}")
    pl = pd.concat([dd(ev[ev.v == f"placebo {i}"]) for i in (1, 2, 3)])
    a, b = X.diff(dd(ev[ev.v == "LIVE"]), pl)
    print(f"LIVE - placebo: {a:+.3f}±{b:.3f}")
    d = dd(ev[ev.v == "LIVE"]).reset_index(drop=True)
    print("\nwithin LIVE: group vs the rest")
    for name, m in {"depth < 0.05 ATR H1": d.depth < 0.05, "depth < 0.1": d.depth < 0.1, "depth 0.1-0.5": d.depth.between(0.1, 0.5),
                    "depth > 0.5": d.depth > 0.5, "sweep no. >= 2": d.number >= 2, "sweep no. >= 3": d.number >= 3,
                    "swing pool older than 5 days": (d.kind == "swing") & (d.age > 30),
                    "broken M15 leg < 1 ATR H1": d.choch_leg < 1, "SL > 2.5 ATR": d.sl > 2.5,
                    "room to pool < 0.5R": d.room < 0.5}.items():
        r = [(p, int(m[g.index].sum()), *X.diff(g[m[g.index]], g[~m[g.index]])) for p, g in four(d)]
        ok = [z for z in r if z[3] == z[3]]
        w = np.array([z[3] ** -2 for z in ok])
        mean, se = float((w * [z[2] for z in ok]).sum() / w.sum()), float(w.sum() ** -0.5)
        print(f"{name:30s} share {m.mean():4.0%} " + " | ".join(f"{p} Δ{x:+.3f}" for p, _, x, _ in r) + f" | all Δ{mean:+.3f}±{se:.3f}")


if __name__ == "__main__":
    {"run": run, "report": report}[sys.argv[1]]()
