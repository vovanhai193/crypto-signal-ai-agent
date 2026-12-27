"""Factors taken from the strategies on Minara's marketplace, measured on the live
rules of trend-pullback, liquidity-sweep and breakout-volume.
Results and the list of factors: docs/research/minara-factors.md.

GATE, fixed before the first run. Groups: the third of trades the strategies would
prefer against the rest (thirds cut on dev + val), or yes against no. PASS = same
sign on dev and val, |t| >= 2 on dev + val together, same sign on old; then one look
at rec. 19 factors x 3 methods + 3 exits x 3 methods = 66 tests, so 1-3 may reach
|t| >= 2 by luck; only |t| >= 3.4 would survive a correction for that many. All
periods were read by earlier studies. Every value uses bars closed at the entry.

  uv run python -m scripts.research.minara_factors trades    # every trade of the three methods, ~40s
  uv run python -m scripts.research.minara_factors factors   # needs trades
  uv run python -m scripts.research.minara_factors exits     # needs trades
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import breakout_context as BC
from scripts.research import pause_engulf as PE
from scripts.research import review_replay as R
from scripts.research import sweep_broken_levels as SB
from scripts.research import sweep_smc as X
from scripts.research.breakout_replay import H24, MGMT
from toolkit import liquidity as L
from toolkit.breakout import break_quality, strong_candle, structure_break
from toolkit.indicators import atr, ema

CFG = R.CFG
TRADES = X.OUT.with_name("minara_trades.pkl")
_score = R.score


def _keep_prices(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation=None, trail_src=None):
    res = _score(direction, entry, stop, tps, mgmt, m15, s, hold, invalidation, trail_src)
    return res and res | {"entry": entry, "stop": stop, "tps": tuple(tps)}


def _breakout(item) -> list[dict]:
    """The live rule of breakout-volume, as breakout_context.py, on any era."""
    era, coin = item
    d = X.load(era, coin)
    if d is None:
        return []
    p, sc, h1, arr = CFG.breakout, CFG.screener, d["h1"], R._m15_arrays(d["m15"])
    o, hi, lo, c, v = (h1[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    ts, a = h1.ts.to_numpy(np.int64), atr(h1, CFG.risk.atr_period).to_numpy()
    vmean = h1.volume.rolling(p.volume_mean_bars).mean().shift(1).to_numpy()
    own, rows = BC._trend(d["h4"]), []
    for t in range(300, len(h1)):
        end = int(ts[t] + L.H1_MS)
        if not vmean[t] > 0 or v[t] < p.min_rel_volume * vmean[t] or not sc.min_atr_pct <= a[t] / c[t] * 100 <= sc.max_atr_pct:
            continue
        b = structure_break(hi, lo, c, t, a[t], p)
        if b is None or b["break_atr"] < p.min_break_atr:
            continue
        side, sign = b["direction"], 1 if b["direction"] == "LONG" else -1
        if BC._at(own, end) != sign or not strong_candle(break_quality(o, hi, lo, c, t, a[t - 1], side, b["level"], p), p):
            continue
        s = int(np.searchsorted(arr["ts"], end))
        if s + H24 > len(arr["ts"]) or arr["ts"][s] != end:
            continue
        risk = p.sl_atr * a[t]
        res = _keep_prices(side, c[t], c[t] - sign * risk, [c[t] + sign * p.tp_r * risk], MGMT["fixed"][1], arr, s, H24)
        if res:
            rows.append(dict(era=era, sym=coin, side=side, ts=end, **res))
    return rows


def _one(job) -> list[dict]:
    method, item = job
    R.score = _keep_prices
    if method == "breakout":
        rows = _breakout(item)
    elif method == "sweep":
        rows = [{k.removeprefix("mkt_"): v for k, v in r.items()} for r in SB.one(item) if r["v"] == "not closed through"]
    else:
        rows = [{k.removeprefix("x_"): v for k, v in r.items()} for r in PE.run(item)
                if r["kind"] == "candle" and r["pattern"] in ("live", "pause1", "pause2")]
    if method == "sweep" or not rows:
        return [{**r, "method": method} for r in rows]
    end_old = X.OLD_END if item[0] == "old" else np.inf
    return [{**r, "method": method} for r in rows if r["ts"] < end_old]


def trades() -> None:
    items = PE.T.items()
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        d = pd.DataFrame([r for part in procs.imap_unordered(_one, [(m, i) for m in ("trend", "sweep", "breakout") for i in items]) for r in part])
    keep = []
    for (method, era), g in d.groupby(["method", "era"]):
        hours = CFG.signals.dedupe_hours if method != "trend" else 6
        keep.append(R.dedupe(g.assign(x_r=g.r, x_out=g.out), "x", hours=0 if method == "sweep" else hours, per_pool=method == "sweep"))
    d = pd.concat(keep).reset_index(drop=True)
    d["per"] = np.where(d.era == "old", "old", np.where(d.era == "recent", "rec", np.where(d.ts < R.SPLIT, "dev", "val")))
    d[["method", "era", "per", "sym", "side", "ts", "entry", "stop", "tps", "r", "gross", "fee", "out", "how", "mfe", "mae"]].to_pickle(TRADES)
    for m, g in d.groupby("method"):
        print(f"{m:9s} n={len(g):5d} {g.r.mean():+.3f}±{R.se_by_day(g.r, g.ts):.3f} | " + " ".join(f"{p} {x.r.mean():+.3f} ({len(x)})" for p, x in g.groupby("per")))


# ------------------------------------------------------------------- factors
# name: (what the strategies say, True = the high third is preferred / the flag is good)
FACTORS = {
    "breadth": ("share of coins beyond their 20-day mean, on the trade's side", True),
    "clean": ("market moves straight: median 7-day efficiency ratio of the coins", True),
    "dispersion": ("7-day returns spread wide across coins, against its 90-day median", True),
    "btc60": ("BTC on the trade's side of its 60-day mean", True),
    "btc_calm": ("BTC 7-day volatility against its 90-day median", False),
    "rs30": ("30-day return ranked across coins, on the trade's side", True),
    "rs7": ("7-day return ranked across coins, on the trade's side", True),
    "vol_rank": ("30-day volatility ranked across coins", False),
    "mom14": ("price beyond its level 14 days ago, on the trade's side", True),
    "ema200": ("H4 EMA50 beyond EMA200, on the trade's side", True),
    "extended": ("distance from the H4 EMA50 in ATR, on the trade's side", False),
    "rsi": ("RSI(14) H1 on the trade's side", True),
    "rsi_reset": ("lowest RSI(14) H1 of the last 24 bars, on the trade's side", False),
    "atr_regime": ("ATR(14) H1 against its mean of 100 bars", False),
    "squeeze": ("Bollinger width H1 at its narrowest in the 12 bars before, percentile of 120", False),
    "delta20": ("volume weighted by where each H1 bar closes, 20 bars, on the trade's side", True),
    "volume2": ("the H1 bar before the last one also had volume >= 1.5x", True),
    "streak": ("the method's last 3 closed trades all lost", False),
    "coin_loss": ("the method's last trade on this coin lost, less than 24h ago", False),
}
H1, H4 = L.H1_MS, L.H4_MS


def series(coin: str) -> pd.DataFrame:
    """15m bars of the three data sets, joined."""
    from scripts.research.minara_rules import series as joined
    return joined(coin)


def _coins() -> list[str]:
    return sorted({c for _, c in PE.T.items()})


def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up, down = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean(), (-d).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / down)


def _coin(job) -> tuple:
    """Closes on the H4 grid for the market panel, and this coin's own facts at its trades."""
    coin, t = job
    m = series(coin)
    h1, h4 = R._agg(m, H1), R._agg(m, H4)
    panel = pd.Series(h4.close.to_numpy(float), index=h4.ts.to_numpy(np.int64) + H4, name=coin)
    if not len(t):
        return panel, None
    c1, v1 = h1.close, h1.volume
    end1, end4 = h1.ts.to_numpy(np.int64) + H1, h4.ts.to_numpy(np.int64) + H4
    a1, a4 = atr(h1, 14), atr(h4, 14)
    mid, sd = c1.rolling(20).mean(), c1.rolling(20).std()
    width = 4 * sd / mid
    clv = ((2 * c1 - h1.high - h1.low) / (h1.high - h1.low).replace(0, np.nan)).fillna(0)
    rsi = _rsi(c1)
    f1 = pd.DataFrame({
        "rsi": rsi, "rsi_lo": rsi.rolling(24).min(), "rsi_hi": rsi.rolling(24).max(),
        "atr_regime": a1 / a1.rolling(100).mean(),
        "squeeze": width.rolling(120).rank(pct=True).rolling(12).min().shift(1),
        "delta20": (clv * v1).rolling(20).sum() / v1.rolling(20).sum(),
        "volume2": (v1 / v1.rolling(20).mean().shift(1)).shift(1) >= 1.5,
    })
    c4, e50 = h4.close, ema(h4.close, 50)
    f4 = pd.DataFrame({"mom14": c4 / c4.shift(84) - 1, "ema200": (e50 - ema(c4, 200)).where(np.arange(len(c4)) >= 200),
                       "extended": (c4 - e50) / a4})
    i1 = np.searchsorted(end1, t.ts, side="right") - 1
    i4 = np.searchsorted(end4, t.ts, side="right") - 1
    x = pd.concat([f1.iloc[i1].reset_index(drop=True), f4.iloc[i4].reset_index(drop=True)], axis=1)
    x.index = t.index
    long = t.side == "LONG"
    sign = np.where(long, 1, -1)
    x["rsi"] = x.rsi.where(long, 100 - x.rsi)
    x["rsi_reset"] = x.rsi_lo.where(long, 100 - x.rsi_hi)
    for k in ("mom14", "ema200", "extended", "delta20"):
        x[k] = x[k] * sign
    for k in ("mom14", "ema200"):
        x[k] = (x[k] > 0).where(x[k].notna())
    return panel, x.drop(columns=["rsi_lo", "rsi_hi"])


