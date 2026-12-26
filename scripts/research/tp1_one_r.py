"""What if closing at TP1 must bank at least 1R (trader's request, 2026-12-26)?
Same trades and stops as live, only TP1 and the share closed there change.
Banked = fraction x R of TP1; the stop then goes to entry, so a trade that
touches TP1 ends at >= 1R before fees. breakout-volume is not here: it closes
everything at 2R already.

  uv run python -m scripts.research.tp1_one_r run trend|sweep
  uv run python -m scripts.research.tp1_one_r report trend|sweep
  uv run python -m scripts.research.tp1_one_r final          # the rules chosen that day, from the live code

`run` / `report` were made with the config of 2026-12-25 (commit 83c95c7); with
the config changed since, use `final`, which compares with their stored "LIVE".
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_broken_levels as B
from service.management import mark, resolve, to_r, trail_levels, walk_r
from toolkit import liquidity as L

CFG = R.CFG
OUT = B.OUT.parent
LIVE = {"trend": CFG.resolve_method("trend-pullback").management, "sweep": CFG.resolve_method("liquidity-sweep").management}
VARIANTS = ("LIVE", "SHARE", "TP1_2R", "TP1_2.5R", "ALL_TP1", "ALL_2R")
LABEL = {"LIVE": "live", "SHARE": "same TP1, close 1/R of it (>= 1R)", "TP1_2R": "TP1 at 2R, close 50%",
         "TP1_2.5R": "TP1 at 2.5R, close 40%", "ALL_TP1": "close all at TP1", "ALL_2R": "close all at 2R"}
_live_score = R.score


def variant(name: str, what: str, rr: list[float], live):
    """(targets in R, management) of one variant. `rr`: the live targets in R."""
    two = len(rr) == 2
    full = live.model_copy(update={"partials_two_tp": [], "partials_one_tp": [], "one_tp_runner": False})
    if name == "LIVE":
        return rr, live
    if name == "ALL_TP1":
        return rr[:1], full
    if name == "ALL_2R":
        return [2.0], full
    if not two and what == "trend":
        return rr, live  # one TP at 2R, 70% closed there: 1.4R already
    first = {"SHARE": rr[0], "TP1_2R": 2.0, "TP1_2.5R": 2.5}[name]
    if not two or rr[1] <= first + 0.2:
        return [first], full
    share = min(1.0, 1.0 / first)
    if share > 0.999:
        return [first], full
    return [first, rr[1]], live.model_copy(update={"partials_two_tp": [("tp1", share)]})


def walk(direction, entry, stop, rr, mgmt, m15, s, hold, invalidation, trail_src) -> dict:
    """R.score, plus whether the first target was reached."""
    risk, sign = abs(entry - stop), 1 if direction == "LONG" else -1
    tps = [entry + sign * r * risk for r in rr]
    pr = to_r(resolve(direction, entry, stop, tps, mgmt, invalidation_level=invalidation), direction, entry, stop)
    e = min(s + hold, len(m15["h"]))
    hi, lo, cl = m15["h"][s:e], m15["l"][s:e], m15["c"][s:e]
    fav, adv = ((hi - entry), (lo - entry)) if sign > 0 else ((entry - lo), (entry - hi))
    close, trail = sign * (cl - entry) / risk, None
    if pr.trail and trail_src is not None:
        a = max(0, int(np.searchsorted(trail_src["close_ts"], m15["ts"][s])) - 60)
        b = int(np.searchsorted(trail_src["close_ts"], m15["ts"][e - 1] + L.M15_MS, side="right")) + 1
        trail = trail_levels(direction, trail_src["h"][a:b], trail_src["l"][a:b], trail_src["close_ts"][a:b],
                             m15["ts"][s:e] + L.M15_MS, mgmt.trail_fractal, entry, risk)
    res = walk_r(pr, fav / risk, adv / risk, close, trail=trail)
    gross = res.r if res.event is not None else mark(res, float(close[-1]))
    return {"gross": float(gross), "hit": bool(res.taken) or res.event == "TP"}


def scorer(what: str):
    """Stands in for R.score: the live result as before, plus every variant's."""
    def score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation=None, trail_src=None):
        res = _live_score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation, trail_src)
        if res is None or mgmt != LIVE[what]:
            return res
        rr = [abs(tp - entry) / abs(entry - stop) for tp in tps]
        res["rr1"], res["n"] = rr[0], len(rr)
        for name in VARIANTS:
            targets, mg = variant(name, what, rr, LIVE[what])
            res.update({f"{name}_{k}": v for k, v in
                        walk(direction, entry, stop, targets, mg, m15, s, hold, invalidation, trail_src).items()})
        assert abs(res["LIVE_gross"] - res["gross"]) < 1e-9
        return res
    return score


