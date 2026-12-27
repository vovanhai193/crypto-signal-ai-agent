"""The breakout-volume management in config/config.yaml, scored by the live code
(service/management.py) on the replay trades, against the numbers of exit_grid.py it was
chosen from. Fee 0.1% + funding; two trades per side and hour counted (Desk).

  uv run python -m scripts.research.breakout_live_exit    # needs exit_grid run; ~20 s
"""

from __future__ import annotations

import os
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research import exit_grid as G
from scripts.research.trend_m15_entry import _stat
from service.management import distance_levels, mark, resolve, to_r, walk_r
from shared.config import load_config

M, L, RM = G.M, G.L, load_config(str(Path(__file__).resolve().parents[2] / "config" / "config.yaml")).resolve_method("breakout-volume")
HOLDS = (24, 48, 120)


def _coin(job) -> list[tuple]:
    coin, t = job
    m = M.series(coin)
    ts, h, l, c = m.ts.to_numpy(np.int64), *(m[k].to_numpy(float) for k in ("high", "low", "close"))
    rows = []
    for i, side, t0, entry, stop, fee in zip(t.index, t.side, t.ts, t.entry, t.stop, t.fee):
        sign, risk = 1 if side == "LONG" else -1, abs(entry - stop)
        plan = to_r(resolve(side, entry, stop, [entry + 2 * sign * risk], RM.management), side, entry, stop)
        s = int(np.searchsorted(ts, t0))
        row = [i]
        for hours in HOLDS:
            x = slice(s, s + hours * 4)
            up, down, close = ((v[x] - entry) * sign / risk for v in ((h, l, c) if sign > 0 else (l, h, c)))
            path = walk_r(plan, up, down, close, trail=distance_levels(up, ts[x] + L.M15_MS, M.H1, plan.trail_width))
            held = path.at if path.event else len(up) - 1
            row.append((path.r if path.event else mark(path, close[-1])) - fee - 1e-4 * entry / risk / 32 * (held + 1))
        rows.append(tuple(row))
    return rows


def main() -> None:
    _, d, x = next(z for z in G._load() if z[0] == "breakout")
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        rows = [r for part in procs.map(_coin, list(d.groupby("sym")), chunksize=1) for r in part]
    got = pd.DataFrame(rows, columns=["i", *HOLDS]).set_index("i").loc[d.index]
    for hours in HOLDS:
        want = x[:, 2, G.WAYS.index("trail 3 ATR"), G.HOLDS.index(hours)]
        off = np.abs(got[hours].to_numpy() - want)
        y = d.assign(v=got[hours], more=got[hours] - d.live)
        mu, (more, e) = _stat(y, "v")[0], _stat(y, "more")
        print(f"{hours:3d}h: {len(d)} trades, {(off > .02).sum()} differ by more than 0.02R (largest {off.max():.3f}) | {mu:+.3f}R, against TP 2R in 24h {more:+.3f}±{np.sqrt((e ** 2).sum()):.3f}"
              f" | win {(y.v > 0).mean():.0%}, 0.5R or more {(y.v >= .5).mean():.0%}, 3R or more {(y.v >= 3).mean():.1%}, largest {y.v.max():.1f}R")


if __name__ == "__main__":
    main()
