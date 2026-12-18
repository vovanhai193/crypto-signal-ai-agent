"""Mechanical (no-LLM) replay of the liquidity-sweep idea.

Pre-registered splits/criteria and results: docs/research/liquidity-sweep.md. Events come from toolkit/liquidity.py, the
same code the live snapshot uses.

Splits (fixed before looking): dev < 2025-07-01 <= validation < 2026-07-01 (hist/raw);
holdout = data/research/recent (2026-07 .. 2026-12), read only with --holdout.

  uv run python -m scripts.research.liquidity_sweep core       # does price reverse after a sweep?
  uv run python -m scripts.research.liquidity_sweep variants   # trade rules on dev (+ validation)
  uv run python -m scripts.research.liquidity_sweep cont       # trade WITH the sweep, dev
  uv run python -m scripts.research.liquidity_sweep check      # frozen rule; --holdout reads recent/ (once)
"""

from __future__ import annotations

import pickle
import sys
from dataclasses import dataclass, replace
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

from toolkit import liquidity as L

RAW = Path("data/research/hist/raw")
RECENT = Path("data/research/recent")
SPLIT = int(pd.Timestamp("2025-07-01", tz="UTC").timestamp() * 1000)
FEE = 0.001  # round trip, of notional
ATR_PCT = (0.8, 8.0)  # screener band on H4 ATR%, as the live screener


