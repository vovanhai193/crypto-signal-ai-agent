"""Replay of the breakout-volume live rule with the structure level (2026-12-22):
the last lower high of a falling H1 wave, or the top of a sideways range (SHORT
mirrored), instead of the 55-bar high. Same data, splits, fee and statistics as
breakout_replay; stop 2 ATR, all out at 2R, 24h. The level comes from
toolkit.breakout.structure_break, the function the live method runs.

The holdout was spent on 2026-12-19 and is not read. Sideways and swing sizes
were seen on both halves: read the tables as a description, not as proof.

  uv run python -m scripts.research.breakout_structure
"""

from __future__ import annotations

from multiprocessing import Pool

import numpy as np
import pandas as pd

from scripts.research.breakout_replay import CFG, EVENTS, H24, MGMT
from scripts.research.review_replay import _coins, _m15_arrays, dedupe, line, load_coin, score
from toolkit import liquidity as L
from toolkit.breakout import break_quality, strong_candle, structure_break
from toolkit.indicators import atr, ema


def coin_events(coin: str) -> pd.DataFrame:
    d = load_coin(coin)
    if d is None:
        return pd.DataFrame()
    h1, arr = d["h1"], _m15_arrays(d["m15"])
    p, mgmt = CFG.breakout, MGMT["fixed"][1]
    o, hi, lo, c, v = (h1[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    ts = h1.ts.to_numpy(np.int64)
    a = atr(h1, CFG.risk.atr_period).to_numpy()
    vmean = h1.volume.rolling(p.volume_mean_bars).mean().shift(1).to_numpy()
    hh, ll = h1.high.rolling(55).max().shift(1).to_numpy(), h1.low.rolling(55).min().shift(1).to_numpy()
    ts4, c4 = d["h4"].ts.to_numpy(np.int64), d["h4"].close.to_numpy(float)
    f4, s4 = ema(d["h4"].close, CFG.screener.ema_fast).to_numpy(), ema(d["h4"].close, CFG.screener.ema_slow).to_numpy()
    rows = []
    for t in range(300, len(h1) - 2):
        if not vmean[t] > 0:
            continue
        brk = structure_break(hi, lo, c, t, a[t], p)
        if brk is None:
            continue
        end = int(ts[t] + L.H1_MS)
        s = int(np.searchsorted(arr["ts"], end))
        if s >= len(arr["ts"]) or arr["ts"][s] != end:
            continue
        sign = 1 if brk["direction"] == "LONG" else -1
        k = int(np.searchsorted(ts4, end - L.H4_MS, side="right")) - 1   # last closed H4 bar
        if k < 50:
            continue
        h4 = ("with" if sign * c4[k] > sign * f4[k] > sign * s4[k]
              else "against" if sign * c4[k] < sign * f4[k] < sign * s4[k] else "mixed")
        q = break_quality(o, hi, lo, c, t, a[t - 1], brk["direction"], brk["level"], p)
        risk = p.sl_atr * a[t]
        res = score(brk["direction"], c[t], c[t] - sign * risk, [c[t] + sign * p.tp_r * risk], mgmt, arr, s, H24)
        if res:
            rows.append(dict(sym=coin, side=brk["direction"], ts=end, kind=brk["level_type"], h4=h4, strong=strong_candle(q, p), **q, brk=brk["break_atr"],
                             rv=v[t] / vmean[t], atr_pct=a[t] / c[t] * 100,
                             brk55=bool(c[t] > hh[t] if sign > 0 else c[t] < ll[t]),
                             **{f"x_{k}": res[k] for k in ("r", "gross", "out")}))
    return pd.DataFrame(rows)


def report(ev: pd.DataFrame) -> None:
    sc, p = CFG.screener, CFG.breakout
    old = pd.read_pickle(EVENTS)
    old = old[(old.rv >= 2) & old.brk55 & (old.break_atr >= 1) & old.atr_pct.between(sc.min_atr_pct, sc.max_atr_pct)]
    line("old rule (55-bar, >= 1 ATR past 20-bar)", dedupe(old, "atr_fixed24"), "atr_fixed24")
    ev = ev[ev.atr_pct.between(sc.min_atr_pct, sc.max_atr_pct)]
    broke = (ev.rv >= p.min_rel_volume) & (ev.brk >= p.min_break_atr)
    with_h4 = broke & (ev.h4 == "with")
    live = with_h4 & ev.strong
    for name, mask in [
        ("LIVE: structure + H4 with + strong candle", live),
        ("  dropped: weak candle", with_h4 & ~ev.strong), ("  without the candle rule", with_h4),
        ("  dropped: H4 mixed", broke & (ev.h4 == "mixed")), ("  dropped: H4 against", broke & (ev.h4 == "against")),
        ("  without the H4 filter", broke),
        ("  wave", live & (ev.kind == "wave")), ("  sideway", live & (ev.kind == "sideway")),
        ("  LONG", live & (ev.side == "LONG")), ("  SHORT", live & (ev.side == "SHORT")),
        ("  also a 55-bar break", live & ev.brk55), ("  not a 55-bar break", live & ~ev.brk55),
        ("  squeezed", live & (ev.squeeze_ratio <= p.squeeze_max_ratio)),
        ("  not squeezed", live & ~(ev.squeeze_ratio <= p.squeeze_max_ratio)),
        ("  level touched >= 2x", live & (ev.level_touches >= p.clear_touches)),
        ("  level touched < 2x", live & (ev.level_touches < p.clear_touches)),
        ("  decisive close", live & (ev.close_position >= p.decisive_close)),
        ("  no decisive close", live & (ev.close_position < p.decisive_close)),
        ("live, break >= 1 ATR", live & (ev.brk >= 1)),
        ("volume >= 1.5x, break >= 0.5 ATR", (ev.rv >= 1.5) & (ev.brk >= 0.5)),
        ("no volume / size filter", ev.rv > 0),
    ]:
        line(name, dedupe(ev[mask], "x"), "x")


if __name__ == "__main__":
    with Pool(8) as procs:
        report(pd.concat(procs.map(coin_events, _coins(), chunksize=1), ignore_index=True))
