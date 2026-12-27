"""Quick checks for better entries of trend-pullback, on trades already replayed.
Results: docs/research/trend-entry-ideas.md.

Fixed before the first run. Two outcomes: the live rules, and the proposed way out (a
third at 3R, the rest trailing 3 ATR, 120h). Every trade weighs min(1, 2 / n) among the n
of its hour and side, as the Desk allows. Good group against the rest:
  squeeze   the third with the narrowest H1 band before the candle (minara_factors.py)
  breakout  the coin had a breakout-volume entry on the same side in the last 72h
  against   the coin had one on the other side in the last 72h (expected to be worse)
  short     SHORT against LONG
PASS = same sign on old, dev and val, |t| >= 2 on all trades; then a look at rec. 4 ideas x
2 outcomes = 8 tests; squeeze and short were already seen, breakout and against were not.

  uv run python -m scripts.research.trend_entry_ideas    # needs exit_grid run, minara_factors factors
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.research import exit_grid as G
from scripts.research import minara_factors as M

PERIODS = ("old", "dev", "val", "rec")


def _recent(t: pd.DataFrame, b: pd.DataFrame, same: bool, hours: int = 72) -> np.ndarray:
    """Whether a breakout entry on the same (or other) side came in the `hours` before."""
    seen = {k: np.sort(g.ts.to_numpy()) for k, g in b.groupby(["sym", "side"])}
    other = {"LONG": "SHORT", "SHORT": "LONG"}
    out = []
    for sym, side, ts in zip(t.sym, t.side, t.ts):
        e = seen.get((sym, side if same else other[side]), np.array([]))
        out.append(np.searchsorted(e, ts, side="right") > np.searchsorted(e, ts - hours * M.H1))
    return np.array(out)


def _gap(v, w, day, good):
    e, out = np.zeros(len(v)), []
    for g, sign in ((good, 1), (~good, -1)):
        mu = (v[g] * w[g]).sum() / w[g].sum()
        e[g] = sign * w[g] * (v[g] - mu) / w[g].sum()
        out.append(mu)
    return out[0], out[1], np.sqrt((np.bincount(day, e) ** 2).sum())


def main() -> None:
    every = pd.read_pickle(M.TRADES)
    f = pd.read_pickle(M.TRADES.with_name("minara_factors.pkl"))
    f = f[f.method == "trend"].set_index(["sym", "side", "ts"])["squeeze"]
    _, d, x = next(G._load())
    new = x[:, 2, G.WAYS.index("third 3R + trail"), 2].astype(float)
    w = np.minimum(1, 2 / d.groupby([d.ts // M.H1, d.side]).ts.transform("size").to_numpy())
    day = pd.factorize(d.ts // M.R.DAY)[0]
    s = f.reindex(pd.MultiIndex.from_frame(d[["sym", "side", "ts"]])).to_numpy()
    b = every[every.method == "breakout"]
    cut = np.nanquantile(s[d.per.isin(["dev", "val"]).to_numpy()], 1 / 3)
    ideas = {"squeeze": s <= cut, "breakout": _recent(d, b, True), "against": _recent(d, b, False), "short": (d.side == "SHORT").to_numpy()}
    ideas |= {"squeeze + short": ideas["squeeze"] & ideas["short"], "squeeze + long": ideas["squeeze"] & ~ideas["short"]}
    for title, v in (("live rules", d.live.to_numpy()), ("a third at 3R, trailing 3 ATR", new)):
        print(f"\n== {title}: all {np.average(v, weights=w):+.3f}")
        for name, good in ideas.items():
            a, r, se = _gap(v, w, day, good)
            per = " ".join(f"{p} {np.subtract(*_gap(v[m], w[m], day[m], good[m])[:2]):+.2f}" for p in PERIODS for m in [(d.per == p).to_numpy()])
            print(f"{name:16s} n={good.sum():5d} {a:+.3f} rest {r:+.3f} | {a - r:+.3f}±{se:.3f} t={(a - r) / se:+.1f} | {per}")


if __name__ == "__main__":
    main()
