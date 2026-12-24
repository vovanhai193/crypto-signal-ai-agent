"""Downtrend -> H1 closes above the old high -> pullback -> reversal candle or
small-timeframe break: enter there (the trader on PUMP, 2026-12-23 14:00 VN).
SHORT is the mirror. Mechanical, no LLM; fees included.

Read as rules (LONG): the last two confirmed H1 swing highs and lows (±n) fall;
an H1 close passes the last lower high (once per wave). Leg = lowest low since
that high (origin) .. highest price since the break. Pullback: price gives back
>= 50% of the leg; an H1 close under the origin ends it, as do 36 hours. Trigger:
  h1    H1 candle closing above the highs of the 3 bars before it, body >= 0.7 ATR and >= 50% of its range
  m15   M15 close >= 0.1 ATR above the newest M15 swing of candle bodies (the early CHoCH of liquidity-sweep)
  m15v  the same on >= 2x volume
Stop: pullback low - 0.25 ATR H1, kept when 0.5-3.5 ATR away.

Fixed before the first run. Primary: n = 3, triggers h1 and m15, all out at 2R
within 48 h. Bar: above zero after fees on dev, val and old, and above random
entries (same coin, side and stop size, 1-10 days away) by 2 standard errors.
The shape was drawn from PUMP itself, so PUMP proves nothing.

  uv run python -m scripts.research.break_pullback run|report|live PUMP 2026-12-20 2026-12-25
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_smc as X
from scripts.research.sweep_choch_body import swings
from shared.config import ManagementConfig
from toolkit import liquidity as L

OUT = X.OUT.with_name("break_pullback_events.pkl")
FIXED = ManagementConfig(partials_one_tp=[], partials_two_tp=[], lock_at_r=None)
HALF = ManagementConfig(partials_two_tp=[("tp1", 0.5)], lock_at_r=None)
TRIGGERS, WINDOW, DEPTH = ("h1", "m15", "m15v"), 36 * 4, 0.5


def breaks(h, l, c, n: int):
    """LONG space, H1: (bar, level, index of the broken high) of each first close above the last lower high of a falling wave."""
    his = [i for i in range(n, len(h) - n) if h[i] == h[i - n:i + n + 1].max()]
    los = [i for i in range(n, len(l) - n) if l[i] == l[i - n:i + n + 1].min()]
    a = b = 0
    used = -1
    for t in range(2 * n + 1, len(c)):
        while a < len(his) and his[a] + n < t:
            a += 1
        while b < len(los) and los[b] + n < t:
            b += 1
        if a < 2 or b < 2:
            continue
        i, j = his[a - 1], his[a - 2]
        if i != used and h[i] < h[j] and l[los[b - 1]] < l[los[b - 2]] and c[t] > h[i] and t - i <= 72:
            used = i
            yield t, float(h[i]), i


def setups(d: dict, side: str, n: int) -> list[dict]:
    other = "SHORT" if side == "LONG" else "LONG"  # L.oriented is SHORT space: the other side's view is LONG space
    m15, h1, h4 = d["m15"], d["h1"], d["h4"]
    o, h, l, c = L.oriented(m15, other)
    O, H, Lo, C = L.oriented(h1, other)
    _, H4h, H4l, C4 = L.oriented(h4, other)
    a1, a15, a4 = L._atr(H, Lo, C), L._atr(h, l, c), L._atr(H4h, H4l, C4)
    e4 = pd.Series(C4).ewm(span=50, adjust=False).mean().to_numpy()
    top15 = -swings(-o, -h, -c, "body", 2)  # swing highs of candle bodies
    v = m15.volume.to_numpy(float)
    rv = v / m15.volume.rolling(20).mean().shift(1).to_numpy()
    V1 = (h1.volume / h1.volume.rolling(20).mean().shift(1)).to_numpy()
    ts, ts1, ts4 = (x.ts.to_numpy(np.int64) for x in (m15, h1, h4))
    out = []
    for b, level, i0 in breaks(H, Lo, C, n):
        if b < 200:
            continue
        origin = float(Lo[i0:b + 1].min())
        end = int(ts1[b] + L.H1_MS)
        s = int(np.searchsorted(ts, end))
        top, low, armed, done = float(H[i0 + 1:b + 1].max()), np.inf, False, set()
        for i in range(s, min(s + WINDOW, len(c) - 5)):
            if h[i] > top:
                top, low, armed = float(h[i]), np.inf, False
            low = min(low, float(l[i]))
            hour = (ts[i] + L.M15_MS) % L.H1_MS == 0
            if hour and c[i] < origin:
                break
            k = int(np.searchsorted(ts1, ts[i] + L.M15_MS - L.H1_MS, side="right")) - 1  # last closed H1 bar
            if top - origin < 2 * a1[b]:
                continue
            armed |= (top - low) / (top - origin) >= DEPTH
            if not armed:
                continue
            fired = set()
            if hour and C[k] > H[k - 3:k].max() and C[k] - O[k] >= max(0.7 * a1[k - 1], 0.5 * (H[k] - Lo[k])):
                fired.add("h1")
            known = top15[max(0, i - 50):i - 2]
            known = known[~np.isnan(known)]
            if len(known) and c[i] > known[-1] + 0.1 * a15[i]:
                fired |= {"m15", "m15v"} if rv[i] >= 2 else {"m15"}
            for trig in fired - done:
                done.add(trig)
                stop, entry = low - 0.25 * a1[k], float(c[i])
                k4 = int(np.searchsorted(ts4, ts[i] + L.M15_MS - L.H4_MS, side="right")) - 1
                if not 0.5 <= (entry - stop) / a1[k] <= 3.5 or not 0.8 <= a4[k4] / abs(C4[k4]) * 100 <= 8:
                    continue
                out.append(dict(side=side, n=n, trig=trig, s=i + 1, ts=int(ts[i] + L.M15_MS), entry=entry, stop=stop, top=top, level=level,
                                break_ts=int(ts1[b]), origin=origin, depth=(top - low) / (top - origin), leg=(top - origin) / a1[b],
                                break_vol=float(V1[b]), trig_vol=float(V1[k] if trig == "h1" else rv[i]),
                                hours=(ts[i] + L.M15_MS - end) / L.H1_MS, h4=bool(C4[k4] > e4[k4]), sl=(entry - stop) / a1[k]))
            if len(done) == len(TRIGGERS):
                break
    return out


def outcomes(e: dict, arr: dict, s: int, entry: float, stop: float, top: float, tag: str) -> dict:
    p = lambda x: L.real_price(x, "SHORT" if e["side"] == "LONG" else "LONG")  # noqa: E731
    risk = entry - stop
    plans = {"2r48": ([entry + 2 * risk], FIXED, 192), "2r24": ([entry + 2 * risk], FIXED, 96), "3r72": ([entry + 3 * risk], FIXED, 288)}
    if tag == "x" and top - entry >= risk:
        plans["top"] = ([top, entry + max(3 * risk, 1.5 * (top - entry))], HALF, 288)  # half at the leg's high, stop to entry
    out = {}
    for name, (tps, mg, hold) in plans.items():
        r = R.score(e["side"], p(entry), p(stop), [p(t) for t in tps], mg, arr, s, hold)
        if r:
            out.update({f"{tag}_{name}_{k}": r[k] for k in ("r", "gross", "out")})
    return out


def one(item):
    era, coin = item
    d = X.load(era, coin)
    if d is None:
        return []
    arr = R._m15_arrays(d["m15"])
    rng = np.random.default_rng(list(coin.encode()))
    rows = []
    for side in ("LONG", "SHORT"):
        c = L.oriented(d["m15"], "SHORT" if side == "LONG" else "LONG")[3]
        for n in (3, 5):
            for e in setups(d, side, n):
                if era == "old" and e["ts"] >= X.OLD_END:
                    continue
                row = {**e, "era": era, "sym": coin, **outcomes(e, arr, e["s"], e["entry"], e["stop"], e["top"], "x")}
                z = e["s"] + int(rng.choice([-1, 1]) * rng.integers(96, 960))
                if 1000 < z < len(c) - 300:
                    px = float(c[z - 1])
                    row.update(outcomes(e, arr, z, px, px - (e["entry"] - e["stop"]) / abs(e["entry"]) * abs(px), 0, "rnd"))
                rows.append(row)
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
    four = lambda d: [*X.periods(d), ("rec", d[d.era == "recent"])]  # noqa: E731
    dd = lambda d, x: pd.concat([R.dedupe(g, f"x_{x}") for _, g in d.groupby("era")])  # noqa: E731
    cell = lambda x, t: f"{x.mean():+.3f}±{R.se_by_day(x, t):.3f}"  # noqa: E731
    for n in (3, 5):
        for trig in TRIGGERS:
            for x in ("2r48", "2r24", "3r72", "top"):
                d = dd(ev[(ev.n == n) & (ev.trig == trig)], x)
                star = "*" if n == 3 and trig != "m15v" and x == "2r48" else " "
                r, g = d[f"x_{x}_r"], d[f"x_{x}_gross"]
                rnd = "" if x == "top" else f" | random {d[f'rnd_{x}_r'].mean():+.3f}, Δ {cell((r - d[f'rnd_{x}_r']).dropna(), d.ts)}"
                print(f"{star}n{n} {trig:4s} {x:4s} " + " | ".join(f"{p} n={len(q):4d} {q[f'x_{x}_r'].mean():+.3f}" for p, q in four(d))
                      + f" | all {cell(r, d.ts)} gross {g.mean():+.3f} win {(g > 0).mean():.0%}{rnd}")
    for trig in ("h1", "m15"):
        d = dd(ev[(ev.n == 3) & (ev.trig == trig)], "2r48").reset_index(drop=True)
        print(f"\nn3 {trig} 2r48: group and Δ to the rest; SL {d.sl.median():.2f} ATR, {d.hours.median():.0f} h after the break")
        for k, m in {"LONG": d.side == "LONG", "depth 50-75%": d.depth < .75, "depth 75-100%": d.depth.between(.75, 1), "swept the origin (> 100%)": d.depth > 1,
                     "break volume >= 2x": d.break_vol >= 2, "trigger volume >= 1.5x": d.trig_vol >= 1.5, "leg >= 5 ATR": d.leg >= 5,
                     "with H4 EMA50": d.h4, "within 12 h": d.hours <= 12, "SL < 1.5 ATR": d.sl < 1.5,
                     "like PUMP: deep, both volumes": (d.depth >= .75) & (d.break_vol >= 2) & (d.trig_vol >= 1.5)}.items():
            q = d.rename(columns={"x_2r48_r": "mkt_r"})
            dl, se = X.diff(q[m], q[~m])
            print(f"  {k:32s} {m.mean():4.0%} {q.mkt_r[m].mean():+.3f} | Δ " + " ".join(
                f"{p} {X.diff(g[m[g.index]], g[~m[g.index]])[0]:+.3f}" for p, g in four(q)) + f" | all {dl:+.3f}±{se:.3f} t={dl / se:+.1f}")


def live(coin: str, start: str, stop: str) -> None:
    import ccxt
    ex, rows = ccxt.binanceusdm(), []
    since, until = (int(pd.Timestamp(x, tz="UTC").timestamp() * 1000) for x in (start, stop))
    t = since - 45 * R.DAY
    while t < until:
        got = ex.fetch_ohlcv(f"{coin}/USDT:USDT", "15m", since=t, limit=1500)
        if not got:
            break
        rows += got
        t = got[-1][0] + L.M15_MS
    m = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    m = m[m.ts + L.M15_MS <= min(until, ex.milliseconds())].reset_index(drop=True)
    d = {"m15": m, "h1": R._agg(m, L.H1_MS), "h4": R._agg(m, L.H4_MS)}
    vn = lambda x: f"{pd.Timestamp(x, unit='ms') + pd.Timedelta(hours=7):%d/%m %H:%M}"  # noqa: E731
    arr = R._m15_arrays(m)
    for side in ("LONG", "SHORT"):
        for n in (3, 5):
            for e in setups(d, side, n):
                if e["ts"] >= since:
                    f = lambda x: abs(round(x, 8))  # noqa: E731
                    o = outcomes(e, arr, e["s"], e["entry"], e["stop"], e["top"], "x")
                    print(f"{side} n{n} {e['trig']:4s} break candle {vn(e['break_ts'])} level {f(e['level'])} -> signal {vn(e['ts'])} entry {f(e['entry'])}"
                          f" SL {f(e['stop'])} top {f(e['top'])} depth {e['depth']:.0%} vol break {e['break_vol']:.1f}x trigger {e['trig_vol']:.1f}x"
                          f" | gross " + " ".join(f"{k[2:-6]} {o[k]:+.2f}" for k in o if k.endswith("gross")))


if __name__ == "__main__":
    {"run": run, "report": report, "live": live}[sys.argv[1]](*sys.argv[2:])
