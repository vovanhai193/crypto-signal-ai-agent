"""Attempts to break what minara_factors.py found (2026-12-27). Added after its first
run, so nothing here can turn a finding into a proof.

  uv run python -m scripts.research.minara_checks luck       # the same table with results shuffled
  uv run python -m scripts.research.minara_checks squeeze    # other windows and measures of the squeeze
  uv run python -m scripts.research.minara_checks trailing   # other widths and holding limits
Needs `minara_factors trades` and `factors`; each takes seconds to a minute.
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import minara_factors as M

R, X, L = M.R, M.X, M.L
PERIODS = ("dev", "val", "old", "rec")
FACTS = M.TRADES.with_name("minara_factors.pkl")
WORKERS = max(1, (os.cpu_count() or 4) - 3)


def _t(r, day, a, b) -> float:
    """t of mean(a) - mean(b), errors summed by day."""
    e = np.where(a, (r - r[a].mean()) / a.sum(), 0) - np.where(b, (r - r[b].mean()) / b.sum(), 0)
    return (r[a].mean() - r[b].mean()) / np.sqrt((np.bincount(day, e) ** 2).sum())


def luck(n: int = 400) -> None:
    """Largest |t| and number of PASS over the 57 factor tests, against results
    rotated in time inside each period (runs of days stay together)."""
    f, rng, sets = pd.read_pickle(FACTS), np.random.default_rng(1), []
    for _, g in f.groupby("method"):
        g = g.sort_values("ts").reset_index(drop=True)
        per = [(g.per == p).to_numpy() for p in PERIODS]
        main, tests = per[0] | per[1], []
        for name, (_, high) in M.FACTORS.items():
            ok, x = g[name].notna().to_numpy(), g[name].astype(float).to_numpy()
            if np.isin(x[ok], [0, 1]).all():
                good = (x == 1) == high
            else:
                a, b = np.quantile(x[ok & main], [1 / 3, 2 / 3])
                good = x > b if high else x <= a
            tests.append((ok & good, ok & ~good))
        sets.append((g.r.to_numpy(), pd.factorize(g.ts // R.DAY)[0], per, main, tests))

    def once(shuffle: bool) -> tuple[float, int]:
        top, passed = 0.0, 0
        for r, day, per, main, tests in sets:
            if shuffle:
                r = r.copy()
                for p in per:
                    i = np.flatnonzero(p)
                    r[i] = np.roll(r[i], rng.integers(20, len(i) - 20))
            for a, b in tests:
                top = max(top, abs(_t(r, day, a, b)))
                sign = [np.sign(r[a & p].mean() - r[b & p].mean()) for p in per[:3]]
                passed += abs(_t(r, day, a & main, b & main)) >= 2 and sign[0] == sign[1] == sign[2]
        return top, passed

    top, passed = once(False)
    z = np.array([once(True) for _ in range(n)])
    print(f"real: max |t| {top:.2f}, {passed} PASS")
    print(f"shuffled: max |t| median {np.median(z[:, 0]):.2f}, 95% {np.quantile(z[:, 0], .95):.2f}, as large in {(z[:, 0] >= top).mean():.0%};"
          f" PASS on average {z[:, 1].mean():.1f}, as many in {(z[:, 1] >= passed).mean():.0%}")


def _squeeze(job) -> pd.DataFrame:
    coin, g = job
    h = R._agg(M.series(coin), M.H1)
    width = 4 * h.close.rolling(20).std() / h.close.rolling(20).mean()
    a = M.atr(h, 14) / h.close
    span = (h.high.rolling(12).max() - h.low.rolling(12).min()) / h.close
    f = {f"Bollinger, rank {n}, lowest of {k}": width.rolling(n).rank(pct=True).rolling(k).min().shift(1) for n in (60, 120, 240, 480) for k in (6, 12, 24)}
    f |= {"Bollinger / ATR": (width / a).rolling(12).min().shift(1), "ATR14, rank 120": a.rolling(120).rank(pct=True).rolling(12).min().shift(1),
          "12-bar range, rank 120": span.rolling(120).rank(pct=True).shift(1)}
    x = pd.DataFrame(f).iloc[np.searchsorted(h.ts.to_numpy(np.int64) + M.H1, g.ts, side="right") - 1]
    return x.set_axis(g.index)


def squeeze() -> None:
    d = pd.read_pickle(FACTS)
    d = d[d.method == "trend"]
    with Procs(WORKERS) as procs:
        x = pd.concat(procs.map(_squeeze, list(d.groupby("sym")), chunksize=1))
    main = d.per.isin(["dev", "val"])
    for name in x:
        M._verdict(name, d[x[name].notna()], (x[name] <= x[name][main].quantile(1 / 3))[x[name].notna()])
    good = d["squeeze"] <= d["squeeze"][main].quantile(1 / 3)
    for side in ("LONG", "SHORT"):
        M._verdict(side, d[d.side == side], good[d.side == side])
    for lo, hi in ((0, .05), (.05, .1), (.1, .2), (.2, .5), (.5, 1.01)):
        m = d["squeeze"].ge(lo) & d["squeeze"].lt(hi)
        print(f"  squeeze {lo}-{hi}: n={m.sum()} {d.r[m].mean():+.3f}±{R.se_by_day(d.r[m], d.ts[m]):.3f}")


def _trailing(job) -> pd.DataFrame:
    coin, g = job
    m = M.series(coin)
    ts, h, l, c = m.ts.to_numpy(np.int64), *(m[k].to_numpy(float) for k in ("high", "low", "close"))
    h1 = R._agg(m, M.H1)
    end1, a1, out = h1.ts.to_numpy(np.int64) + M.H1, M.atr(h1, 14).to_numpy(), []
    for i, side, t0, entry, stop, gross, closed in zip(g.index, g.side, g.ts, g.entry, g.stop, g.gross, g.out):
        s, n = int(np.searchsorted(ts, t0)), 480
        if s + n > len(ts) or ts[s + n - 1] - ts[s] != (n - 1) * L.M15_MS:
            continue
        k, sign, risk = int(np.searchsorted(end1, t0, side="right")) - 1, 1 if side == "LONG" else -1, abs(entry - stop)
        up, down = (h, l) if sign > 0 else (-l, -h)
        high, low, last = up[s:s + n].reshape(-1, 4).max(1), down[s:s + n].reshape(-1, 4).min(1), sign * c[s:s + n].reshape(-1, 4)[:, 3]
        best = np.r_[-np.inf, np.maximum.accumulate(high)[:-1]]  # known when the hour opens
        fund = 1e-4 * entry / risk / 8
        row = {"i": i, "live": gross - fund * ((closed - t0) / M.H1 + .25)}
        for mult in (2, 3, 4, 5):
            level = np.maximum.accumulate(np.maximum(sign * stop, best - mult * a1[k]))
            for hold in (24, 48, 120):
                hit = np.flatnonzero(low[:hold] <= level[:hold])
                q = hit[0] if len(hit) else hold - 1
                row[f"{mult} ATR, {hold}h"] = ((level[q] if len(hit) else last[q]) - sign * entry) / risk - fund * (q + 1)
        out.append(row)
    return pd.DataFrame(out).set_index("i") if out else pd.DataFrame()


def trailing() -> None:
    t = pd.read_pickle(M.TRADES)
    with Procs(WORKERS) as procs:
        d = t.join(pd.concat(procs.map(_trailing, list(t.groupby("sym")), chunksize=1)), how="inner")
    for method, g in d.groupby("method"):
        print(f"\n== {method}: live net {(g.live - g.fee).mean():+.3f}, sd {g.live.std():.2f}, win {(g.gross >= .5).mean():.0%}")
        for name in [c for c in g if "ATR" in c]:
            x, net = g[name] - g.live, g[name] - g.fee
            print(f"{name:12s} net {net.mean():+.3f}±{R.se_by_day(net, g.ts):.3f} change {x.mean():+.3f}±{R.se_by_day(x, g.ts):.3f} | "
                  + " ".join(f"{p} {x[g.per == p].mean():+.2f}" for p in PERIODS)
                  + f" | sd {net.std():.2f} win {(g[name] >= .5).mean():.0%} without the best 1% {net.sort_values()[:-max(1, len(g) // 100)].mean():+.3f}")


if __name__ == "__main__":
    {"luck": luck, "squeeze": squeeze, "trailing": trailing}[sys.argv[1]]()
