"""Why do liquidity-sweep reversal trades lose? Loss anatomy + what-ifs.

Same events and base trade rule as scripts/research/liquidity_sweep.py (H4 pool, H1 sweep,
M15 CHoCH entry, SL beyond the cluster extreme + 0.1 ATR H1, TP = opposite H4 pools, deployed
management, 24 h hold). For every trade it also looks LOOK bars (3 days) past entry, ignoring the
stop, to sort each loss into:

  A  stop hunted: stopped, then price reached TP1 within 3 days of entry
  B  right then wrong: went >= 1R our way, came back to the stop, never reached TP1
  C  wrong from entry: never went 0.5R our way, never reached TP1
  D  in between (0.5-1R our way, then stop, no TP1)
  E  expired at a loss (no stop, no target in 24 h)

and profiles each group (sweep, pool, approach, H4/BTC context, session) against the winners.
What-ifs re-simulate the same trades with a wider stop, closer targets, a limit entry on a
retest, a longer hold. Dev + validation only (hist/raw); the holdout stays closed.

  uv run python -m scripts.research.sweep_anatomy
"""

from __future__ import annotations

from dataclasses import replace
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research.liquidity_sweep import ATR_PCT, FEE, SPLIT, Rules, _bias, load, se_by_day, simulate, targets
from toolkit import liquidity as L

LOOK = 288  # M15 bars = 3 days


def _first(mask) -> int:
    i = np.flatnonzero(mask)
    return int(i[0]) if len(i) else -1


def _what_ifs(e, risk, tps, a, stop, pool, mh, ml, mc, s, hold):
    """Re-simulate one trade (SHORT orientation) under each alternative; net R after fees."""
    out = {}

    def sim(name, e2, risk2, tps2, s2=s, hold2=hold):
        if risk2 <= 0 or not tps2:
            out[name] = np.nan
            return
        res = simulate(e2, risk2, tps2, mh, ml, mc, s2, hold2)[0]
        out[name] = res - FEE * abs(e2) / risk2

    price_tps = [e - t * risk for t in tps]  # target prices stay where they are
    for k in (0.5, 1.0):
        r2 = risk + k * a
        sim(f"SL +{k} ATR", e, r2, [(e - p) / r2 for p in price_tps])
    sim("TP 1R only", e, risk, [1.0])
    sim("TP 1.5R only", e, risk, [1.5])
    sim("half at 1R, rest as is", e, risk, [1.0, max(tps[-1], 1.01)])
    # Exit early when an M15 bar closes back beyond the swept pool: the sweep
    # has turned into a breakout. Kept as is once TP1 (or 2R) has been reached.
    res, out_j = simulate(e, risk, tps, mh, ml, mc, s, hold)[:2]
    k = _first(mc[s:out_j] > pool)
    if k >= 0 and ((e - ml[s:s + k + 1]) / risk).max() < min(tps[0], 2.0):
        out["exit on close back beyond pool"] = (e - mc[s + k]) / risk - FEE * abs(e) / risk
    else:
        out["exit on close back beyond pool"] = res - FEE * abs(e) / risk
    sim("hold 48h", e, risk, tps, hold2=2 * hold)
    sim("hold 72h", e, risk, tps, hold2=3 * hold)
    # Limit entries after the CHoCH, valid 16 M15 bars; not filled = no trade (NaN).
    for name, limit in (("limit at pool (retest)", pool), ("limit 50% to SL", e + 0.5 * risk)):
        if limit <= e:
            out[name] = np.nan
            continue
        j = _first(mh[s:s + 16] >= limit)
        if j < 0:
            out[name] = np.nan
            continue
        r2 = stop - limit
        sim(name, limit, r2, [(limit - p) / r2 for p in price_tps if (limit - p) / r2 > 0] or None, s2=s + j)
    return out