def _market(p: pd.DataFrame, t: pd.DataFrame) -> pd.DataFrame:
    """Facts of the whole market at each trade, from the H4 closes of every coin."""
    enough = p.notna().sum(axis=1) >= 15
    r7, r30, step = p / p.shift(42) - 1, p / p.shift(180) - 1, np.log(p).diff()
    mean20 = p.rolling(120).mean()
    above = (p > mean20).where(mean20.notna()).mean(axis=1)
    er = (p - p.shift(42)).abs() / p.diff().abs().rolling(42).sum()
    spread = r7.std(axis=1)
    bvol = step["BTC"].rolling(42).std()
    b60 = p["BTC"] / p["BTC"].rolling(360).mean() - 1
    wide = {"breadth": above, "clean": er.median(axis=1), "dispersion": spread / spread.rolling(540).median(),
            "btc60": b60, "btc_calm": bvol / bvol.rolling(540).median()}
    i = np.searchsorted(p.index.to_numpy(), t.ts, side="right") - 1
    out = pd.DataFrame({k: v.where(enough).to_numpy()[i] for k, v in wide.items()}, index=t.index)
    col = p.columns.get_indexer(t.sym)
    for k, v in (("rs30", r30), ("rs7", r7), ("vol_rank", step.rolling(180).std())):
        out[k] = v.rank(axis=1, pct=True).where(enough, axis=0).to_numpy()[i, col]
    short = t.side == "SHORT"
    for k in ("breadth", "rs30", "rs7"):
        out[k] = out[k].mask(short, 1 - out[k])
    out["btc60"] = ((out.btc60 > 0) != short).where(out.btc60.notna())
    return out


