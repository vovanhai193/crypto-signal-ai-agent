"""Replay of wave-pullback (docs/research/wave-pullback.md) with the live code:
every signal is toolkit.wave.wave_facts at a closed H1 candle, entered at its
close, then followed by service.management.walk_r under the method's own plan,
as the tracker does. Mechanical, no LLM.

  uv run python -m scripts.research.wave_pullback events   # a few minutes -> data/research/hist/review/wave_pullback.pkl
  uv run python -m scripts.research.wave_pullback report
Needs the data of scripts/research/sweep_smc.py; an era without taker volume is left out.
"""

from __future__ import annotations

import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_smc as X
from scripts.research import trend_ema50 as T
from service.management import distance_levels, mark, resolve, to_r, walk_r
from toolkit import wave as W

CFG, H = T.CFG, 3_600_000
METHOD = CFG.resolve_method(W.METHOD)
OUT = Path("data/research/hist/review/wave_pullback.pkl")
HOLD = METHOD.expire_after_bars * 4     # M15 candles
FEE = (CFG.costs.maker_pct + CFG.costs.taker_pct) / 100     # a limit entry, a market exit


def _result(m15: pd.DataFrame, q: int, side: str, px: float, stop: float, tps: list[float]) -> dict:
    """R after fees under the live plan, and when it ended."""
    bars, risk, sign = m15.iloc[q:q + HOLD], abs(px - stop), 1 if side == "LONG" else -1
    hi, lo, close = (sign * (bars[k].to_numpy(float) - px) / risk for k in ("high", "low", "close"))
    best, worst = np.maximum(hi, lo), np.minimum(hi, lo)
    plan = to_r(resolve(side, px, stop, tps, METHOD.management), side, px, stop)
    ends = bars["ts"].to_numpy(np.int64) + 900_000
    trail = distance_levels(best, ends, H, plan.trail_width) if plan.trail_width else None
    path = walk_r(plan, best, worst, close, trail=trail)
    done = path.r is not None
    return {"r": (path.r if done else mark(path, close[-1])) - FEE * px / risk, "mfe": path.mfe,
            "out": int(ends[path.at if done else -1])}


def one(item) -> list[dict]:
    d = X.load(*item)
    if d is None or len(d["h1"]) < 500 or len(d["h4"]) < 300 or not d.get("taker_h1"):
        return []
    h1, h4, m15, d1 = (R._with_timestamp(x).reset_index(drop=True) for x in (d["h1"], d["h4"], d["m15"], R._agg(d["m15"], 24 * H)))
    h1["taker_buy"] = h1["ts"].map(d["taker_h1"]).fillna(0.5) * h1["volume"]
    t1, t4, td, tm = (x["ts"].to_numpy(np.int64) for x in (h1, h4, d1, m15))
    # Cheap and wider than the rule: the live code decides.
    share = h1["taker_buy"] / h1["volume"]
    busy = h1["volume"] >= 0.99 * CFG.wave.min_volume * h1["volume"].shift(1).rolling(12).median()
    maybe = np.flatnonzero((np.maximum(share, 1 - share) >= CFG.wave.min_delta - 0.001) & busy & (np.arange(len(h1)) > 300))
    out = []
    for t in maybe:
        now = t1[t] + H
        q, k, day = int(np.searchsorted(tm, now)), np.searchsorted(t4, now - 4 * H, "right"), np.searchsorted(td, now - 24 * H, "right")
        if q >= len(tm) - 20 or tm[q] != now or k < 200 or day < 2 * CFG.wave.d1_adx_period + 2:
            continue
        try:
            f = W.wave_facts(h4.iloc[max(0, k - METHOD.preset.htf_bars):k].reset_index(drop=True),
                             h1.iloc[max(0, t + 1 - METHOD.preset.ltf_bars):t + 1].reset_index(drop=True), CFG,
                             lambda since: m15.iloc[m15["timestamp"].searchsorted(since):q],
                             load_d1=lambda: d1.iloc[max(0, day - 300):day])
        except ValueError:     # too few D1 candles for the ADX: the live code sends nothing either
            continue
        g = W.wave_geometry(f, CFG, "last_close")
        if not g or not g["sl_in_range"] or not all(ok for name, ok in f["checks"].items() if name != "d1_adx"):
            continue
        out.append({"era": item[0], "sym": item[1], "side": f["direction"], "ts": int(now), "adx": f["d1_adx"],
                    "live": all(f["checks"].values()), "star": W.is_star(f), "pattern": f["reaction"]["pattern"] or "none",
                    "delta": f["reaction"]["delta"], "zones": "+".join(f["zones"]), "depth": f["wave"]["depth"],
                    **_result(m15, q, f["direction"], g["entry_reference"], g["stop_loss"], g["take_profits"])})
    return out


def _one_at_a_time(d: pd.DataFrame) -> pd.DataFrame:
    """No second trade on a coin + side while one is open."""
    keep, busy = [], {}
    for i, era, sym, side, ts, end in d.sort_values("ts")[["era", "sym", "side", "ts", "out"]].itertuples():
        if ts >= busy.get((era, sym, side), 0):
            busy[(era, sym, side)] = end
            keep.append(i)
    return d.loc[keep]


def show(name: str, d: pd.DataFrame) -> None:
    d = _one_at_a_time(d)
    if len(d) < 40:
        print(f"{name:28s} n={len(d)}")
        return
    years = d.groupby(pd.to_datetime(d.ts, unit="ms").dt.year).r.sum().round(0).to_dict()
    print(f"{name:28s} n={len(d):5d} win {(d.r > 0.5).mean():.0%} loss {(d.r < 0).mean():.0%} | {d.r.mean():+.3f} "
          f"± {R.se_by_day(d.r, d.ts):.3f}, total {d.r.sum():+.0f} | {years}")


def report(ev: pd.DataFrame) -> None:
    coins = {s.split("/")[0] for s in CFG.wave.symbols}
    live = ev[ev.live]
    show("signals, every coin", live)
    show("  D1 ADX too high", ev[~ev.live])
    live = live[live.sym.isin(coins)]
    show("signals, wave.symbols", live)
    for by in ("star", "side", "pattern"):
        for value, group in live.groupby(by):
            show(f"  {by} {value}", group)
    for kind in ("order_block", "breaker", "poc", "fib_high", "old_low"):
        show(f"  with {kind}", live[live.zones.str.split("+").map(lambda z: kind in z)])


if __name__ == "__main__":
    if sys.argv[1:] == ["events"]:
        with Pool(6, maxtasksperchild=6) as pool:
            pd.DataFrame([x for r in pool.imap_unordered(one, T.items()) for x in r]).to_pickle(OUT)
    report(pd.read_pickle(OUT))