def scan(args):
    sym, (m15, h1, h4), btc, r = args
    ts15 = m15["ts"].to_numpy(np.int64)
    btc_ts, btc_c = btc
    rows = []
    for side in ("SHORT", "LONG"):
        sign = 1 if side == "SHORT" else -1  # reversal SHORT wants BTC falling
        _, H4h, H4l, H4c = L.oriented(h4, side)
        a4 = L._atr(H4h, H4l, H4c)
        ts4 = h4["ts"].to_numpy(np.int64)
        _, hh, hl, hc = L.oriented(h1, side)
        a1 = L._atr(hh, hl, hc)
        ts1 = h1["ts"].to_numpy(np.int64)
        vol = h1["volume"].to_numpy(float)
        _, mh, ml, mc = L.oriented(m15, side)
        pools = L.find_pools(h4, side, swing=r.swing)
        used: set[int] = set()
        busy_until = -1
        for sw in L.find_sweeps(h1, pools, side, max_age_h4=r.max_age_h4):
            j = sw.h1
            if j < 300 or sw.pool.bar in used:
                continue
            end_ts = int(ts1[j] + L.H1_MS)
            k4 = int(np.searchsorted(ts4, end_ts - L.H4_MS, side="right")) - 1
            atr_pct = a4[k4] / abs(H4c[k4]) * 100
            if not ATR_PCT[0] <= atr_pct <= ATR_PCT[1] or sw.depth_atr > r.max_depth:
                continue
            ch = L.find_choch(m15, end_ts, sw.pool.level, sw.extreme, side, window=r.choch_window)
            if ch is None:
                continue
            s, e, extreme = ch.m15 + 1, mc[ch.m15], ch.extreme
            if s + LOOK >= len(mc) or s <= busy_until:
                continue
            a = a1[j]
            stop = extreme + r.sl_buffer * a
            risk = stop - e
            if risk <= 0 or risk > r.max_sl_atr * a:
                continue
            tps = targets(r, e, risk, L.opposite_levels(h4, side, int(ts15[s]), swing=r.swing, count=4))
            if not tps:
                continue
            res, out_j, how, mfe = simulate(e, risk, tps, mh, ml, mc, s, r.hold_m15)
            used.add(sw.pool.bar)
            busy_until = out_j

            # ---- look 3 days past entry, ignoring the stop
            fav = (e - ml[s:s + LOOK]) / risk
            adv = (mh[s:s + LOOK] - e) / risk
            k_tp1 = _first(fav >= tps[0])
            k_fin = _first(fav >= tps[-1])
            mae_to_tp1 = adv[:k_tp1 + 1].max() if k_tp1 >= 0 else adv.max()
            stopped = how == "stop"
            after = None
            if stopped:
                after = out_j - s  # bar of the stop, relative to entry
            hunted = stopped and k_tp1 > after
            # how far beyond the stop price went (R) before TP1 (hunted) or in total (not)
            beyond = (mae_to_tp1 - 1.0) if stopped else np.nan

            kb = int(np.searchsorted(btc_ts, end_ts, side="right")) - 1
            btc_24h = sign * (btc_c[kb - 6] - btc_c[kb]) / btc_c[kb] * 100 if kb >= 6 else np.nan
            med = np.median(vol[j - 20:j])
            hour = pd.Timestamp(int(ts15[s]), unit="ms").hour
            rows.append(dict(
                sym=sym, side=side, ts=int(ts15[s]), r=res - FEE * abs(e) / risk, how=how, mfe=mfe,
                tp1=tps[0], final=tps[-1], sl_atr=risk / a, sl_pct=risk / abs(e) * 100,
                number=sw.number, depth=sw.depth_atr, touches=sw.pool.touches, age=sw.pool_age_h4,
                choch_bars=ch.bars, rel_vol=vol[j] / med if med > 0 else np.nan,
                bias=_bias(H4h, H4l, k4, r.swing), btc_24h=btc_24h,
                approach=(hc[j - 1] - hc[j - 25]) / a,  # rally INTO the swept high, H1 ATR
                session="Asia" if hour < 8 else "EU" if hour < 13 else "US" if hour < 21 else "late",
                hunted=hunted, tp1_3d=k_tp1 >= 0, fin_3d=k_fin >= 0, beyond=beyond,
                beyond_atr=beyond * risk / a if stopped else np.nan,
                **_what_ifs(e, risk, tps, a, stop, sw.pool.level, mh, ml, mc, s, r.hold_m15),
            ))
    return rows


def category(d: pd.DataFrame) -> pd.Series:
    c = pd.Series("WIN", index=d.index)
    c[d.r <= 0] = "BE/fee"
    loss = d.how == "stop"
    c[loss & d.hunted] = "A stop hunted"
    c[loss & ~d.hunted & (d.mfe >= 1.0)] = "B right then wrong"
    c[loss & ~d.hunted & (d.mfe < 0.5)] = "C wrong from entry"
    c[loss & ~d.hunted & (d.mfe >= 0.5) & (d.mfe < 1.0)] = "D in between"
    c[(d.how == "expired") & (d.r < 0)] = "E expired at a loss"
    return c