def _history(t: pd.DataFrame) -> pd.DataFrame:
    """Losing runs of the method, from trades closed before the entry."""
    out = []
    for _, g in t.groupby(["method", "era"]):
        g = g.sort_values("ts")
        closed = g.sort_values("out")
        ends, lost = closed.out.to_numpy() + L.M15_MS, (closed.gross < -1e-9).to_numpy()
        k = np.searchsorted(ends, g.ts, side="right")
        streak = [bool(lost[n - 3:n].all()) if n >= 3 else np.nan for n in k]
        by = {c: (x.out.to_numpy() + L.M15_MS, (x.gross < -1e-9).to_numpy()) for c, x in closed.groupby("sym")}
        near = []
        for c, ts in zip(g.sym, g.ts):
            e, bad = by[c]
            n = int(np.searchsorted(e, ts, side="right"))
            near.append(bool(n and bad[n - 1] and ts - e[n - 1] < R.DAY))
        out.append(pd.DataFrame({"streak": streak, "coin_loss": near}, index=g.index))
    return pd.concat(out)


def factors() -> None:
    t = pd.read_pickle(TRADES)
    jobs = [(c, t[t.sym == c]) for c in _coins()]
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        got = procs.map(_coin, jobs, chunksize=1)
    panel = pd.concat([p for p, _ in got], axis=1).sort_index()
    f = t.join(pd.concat([x for _, x in got if x is not None])).join(_market(panel, t)).join(_history(t))
    f.to_pickle(TRADES.with_name("minara_factors.pkl"))
    main = f.per.isin(["dev", "val"])
    for method, g in f.groupby("method"):
        print(f"\n== {method}: {len(g)} trades, {g.r.mean():+.3f}")
        for name, (_, high) in FACTORS.items():
            v = g[name]
            ok = v.notna()
            if v[ok].astype(float).isin([0, 1]).all():
                good, thirds = v[ok].astype(bool) == high, ""
            else:
                a, b = v[main & ok].quantile([1 / 3, 2 / 3])
                x = v[ok].astype(float)
                good = x > b if high else x <= a
                thirds = " thirds " + " ".join(f"{g.r[ok][m].mean():+.3f}" for m in (x <= a, (x > a) & (x <= b), x > b))
            _verdict(name, g[ok], good, thirds)


