"""An earlier CHoCH for liquidity-sweep, as the trader reads it (TRUMP #59,
2026-12-23): the M15 swing is made of candle BODIES, it is the newest one (also
one formed after the sweep), and the break is a close clearly beyond it. Only
the detection changes; every other rule, stop, target and exit is the live one.

Bar fixed before the first run: earlier than live, and R per trade no worse
than live on both dev and validation. All periods have been looked at before.

  uv run python -m scripts.research.sweep_choch_body run|report|trump
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_smc as X
from toolkit import liquidity as L
from toolkit import sweep as S

OUT = X.OUT.with_name("choch_body_events.pkl")
CFG, LQ, METHOD = X.CFG, X.LQ, X.METHOD
# name: (swing made of, newest swing instead of the last before the sweep ended, close beyond by x ATR M15)
VARIANTS = {
    "OLD RULE": ("wick", False, 0.0),
    "wick, newest": ("wick", True, 0.0),
    "body, before sweep": ("body", False, 0.0),
    "body, newest": ("body", True, 0.0),
    "body, newest, 0.1 ATR": ("body", True, 0.1),
    "body, newest, 0.25 ATR": ("body", True, 0.25),
    "body, newest, 0.5 ATR": ("body", True, 0.5),
}


def swings(o, l, c, kind: str, fractal: int) -> np.ndarray:
    """SHORT space: the swing low at each bar that is one, else nan."""
    x = np.minimum(o, c) if kind == "body" else l
    roll = pd.Series(x).rolling(2 * fractal + 1, center=True).min().to_numpy()
    return np.where(x == roll, x, np.nan)


def detect(ts, h, c, a, low, start: int, pool: float, extreme: float, newest: bool, margin: float,
           fractal: int = 2, window: int = 16, lookback: int = 48) -> L.Choch | None:
    """toolkit.liquidity.find_choch with the swing and the break as given."""
    def last(before: int):  # the newest swing confirmed by the close of bar before - 1
        for i in range(before - 1 - fractal, max(fractal, start - lookback) - 1, -1):
            if low[i] == low[i]:
                return float(low[i])
        return None

    level = last(start)
    for j in range(start, min(start + window, len(h))):
        extreme = max(extreme, h[j])
        if (ts[j] + L.M15_MS) % L.H1_MS == 0 and c[j] > pool:
            return None
        if newest:
            level = last(j)
        if level is not None and c[j] < level - margin * a[j]:
            return L.Choch(m15=j, level=level, extreme=float(extreme), bars=j - start + 1)
    return None


def one(item) -> list[dict]:
    era, coin = item
    d = X.load(era, coin)
    if d is None:
        return []
    m15, h1, h4 = d["m15"], d["h1"], d["h4"]
    arr = R._m15_arrays(m15)
    ts15, ts1, ts4 = arr["ts"], h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    rel = (h1.volume / h1.volume.shift(1).rolling(20).median()).to_numpy()
    rows = []
    for side in ("SHORT", "LONG"):
        o, h, l, c = L.oriented(m15, side)
        a15 = L._atr(h, l, c)
        fo, fh, fl, fc = L.oriented(h1, side)
        a1 = L._atr(fh, fl, fc)
        _, H, Lo, C = L.oriented(h4, side)
        a4 = L._atr(H, Lo, C)
        low = {k: swings(o, l, c, k, LQ.choch_fractal) for k in ("wick", "body")}
        for sw in L.find_sweeps(h1, S.all_pools(h4, h1, side, CFG), side, max_age_h4=LQ.pool_max_age_htf):
            j = sw.h1
            end = int(ts1[j] + L.H1_MS)
            if j < 720 or not rel[j] >= LQ.min_sweep_volume or L.is_weekend(int(ts1[j])) or sw.depth_atr > LQ.max_depth_atr \
                    or (era == "old" and end >= X.OLD_END):
                continue
            k4 = L._h4_last_closed(ts4, end)
            if not CFG.screener.min_atr_pct <= a4[k4] / abs(C[k4]) * 100 <= CFG.screener.max_atr_pct:
                continue
            start = int(np.searchsorted(ts15, end))
            for name, (kind, newest, margin) in VARIANTS.items():
                ch = detect(ts15, h, c, a15, low[kind], start, sw.pool.level, sw.extreme, newest, margin,
                            LQ.choch_fractal, LQ.choch_window_bars)
                if name == "OLD RULE":
                    assert ch == L.find_choch(m15, end, sw.pool.level, sw.extreme, side, fractal=LQ.choch_fractal,
                                              window=LQ.choch_window_bars)
                if name == "body, newest, 0.1 ATR":  # live since 2026-12-24
                    assert ch == L.find_choch(m15, end, sw.pool.level, sw.extreme, side, fractal=LQ.choch_fractal,
                                              window=LQ.choch_window_bars, break_atr=0.1)
                if ch is None or ch.m15 + 5 >= len(ts15):
                    continue
                s = ch.m15 + 1
                wick = float(fh[j] - max(fo[j], fc[j]))
                stop = L.review_stop(ch.extreme, {"atr_h1": a1[j], "wick": wick, "wick_atr": wick / a1[j]}, LQ)
                entry = float(c[s - 1])
                if not 0.5 <= (stop - entry) / a1[j] <= 3.5:
                    continue
                lv = L.opposite_levels(h4, side, int(ts15[s]), swing=LQ.pool_swing, count=4)
                t = L.review_targets(entry, stop, lv, LQ, CFG.risk.min_rr, CFG.risk.max_rr)
                p = lambda x: L.real_price(x, side)  # noqa: E731
                res = R.score(side, p(entry), p(stop), [p(x) for x in t["take_profits"]], METHOD.management, arr, s,
                              METHOD.expire_after_bars, p(sw.pool.level))
                if res:
                    rows.append(dict(v=name, era=era, sym=coin, side=side, ts=int(ts15[s]), sweep=end, bars=ch.bars,
                                     pool_key=f"{sw.pool.kind}{sw.pool.bar}", entry=entry, sl=float((stop - entry) / a1[j]),
                                     sl_pct=float((stop - entry) / abs(entry) * 100), **{f"mkt_{k}": x for k, x in res.items()}))
    return rows


def run() -> None:
    items = [("hist", c) for c in R._coins()] + [("old", f.stem) for f in sorted(X.OLD_RAW.glob("*.pkl"))]
    items += [("recent", k.split("/")[0]) for k in pd.read_pickle(X.RECENT)]
    with Procs(max(1, (os.cpu_count() or 4) - 3), maxtasksperchild=8) as procs:
        rows = [x for r in procs.imap_unordered(one, items) for x in r]
    pd.DataFrame(rows).to_pickle(OUT)
    print(len(rows), "->", OUT)


def report() -> None:
    ev = pd.read_pickle(OUT)
    dd = {v: pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in g.groupby("era")]) for v, g in ev.groupby("v")}
    four = lambda d: [*X.periods(d), ("rec", d[d.era == "recent"])]  # noqa: E731
    key = ["era", "sym", "side", "sweep"]
    live = dd["OLD RULE"].drop_duplicates(key).set_index(key)
    for v in VARIANTS:
        d = dd[v]
        cells = " | ".join(f"{p} n={len(g):4d} {g.mkt_r.mean():+.3f}±{R.se_by_day(g.mkt_r, g.ts):.3f}" for p, g in four(d))
        print(f"{v:24s} {cells} | all {d.mkt_r.mean():+.3f}±{R.se_by_day(d.mkt_r, d.ts):.3f} gross {d.mkt_gross.mean():+.3f} "
              f"win {(d.mkt_gross > 0).mean():.0%} bars {d.bars.median():.0f} SL {d.sl.median():.2f} ATR")
        if v == "OLD RULE":
            continue
        x = d.drop_duplicates(key).set_index(key)
        both = x.join(live.add_suffix("_l"), how="inner")
        gain = both.bars_l - both.bars
        only, lost = x[~x.index.isin(live.index)], live[~live.index.isin(x.index)]
        dl = both.mkt_r - both.mkt_r_l
        e = both[gain > 0]
        de = e.mkt_r - e.mkt_r_l
        print(f"{'':24s} same sweeps {len(both)}: earlier {(gain > 0).mean():.0%}, later {(gain < 0).mean():.0%}; Δ {dl.mean():+.3f}±{R.se_by_day(dl, both.ts):.3f}"
              f" | the earlier ones: {gain[gain > 0].median() * 15:.0f} min (median), Δ {de.mean():+.3f}±{R.se_by_day(de, e.ts):.3f}"
              f" | only here {len(only)} at {only.mkt_r.mean():+.3f}, only old {len(lost)} at {lost.mkt_r.mean():+.3f}")


def trump() -> None:
    from datetime import datetime, timezone

    from toolkit.binance_client import fetch_ohlcv, make_exchange
    m = S._with_ts(fetch_ohlcv(make_exchange(), "TRUMP/USDT:USDT", "15m", 300, now=datetime(2026, 12, 23, 17, tzinfo=timezone.utc)))
    o, h, l, c = L.oriented(m, "SHORT")
    ts, a = m["ts"].to_numpy(np.int64), L._atr(h, l, c)
    start = int(np.searchsorted(ts, int(datetime(2026, 12, 23, 12, tzinfo=timezone.utc).timestamp() * 1000)))
    for v, (kind, newest, margin) in VARIANTS.items():
        ch = detect(ts, h, c, a, swings(o, l, c, kind, 2), start, 0.7738, 0.7779, newest, margin)
        at = None if ch is None else pd.Timestamp(int(ts[ch.m15]), unit="ms") + pd.Timedelta(hours=7)
        print(f"{v:24s}", None if ch is None else f"candle {at:%H:%M} (VN) level {ch.level} close {c[ch.m15]} ({(ch.level - c[ch.m15]) / a[ch.m15]:.2f} ATR)")


if __name__ == "__main__":
    {"run": run, "report": report, "trump": trump}[sys.argv[1]]()
