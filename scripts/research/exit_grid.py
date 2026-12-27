"""Stop and target of the three methods, measured on a full grid: is a far target
(3R, 5R, 10R), or no target and a trailing stop, better than banking 1R at TP1?
Results: docs/research/exit-grid.md. Trader's request, 2026-12-27.

PLAN, fixed before the first run (3 ATR trailing without a target was already seen
in minara_factors.py). Same entries as the live rules, R after fee and funding, 1R =
the trade's own stop, so a wider stop is a smaller position. Grid:
  stop    0.5 0.75 1 1.5 2 3 times the live distance
  hold    24 48 120 240 hours
  way out fixed target 1 1.5 2 3 4 5 7 10 15 R or none | trailing 2 3 4 6 8 ATR H1 from
          the entry | trailing 3 ATR from +1R / +2R | stop to entry at +1R / +2R, no target |
          half at 2R, the rest trailing 3 ATR | a third at 3R, the rest trailing 3 ATR
CHOICE: a cell's score is its mean R on the choosing periods averaged with its
neighbours on the stop and hold axes. Choose on old + dev, test on val + rec; then the
other way round. A change is worth proposing when the cell chosen on one half beats the
live rule on the other half in BOTH directions, with |t| >= 2 on all trades together.
All periods were read by earlier studies.

  uv run python -m scripts.research.exit_grid run      # needs minara_factors trades
  uv run python -m scripts.research.exit_grid reach    # how often +kR comes before -1R
  uv run python -m scripts.research.exit_grid grid
  uv run python -m scripts.research.exit_grid choose
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import minara_factors as M

R, L = M.R, M.L
OUT = M.TRADES.with_name("exit_grid.pkl")
STOPS, HOLDS = (.5, .75, 1, 1.5, 2, 3), (24, 48, 120, 240)
TARGETS = (1, 1.5, 2, 3, 4, 5, 7, 10, 15)
BARS = HOLDS[-1] * 4
WAYS = [f"TP {k:g}R" for k in TARGETS] + ["no TP"] + [f"trail {a} ATR" for a in (2, 3, 4, 6, 8)] \
    + ["trail 3 ATR from +1R", "trail 3 ATR from +2R", "entry at +1R", "entry at +2R", "half 2R + trail", "third 3R + trail"]


def _first(mask: np.ndarray) -> int:
    i = int(mask.argmax())
    return i if mask[i] else BARS


def _paths(up, down, close, best, a):
    """(way, R, bar left) for each hold. Everything in R of this stop, the entry at 0.
    `best`: highest R of the hours already closed. The stop is read before the target."""
    last = [h * 4 - 1 for h in HOLDS]

    def leave(level, target=np.inf):
        """R and bar of the exit, before the holding limit."""
        s = _first(down <= level)
        t = _first(up >= target) if target < np.inf else BARS
        return (target, t) if t < s else (level if np.isscalar(level) else level[min(s, BARS - 1)], s)

    def held(x):
        r, at = x
        return [(r, at) if at <= q else (close[q], q) for q in last]

    def trail(width, start=-np.inf):
        return np.where(best >= start, np.maximum(-1., best - width), -1.)

    out = [held(leave(-1., k)) for k in TARGETS] + [held(leave(-1.))]
    out += [held(leave(trail(w * a))) for w in (2, 3, 4, 6, 8)]
    out += [held(leave(trail(3 * a, s))) for s in (1, 2)]
    out += [held(leave(np.where(best >= s, 0., -1.))) for s in (1, 2)]
    runner = held(leave(trail(3 * a)))
    for k, part in ((2, 1 / 2), (3, 1 / 3)):
        first = held(leave(trail(3 * a), k))  # the part leaves at the target or with the runner
        out.append([(part * f + (1 - part) * r, max(p, q)) for (f, p), (r, q) in zip(first, runner)])
    return out


def _coin(job):
    coin, t = job
    m = M.series(coin)
    ts, h, l, c = m.ts.to_numpy(np.int64), *(m[k].to_numpy(float) for k in ("high", "low", "close"))
    h1 = R._agg(m, M.H1)
    end1, a1 = h1.ts.to_numpy(np.int64) + M.H1, M.atr(h1, 14).to_numpy()
    ids, cells, live = [], [], []
    for i, side, t0, entry, stop, gross, fee, out in zip(t.index, t.side, t.ts, t.entry, t.stop, t.gross, t.fee, t.out):
        s = int(np.searchsorted(ts, t0))
        if s + BARS > len(ts) or ts[s + BARS - 1] - ts[s] != (BARS - 1) * L.M15_MS:
            continue
        sign, risk = (1 if side == "LONG" else -1), abs(entry - stop)
        up, down = ((h if sign > 0 else l)[s:s + BARS] - entry) * sign / risk, ((l if sign > 0 else h)[s:s + BARS] - entry) * sign / risk
        close = (c[s:s + BARS] - entry) * sign / risk
        hour = np.maximum.accumulate(up.reshape(-1, 4).max(1))
        best = np.repeat(np.r_[-np.inf, hour[:-1]], 4)
        a = a1[int(np.searchsorted(end1, t0, side="right")) - 1] / risk
        fund = 1e-4 * entry / risk / 32
        cube = np.array([[[r - (fee + fund * (q + 1)) / w for r, q in way] for way in _paths(up / w, down / w, close / w, best / w, a / w)] for w in STOPS], dtype=np.float32)
        ids.append(i)
        cells.append(cube)
        live.append(gross - fee - fund * ((out - t0) / L.M15_MS + 1))
    return ids, np.array(cells), live


def run() -> None:
    t = pd.read_pickle(M.TRADES)
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        got = [g for g in procs.map(_coin, list(t.groupby("sym")), chunksize=1) if g[0]]
    d = t.loc[np.concatenate([g[0] for g in got])].assign(live=np.concatenate([g[2] for g in got]))
    pd.to_pickle((d, np.concatenate([g[1] for g in got])), OUT)
    print(d.groupby("method").live.agg(["size", "mean"]))


def _load():
    d, x = pd.read_pickle(OUT)
    for method in ("trend", "breakout", "sweep"):
        k = (d.method == method).to_numpy()
        yield method, d[k], x[k]


def reach() -> None:
    """The chance that +kR comes before -1R within ten days, against 1 / (1 + k), the
    chance when price has no direction. Read off the fixed targets (net R near k = hit)."""
    for method, d, x in _load():
        print(f"\n== {method}, live stop, {len(d)} trades")
        for i, k in enumerate(TARGETS):
            hit = x[:, 2, i, 3] > k - .4
            print(f"  +{k:>4g}R: {hit.mean():5.1%}  no direction {1 / (1 + k):5.1%} | "
                  + " ".join(f"{p} {hit[(d.per == p).to_numpy()].mean():5.1%}" for p in ("old", "dev", "val", "rec")))


def _line(name, d, r) -> str:
    diff = r - d.live.to_numpy()
    se, sed = R.se_by_day(pd.Series(r, d.index), d.ts), R.se_by_day(pd.Series(diff, d.index), d.ts)
    per = " ".join(f"{p} {diff[(d.per == p).to_numpy()].mean():+.2f}" for p in ("old", "dev", "val", "rec") if (d.per == p).any())
    return (f"{name:34s} {r.mean():+.3f}±{se:.3f} | vs live {diff.mean():+.3f}±{sed:.3f} t={diff.mean() / max(sed, 1e-9):+.1f} | {per} | win {(r > 0).mean():.0%}"
            f" ≥3R {(r >= 2.9).mean():.0%} ≥10R {(r >= 9.5).mean():.1%} sd {r.std():.2f} without best 1% {np.sort(r)[:-max(1, len(r) // 100)].mean():+.3f}")


def grid() -> None:
    for method, d, x in _load():
        print(f"\n== {method}\n" + _line("live", d, d.live.to_numpy()))
        for j, way in enumerate(WAYS):
            print(_line(f"{way}, live stop, 120h", d, x[:, 2, j, 2]))
        for title, table in (("120h, by stop width", x.mean(0)[:, :, 2].T), ("live stop, by hold", x.mean(0)[2])):
            print(f"-- mean R, {title}: {STOPS if 'width' in title else HOLDS}")
            for way, row in zip(WAYS, table):
                print(f"   {way:22s} " + " ".join(f"{v:+.3f}" for v in row))


def _smooth(z: np.ndarray) -> np.ndarray:
    """Mean of a cell and its neighbours on the stop and hold axes."""
    out = np.empty_like(z)
    for s in range(z.shape[0]):
        for h in range(z.shape[2]):
            near = [(s, h)] + [(s + a, h + b) for a, b in ((-1, 0), (1, 0), (0, -1), (0, 1)) if 0 <= s + a < z.shape[0] and 0 <= h + b < z.shape[2]]
            out[s, :, h] = np.mean([z[p, :, q] for p, q in near], axis=0)
    return out


def choose() -> None:
    for method, d, x in _load():
        print(f"\n== {method}")
        for a, b in ((("old", "dev"), ("val", "rec")), (("val", "rec"), ("old", "dev"))):
            m, n = d.per.isin(a).to_numpy(), d.per.isin(b).to_numpy()
            score = _smooth(x[m].mean(0).astype(float))
            print(f"chosen on {'+'.join(a)}, tested on {'+'.join(b)} (live there {d.live[n].mean():+.3f})")
            for flat in np.argsort(-score, axis=None)[:3]:
                s, w, h = np.unravel_index(flat, score.shape)
                print("  " + _line(f"{WAYS[w]}, stop x{STOPS[s]}, {HOLDS[h]}h", d[n], x[n, s, w, h]))


if __name__ == "__main__":
    {"run": run, "reach": reach, "grid": grid, "choose": choose}[sys.argv[1]]()