def _trend(coin: str) -> pd.DataFrame:
    path = OUT / "parts" / f"tp1_trend_{coin}.pkl"
    if path.exists():
        return pd.read_pickle(path)
    R.score = scorer("trend")
    d = pd.DataFrame(R.trend_events(coin))
    path.parent.mkdir(parents=True, exist_ok=True)
    d.to_pickle(path)
    return d


def _sweep(item) -> pd.DataFrame:
    R.score = scorer("sweep")
    return pd.DataFrame([r for r in B.one(item) if r["v"] == "not closed through"])


def run(what: str) -> None:
    fn, items = _trend, R._coins()
    if what == "sweep":
        fn = _sweep
        items = [("hist", c) for c in items] + [("old", f.stem) for f in sorted(B.X.OLD_RAW.glob("*.pkl"))]
        items += [("recent", k.split("/")[0]) for k in pd.read_pickle(B.X.RECENT)]
    parts = []
    with Procs(max(1, (os.cpu_count() or 4) - 2), maxtasksperchild=4) as procs:
        for i, d in enumerate(procs.imap_unordered(fn, items), 1):
            parts.append(d)
            print(f"  {i}/{len(items)}", flush=True)
    d = pd.concat([p for p in parts if len(p)], ignore_index=True)
    d.to_pickle(OUT / f"tp1_{what}.pkl")
    print(len(d))


def report(what: str) -> None:
    d = pd.read_pickle(OUT / f"tp1_{what}.pkl")
    if what == "trend":
        checks = [c for c in d.columns if c.startswith("c_") and c not in (
            "c_clear_of_d1_zone", "c_not_crowded", "c_reaction", "c_ob_score")]
        print("checks:", checks)
        d = d[d[checks].fillna(False).astype(bool).all(axis=1) & d.new_sl_atr.between(0, 3.5) & d.new_review_r.notna()]
        d = R.dedupe(d, "new_review", hours=CFG.signals.dedupe_hours)
        d = d[[c for c in d.columns if not c.startswith("old_")]].rename(columns=lambda c: c.removeprefix("new_review_"))
        periods = [("dev", d.ts < R.SPLIT), ("val", d.ts >= R.SPLIT)]
    else:
        d = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in d.groupby("era")])
        d = d.rename(columns=lambda c: c.removeprefix("mkt_"))
        hist = d.era == "hist"
        periods = [("old", d.era == "old"), ("dev", hist & (d.ts < R.SPLIT)), ("val", hist & (d.ts >= R.SPLIT)),
                   ("rec", d.era == "recent")]
    print(f"{what}: {len(d)} trades, two TPs {(d.n == 2).mean():.0%}, live TP1 (two TPs) median {d.rr1[d.n == 2].median():.2f}R, "
          f"fee median {d.fee.median():.3f}R")
    for v in VARIANTS:
        g, hit = d[f"{v}_gross"], d[f"{v}_hit"].astype(bool)
        net, delta = g - d.fee, g - d["LIVE_gross"]
        win, loss = g >= 0.5 - 1e-9, g < -1e-9
        print(f"{LABEL[v]:36s} " + " ".join(f"{p} {net[m].mean():+.3f}" for p, m in periods)
              + f" | all {net.mean():+.3f}±{R.se_by_day(net, d.ts):.3f} | vs live {delta.mean():+.4f}±{R.se_by_day(delta, d.ts):.4f}"
              f" ({' '.join(f'{p} {delta[m].mean():+.3f}' for p, m in periods)})"
              f" | TP1 hit {hit.mean():.0%}, of them >=1R {(g[hit] >= 1 - 1e-6).mean():.0%}"
              f" | win {win.mean():.0%} flat {(~win & ~loss).mean():.0%} loss {loss.mean():.0%}, win rate {win.sum() / (win | loss).sum():.0%}"
              f" | sd {net.std():.2f}")


