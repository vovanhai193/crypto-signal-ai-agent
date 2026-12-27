"""trend-pullback with the stop behind the confirmation candle instead of the whole
pullback (trader's idea, 2026-12-27). Results: docs/research/trend-candle-stop.md.

PLAN, fixed before the first run. Same entries as the live rule; R of each trade's own stop,
after 0.1% fee + 0.1% slippage + funding; two trades per side and hour count (Desk); 120h.
Stops (LONG): live; the low of the confirmation candle, or of the last 3 candles (the whole
pattern), minus 0.1 / 0.3 / 0.5 ATR H1. MAIN stop = candle - 0.3 ATR.
Ways out: TP 2 3 5 10 R, trailing 3 ATR, a third at 3R + trailing 3 ATR (MAIN), and the same
target PRICE for every stop (3R of the live stop): there a nearer stop earns more R per win.
GATE: MAIN stop with MAIN way out better than the live rule and than the live stop with
the same way out, in old, dev, val and rec, |t| >= 2 on all trades. 7 stops x 7 ways out are shown.
All periods were read by earlier studies; a stop of half the live distance was already seen.

  uv run python -m scripts.research.trend_candle_stop    # needs exit_grid run; seconds
"""

from __future__ import annotations

import os
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import exit_grid as G
from scripts.research.trend_m15_entry import SLIP, _live, _stat, _versus

M, R, L = G.M, G.R, G.L
SHOW = ["TP 2R", "TP 3R", "TP 5R", "TP 10R", "trail 3 ATR", "third 3R + trail"]
WAY, SAME = "third 3R + trail", "same price as live 3R"
STOPS = ["live"] + [f"{w} -{b}" for w in ("candle", "pattern") for b in (.1, .3, .5)]


def _coin(job) -> pd.DataFrame:
    coin, t = job
    m = M.series(coin)
    ts, h, l, c = m.ts.to_numpy(np.int64), *(m[k].to_numpy(float) for k in ("high", "low", "close"))
    h1 = R._agg(m, M.H1)
    end1, a1 = h1.ts.to_numpy(np.int64) + M.H1, M.atr(h1, 14).to_numpy()
    h1h, h1l = h1.high.to_numpy(float), h1.low.to_numpy(float)
    rows = []
    for i, side, t0, entry, stop in zip(t.index, t.side, t.ts, t.entry, t.stop):
        s, k, sign = int(np.searchsorted(ts, t0)), int(np.searchsorted(end1, t0)), 1 if side == "LONG" else -1
        assert end1[k] == t0
        n = G.BARS
        up, down, close = ((x[s:s + n] - entry) * sign for x in ((h, l, c) if sign > 0 else (l, h, c)))
        best = np.repeat(np.r_[-np.inf, np.maximum.accumulate(up.reshape(-1, 4).max(1))[:-1]], 4)
        far = {"candle": 1, "pattern": 3}
        for name in STOPS:
            if name == "live":
                risk = abs(entry - stop)
            else:
                kind, buf = name.split(" -")
                x = slice(k - far[kind] + 1, k + 1)
                risk = sign * (entry - (h1l[x].min() if sign > 0 else h1h[x].max())) + float(buf) * a1[k]
            way = G._paths(up / risk, down / risk, close / risk, best / risk, a1[k] / risk)
            cost, fund = (.001 + SLIP) * entry / risk, 1e-4 * entry / risk / 32
            row = {"i": i, "stop_name": name, "risk_pct": risk / entry * 100, "risk_atr": risk / a1[k], "cost": cost}
            for w in SHOW:
                r, q = way[G.WAYS.index(w)][2]
                row[w] = r - cost - fund * (q + 1)
            goal, last = 3 * abs(entry - stop), 479
            out, hit = min(G._first(down <= -risk), last + 1), min(G._first(up >= goal), last + 1)
            r = goal / risk if hit < out else -1. if out <= last else close[last] / risk
            row[SAME] = r - cost - fund * (min(out, hit, last) + 1)
            rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    live = _live()
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        x = pd.concat(procs.map(_coin, list(live.groupby("sym")), chunksize=1))
    base = live[["sym", "side", "ts", "per", "live"]]
    sets = {n: base.join(g.set_index("i"), how="inner") for n, g in x.groupby("stop_name")}
    near = sets["live"].risk_atr
    mu, e = _stat(live, "live")
    print(f"live rule {mu:+.3f}±{np.sqrt((e ** 2).sum()):.3f}, n={len(live)}, win {(live.live > 0).mean():.0%}")
    for name in STOPS:
        d = sets[name]
        print(f"\n-- stop {name}: median {d.risk_atr.median():.2f} ATR, {d.risk_pct.median():.2f}% of price, cost {d.cost.median():.3f}R, nearer than live by {1 - (d.risk_atr / near).median():.0%}")
        for col in SHOW + [SAME]:
            mu, e = _stat(d, col)
            print(f"   {col:22s} {mu:+.3f}±{np.sqrt((e ** 2).sum()):.3f} | " + " ".join(f"{p} {_stat(d[d.per == p], col)[0]:+.3f}" for p in ("old", "dev", "val", "rec"))
                  + f" | before costs {_stat(d.assign(b=d[col] + d.cost), 'b')[0]:+.3f} | win {(d[col] > 0).mean():.0%} average win {d[col][d[col] > 0].mean():+.2f}R | against live rule {_versus(d, col, live, 'live').split(' old')[0]}")
    print("\nGATE")
    for name in STOPS[1:]:
        print(f"{name:13s} live rule {_versus(sets[name], WAY, live, 'live')}\n{'':13s} live stop {_versus(sets[name], WAY, sets['live'], WAY)}")


if __name__ == "__main__":
    main()
