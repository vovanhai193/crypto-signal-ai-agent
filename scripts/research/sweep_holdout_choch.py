"""One-shot holdout check (run 2026-12-19, see docs/research/liquidity-sweep.md section 4).

  uv run python -m scripts.research.sweep_holdout_choch
"""
# One-shot holdout check of a hypothesis fixed BEFORE running:
# trades whose CHoCH came > 4 M15 bars after the sweep hour beat those with <= 4.
from multiprocessing import Pool as Procs
import numpy as np, pandas as pd
from scripts.research.liquidity_sweep import Rules, load, se_by_day
from scripts.research import sweep_anatomy as A
from toolkit import liquidity as L

if __name__ == "__main__":
    for name, holdout in (("DEV+VAL (seen)", False), ("HOLDOUT 2026-07..12 (first look)", True)):
        data = load(holdout)
        b = data["BTC/USDT:USDT"][2]
        btc = (b["ts"].to_numpy(np.int64) + L.H4_MS, b["close"].to_numpy(float))
        with Procs() as p:
            out = p.map(A.scan, [(s, data[s], btc, Rules()) for s in data])
        d = pd.DataFrame([x for rows in out for x in rows])
        cat = A.category(d)
        print(f"\n{name}: {len(data)} coins, {len(d)} trades, net {d.r.mean():+.3f}")
        for label, g in (("CHoCH <= 4 bars", d[d.choch_bars <= 4]), ("CHoCH > 4 bars", d[d.choch_bars > 4])):
            c = cat[g.index]
            print(f"  {label:16s} n={len(g):5d} net {g.r.mean():+.3f} ±{se_by_day(g.r, g.ts):.3f} win {(g.r>0).mean():.0%}"
                  f"  wrong-from-entry {(c=='C wrong from entry').mean():.0%}  stop-hunted {(c=='A stop hunted').mean():.0%}")