WHAT_IFS = ["exit on close back beyond pool", "SL +0.5 ATR", "SL +1.0 ATR", "TP 1R only", "TP 1.5R only", "half at 1R, rest as is",
            "hold 48h", "hold 72h", "limit at pool (retest)", "limit 50% to SL"]


def report(d: pd.DataFrame, name: str):
    d = d.assign(cat=category(d))
    print(f"\n===== {name}: {len(d)} trades, net {d.r.mean():+.3f}R ±{se_by_day(d.r, d.ts):.3f}, "
          f"win {(d.r > 0).mean():.0%}")
    t = d.groupby("cat").agg(n=("r", "size"), avg_r=("r", "mean"), mfe=("mfe", "median"))
    t["share"] = t.n / len(d)
    print(t.round(3).to_string())

    stops = d[d.how == "stop"]
    print(f"\nfull stops: {len(stops)} ({len(stops) / len(d):.0%} of trades)")
    print(f"  later reached TP1 within 3 days (A): {stops.hunted.mean():.0%}")
    print(f"  later reached the final TP within 3 days: {(stops.fin_3d & stops.hunted).mean():.0%}")
    a = stops[stops.hunted]
    if len(a):
        q = a.beyond_atr.quantile([.25, .5, .75]).round(2).tolist()
        print(f"  A: price went beyond the stop by (H1 ATR) p25/p50/p75 = {q} before TP1;"
              f" within +0.5 ATR: {(a.beyond_atr <= .5).mean():.0%}, +1 ATR: {(a.beyond_atr <= 1).mean():.0%}")
    nh = stops[~stops.hunted]
    if len(nh):
        print(f"  not hunted: kept going beyond the stop by median {nh.beyond_atr.median():.2f} ATR "
              f"(3 days) - a real breakout")

    print("\nprofile (median; share for flags) by group:")
    prof = d.groupby("cat").agg(
        n=("r", "size"), depth=("depth", "median"), repeat=("number", lambda x: (x > 1).mean()),
        equal=("touches", lambda x: (x > 0).mean()), age_h4=("age", "median"),
        choch_bars=("choch_bars", "median"), rel_vol=("rel_vol", "median"), approach=("approach", "median"),
        sl_atr=("sl_atr", "median"), sl_pct=("sl_pct", "median"), tp1_rr=("tp1", "median"),
        btc_with=("btc_24h", lambda x: (x > 0).mean()), range_h4=("bias", lambda x: (x == "range").mean()),
        against_h4=("bias", lambda x: (x == "against").mean()),
    )
    print(prof.round(2).to_string())

    print("\nloss mix by context (share of trades in each group):")
    for col, f in (("session", None), ("bias", None), ("approach", [-99, 0, 2, 4, 99]),
                   ("btc_24h", [-99, -1, 0, 1, 99]), ("sl_atr", [0, .75, 1.25, 2, 9]), ("choch_bars", [0, 2, 4, 8, 16]), ("tp1", [0, 1.5, 2.5, 4, 99])):
        key = d[col] if f is None else pd.cut(d[col], f).astype(str)
        x = pd.crosstab(key, d.cat, normalize="index").round(2)
        x.insert(0, "n", key.value_counts())
        x.insert(1, "avg_r", d.groupby(key).r.mean().round(3))
        print(f"-- {col}\n{x.to_string()}")

    print("\nwhat-if (same trades, net R; limit entries count only filled trades):")
    print(f"  {'base':28s} n={len(d):5d} net {d.r.mean():+.3f} win {(d.r > 0).mean():.0%}")
    for w in WHAT_IFS:
        x = d[w].dropna()
        print(f"  {w:28s} n={len(x):5d} net {x.mean():+.3f} ±{se_by_day(x, d.ts[x.index]):.3f} win {(x > 0).mean():.0%}")


def main():
    data = load()
    btc_h4 = data["BTC/USDT:USDT"][2]
    btc = (btc_h4["ts"].to_numpy(np.int64) + L.H4_MS, btc_h4["close"].to_numpy(float))
    variants = {"base (H4 swing 5)": Rules(), "bigger pools (H4 swing 10)": replace(Rules(), swing=10)}
    with Procs() as procs:
        for name, r in variants.items():
            out = procs.map(scan, [(s, data[s], btc, r) for s in data])
            d = pd.DataFrame([x for rows in out for x in rows])
            d.to_pickle(f"data/research/sweep_anatomy_{r.swing}.pkl")
            for part, label in ((d[d.ts < SPLIT], "DEV"), (d[d.ts >= SPLIT], "VALIDATION")):
                report(part, f"{name} | {label}")


if __name__ == "__main__":
    main()