# ------------------------------------------------ the chosen rules, by live code

FINAL = {"NEW": "new rules (live config)", "ONE_2R": "  same, but one TP stays at 2R", "NEAREST": "  same, TP2 only if the next level is >= 3R"}


def _final_trend(item) -> list[dict]:
    from toolkit.market import _snapshot_geometry, _summarize_timeframe

    coin, events = item
    d = R.load_coin(coin)
    arr, h1, h4 = R._m15_arrays(d["m15"]), R._with_timestamp(d["h1"]), R._with_timestamp(d["h4"])
    m = CFG.resolve_method("trend-pullback")
    close1, close4 = h1.ts.to_numpy(np.int64) + L.H1_MS, h4.ts.to_numpy(np.int64) + L.H4_MS
    src = {"h": h1.high.to_numpy(float), "l": h1.low.to_numpy(float), "close_ts": close1}
    two_r = CFG.model_copy(update={"setup_geometry": CFG.setup_geometry.model_copy(update={"one_tp_r": 2.0})})
    out = []
    for i, side, ts in events:
        t, k = int(np.searchsorted(close1, ts)) + 1, int(np.searchsorted(close4, ts, side="right"))
        ltf_df, htf_df = h1.iloc[t - m.preset.ltf_bars:t], h4.iloc[k - m.preset.htf_bars:k]
        s, row = int(np.searchsorted(arr["ts"], ts)), {"i": i}
        ltf = _summarize_timeframe(ltf_df, CFG)
        htf = _summarize_timeframe(htf_df, CFG, level_reference=ltf["last_close"],
                                   level_lookback=CFG.setup_geometry.htf_level_swing_lookback)
        for name in FINAL:
            g = _snapshot_geometry(htf, ltf, htf_df, ltf_df, two_r if name == "ONE_2R" else CFG, m.preset)
            e, stop = g["entry_reference"], g["stop_loss"]
            rr = [abs(x - e) / abs(e - stop) for x in g["tp_plan"]["take_profits"]]
            if name == "NEAREST" and len(rr) == 2:
                ahead = [t_["rr"] for t_ in g["targets"] if t_["rr"] > rr[0] + 1e-9]
                rr = rr if min(ahead) >= 3 - 1e-9 else rr[:1]
            res = walk(side, e, stop, rr, m.management, arr, s, m.expire_after_bars * 4, None, src)
            row.update({f"{name}_gross": res["gross"], f"{name}_hit": res["hit"], f"{name}_n": len(rr), f"{name}_rr1": rr[0]})
        out.append(row)
    return out


def _final_sweep(item) -> pd.DataFrame:
    def score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation=None, trail_src=None):
        res = _live_score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation, trail_src)
        if res is not None:
            rr = [abs(x - entry) / abs(entry - stop) for x in tps]
            w = walk(direction, entry, stop, rr, mgmt, m15, s, hold, invalidation, trail_src)
            res.update(NEW_gross=w["gross"], NEW_hit=w["hit"], NEW_n=len(rr), NEW_rr1=rr[0])
        return res
    R.score = score
    return pd.DataFrame([r for r in B.one(item) if r["v"] == "not closed through"])


