"""How long may a trade stay open (trader's idea, 2026-12-26: 48h instead of 24h)?
Same trades, stops, targets and management as live; only the time limit changes.
Net = gross - fee - 0.01% funding per 8h held. Read with `d48`: the change per
trade against 24h, by period.

  uv run python -m scripts.research.hold_hours trend|sweep
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_broken_levels as B
from scripts.research import tp1_one_r as T
from service.management import mark, resolve, to_r, trail_levels, walk_r
from toolkit import liquidity as L

HOURS = (12, 24, 36, 48, 72)
CFG = R.CFG
_live_score = R.score


def held(direction, entry, stop, rr, mgmt, m15, s, invalidation, src) -> dict:
    """{hours}_gross / _open (hit the limit) / _h (hours held). The path is
    walked bar by bar, so a longer limit only adds bars at the end."""
    risk, sign = abs(entry - stop), 1 if direction == "LONG" else -1
    pr = to_r(resolve(direction, entry, stop, [entry + sign * r * risk for r in rr], mgmt, invalidation_level=invalidation),
              direction, entry, stop)
    out = {}
    for hours in HOURS:
        e = min(s + hours * 4, len(m15["h"]))
        hi, lo, cl = m15["h"][s:e], m15["l"][s:e], m15["c"][s:e]
        fav, adv = ((hi - entry), (lo - entry)) if sign > 0 else ((entry - lo), (entry - hi))
        close, trail = sign * (cl - entry) / risk, None
        if pr.trail and src is not None:
            a = max(0, int(np.searchsorted(src["close_ts"], m15["ts"][s])) - 60)
            b = int(np.searchsorted(src["close_ts"], m15["ts"][e - 1] + L.M15_MS, side="right")) + 1
            trail = trail_levels(direction, src["h"][a:b], src["l"][a:b], src["close_ts"][a:b], m15["ts"][s:e] + L.M15_MS,
                                 mgmt.trail_fractal, entry, risk)
        res = walk_r(pr, fav / risk, adv / risk, close, trail=trail)
        timed_out = res.event is None
        bars = e - s if timed_out else res.at + 1
        gross = mark(res, float(close[-1])) if timed_out else res.r
        out |= {f"{hours}_gross": float(gross), f"{hours}_open": timed_out, f"{hours}_h": bars / 4,
                f"{hours}_fund": bars / 32 * 0.0001 * entry / risk, "full": s + max(HOURS) * 4 <= len(m15["h"])}
    return out


def _trend(item) -> list[dict]:
    from toolkit.market import _snapshot_geometry, _summarize_timeframe

    coin, events = item
    d = R.load_coin(coin)
    arr, h1, h4 = R._m15_arrays(d["m15"]), R._with_timestamp(d["h1"]), R._with_timestamp(d["h4"])
    m = CFG.resolve_method("trend-pullback")
    close1, close4 = h1.ts.to_numpy(np.int64) + L.H1_MS, h4.ts.to_numpy(np.int64) + L.H4_MS
    src = {"h": h1.high.to_numpy(float), "l": h1.low.to_numpy(float), "close_ts": close1}
    out = []
    for i, side, ts in events:
        t, k = int(np.searchsorted(close1, ts)) + 1, int(np.searchsorted(close4, ts, side="right"))
        ltf_df, htf_df = h1.iloc[t - m.preset.ltf_bars:t], h4.iloc[k - m.preset.htf_bars:k]
        ltf = _summarize_timeframe(ltf_df, CFG)
        htf = _summarize_timeframe(htf_df, CFG, level_reference=ltf["last_close"],
                                   level_lookback=CFG.setup_geometry.htf_level_swing_lookback)
        g = _snapshot_geometry(htf, ltf, htf_df, ltf_df, CFG, m.preset)
        e, stop = g["entry_reference"], g["stop_loss"]
        rr = [abs(x - e) / abs(e - stop) for x in g["tp_plan"]["take_profits"]]
        out.append({"i": i, **held(side, e, stop, rr, m.management, arr, int(np.searchsorted(arr["ts"], ts)), None, src)})
    return out


def _sweep(item) -> pd.DataFrame:
    def score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation=None, trail_src=None):
        res = _live_score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation, trail_src)
        if res is not None:
            rr = [abs(x - entry) / abs(entry - stop) for x in tps]
            res.update(held(direction, entry, stop, rr, mgmt, m15, s, invalidation, trail_src))
            assert abs(res["24_gross"] - res["gross"]) < 1e-9
        return res
    R.score = score
    return pd.DataFrame([r for r in B.one(item) if r["v"] == "not closed through"])


def main(what: str) -> None:
    procs_n = max(1, (os.cpu_count() or 4) // 2)
    if what == "trend":
        d = pd.read_pickle(T.OUT / "tp1_trend.pkl")
        checks = [f"c_{c}" for c in ("trend_strength", "pullback_age", "setup_zone", "pullback_depth", "confirmation", "near_zone", "volatility")]
        d = d[d[checks].fillna(False).astype(bool).all(axis=1) & d.new_sl_atr.between(0, 3.5) & d.new_review_r.notna()]
        d = R.dedupe(d, "new_review", hours=CFG.signals.dedupe_hours)
        d = d[[c for c in d.columns if not c.startswith("old_")]].rename(columns=lambda c: c.removeprefix("new_review_")).reset_index(drop=True)
        with Procs(procs_n) as p:
            rows = [r for part in p.imap_unordered(_trend, [(c, list(zip(x.index, x.side, x.ts))) for c, x in d.groupby("sym")]) for r in part]
        d = d.join(pd.DataFrame(rows).set_index("i"))
        periods = [("dev", d.ts < R.SPLIT), ("val", d.ts >= R.SPLIT)]
    else:
        items = [("hist", c) for c in R._coins()] + [("old", f.stem) for f in sorted(B.X.OLD_RAW.glob("*.pkl"))]
        items += [("recent", k.split("/")[0]) for k in pd.read_pickle(B.X.RECENT)]
        with Procs(procs_n) as p:
            d = pd.concat([x for x in p.imap_unordered(_sweep, items) if len(x)], ignore_index=True)
        d = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in d.groupby("era")]).rename(columns=lambda c: c.removeprefix("mkt_"))
        hist = d.era == "hist"
        periods = [("old", d.era == "old"), ("dev", hist & (d.ts < R.SPLIT)), ("val", hist & (d.ts >= R.SPLIT)), ("rec", d.era == "recent")]
    keep = d.full.astype(bool)
    periods = [(p, m[keep]) for p, m in periods]
    d = d[keep]
    d.to_pickle(T.OUT / f"hold_{what}.pkl")
    base = d["24_gross"] - d.fee - d["24_fund"]
    print(f"{what}: {len(d)} trades; still open at 24h: {d['24_open'].mean():.0%}")
    for h in HOURS:
        g = d[f"{h}_gross"]
        net = g - d.fee - d[f"{h}_fund"]
        delta = net - base
        print(f"{h:3d}h net {net.mean():+.3f}±{R.se_by_day(net, d.ts):.3f} ({' '.join(f'{p} {net[m].mean():+.3f}' for p, m in periods)})"
              f" | vs 24h {delta.mean():+.4f}±{R.se_by_day(delta, d.ts):.4f} ({' '.join(f'{p} {delta[m].mean():+.3f}' for p, m in periods)})"
              f" | win {(g >= .5 - 1e-9).mean():.0%} loss {(g < -1e-9).mean():.0%} timed out {d[f'{h}_open'].mean():.0%} hold mean {d[f'{h}_h'].mean():.1f}h"
              f" | sd {net.std():.2f}")
    o = d[d["24_open"].astype(bool)]
    a = o["24_gross"]
    for name, m in (("all", a > -9), ("losing at 24h", a < 0), ("0..1R at 24h", (a >= 0) & (a < 1)), (">= 1R at 24h", a >= 1)):
        x = (o["48_gross"] - o["48_fund"] - a + o["24_fund"])[m]
        print(f"  open at 24h, {name:14s} n={m.sum():5d} 24h {a[m].mean():+.2f}R -> 48h {o['48_gross'][m].mean():+.2f}R, change {x.mean():+.3f}±{R.se_by_day(x, o.ts[m]):.3f}")


if __name__ == "__main__":
    main(sys.argv[1])
