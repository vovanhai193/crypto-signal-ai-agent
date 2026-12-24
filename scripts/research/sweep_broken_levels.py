"""Do H4 lows/highs that price already broke belong among liquidity-sweep's
opposite levels (TP2, "support very near")? DOGE #68, 2026-12-24: the "support"
0.05075 was a low of 21/11 that price had closed through weeks before.

Same events, stops, first target and exits as live; only the list of levels
changes. Decided before the first run: the rule to adopt is "no later H4 close
beyond the level" unless it is worse than live by more than one standard error.

  uv run python -m scripts.research.sweep_broken_levels run|report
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

OUT = X.OUT.with_name("broken_levels_events.pkl")
CFG, LQ, METHOD = X.CFG, X.LQ, X.METHOD
VARIANTS = ("LIVE", "not closed through", "not traded through")


def levels(l, c, last: int, swing: int, how: str, count: int = 4) -> list[float]:
    """SHORT space: opposite_levels, minus the lows price went through since."""
    out = set()
    for i in range(last - swing, max(swing, last - 200) - 1, -1):
        if l[i] != l[i - swing:i + swing + 1].min() or l[i] >= c[last]:
            continue
        after = {"LIVE": None, "not closed through": c, "not traded through": l}[how]
        if after is None or after[i + 1:last + 1].min() >= l[i]:
            out.add(float(l[i]))
    return sorted(out, reverse=True)[:count]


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
        _, _, _, c = L.oriented(m15, side)
        fo, fh, fl, fc = L.oriented(h1, side)
        a1 = L._atr(fh, fl, fc)
        _, H, Lo, C = L.oriented(h4, side)
        a4 = L._atr(H, Lo, C)
        for sw in L.find_sweeps(h1, S.all_pools(h4, h1, side, CFG), side, max_age_h4=LQ.pool_max_age_htf):
            j = sw.h1
            end = int(ts1[j] + L.H1_MS)
            if j < 720 or not rel[j] >= LQ.min_sweep_volume or L.is_weekend(int(ts1[j])) or sw.depth_atr > LQ.max_depth_atr \
                    or (era == "old" and end >= X.OLD_END):
                continue
            k4 = L._h4_last_closed(ts4, end)
            if not CFG.screener.min_atr_pct <= a4[k4] / abs(C[k4]) * 100 <= CFG.screener.max_atr_pct:
                continue
            ch = L.find_choch(m15, end, sw.pool.level, sw.extreme, side, fractal=LQ.choch_fractal,
                              window=LQ.choch_window_bars, break_atr=LQ.choch_break_atr)
            if ch is None or ch.m15 + 5 >= len(ts15):
                continue
            s = ch.m15 + 1
            wick = float(fh[j] - max(fo[j], fc[j]))
            stop = L.review_stop(ch.extreme, {"atr_h1": a1[j], "wick": wick, "wick_atr": wick / a1[j]}, LQ)
            entry = float(c[s - 1])
            if not 0.5 <= (stop - entry) / a1[j] <= 3.5:
                continue
            last = int(np.searchsorted(ts4, int(ts15[s]) - L.H4_MS, side="right")) - 1
            if last < 2 * LQ.pool_swing:
                continue
            p = lambda x: L.real_price(x, side)  # noqa: E731
            for how in VARIANTS:
                lv = levels(Lo, C, last, LQ.pool_swing, how)
                if how == "LIVE":
                    assert lv == L.opposite_levels(h4, side, int(ts15[s]), swing=LQ.pool_swing, count=4)
                if how == "not closed through":  # live since 2026-12-25
                    assert lv == L.opposite_levels(h4, side, int(ts15[s]), swing=LQ.pool_swing, count=4, standing_only=True)
                t = L.review_targets(entry, stop, lv, LQ, CFG.risk.min_rr, CFG.risk.max_rr)
                res = R.score(side, p(entry), p(stop), [p(x) for x in t["take_profits"]], METHOD.management, arr, s,
                              METHOD.expire_after_bars, p(sw.pool.level))
                if res:
                    rows.append(dict(v=how, era=era, sym=coin, side=side, ts=int(ts15[s]), sweep=end,
                                     pool_key=f"{sw.pool.kind}{sw.pool.bar}", entry=entry, room=t["room_r"],
                                     tps=len(t["take_profits"]), rr=t["rr"], **{f"mkt_{k}": x for k, x in res.items()}))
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
    key = ["era", "sym", "side", "sweep", "pool_key"]
    # one entry list for all variants (deduped on the live exits), so the same trades are compared
    keep = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in ev[ev.v == "LIVE"].groupby("era")])[key]
    base = ev[ev.v == "LIVE"].merge(keep, on=key).drop_duplicates(key).set_index(key)
    four = lambda d: [*X.periods(d), ("rec", d[d.era == "recent"])]  # noqa: E731
    for v in VARIANTS:
        d = ev[ev.v == v].merge(keep, on=key).drop_duplicates(key)
        cells = " | ".join(f"{p} n={len(g)} {g.mkt_r.mean():+.3f}" for p, g in four(d))
        near = d.room < LQ.conf_room_r
        print(f"{v:20s} {cells} | all {d.mkt_r.mean():+.4f}±{R.se_by_day(d.mkt_r, d.ts):.3f} | 2 TP {(d.tps == 2).mean():.0%}"
              f" | near level {near.mean():.0%}: {d[near].mkt_r.mean():+.3f} vs {d[~near].mkt_r.mean():+.3f} (Δ±{X.diff(d[near], d[~near])[1]:.3f})")
        x = d.set_index(key).join(base[["mkt_r", "rr"]].add_suffix("_l"))
        ch = x[(x.rr - x.rr_l).abs() > 1e-9]
        dl = x.mkt_r - x.mkt_r_l
        print(f"{'':20s} Δ vs live, same trades {dl.mean():+.4f}±{R.se_by_day(dl, x.ts):.4f}; targets changed on {len(ch)} ({len(ch) / len(x):.0%})"
              + (f", there {(ch.mkt_r - ch.mkt_r_l).mean():+.3f}±{R.se_by_day(ch.mkt_r - ch.mkt_r_l, ch.ts):.3f}" if len(ch) else "")
              + " | " + " ".join(f"{p} {(g.mkt_r - g.mkt_r_l).mean():+.4f}" for p, g in four(x.reset_index())))


if __name__ == "__main__":
    {"run": run, "report": report}[sys.argv[1]]()
