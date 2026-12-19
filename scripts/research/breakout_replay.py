"""Mechanical replay of a volume breakout, the `breakout-volume` screen of the
trading-skills pack moved to H1 crypto futures. No LLM.

Base rule (LONG; SHORT mirrored): an H1 bar closes above the highest high of
the previous N bars (20, or 55 = Donchian) with volume >= V x the mean of the
previous 50 bars. Entry at that close (the next M15 bar's open). Facts kept per
event for the variants: N, relative volume, a fresh break (the previous close
was still inside the range), H4 trend state (EMA20/EMA50 of the last closed H4
bar: with / against / mixed), distance to EMA20 H1 in ATR, breakout size, where
the bar closed in its range, ATR% H1.

Stops: `atr` = 2 ATR H1 from entry (Donchian style); `bar` = the breakout
bar's low - 0.2 ATR, at least 0.7 ATR. Management (service.management.walk_r,
the tracker's core): `fixed` = all at 2R; `half` = 50% at 1.5R, stop to entry,
rest trails H1 swings to 4R; `runner` = 50% at 2R, the rest trails H1 swings
with no target. 24h hold (`runner` also 72h). Fee 0.1% of notional round trip.

Same data, splits and statistics as review_replay: dev < 2025-07-01 <= val,
SE clustered by day, one open trade per (coin, side). Pass bar, set before the
run: mean R after fees > 0 in dev and validation, >= 300 trades each, the
variant picked on dev. The holdout (data/research/recent) was spent on
2026-12-19 and is not read.

  uv run python -m scripts.research.breakout_replay events   # cache events
  uv run python -m scripts.research.breakout_replay report   # tables
"""

from __future__ import annotations

import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research.review_replay import OUT, _coins, _m15_arrays, dedupe, line, load_coin, score
from shared.config import ManagementConfig, load_config
from toolkit import liquidity as L
from toolkit.indicators import atr, ema

CFG = load_config()
PARTS = OUT / "breakout_parts"
EVENTS = OUT / "breakout_events.pkl"
VOL_MIN = 1.2          # events cached from this relative volume up; variants filter higher
H24, H72 = 96, 288     # M15 bars

MGMT = {
    "fixed": ([2.0], ManagementConfig(partials_one_tp=[], lock_at_r=None)),
    "half": ([1.5, 4.0], ManagementConfig(partials_two_tp=[("tp1", 0.5)], lock_at_r=None, trail="ltf_swing")),
    "runner": ([2.0], ManagementConfig(partials_one_tp=[("tp", 0.5)], one_tp_runner=True, lock_at_r=None,
                                       trail="ltf_swing")),
}


def _stop(side: str, entry: float, bar_low: float, bar_high: float, a: float, kind: str) -> float:
    sign = 1 if side == "LONG" else -1
    if kind == "atr":
        return entry - sign * 2.0 * a
    beyond = (bar_low - 0.2 * a) if side == "LONG" else (bar_high + 0.2 * a)
    if abs(entry - beyond) < 0.7 * a:
        beyond = entry - sign * 0.7 * a
    return beyond


