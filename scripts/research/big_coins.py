"""The live rules on the 24 large coins only (trader's question, 2026-12-27), against the
other 40. One look, no gate; the list is today's large coins, so it knows the survivors.
`cost` adds 0.1% slippage to the 0.1% fee. At most two trades per side and hour are
counted, within each group of coins.

  uv run python -m scripts.research.big_coins    # needs exit_grid run
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.research import exit_grid as G
from scripts.research.trend_m15_entry import SLIP, _stat

BIG = "BTC ETH SOL BNB XRP DOGE ADA AVAX LINK LTC BCH DOT TRX TON SUI NEAR ATOM ETC XMR ZEC UNI AAVE HYPE TAO".split()
TOP = "BTC ETH SOL BNB XRP".split()


def main() -> None:
    for method, d, x in G._load():
        d = d.copy()
        slip = SLIP * d.entry / (d.entry - d.stop).abs()
        d["live"] -= slip
        d["third 3R + trail"] = x[:, 2, G.WAYS.index("third 3R + trail"), 2] - slip
        d["trail 3 ATR"] = x[:, 2, G.WAYS.index("trail 3 ATR"), 2] - slip
        d["cost"] = d.fee + slip
        big = d.sym.isin(BIG)
        print(f"\n== {method}")
        for name, g in {"all 64": d, "24 large": d[big], "other 40": d[~big], "BTC ETH SOL BNB XRP": d[d.sym.isin(TOP)]}.items():
            for col in ("live", "third 3R + trail", "trail 3 ATR"):
                mu, e = _stat(g, col)
                per = " ".join(f"{p} {_stat(g[g.per == p], col)[0]:+.3f}" for p in ("old", "dev", "val", "rec"))
                print(f"{name:20s} {col:17s} n={len(g):5d} {mu:+.3f}±{np.sqrt((e ** 2).sum()):.3f} | {per} | cost {g.cost.median():.3f} before {_stat(g.assign(b=g[col] + g.cost), 'b')[0]:+.3f}"
                      f" | win {(g[col] > 0).mean():.0%} LONG {_stat(g[g.side == 'LONG'], col)[0]:+.3f} SHORT {_stat(g[g.side == 'SHORT'], col)[0]:+.3f}")
        for col in ("live", "third 3R + trail"):
            (a, e), (b, f) = _stat(d[big], col), _stat(d[~big], col)
            se = np.sqrt((e.sub(f, fill_value=0) ** 2).sum())
            print(f"large minus other, {col}: {a - b:+.3f}±{se:.3f} t={(a - b) / se:+.1f}")
        by = d[big].groupby("sym").live.agg(["size", "mean", "sum"]).sort_values("mean")
        print("large coins above zero:", (by["mean"] > 0).sum(), "of", len(by), "|", ", ".join(f"{s} {r['mean']:+.2f} ({r['size']:.0f})" for s, r in by.iterrows()))


if __name__ == "__main__":
    main()