def _verdict(name: str, d: pd.DataFrame, good: pd.Series, tail: str = "") -> None:
    by = {p: d.per == p for p in ("dev", "val", "old", "rec")}
    gap = {p: d.r[good & m].mean() - d.r[~good & m].mean() for p, m in by.items()}
    m = by["dev"] | by["val"]
    dl, se = X.diff(d[good & m], d[~good & m], "r")
    al, ase = X.diff(d[good], d[~good], "r")
    ok = abs(dl / se) >= 2 and np.sign(gap["dev"]) == np.sign(gap["val"]) == np.sign(gap["old"])
    print(f"{name:11s} n={good.sum():5d}/{len(d):5d} good {d.r[good].mean():+.3f} rest {d.r[~good].mean():+.3f} | dev+val {dl:+.3f}±{se:.3f} t={dl / se:+.1f}"
          f" | " + " ".join(f"{p} {x:+.3f}" for p, x in gap.items()) + f" | all {al:+.3f}±{ase:.3f} t={al / ase:+.1f} {'PASS' if ok else ''}{tail}")


# --------------------------------------------------------------------- exits
def _exit_coin(job) -> pd.DataFrame:
    """Same entries and stops, other ways out, up to 5 days; net of fee and 0.01% funding per 8h."""
    coin, t = job
    m = series(coin)
    ts, h, l, c = m.ts.to_numpy(np.int64), *(m[k].to_numpy(float) for k in ("high", "low", "close"))
    h1 = R._agg(m, H1)
    end1, c1, hi1, lo1 = h1.ts.to_numpy(np.int64) + H1, *(h1[k].to_numpy(float) for k in ("close", "high", "low"))
    a1 = atr(h1, 14).to_numpy()
    middle = ((h1.high.rolling(20).max() + h1.low.rolling(20).min()) / 2).to_numpy()
    rows = []
    for i, side, t0, entry, stop, gross, out in zip(t.index, t.side, t.ts, t.entry, t.stop, t.gross, t.out):
        s, k = int(np.searchsorted(ts, t0)), int(np.searchsorted(end1, t0, side="right")) - 1
        n = 480
        if s + n > len(ts) or ts[s + n - 1] - ts[s] != (n - 1) * L.M15_MS:
            continue
        sign, risk = (1 if side == "LONG" else -1), abs(entry - stop)
        fund = 1e-4 * entry / risk / 32
        row = {"i": i, "live": gross - fund * ((out - t0) / L.M15_MS + 1)}
        for name in ("chandelier", "midline", "3bars"):
            level, res, best = stop, None, -np.inf
            for q in range(n // 4):  # one H1 bar at a time: the stop first, then the rule at its close
                a = s + 4 * q
                bars = slice(a, a + 4)
                if (l[bars].min() <= level) if sign > 0 else (h[bars].max() >= level):
                    res = sign * (level - entry) / risk
                    break
                j = k + 1 + q
                best = max(best, sign * (hi1[j] if sign > 0 else lo1[j]))
                if name == "chandelier":
                    new = best - 3 * a1[k]
                    level = sign * max(sign * level, new)
                elif name == "midline" and sign * (c1[j] - middle[j]) < 0 or name == "3bars" and q == 2 and sign * (c1[j] - entry) < 0:
                    res = sign * (c1[j] - entry) / risk
                    break
                if name == "3bars" and q == 2:  # moving: back to the live rules
                    res = gross
                    q = int((out - t0) / L.M15_MS / 4)
                    break
            if name == "3bars" and out < t0 + 3 * H1:  # the live rules had closed it already
                res, q = gross, int((out - t0) / L.M15_MS / 4)
            if res is None:
                res = sign * (c[s + n - 1] - entry) / risk
            row[name] = res - fund * 4 * (q + 1)
        rows.append(row)
    return pd.DataFrame(rows).set_index("i") if rows else pd.DataFrame()


def exits() -> None:
    t = pd.read_pickle(TRADES)
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        d = t.join(pd.concat(procs.map(_exit_coin, [(c, g) for c, g in t.groupby("sym")], chunksize=1)), how="inner")
    for method, g in d.groupby("method"):
        print(f"\n== {method}: {len(g)} trades, live after fee and funding {(g.live - g.fee).mean():+.3f}")
        for name in ("chandelier", "midline", "3bars"):
            x = g[name] - g.live
            m = g.per.isin(["dev", "val"])
            se, al = R.se_by_day(x[m], g.ts[m]), R.se_by_day(x, g.ts)
            gap = {p: x[g.per == p].mean() for p in ("dev", "val", "old", "rec")}
            ok = abs(x[m].mean() / se) >= 2 and np.sign(gap["dev"]) == np.sign(gap["val"]) == np.sign(gap["old"])
            print(f"{name:11s} net {(g[name] - g.fee).mean():+.3f} | change dev+val {x[m].mean():+.3f}±{se:.3f} t={x[m].mean() / se:+.1f} | "
                  + " ".join(f"{p} {v:+.3f}" for p, v in gap.items()) + f" | all {x.mean():+.3f}±{al:.3f} {'PASS' if ok else ''}")


if __name__ == "__main__":
    {"trades": trades, "factors": factors, "exits": exits}[sys.argv[1]]()