def coin_events(coin: str) -> list[dict]:
    d = load_coin(coin)
    if d is None:
        return []
    h1, h4, arr = d["h1"], d["h4"], _m15_arrays(d["m15"])
    ts1, ts4 = h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    o, hi, lo, c, v = (h1[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    a1 = atr(h1, CFG.risk.atr_period).to_numpy()
    e20 = ema(h1.close, 20).to_numpy()
    f4, s4, c4 = ema(h4.close, 20).to_numpy(), ema(h4.close, 50).to_numpy(), h4.close.to_numpy(float)
    hh = {n: h1.high.rolling(n).max().shift(1).to_numpy() for n in (20, 55)}
    ll = {n: h1.low.rolling(n).min().shift(1).to_numpy() for n in (20, 55)}
    vmean = h1.volume.rolling(50).mean().shift(1).to_numpy()
    trail_src = {"h": hi, "l": lo, "close_ts": ts1 + L.H1_MS}
    rows = []
    for t in range(300, len(h1) - 2):
        if not (vmean[t] > 0 and a1[t] > 0):
            continue
        rv = v[t] / vmean[t]
        if rv < VOL_MIN:
            continue
        for side in ("LONG", "SHORT"):
            up = side == "LONG"
            brk20 = c[t] > hh[20][t] if up else c[t] < ll[20][t]
            if not brk20:
                continue
            brk55 = c[t] > hh[55][t] if up else c[t] < ll[55][t]
            fresh = c[t - 1] <= hh[20][t - 1] if up else c[t - 1] >= ll[20][t - 1]
            end = int(ts1[t] + L.H1_MS)
            k = int(np.searchsorted(ts4, end - L.H4_MS, side="right")) - 1
            if k < 60:
                continue
            with_ = (c4[k] > f4[k] > s4[k]) if up else (c4[k] < f4[k] < s4[k])
            against = (f4[k] < s4[k]) if up else (f4[k] > s4[k])
            s = int(np.searchsorted(arr["ts"], end))
            if s >= len(arr["ts"]) or arr["ts"][s] != end:
                continue
            sign = 1 if up else -1
            rng = hi[t] - lo[t]
            row = dict(sym=coin, side=side, ts=end, rv=rv, brk55=bool(brk55), fresh=bool(fresh),
                       h4=("with" if with_ else "against" if against else "mixed"),
                       ema_dist_atr=sign * (c[t] - e20[t]) / a1[t],
                       break_atr=sign * (c[t] - (hh[20][t] if up else ll[20][t])) / a1[t],
                       close_pos=((c[t] - lo[t]) / rng if up else (hi[t] - c[t]) / rng) if rng > 0 else np.nan,
                       atr_pct=a1[t] / c[t] * 100, hour_utc7=int((end // L.H1_MS + 7) % 24))
            entry = c[t]
            for sk in ("atr", "bar"):
                stop = _stop(side, entry, lo[t], hi[t], a1[t], sk)
                risk = abs(entry - stop)
                row[f"{sk}_sl_atr"] = risk / a1[t]
                for mk, (rs, mg) in MGMT.items():
                    tps = [entry + sign * r * risk for r in rs]
                    for hk, hold in (("24", H24),) + ((("72", H72),) if mk == "runner" else ()):
                        res = score(side, entry, stop, tps, mg, arr, s, hold,
                                    trail_src=trail_src if mg.trail != "none" else None)
                        if res:
                            row.update({f"{sk}_{mk}{hk}_{x}": res[x] for x in ("r", "gross", "fee", "out", "how")})
            rows.append(row)
    return rows


def _cached(coin: str) -> pd.DataFrame:
    path = PARTS / f"{coin}.pkl"
    if path.exists():
        return pd.read_pickle(path)
    df = pd.DataFrame(coin_events(coin))
    PARTS.mkdir(parents=True, exist_ok=True)
    df.to_pickle(path)
    return df


def events() -> None:
    parts = []
    with Procs(maxtasksperchild=4) as procs:
        for i, df in enumerate(procs.imap_unordered(_cached, _coins()), 1):
            parts.append(df)
            print(f"  {i} coins done", flush=True)
    ev = pd.concat([p for p in parts if len(p)], ignore_index=True)
    ev.to_pickle(EVENTS)
    print(f"{len(ev)} events, {ev.sym.nunique()} coins -> {EVENTS}")


def report() -> None:
    ev = pd.read_pickle(EVENTS)
    sc = CFG.screener
    ok_vol = ev.atr_pct.between(sc.min_atr_pct, sc.max_atr_pct)

    def go(name, mask, col):
        line(name, dedupe(ev[mask & ok_vol], col), col)

    base = ev.rv >= 1.5
    print("\nVolume breakout, H1 close, fee 0.1%; ±: SE clustered by day; one open trade per (coin, side)")
    print("-- base rule (20-bar break, volume >= 1.5x), by stop / management")
    for sk in ("atr", "bar"):
        for mk in ("fixed24", "half24", "runner24", "runner72"):
            go(f"  stop {sk:3s} · {mk}", base, f"{sk}_{mk}")
    col = "atr_half24"
    print(f"-- variants, scored with {col}")
    for name, mask in [
        ("volume >= 1.2x", ev.rv >= 1.2), ("volume >= 1.5x (base)", base), ("volume >= 2x", ev.rv >= 2),
        ("volume >= 3x", ev.rv >= 3),
        ("base + 55-bar break", base & ev.brk55), ("base + fresh break", base & ev.fresh),
        ("base + H4 with", base & (ev.h4 == "with")), ("base + H4 against", base & (ev.h4 == "against")),
        ("base + H4 mixed", base & (ev.h4 == "mixed")),
        ("base + EMA20 H1 <= 2.5 ATR", base & (ev.ema_dist_atr <= 2.5)),
        ("base + EMA20 H1 > 2.5 ATR", base & (ev.ema_dist_atr > 2.5)),
        ("base + break <= 0.5 ATR", base & (ev.break_atr <= 0.5)),
        ("base + break > 1 ATR", base & (ev.break_atr > 1)),
        ("base + close in top 25%", base & (ev.close_pos >= 0.75)),
        ("base + LONG", base & (ev.side == "LONG")), ("base + SHORT", base & (ev.side == "SHORT")),
        ("base + 14-21h UTC+7", base & ev.hour_utc7.between(14, 20)),
        ("base + 0-7h UTC+7", base & ev.hour_utc7.between(0, 6)),
    ]:
        go("  " + name, mask, col)


if __name__ == "__main__":
    {"events": events, "report": report}[sys.argv[1]]()
