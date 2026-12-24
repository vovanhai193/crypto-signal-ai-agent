"""Does a liquidity-sweep trade against the H4 move, taken away from the old D1
high/low, do worse? (the trader on TRUMP #59, 2026-12-23: SHORT while H4 rises,
D1 falling but price not yet back at the old D1 high.) Groups are formed from
closed candles at the entry only; events are those of sweep_choch_body.py.

All periods have been looked at before. Bar fixed before the first run: the
TRUMP group is worse than the rest on dev, val and old, and |t| >= 2 pooled.

  uv run python -m scripts.research.sweep_htf_side
"""

from __future__ import annotations

import os
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_choch_body as B
from scripts.research import sweep_smc as X
from toolkit import liquidity as L

NEAR_ATR = 0.25  # the sweep reached the old D1 high: within N ATR D1


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def facts(d: dict, side: str, now: int, sweep_end: int) -> dict:
    """SHORT space. h4_*: +1 with the trade, -1 against it."""
    out = {}
    cut = d["h4"][d["h4"].ts + L.H4_MS <= now].iloc[-200:]
    _, h, l, c = L.oriented(cut, side)
    out["h4_struct"] = X.bias(h, l, 2)
    out["h4_ema"] = 1 if c[-1] < ema(c, 50)[-1] else -1
    out["h4_ema20"] = 1 if c[-1] < ema(c, 20)[-1] else -1
    d1 = d["d1"][d["d1"].ts + R.DAY <= now].iloc[-120:]
    if len(d1) < 60:
        return {}
    _, h, l, c = L.oriented(d1, side)
    out["d1_struct"], out["d1_ema"] = X.bias(h, l, 2), 1 if c[-1] < ema(c, 50)[-1] else -1
    m = d["m15"]
    i, j = np.searchsorted(m.ts.to_numpy(np.int64), [sweep_end - L.H1_MS, now])
    top = L.oriented(m.iloc[i:j], side)[1].max()
    old = L.old_d1_level(d1, side, top, NEAR_ATR)
    out["no_level"] = old is None
    out["at_d1_high"] = old is not None and old["reached"]
    return out


def one(item):
    era, coin, ev = item
    d = X.load(era, coin)
    d["d1"] = R._agg(d["m15"], R.DAY)
    return [{**e, **f} for e in ev for f in [facts(d, e["side"], e["ts"], e["sweep"])] if f]


def main() -> None:
    ev = pd.read_pickle(B.OUT)
    for v, name in (("OLD RULE", "old CHoCH"), ("body, newest, 0.1 ATR", "early CHoCH")):
        d = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in ev[ev.v == v].groupby("era")])
        items = [(e, s, g.to_dict("records")) for (e, s), g in d.groupby(["era", "sym"])]
        with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
            d = pd.DataFrame([r for x in procs.imap_unordered(one, items) for r in x])
        d["short_of"] = ~d.at_d1_high & ~d.no_level
        day = d.pool_key.str.startswith("day")
        masks = {}
        for h in ("h4_struct", "h4_ema", "h4_ema20"):
            masks[f"against H4 ({h})"] = d[h] < 0
            masks[f"  ...and not at the old D1 high ({h})"] = (d[h] < 0) & d.short_of
            masks[f"  ...and D1 falling = TRUMP ({h})"] = (d[h] < 0) & d.short_of & (d.d1_ema > 0)
        masks |= {"at the old D1 high": d.at_d1_high, "short of it": d.short_of, "no such level": d.no_level, "against D1 (ema50)": d.d1_ema < 0,
                  "against D1 (structure)": d.d1_struct < 0, "with H4 and D1 (ema50)": (d.h4_ema > 0) & (d.d1_ema > 0),
                  "previous-day pool": day}
        print(f"\n== {name}: {len(d)} trades, {d.mkt_r.mean():+.3f}R. group R, and Δ to the rest")
        for k, m in masks.items():
            cells = []
            for p, g in [*X.periods(d), ("rec", d[d.era == "recent"])]:
                dl, _ = X.diff(g[m[g.index]], g[~m[g.index]])
                cells.append(f"{p} {dl:+.3f}")
            dl, se = X.diff(d[m], d[~m])
            print(f"{k:46s} {m.mean():4.0%} {d.mkt_r[m].mean():+.3f} | Δ {' '.join(cells)} | all {dl:+.3f}±{se:.3f} t={dl / se:+.1f}")


if __name__ == "__main__":
    main()