def agg(m: pd.DataFrame, ms: int) -> pd.DataFrame:
    g = m.assign(b=m.ts // ms * ms).groupby("b")
    n = g.size()
    d = pd.DataFrame(dict(open=g.open.first(), high=g.high.max(), low=g.low.min(), close=g.close.last(),
                          volume=g.volume.sum()))
    return d[n == ms // L.M15_MS].rename_axis("ts").reset_index()


def load(holdout: bool = False) -> dict:
    out = {}
    if holdout:
        data = pickle.loads((RECENT / "data.pkl").read_bytes())
        m15 = pickle.loads((RECENT / "m15.pkl").read_bytes())
        for s in data:
            out[s] = (m15[s].sort_values("ts").reset_index(drop=True), data[s][0], data[s][1])
        return out
    for f in sorted(RAW.glob("*.pkl")):
        m = pd.read_pickle(f).sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
        if len(m) < 9000:
            continue
        out[f.stem + "/USDT:USDT"] = (m, agg(m, L.H1_MS), agg(m, L.H4_MS))
    return out


# ---------------------------------------------------------------- rules

@dataclass(frozen=True)
class Rules:
    swing: int = 5              # H4 bars each side of a pool
    max_age_h4: int = 60        # pool lifetime
    entry: str = "choch"        # "h1": close of the sweep bar; "choch": M15 change of character
    choch_window: int = 16      # M15 bars to wait for it
    min_depth: float = 0.0      # wick beyond the pool, H1 ATR
    max_depth: float = 1.5
    number: str = "any"         # "first", "repeat" (2+), "any"
    min_touches: int = 0        # equal highs at the pool
    sl_buffer: float = 0.1      # beyond the extreme, H1 ATR
    min_sl_pct: float = 0.0     # floor on stop distance, % of price (fees)
    max_sl_atr: float = 3.0
    target: str = "struct"      # "struct": opposite H4 pools; "r2", "r3": one fixed target
    min_rr: float = 1.0
    hold_m15: int = 96          # 24 h
    manage: bool = True         # deployed management (half at TP1 / 3R, stop to entry)
    one_per_pool: bool = True   # one trade per pool


def simulate(e, risk, tps, h, l, c, s, hold, manage=True):
    """SHORT orientation, from M15 bar s. Deployed management (service/sizing.py):
    half at TP1 (or 3R for a single far TP) then stop to entry; stop to entry at 2R
    when the first target is beyond it. Stop first inside a bar."""
    stop, half, bank, final, moved = -1.0, False, 0.0, tps[-1], False
    part = tps[0] if len(tps) > 1 else (3.0 if final > 3 else None)
    be = 2.0 if tps[0] > 2 else None
    if not manage:
        part = be = None
    mfe = 0.0
    end = min(s + hold, len(c))
    for j in range(s, end):
        fav, adv, w = (e - l[j]) / risk, (e - h[j]) / risk, 0.5 if half else 1.0
        if adv <= stop:
            return bank + w * stop, j, "stop" if stop < 0 else "entry", mfe
        mfe = max(mfe, fav)
        new = stop
        if part and not half and fav >= part:
            half, bank, w, new = True, 0.5 * part, 0.5, 0.0
        if be and fav >= be:
            new = 0.0
        if fav >= final:
            return bank + w * final, j, "target", mfe
        moved = moved or new > stop
        stop = max(stop, new)
    j = end - 1
    return bank + (0.5 if half else 1.0) * (e - c[j]) / risk, j, "expired", mfe


def targets(r: Rules, e, risk, levels):
    if r.target.startswith("r"):
        return [float(r.target[1:])]
    rr = [(e - x) / risk for x in levels]
    rr = [x for x in rr if x >= r.min_rr]
    if not rr:
        return None
    tps = [rr[0]] + [x for x in rr[1:] if x >= 2.0][:1]
    if tps[-1] > 10:
        tps = [x for x in tps if x <= 10] or None
    return tps


def scan(args):
    sym, (m15, h1, h4), r, mode = args
    ts15 = m15["ts"].to_numpy(np.int64)
    rows = []
    for side in ("SHORT", "LONG"):
        _, H4h, H4l, H4c = L.oriented(h4, side)
        a4 = L._atr(H4h, H4l, H4c)
        ts4 = h4["ts"].to_numpy(np.int64)
        _, hh, hl, hc = L.oriented(h1, side)
        a1 = L._atr(hh, hl, hc)
        ts1 = h1["ts"].to_numpy(np.int64)
        _, mh, ml, mc = L.oriented(m15, side)
        pools = L.find_pools(h4, side, swing=r.swing)
        sweeps = L.find_sweeps(h1, pools, side, max_age_h4=r.max_age_h4)
        used: set[int] = set()
        busy_until = -1
        for sw in sweeps:
            j = sw.h1
            if j < 300:
                continue
            end_ts = int(ts1[j] + L.H1_MS)
            k4 = int(np.searchsorted(ts4, end_ts - L.H4_MS, side="right")) - 1
            atr_pct = a4[k4] / abs(H4c[k4]) * 100
            info = dict(sym=sym, side=side, ts=end_ts, depth=sw.depth_atr, number=sw.number,
                        touches=sw.pool.touches, pools=sw.pools_swept, age=sw.pool_age_h4, atr_pct=atr_pct)
            if mode == "core":
                vol = h1["volume"].to_numpy(float)
                info["rel_vol"] = vol[j] / np.median(vol[j - 20:j]) if np.median(vol[j - 20:j]) > 0 else np.nan
                info["bias"] = _bias(H4h, H4l, k4, r.swing)
                c0 = hc[j]
                fwd = {f"f{k}": (c0 - hc[j + k]) / a1[j] if j + k < len(hc) else np.nan for k in (4, 8, 24)}
                rows.append(dict(info, fee_atr=FEE * abs(c0) / a1[j], **fwd))
                continue
            if mode == "cont":
                rows += _continuation(info, r, sw, j, hh, hl, hc, a1, mh, ml, mc, ts15, end_ts, atr_pct)
                continue
            # trade rules
            if not ATR_PCT[0] <= atr_pct <= ATR_PCT[1]:
                continue
            if not r.min_depth <= sw.depth_atr <= r.max_depth:
                continue
            if r.number == "first" and sw.number != 1 or r.number == "repeat" and sw.number < 2:
                continue
            if sw.pool.touches < r.min_touches:
                continue
            if r.one_per_pool and sw.pool.bar in used:
                continue
            if r.entry == "h1":
                s = int(np.searchsorted(ts15, end_ts))
                e, extreme = hc[j], sw.extreme
            else:
                ch = L.find_choch(m15, end_ts, sw.pool.level, sw.extreme, side, window=r.choch_window)
                if ch is None:
                    continue
                s, e, extreme = ch.m15 + 1, mc[ch.m15], ch.extreme
            if s >= len(mc) or s <= busy_until:
                continue
            a = a1[j]
            stop = extreme + r.sl_buffer * a
            risk = stop - e
            if risk <= 0 or risk > r.max_sl_atr * a or risk / abs(e) * 100 < r.min_sl_pct:
                continue
            levels = L.opposite_levels(h4, side, int(ts15[s]), swing=r.swing, count=4)
            tps = targets(r, e, risk, levels)
            if not tps:
                continue
            res, out_j, how, mfe = simulate(e, risk, tps, mh, ml, mc, s, r.hold_m15, r.manage)
            fee = FEE * abs(e) / risk
            used.add(sw.pool.bar)
            busy_until = out_j
            rows.append(dict(info, ts=int(ts15[s]), gross=res, r=res - fee, fee=fee, how=how, mfe=mfe,
                             tp1=tps[0], ntp=len(tps), sl_atr=risk / a, sl_pct=risk / abs(e) * 100))
    return rows


@dataclass(frozen=True)
class Cont:
    """Trade WITH the sweep: price that wicks through an H4 pool and closes back
    inside tends to go on through it (core test, 2026-12-19). Entry at the sweep
    bar's close, stop `stop_atr` H1 ATR away, one fixed target."""
    stop_atr: float = 1.0
    rr: float = 2.0
    hold_m15: int = 64
    number: str = "any"
    max_depth: float = 1.5
    stop_at_bar: bool = False   # stop beyond the sweep bar's other end instead
    swing: int = 5
    max_age_h4: int = 60


def _continuation(info, r, sw, j, hh, hl, hc, a1, mh, ml, mc, ts15, end_ts, atr_pct):
    if not ATR_PCT[0] <= atr_pct <= ATR_PCT[1] or sw.depth_atr > r.max_depth:
        return []
    if r.number == "first" and sw.number != 1 or r.number == "repeat" and sw.number < 2:
        return []
    s = int(np.searchsorted(ts15, end_ts))
    if s >= len(mc):
        return []
    # the trade goes UP in SHORT orientation: flip once more so simulate() sees a short
    e = -hc[j]
    risk = (hc[j] - hl[j] + 0.1 * a1[j]) if r.stop_at_bar else r.stop_atr * a1[j]
    if risk <= 0:
        return []
    res, out_j, how, mfe = simulate(e, risk, [r.rr], -ml, -mh, -mc, s, r.hold_m15, manage=True)
    fee = FEE * abs(e) / risk
    return [dict(info, ts=int(ts15[s]), gross=res, r=res - fee, fee=fee, how=how, mfe=mfe, out=int(ts15[out_j]),
                 sl_atr=risk / a1[j], sl_pct=risk / abs(e) * 100)]


CONT = {
    "cont: 1 ATR stop, 2R, 16h": {},
    "cont: 1 ATR, 1.5R": dict(rr=1.5),
    "cont: 1 ATR, 3R": dict(rr=3.0),
    "cont: 0.7 ATR, 2R": dict(stop_atr=0.7),
    "cont: 1.5 ATR, 2R": dict(stop_atr=1.5),
    "cont: stop beyond sweep bar, 2R": dict(stop_at_bar=True),
    "cont: hold 8h": dict(hold_m15=32),
    "cont: hold 24h": dict(hold_m15=96),
    "cont: first sweep only": dict(number="first"),
    "cont: repeat sweeps only": dict(number="repeat"),
    "cont: depth <= 0.5": dict(max_depth=0.5),
}


def continuation(data, procs, only_dev=True):
    weeks = 50.0
    for name, kw in CONT.items():
        d = run(data, Cont(**kw), "cont", procs)
        d = _dedupe_open(d)
        dev, val = split(d)
        line(name + " | DEV", dev, weeks)
        if not only_dev:
            line(name + " | VAL", val, 52.0)


FROZEN = Cont()  # chosen on DEV 2026-12-19: simplest rule within 1 SE of the best


def check(data, procs, holdout=False):
    """The frozen rule, once, on validation (or on the holdout)."""
    d = _dedupe_open(run(data, FROZEN, "cont", procs))
    parts = [("HOLDOUT", d)] if holdout else list(zip(("DEV", "VAL"), split(d)))
    for name, part in parts:
        weeks = (part.ts.max() - part.ts.min()) / (7 * 86_400_000)
        line(f"FROZEN | {name}", part, weeks)
        for side, g in part.groupby("side"):
            line(f"  {name} {side}", g, weeks)
    q = pd.to_datetime(d.ts, unit="ms").dt.to_period("Q").astype(str)
    for k, g in d.groupby(q):
        line(f"  {k}", g, 13.0)
    d.to_pickle(f"data/research/hist/ls_cont_{'holdout' if holdout else 'hist'}.pkl")


def _dedupe_open(d):
    if d.empty:
        return d
    keep, busy = [], {}
    for idx, sym, side, ts, out in d.sort_values("ts")[["sym", "side", "ts", "out"]].itertuples():
        if ts <= busy.get((sym, side), -1):
            continue
        busy[(sym, side)] = out
        keep.append(idx)
    return d.loc[keep]


def _bias(h, l, k4, swing):
    """H4 structure at bar k4 in SHORT orientation (toolkit.sweep._structure):
    'with' = the swept high is against a down-structure (LH+LL: the sweep is
    a pullback into a falling market, reversal = with the trend), 'against' =
    up-structure (HH+HL), else 'range'."""
    hs = [i for i in range(swing, k4 - swing + 1) if h[i] == h[i - swing:i + swing + 1].max()][-2:]
    ls = [i for i in range(swing, k4 - swing + 1) if l[i] == l[i - swing:i + swing + 1].min()][-2:]
    if len(hs) < 2 or len(ls) < 2:
        return "range"
    up = h[hs[1]] > h[hs[0]] and l[ls[1]] > l[ls[0]]
    down = h[hs[1]] < h[hs[0]] and l[ls[1]] < l[ls[0]]
    return "against" if up else "with" if down else "range"


def run(data, r, mode, procs):
    out = procs.map(scan, [(s, data[s], r, mode) for s in data])
    return pd.DataFrame([x for rows in out for x in rows])


def se_by_day(x: pd.Series, ts: pd.Series) -> float:
    day = x.groupby(ts // 86_400_000).agg(["sum", "count"])
    return float(np.sqrt(((day["sum"] - x.mean() * day["count"]) ** 2).sum()) / len(x)) if len(x) else np.nan


def line(name, d, weeks):
    if d.empty:
        return print(f"{name:40s} n=0")
    cum = d.sort_values("ts").r.cumsum()
    print(f"{name:40s} n={len(d):5d} ({len(d) / weeks:4.1f}/wk) win {(d.r > 0).mean():4.0%} "
          f"net {d.r.mean():+.3f} ±{se_by_day(d.r, d.ts):.3f} gross {d.gross.mean():+.3f} fee {d.fee.mean():.3f} "
          f"DD {(cum.cummax() - cum).max():5.1f} SL {d.sl_pct.median():.2f}%", flush=True)


def split(d):
    return d[d.ts < SPLIT], d[d.ts >= SPLIT]


def core(data, procs):
    d = run(data, Rules(), "core", procs)
    d = d.dropna()
    print(f"sweep events: {len(d)}, coins {d.sym.nunique()}")
    for name, part in zip(("DEV", "VALIDATION"), split(d)):
        print(f"\n{name}  (forward move in the reversal direction, H1 ATR, from the sweep bar close)")
        print(f"  median fee {part.fee_atr.median():.3f} ATR")
        for label, g in [("all", part)] + [(f"{c}={v}", gg) for c in ("side", "number_b", "depth_b", "touch_b", "vol_b", "bias")
                                           for v, gg in part.assign(
                                               number_b=np.where(part.number > 1, "repeat", "first"),
                                               depth_b=pd.cut(part.depth, [0, .25, .5, 1, 99]).astype(str),
                                               touch_b=np.where(part.touches > 0, "equal", "single"),
                                               vol_b=pd.cut(part.rel_vol, [0, 1, 1.5, 2.5, 1e9]).astype(str)).groupby(c)]:
            s = " ".join(f"{k}h {g[f'f{k}'].mean():+.3f}±{se_by_day(g[f'f{k}'], g.ts):.3f}" for k in (4, 8, 24))
            print(f"  {label:22s} n={len(g):6d} {s}")


def control(data, procs):
    """Forward move after ANY H1 bar with a long upper wick (>= 0.25 ATR) that closes in its
    lower half - the same candle shape without a pool. Tells whether the pool matters."""
    out = procs.map(_control, list(data.items()))
    d = pd.concat(out)
    for name, part in zip(("DEV", "VALIDATION"), split(d)):
        s = " ".join(f"{k}h {part[f'f{k}'].mean():+.3f}±{se_by_day(part[f'f{k}'], part.ts):.3f}" for k in (4, 8, 24))
        print(f"{name} wick control n={len(part)} {s}")


def _control(item):
    sym, (_, h1, _) = item
    rows = []
    for side in ("SHORT", "LONG"):
        o, h, l, c = L.oriented(h1, side)
        a = L._atr(h, l, c)
        wick = (h - np.maximum(o, c)) / a
        idx = np.flatnonzero((wick >= 0.25) & (c <= (h + l) / 2))
        idx = idx[(idx >= 300) & (idx < len(c) - 24)]
        ts = h1["ts"].to_numpy(np.int64)
        rows.append(pd.DataFrame({"ts": ts[idx] + L.H1_MS, **{f"f{k}": (c[idx] - c[idx + k]) / a[idx] for k in (4, 8, 24)}}))
    return pd.concat(rows)


VARIANTS = {
    "base: CHoCH M15, struct TP": {},
    "entry at sweep H1 close": dict(entry="h1"),
    "first sweep only": dict(number="first"),
    "repeat sweeps only": dict(number="repeat"),
    "equal highs (touches>=1)": dict(min_touches=1),
    "depth >= 0.25 ATR": dict(min_depth=0.25),
    "depth <= 0.5 ATR": dict(max_depth=0.5),
    "SL floor 0.4%": dict(min_sl_pct=0.4),
    "SL buffer 0.3 ATR": dict(sl_buffer=0.3),
    "fixed 2R": dict(target="r2"),
    "fixed 3R": dict(target="r3"),
    "swing 3": dict(swing=3),
    "swing 8": dict(swing=8),
    "hold 8h": dict(hold_m15=32),
    "hold 16h": dict(hold_m15=64),
    "no management": dict(manage=False),
    "pool age <= 30 H4": dict(max_age_h4=30),
    "CHoCH window 8": dict(choch_window=8),
}


def variants(data, procs, only_dev=False):
    weeks = (SPLIT - int(pd.Timestamp("2024-07-15", tz="UTC").timestamp() * 1000)) / (7 * 86_400_000)
    vweeks = 52.0
    results = {}
    for name, kw in VARIANTS.items():
        d = run(data, replace(Rules(), **kw), "trade", procs)
        dev, val = split(d)
        results[name] = d
        line(name + " | DEV", dev, weeks)
        if not only_dev:
            line(name + " | VAL", val, vweeks)
    return results


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "core"
    holdout = "--holdout" in sys.argv
    data = load(holdout)
    print(f"{len(data)} coins, holdout={holdout}")
    with Procs() as procs:
        if what == "core":
            core(data, procs)
            control(data, procs)
        elif what == "check":
            check(data, procs, holdout)
        elif what == "cont":
            continuation(data, procs, only_dev="--val" not in sys.argv)
        elif what == "variants":
            variants(data, procs)


if __name__ == "__main__":
    main()
