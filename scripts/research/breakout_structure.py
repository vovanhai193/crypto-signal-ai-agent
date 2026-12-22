"""Replay of the breakout-volume live rule with the structure level (2026-12-22):
the last lower high of a falling H1 wave, or the top of a sideways range (SHORT
mirrored), instead of the 55-bar high. Same data, splits, fee and statistics as
breakout_replay; stop 2 ATR, all out at 2R, 24h. The level comes from
toolkit.breakout.structure_break, the function the live method runs.

The holdout was spent on 2026-12-19 and is not read. Sideways and swing sizes
were seen on both halves: read the tables as a description, not as proof.

  uv run python -m scripts.research.breakout_structure [retest]
"""

from __future__ import annotations

import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

from scripts.research.breakout_replay import CFG, EVENTS, H24, MGMT
from scripts.research.review_replay import SPLIT, _coins, _m15_arrays, dedupe, line, load_coin, score, se_by_day
from toolkit import liquidity as L
from toolkit.breakout import break_quality, strong_candle, structure_break
from toolkit.indicators import atr, ema


RETEST = "retest" in sys.argv  # spawn workers get the parent's argv
WAITS = {"4h": 16, "8h": 32}


def _retest(arr, s, sign, entry, risk, level, mgmt) -> dict:
    """A limit order back at the broken level, or a fixed part of R below the
    entry, same stop price; dropped when the market trade's 2R trades first.
    `_r`: TP at 2R of the new entry; `_same`: TP left at the market plan's price.
    The fill bar is scored whole (a stop in it is a loss)."""
    side, stop, tp = "LONG" if sign > 0 else "SHORT", entry - sign * risk, entry + sign * CFG.breakout.tp_r * risk
    out = {"back": sign * (entry - level) / risk}
    for name, px in {"level": level, "q25": entry - sign * 0.25 * risk, "q50": entry - sign * 0.5 * risk}.items():
        if not 0 < sign * (px - stop) < risk:
            continue
        for i in range(s, min(s + max(WAITS.values()), len(arr["h"]))):
            near, far = (arr["l"][i], arr["h"][i]) if sign > 0 else (arr["h"][i], arr["l"][i])
            if sign * (px - near) >= 0:
                new = score(side, px, stop, [px + sign * CFG.breakout.tp_r * abs(px - stop)], mgmt, arr, i, H24)
                same = score(side, px, stop, [tp], mgmt, arr, i, H24)
                if new and same:
                    out.update({f"{name}_{w}": x for w, x in {"r": new["r"], "gross": new["gross"], "same": same["r"], "wait": i - s}.items()})
                break
            if sign * (far - tp) >= 0:
                break
    return out


def report_retest(ev: pd.DataFrame) -> None:
    sc, p = CFG.screener, CFG.breakout
    ev = ev[ev.atr_pct.between(sc.min_atr_pct, sc.max_atr_pct) & (ev.rv >= p.min_rel_volume) & (ev.brk >= p.min_break_atr)
            & (ev.h4 == "with") & ev.strong]
    d = dedupe(ev, "x").reset_index(drop=True)
    cell = lambda x, t: f"{x.mean():+.3f}±{se_by_day(x, t):.3f}" if len(x) > 20 else "n/a"  # noqa: E731
    parts = {"all": d.ts > 0, "dev": d.ts < SPLIT, "val": d.ts >= SPLIT}
    print(f"n={len(d)} market {cell(d.x_r, d.ts)}; level back, R: " + str(d.back.quantile([.1, .25, .5, .75, .9]).round(2).to_dict()))
    groups = [(k, m, "all") for k, m in parts.items()]
    for lo, hi in ((0, .5), (.5, .75), (.75, 1), (1, 99)):
        print(f"level {lo}-{hi}R back: share {d.back.between(lo, hi).mean():.0%} market " + " | ".join(
            f"{k} {cell(d.x_r[m & d.back.between(lo, hi)], d.ts[m & d.back.between(lo, hi)])}" for k, m in parts.items()))
        groups += [(f"{k}, level {lo}-{hi}R", m & d.back.between(lo, hi), "level") for k, m in parts.items() if hi <= 1]
    for name in ("level", "q25", "q50"):
        for wait, bars in WAITS.items():
            for g, m, only in groups:
                if only not in ("all", name):
                    continue
                x = d[m]
                f = x[f"{name}_wait"] < bars
                y, z = x[f"{name}_r"].where(f), x[f"{name}_same"].where(f)
                print(f"{name:5s} {wait} {g:20s} n={len(x):4d} fill {f.mean():.0%} | per fill {cell(y[f], x.ts[f])} (same TP {cell(z[f], x.ts[f])})"
                      f" | market: filled {cell(x.x_r[f], x.ts[f])}, missed {cell(x.x_r[~f], x.ts[~f])}"
                      f" | per setup {y.fillna(0).mean():+.3f} vs {x.x_r.mean():+.3f}, Δ {cell(y.fillna(0) - x.x_r, x.ts)}, same TP Δ {cell(z.fillna(0) - x.x_r, x.ts)}")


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
                             **{f"x_{k}": res[k] for k in ("r", "gross", "out")},
                             **(_retest(arr, s, sign, c[t], risk, brk["level"], mgmt) if RETEST else {})))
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
        (report_retest if RETEST else report)(pd.concat(procs.map(coin_events, _coins(), chunksize=1), ignore_index=True))
