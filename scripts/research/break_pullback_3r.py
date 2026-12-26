"""3R (and 4R) targets for break_pullback.py's setups and for liquidity-sweep with
the early CHoCH, same entries and stops, several holding times. Asked by the
trader on 2026-12-24 after 2R failed. Random entries: same coin, side and stop.

  uv run python -m scripts.research.break_pullback_3r
"""

from __future__ import annotations

import os
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import break_pullback as P
from scripts.research import review_replay as R
from scripts.research import sweep_choch_body as B
from scripts.research import sweep_smc as X
from shared.config import ManagementConfig
from toolkit import liquidity as L

BE = ManagementConfig(partials_one_tp=[], partials_two_tp=[], lock_at_r=1.5, lock_stop_r=0.0)  # stop to entry at 1.5R
PLANS = {"2R 48h": (2, P.FIXED, 192), "3R 48h": (3, P.FIXED, 192), "3R 72h": (3, P.FIXED, 288), "3R 7d": (3, P.FIXED, 672),
         "3R 7d, SL to entry at 1.5R": (3, BE, 672), "4R 7d": (4, P.FIXED, 672)}


def one(item):
    era, coin, ev = item
    d = X.load(era, coin)
    arr = R._m15_arrays(d["m15"])
    rng = np.random.default_rng(list(coin.encode()))
    rows = []
    for e in ev:
        s = int(np.searchsorted(arr["ts"], e["ts"]))
        z = s + int(rng.choice([-1, 1]) * rng.integers(96, 960))
        sign = 1 if e["side"] == "LONG" else -1
        row = {k: e[k] for k in ("setup", "era", "sym", "side", "ts", "pool_key", "like")} | {"live_r": e.get("live_r"), "live_out": e.get("live_out")}
        for tag, at, px in (("x", s, e["px"]), ("rnd", z, arr["c"][z - 1] if 1000 < z < len(arr["c"]) - 700 else None)):
            if px is None:
                continue
            risk = e["risk"] * px
            for name, (r, mg, hold) in PLANS.items():
                res = R.score(e["side"], px, px - sign * risk, [px + sign * r * risk], mg, arr, at, hold)
                if res:
                    row.update({f"{tag}_{name}_{k}": res[k] for k in ("r", "gross", "out", "how")})
        rows.append(row)
    return rows


def main() -> None:
    a = pd.read_pickle(P.OUT)
    a = a[a.n == 3].copy()
    a["setup"], a["px"], a["risk"], a["pool_key"] = "break+pullback " + a.trig, a.entry.abs(), (a.entry - a.stop) / a.entry.abs(), ""
    a["like"] = (a.depth >= .75) & (a.break_vol >= 2) & (a.trig_vol >= 1.5)
    b = pd.read_pickle(B.OUT)
    b = b[b.v == "body, newest, 0.1 ATR"].copy()
    b["setup"], b["px"], b["risk"], b["like"], b["live_r"], b["live_out"] = "sweep, early CHoCH", b.entry.abs(), b.sl_pct / 100, False, b.mkt_r, b.mkt_out
    ev = pd.concat([a, b])
    items = [(e, s, g.to_dict("records")) for (e, s), g in ev.groupby(["era", "sym"])]
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        d0 = pd.DataFrame([r for x in procs.imap_unordered(one, items) for r in x])
    cell = lambda x, t: f"{x.mean():+.3f}±{R.se_by_day(x, t):.3f}"  # noqa: E731
    for name, g in d0.groupby("setup"):
        sweep = name.startswith("sweep")
        print(f"\n== {name}")
        if sweep:
            d = pd.concat([R.dedupe(q, "live", per_pool=True) for _, q in g.groupby("era")])
            print(f"{'live plan':28s} " + " | ".join(f"{p} {q.live_r.mean():+.3f}" for p, q in [*X.periods(d), ("rec", d[d.era == "recent"])])
                  + f" | all {cell(d.live_r, d.ts)} n={len(d)}")
        for plan in PLANS:
            d = pd.concat([R.dedupe(q, f"x_{plan}", per_pool=sweep) for _, q in g.groupby("era")])
            r, how = d[f"x_{plan}_r"], d[f"x_{plan}_how"]
            like = d[d.like]
            print(f"{plan:28s} " + " | ".join(f"{p} {q[f'x_{plan}_r'].mean():+.3f}" for p, q in [*X.periods(d), ("rec", d[d.era == "recent"])])
                  + f" | all {cell(r, d.ts)} n={len(d)} target {(how == 'TP').mean():.0%} stop {(how == 'STOP').mean():.0%} expired {(how == 'EXPIRED').mean():.0%}"
                  + f" | vs random {cell((r - d[f'rnd_{plan}_r']).dropna(), d.ts)}"
                  + (f" | like PUMP n={len(like)} {cell(like[f'x_{plan}_r'], like.ts)}" if len(like) else ""))


if __name__ == "__main__":
    main()