def _summary(name: str, d: pd.DataFrame, v: str, periods) -> None:
    g, hit = d[f"{v}_gross"], d[f"{v}_hit"].astype(bool)
    net, delta = g - d.fee, g - d["LIVE_gross"]
    win, loss = g >= 0.5 - 1e-9, g < -1e-9
    two = f" | two TPs {(d[f'{v}_n'] == 2).mean():.0%}, TP1 median {d[f'{v}_rr1'].median():.2f}R" if f"{v}_n" in d else ""
    print(f"{name:42s} " + " ".join(f"{p} {net[m].mean():+.3f}" for p, m in periods)
          + f" | all {net.mean():+.3f}±{R.se_by_day(net, d.ts):.3f} | vs live {delta.mean():+.4f}±{R.se_by_day(delta, d.ts):.4f}"
          f" ({' '.join(f'{p} {delta[m].mean():+.3f}' for p, m in periods)}) | TP1 hit {hit.mean():.0%}, >=1R {(g[hit] >= 1 - 1e-6).mean():.0%}"
          f" | win {win.mean():.0%} flat {(~win & ~loss).mean():.0%} loss {loss.mean():.0%} | sd {net.std():.2f}{two}")


def final() -> None:
    d = pd.read_pickle(OUT / "tp1_trend.pkl")
    checks = [f"c_{c}" for c in ("trend_strength", "pullback_age", "setup_zone", "pullback_depth", "confirmation", "near_zone", "volatility")]
    d = d[d[checks].fillna(False).astype(bool).all(axis=1) & d.new_sl_atr.between(0, 3.5) & d.new_review_r.notna()]
    d = R.dedupe(d, "new_review", hours=CFG.signals.dedupe_hours)
    d = d[[c for c in d.columns if not c.startswith("old_")]].rename(columns=lambda c: c.removeprefix("new_review_")).reset_index(drop=True)
    items = [(c, list(zip(x.index, x.side, x.ts))) for c, x in d.groupby("sym")]
    with Procs() as procs:
        rows = [r for part in procs.imap_unordered(_final_trend, items) for r in part]
    d = d.join(pd.DataFrame(rows).set_index("i"))
    periods = [("dev", d.ts < R.SPLIT), ("val", d.ts >= R.SPLIT)]
    print(f"trend-pullback, {len(d)} trades")
    for v, name in {"LIVE": "live until 2026-12-26", **FINAL}.items():
        _summary(name, d, v, periods)
    print("High-Q rr1 >= 1.8: before", f"{(d.rr1 >= 1.8).mean():.0%}", "now", {x: f"{(d.NEW_rr1 >= x - 1e-9).mean():.0%}" for x in (1.8, 1.5, 1.3)})

    old = pd.read_pickle(OUT / "tp1_sweep.pkl")
    old = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in old.groupby("era")])
    items = [("hist", c) for c in R._coins()] + [("old", f.stem) for f in sorted(B.X.OLD_RAW.glob("*.pkl"))]
    items += [("recent", k.split("/")[0]) for k in pd.read_pickle(B.X.RECENT)]
    with Procs() as procs:
        new = pd.concat([x for x in procs.imap_unordered(_final_sweep, items) if len(x)])
    key = ["era", "sym", "side", "sweep", "pool_key"]
    d = old.merge(new[key + [f"mkt_NEW_{k}" for k in ("gross", "hit", "n", "rr1")]], on=key).rename(columns=lambda c: c.removeprefix("mkt_"))
    hist = d.era == "hist"
    print(f"liquidity-sweep, {len(d)} of {len(old)} trades")
    for v, name in {"LIVE": "live until 2026-12-26", "NEW": FINAL["NEW"]}.items():
        _summary(name, d, v, [("old", d.era == "old"), ("dev", hist & (d.ts < R.SPLIT)), ("val", hist & (d.ts >= R.SPLIT)), ("rec", d.era == "recent")])


if __name__ == "__main__":
    {"run": run, "report": report, "final": lambda: final()}[sys.argv[1]](*sys.argv[2:])
