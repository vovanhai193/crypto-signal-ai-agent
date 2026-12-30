"""Replay of wave-pullback (docs/research/wave-pullback.md) with the live code:
every setup is toolkit.wave.wave_facts at a closed H1 candle, entered at its
close, one target at 3R, at most 10 days. Mechanical, no LLM.

  uv run python -m scripts.research.wave_pullback events   # ~5 min -> data/research/hist/review/wave_pullback.pkl
  uv run python -m scripts.research.wave_pullback report
Needs the data of scripts/research/sweep_smc.py.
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
from toolkit import wave as W
from toolkit.indicators import atr, ema

CFG, H = T.CFG, 3_600_000
METHOD = CFG.resolve_method("wave-pullback")
OUT = Path("data/research/hist/review/wave_pullback.pkl")
HOLD = METHOD.expire_after_bars * 4     # M15 candles
FEE = 0.001                             # both ways


def _result(arr: dict, q: int, sign: int, px: float, risk: float) -> dict:
    """R after fees of one target at 1/2/3/5 R; inside one candle the stop comes first."""
    hi, lo, cl = (arr[x][q:q + HOLD] for x in "hlc")
    gain, loss = ((hi - px) / risk, (lo - px) / risk) if sign > 0 else ((px - lo) / risk, (px - hi) / risk)
    stops = np.flatnonzero(loss <= -1)
    end = stops[0] if len(stops) else len(gain)
    out = {"out": int(arr["ts"][min(q + end, len(arr["ts"]) - 1)])}
    for k in (1, 2, 3, 5):
        out[f"h{k}"] = bool((gain[:end] >= k).any())
        out[f"r{k}"] = (k if out[f"h{k}"] else -1.0 if len(stops) else sign * (cl[-1] - px) / risk) - FEE * px / risk
    return out


def one(item) -> list[dict]:
    d = X.load(*item)
    if d is None or len(d["h1"]) < 500 or len(d["h4"]) < 300:
        return []
    h1, h4, m15 = (R._with_timestamp(d[k]).reset_index(drop=True) for k in ("h1", "h4", "m15"))
    arr = R._m15_arrays(d["m15"])
    t1, t4 = h1["ts"].to_numpy(np.int64), h4["ts"].to_numpy(np.int64)
    k = np.clip(np.searchsorted(t4, t1 - 3 * H, side="right") - 1, 0, None)
    gap = ((ema(h4["close"], CFG.wave.ema_fast) - ema(h4["close"], CFG.wave.ema_slow)) / atr(h4, 14)).to_numpy()[k]
    slow = ema(h4["close"], CFG.wave.ema_slow).to_numpy()[k]
    sign = np.sign(gap)
    o, h, l, c = (h1[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    body, a1 = sign * (c - o), atr(h1, 14).to_numpy()
    tail = np.where(sign > 0, np.minimum(o, c) - l, h - np.maximum(o, c))
    # Cheap and wider than the rule: the live code decides.
    maybe = np.flatnonzero((np.abs(gap) >= 0.95 * CFG.wave.min_ema_gap_atr) & (sign * (c - slow) > 0) & (k >= 200)
                           & (np.arange(len(c)) > 300) & (np.arange(len(c)) < len(c) - 3)
                           & ((body >= 0.25 * a1) | (tail >= 0.55 * (h - l))))
    out = []
    for t in maybe:
        q = int(np.searchsorted(arr["ts"], t1[t] + H))
        if q >= len(arr["ts"]) - 20 or arr["ts"][q] != t1[t] + H:
            continue
        end = pd.Timestamp(t1[t] + H, unit="ms", tz="UTC")

        def load(since, end=end):
            a, z = m15["timestamp"].searchsorted(since), m15["timestamp"].searchsorted(end)
            return m15.iloc[a:z]

        f = W.wave_facts(h4.iloc[max(0, k[t] + 1 - METHOD.preset.htf_bars):k[t] + 1].reset_index(drop=True),
                         h1.iloc[max(0, t + 1 - METHOD.preset.ltf_bars):t + 1].reset_index(drop=True), CFG, load)
        g = W.wave_geometry(f, CFG, "last_close")
        if not g or not g["sl_in_range"]:
            continue
        s, px = (1 if f["direction"] == "LONG" else -1), g["entry_reference"]
        out.append({"era": item[0], "sym": item[1], "side": f["direction"], "ts": int(t1[t] + H), "px": px,
                    "live": all(f["checks"].values()), "volume": f["checks"]["volume"], "pattern": f["reaction"]["pattern"],
                    "zones": "+".join(f["zones"]), "score": f["zone"]["score"], "grade": f["zone"]["grade"],
                    "gap": f["ema_gap_atr"], "distance": f["distance_atr"], "depth": f["wave"]["depth"], "sl_atr": g["sl_atr"],
                    **_result(arr, q, s, px, abs(px - g["stop_loss"]))})
    return out


def _one_at_a_time(d: pd.DataFrame) -> pd.DataFrame:
    """A coin + side has one trade; the next only after it closed, or 48h."""
    keep, busy = [], {}
    for i, era, sym, side, ts, end in d.sort_values("ts")[["era", "sym", "side", "ts", "out"]].itertuples():
        if ts > busy.get((era, sym, side), -1):
            busy[(era, sym, side)] = min(end, ts + 48 * H)
            keep.append(i)
    return d.loc[keep]


def show(name: str, d: pd.DataFrame) -> None:
    d = _one_at_a_time(d)
    if len(d) < 40:
        print(f"{name:28s} n={len(d)}")
        return
    years = d.groupby(pd.to_datetime(d.ts, unit="ms").dt.year).r3.mean().round(2).to_dict()
    print(f"{name:28s} n={len(d):5d} 3R {d.h3.mean():.1%} | TP2R {d.r2.mean():+.3f} TP3R {d.r3.mean():+.3f} "
          f"± {R.se_by_day(d.r3, d.ts):.3f} TP5R {d.r5.mean():+.3f} | {years}")


def report(ev: pd.DataFrame) -> None:
    live = ev[ev.live]
    show("signals", live)
    show("notes (low volume / EMA34)", ev[~ev.live])
    for name, d in (("signals", live), ("all", ev)):
        for by in ("grade", "side", "pattern"):
            for value, group in d.groupby(by):
                show(f"  {name} {value}", group)
    for kind in CFG.wave.zone_points:
        show(f"  signals with {kind}", live[live.zones.str.split("+").map(lambda z: kind in z)])
    weeks = (ev.ts // 86_400_000 // 7).nunique()
    print(f"per week: {len(_one_at_a_time(live)) / weeks:.1f} signals, {len(_one_at_a_time(ev[~ev.live])) / weeks:.1f} notes")


if __name__ == "__main__":
    if sys.argv[1:] == ["events"]:
        with Pool(6, maxtasksperchild=6) as pool:
            pd.DataFrame([x for r in pool.imap_unordered(one, T.items()) for x in r]).to_pickle(OUT)
    report(pd.read_pickle(OUT))
