"""Two rules the trader asked for after STRK #102 (2026-12-30):
1. CHoCH: body breaks body AND wick breaks wick (the close may stay above the old wick).
3. The CHoCH must leave an internal FVG: a gap in the move from the sweep's extreme to the CHoCH, either
   complete at the CHoCH's close ("now") or made by the CHoCH candle itself, known one bar later ("wait").
2. The H1 sweep candle must leave a real rejection wick; without one it looks like a coming breakout.
Every other rule, stop, target and exit is the live one. All periods have been looked at before.

  uv run python -m scripts.research.sweep_rejection run|report|fvg
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_smc as X
from toolkit import liquidity as L
from toolkit import sweep as S

OUT = X.OUT.with_name("sweep_rejection_events.pkl")
CFG, LQ, METHOD = X.CFG, X.LQ, X.METHOD
CHOCH = {"live": (0.1, False), "body+wick": (0.1, True), "body+wick, no margin": (0.0, True)}
SWEEP = {
    "any wick (live)": lambda d: d.ratio >= 0,
    "wick >= 1/3 of candle": lambda d: d.ratio >= 1 / 3,
    "wick >= 1/2 of candle": lambda d: d.ratio >= 0.5,
    "wick >= body": lambda d: d.wick >= d.body,
    "closes in far half": lambda d: d.pos <= 0.5,
    "wick 1/3 + far half": lambda d: (d.ratio >= 1 / 3) & (d.pos <= 0.5),
    "wick >= 0.5 ATR": lambda d: d.wick >= 0.5,
}


def swing_lows(o, l, c, f: int) -> tuple[np.ndarray, np.ndarray]:
    """SHORT space: at each body swing low its body level and the lowest wick of its 2f+1 bars, else nan."""
    x = np.minimum(o, c)
    roll = lambda v: pd.Series(v).rolling(2 * f + 1, center=True).min().to_numpy()  # noqa: E731
    is_swing = x == roll(x)
    return np.where(is_swing, x, np.nan), np.where(is_swing, roll(l), np.nan)


def detect(ts, h, l, c, a, body, wick, start: int, pool: float, extreme: float, margin: float, need_wick: bool) -> L.Choch | None:
    f, lo = LQ.choch_fractal, max(LQ.choch_fractal, start - 48)
    for j in range(start, min(start + LQ.choch_window_bars, len(h))):
        extreme = max(extreme, h[j])
        if (ts[j] + L.M15_MS) % L.H1_MS == 0 and c[j] > pool:
            return None
        i = next((i for i in range(j - 1 - f, lo - 1, -1) if body[i] == body[i]), None)
        if i is not None and c[j] < body[i] - margin * a[j] and (not need_wick or l[j] < wick[i]):
            return L.Choch(m15=j, level=float(body[i]), extreme=float(extreme), bars=j - start + 1)
    return None


def leg_gap(h, l, a, start: int, j: int, upto: int) -> float:
    """Widest gap (M15 ATR) between the extreme of bars start..j and bar `upto`; 0 = none. As toolkit.liquidity.leg_fvg."""
    top = start + int(np.argmax(h[start:j + 1]))
    return max([0.0] + [float((l[i - 2] - h[i]) / a[j]) for i in range(max(2, top + 1), upto + 1)])


def one(item) -> list[dict]:
    era, coin = item
    d = X.load(era, coin)
    if d is None:
        return []
    m15, h1, h4 = d["m15"], d["h1"], d["h4"]
    arr = R._m15_arrays(m15)
    ts15, ts1, ts4 = arr["ts"], h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    rel = (h1.volume / h1.volume.shift(1).rolling(20).median()).to_numpy()
    rows = []
    for side in ("SHORT", "LONG"):
        o, h, l, c = L.oriented(m15, side)
        a15 = L._atr(h, l, c)
        fo, fh, fl, fc = L.oriented(h1, side)
        a1 = L._atr(fh, fl, fc)
        _, H, Lo, C = L.oriented(h4, side)
        a4 = L._atr(H, Lo, C)
        body, wicks = swing_lows(o, l, c, LQ.choch_fractal)
        for n, sw in enumerate(L.find_sweeps(h1, S.all_pools(h4, h1, side, CFG), side, max_age_h4=LQ.pool_max_age_htf)):
            j = sw.h1
            end = int(ts1[j] + L.H1_MS)
            if j < 720 or not rel[j] >= LQ.min_sweep_volume or L.is_weekend(int(ts1[j])) or sw.depth_atr > LQ.max_depth_atr \
                    or (era == "old" and end >= X.OLD_END):
                continue
            k4 = L._h4_last_closed(ts4, end)
            if not CFG.screener.min_atr_pct <= a4[k4] / abs(C[k4]) * 100 <= CFG.screener.max_atr_pct:
                continue
            start = int(np.searchsorted(ts15, end))
            wick, rng = float(fh[j] - max(fo[j], fc[j])), float(fh[j] - fl[j])
            def trade(ch, wait, name, now, late) -> list[dict]:
                s = ch.m15 + 1 + wait
                if wait and c[s - 1] > sw.pool.level:
                    return []
                stop = L.review_stop(ch.extreme, {"atr_h1": a1[j], "wick": wick, "wick_atr": wick / a1[j]}, LQ)
                entry = float(c[s - 1])
                if not 0.5 <= (stop - entry) / a1[j] <= 3.5:
                    return []
                lv = L.opposite_levels(h4, side, int(ts15[s]), swing=LQ.pool_swing, count=4)
                t = L.review_targets(entry, stop, lv, LQ, CFG.risk.min_rr, CFG.risk.max_rr)
                p = lambda x: L.real_price(x, side)  # noqa: E731
                res = R.score(side, p(entry), p(stop), [p(x) for x in t["take_profits"]], METHOD.management, arr, s,
                              METHOD.expire_after_bars, p(sw.pool.level))
                if res:
                    return [dict(v=name, wait=wait, gap_now=now, gap_late=late, era=era, sym=coin, side=side, ts=int(ts15[s]), sweep=end, bars=ch.bars,
                                     pool_key=f"{sw.pool.kind}{sw.pool.bar}", wick=wick / a1[j], ratio=wick / rng,
                                     body=abs(fc[j] - fo[j]) / a1[j], pos=(fc[j] - fl[j]) / rng,
                                     **{f"mkt_{k}": x for k, x in res.items()})]
                return []

            for name, (margin, need) in CHOCH.items():
                ch = detect(ts15, h, l, c, a15, body, wicks, start, sw.pool.level, sw.extreme, margin, need)
                if name == "live" and n % 20 == 0:
                    assert ch == L.find_choch(m15, end, sw.pool.level, sw.extreme, side, fractal=LQ.choch_fractal,
                                              window=LQ.choch_window_bars, break_atr=0.1)
                if ch is None or ch.m15 + 5 >= len(ts15):
                    continue
                now, late = (leg_gap(h, l, a15, start - 4, ch.m15, ch.m15 + k) for k in (0, 1))
                for wait in ((0, 1) if name == "body+wick" else (0,)):
                    rows += trade(ch, wait, name, now, late)
    return rows


def run() -> None:
    items = [("hist", c) for c in R._coins()] + [("old", f.stem) for f in sorted(X.OLD_RAW.glob("*.pkl"))]
    items += [("recent", k.split("/")[0]) for k in pd.read_pickle(X.RECENT)]
    with Procs(max(1, (os.cpu_count() or 4) - 3), maxtasksperchild=8) as procs:
        rows = [x for r in procs.imap_unordered(one, items) for x in r]
    pd.DataFrame(rows).to_pickle(OUT)
    print(len(rows), "->", OUT)


def report() -> None:
    ev = pd.read_pickle(OUT)
    for v in CHOCH:
        print("== CHoCH", v)
        for name, keep in SWEEP.items():
            x = ev[(ev.v == v) & (ev.wait == 0)]
            d = pd.concat([R.dedupe(g, "mkt", per_pool=True) for _, g in x[keep(x)].groupby("era")])
            four = [*X.periods(d), ("rec", d[d.era == "recent"])]
            cells = " | ".join(f"{p} {g.mkt_r.mean():+.3f}±{R.se_by_day(g.mkt_r, g.ts):.3f}" for p, g in four)
            print(f"{name:24s} n={len(d):5d} all {d.mkt_r.mean():+.3f}±{R.se_by_day(d.mkt_r, d.ts):.3f} win {(d.mkt_gross > 0).mean():.0%} bars {d.bars.median():.0f} | {cells}")


def fvg() -> None:
    """The third rule on top of the first two."""
    ev = pd.read_pickle(OUT)
    ev = ev[(ev.v == "body+wick") & (ev.ratio >= LQ.min_wick_ratio)]
    now, late = ev[ev.wait == 0], ev[ev.wait == 1]
    sets = {"no FVG rule": now, "without any FVG": now[now.gap_late <= 0]}
    for x in (0, 0.1, 0.25, 0.5):
        a, b = now[now.gap_now > x], late[(late.gap_now <= x) & (late.gap_late > x)]
        sets |= {f"now > {x} ATR": a, f"only after 1 bar > {x}": b, f"now or wait > {x}": pd.concat([a, b]).sort_values("ts")}
    for name, x in sets.items():
        d = pd.concat([R.dedupe(g, "mkt", per_pool=True) for _, g in x.groupby("era")])
        cells = " | ".join(f"{p} {g.mkt_r.mean():+.3f}" for p, g in [*X.periods(d), ("rec", d[d.era == "recent"])])
        print(f"{name:26s} n={len(d):5d} {d.mkt_r.mean():+.3f}±{R.se_by_day(d.mkt_r, d.ts):.3f} win {(d.mkt_gross > 0).mean():.0%} | {cells}")


if __name__ == "__main__":
    {"run": run, "report": report, "fvg": fvg}[sys.argv[1]]()
