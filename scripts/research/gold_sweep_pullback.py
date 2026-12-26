"""Gold scalp from the trader's 5 steps: M15 trend -> pullback into a zone -> M5 liquidity
sweep -> M1/M5 reversal -> structural stop, fixed R:R. Spot XAUUSD M1 (HistData, New York time).

Written before the first run. LONG (SHORT = same code on negated prices):
 1 trend    last closed M15: EMA20 > EMA50, EMA50 above its value 8 bars ago
 2 zone     sweep low retraces 0.382-0.786 of the last 12h M15 leg AND lies within 0.25 ATR(M15) of
            the EMA20-EMA50 band or of an M15 swing high broken by that leg
 3 sweep    an M5 bar trades under an untouched M5 swing low (+-3 bars, <= 3h old), by at most
            1.5 ATR(M5), and a close is back above it within 3 bars
 4 confirm  within 30 min, before a new low: M1 closes above the latest M1 swing high (+-2),
            or (M5) an up bar closes above the previous high. Entry: next M1 open
 5 exit     stop 0.1 ATR(M5) under the sweep low, at least 0.15% and at most 1% of price; TP n R;
            4h limit; stop checked first; one trade at a time; 14:00-23:59 Vietnam time
Pick on 2010-2018 ("dev"). GATE on 2019-2025 ("test", one run, one variant): net R at a 0.01%
round trip > 0 on the whole period and in both halves (2019 - mid 2022, mid 2022 - 2025).

  uv run python -m scripts.research.gold_sweep_pullback dev | test <confirm> <tp>
"""

from __future__ import annotations

import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from toolkit.indicators import atr, ema

DIR = Path("data/research/gold/m1")
M1, M5, M15, DAY = 60_000, 300_000, 900_000, 86_400_000
FULL = ("trend", "zone", "sweep", "confirm")


def load(year: int) -> pd.DataFrame:
    d = pd.read_csv(DIR / f"{year}.csv", header=None, names=["d", "t", "open", "high", "low", "close", "v"])
    ny = pd.to_datetime(d.d + " " + d.t, format="%Y.%m.%d %H:%M").dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT")
    d["ts"] = (ny.dt.tz_convert("UTC") - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)
    d = d[ny.notna()].drop_duplicates("ts").sort_values("ts")
    return d.astype({"ts": "int64"})[["ts", "open", "high", "low", "close"]].reset_index(drop=True)


def bars(d: pd.DataFrame, size: int) -> pd.DataFrame:
    return d.groupby(d.ts // size * size).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last")).rename_axis("ts").reset_index()


def pivots(x: np.ndarray, k: int, top: bool) -> np.ndarray:
    """Indices of swing highs/lows; bar i is known only once bar i + k has closed."""
    s = pd.Series(x if top else -x)
    return np.flatnonzero((s == s.rolling(2 * k + 1, center=True).max()).to_numpy() & (s > s.shift(1)).to_numpy())


def setups(d: pd.DataFrame, use: tuple, confirm: str) -> list[tuple]:
    m5, m15 = bars(d, M5), bars(d, M15)
    t1, c1, h1, l1 = d.ts.to_numpy(), d.close.to_numpy(), d.high.to_numpy(), d.low.to_numpy()
    t5, o5, h5, l5, c5 = (m5[k].to_numpy() for k in ("ts", "open", "high", "low", "close"))
    t15, h15, l15 = (m15[k].to_numpy() for k in ("ts", "high", "low"))
    a5, a15 = atr(m5, 14).to_numpy(), atr(m15, 14).to_numpy()
    e20, e50 = ema(m15.close, 20).to_numpy(), ema(m15.close, 50).to_numpy()
    lows, tops15, tops1 = pivots(l5, 3, False), pivots(h15, 3, True), pivots(h1, 2, True)
    hour, out = (t5 // 3_600_000 + 7) % 24, []
    for j in np.flatnonzero(hour >= 14):
        if j < 400 or j + 10 >= len(t5):
            continue
        r, level = j, None
        if "sweep" in use:
            for i in lows[np.searchsorted(lows, j - 36):np.searchsorted(lows, j - 3)]:
                if l5[j] < l5[i] < l5[i + 1:j].min() and (level is None or l5[i] < level):
                    level = l5[i]
            if level is None:
                continue
            r = next((k for k in range(j, j + 3) if c5[k] > level), None)
            if r is None:
                continue
        elif l5[j] > l5[j - 6:j].min():          # ablation: any new 30-minute low
            continue
        low = l5[j:r + 1].min()
        if level is not None and level - low > 1.5 * a5[j]:
            continue
        known = t5[r] + M5
        q = int(np.searchsorted(t15, known - M15, side="right")) - 1
        if q < 110:
            continue
        if "trend" in use and not (e20[q] > e50[q] > e50[q - 8]):
            continue
        if "zone" in use:
            top = q - 47 + int(np.argmax(h15[q - 47:q + 1]))
            base = l15[top - 47:top + 1].min()
            depth = (h15[top] - low) / max(h15[top] - base, 1e-9)
            tol = 0.25 * a15[q]
            old = tops15[(tops15 >= top - 96) & (tops15 + 3 < top)]
            old = h15[old][(h15[old] < h15[top]) & (h15[old] > base)]
            band = min(e20[q], e50[q]) - tol <= low <= max(e20[q], e50[q]) + tol
            if not (0.382 <= depth <= 0.786 and (band or (len(old) and np.abs(old - low).min() <= tol))):
                continue
        s = int(np.searchsorted(t1, known))
        if "confirm" not in use:
            e = s
        elif confirm == "M1":
            e = None
            for k in range(s - 1, min(s + 30, len(t1) - 1)):
                if k >= s and l1[k] < low:
                    break
                p = tops1[np.searchsorted(tops1, k - 2, side="right") - 1]
                if c1[k] > h1[p]:
                    e = k + 1
                    break
        else:
            e = None
            for k in range(r, min(r + 7, len(t5) - 1)):
                if k > r and l5[k] < low:
                    break
                if c5[k] > o5[k] and c5[k] > h5[k - 1]:
                    e = int(np.searchsorted(t1, t5[k] + M5))
                    break
        if e is not None and e < len(t1):
            out.append((e, low - 0.1 * a5[j]))
    return out


def trades(year: int, use: tuple, confirm: str, tps: tuple) -> list[pd.DataFrame]:
    d = load(year)
    neg = pd.DataFrame({"ts": d.ts, "open": -d.open, "high": -d.low, "low": -d.high, "close": -d.close})
    sides = {1: d, -1: neg}
    todo = sorted({(e, s, stop) for s, x in sides.items() for e, stop in setups(x, use, confirm)})
    arr = {s: [x[k].to_numpy() for k in ("open", "high", "low", "close")] for s, x in sides.items()}
    ts, res = d.ts.to_numpy(), []
    for tp in tps:
        rows, free = [], -1
        for e, s, stop in todo:
            o, h, l, c = arr[s]
            if e <= free or o[e] <= stop:
                continue
            px = abs(o[e])
            risk = max(o[e] - stop, 0.0015 * px)
            if risk > 0.01 * px:
                continue
            end = int(np.searchsorted(ts, ts[e] + 4 * 3_600_000))
            sl, hit = l[e:end] <= o[e] - risk, h[e:end] >= o[e] + tp * risk
            a, b = (int(np.argmax(x)) if x.any() else 10**9 for x in (sl, hit))
            k = min(a, b)
            g = (-1.0 if a <= b else tp) if k < 10**9 else (c[end - 1] - o[e]) / risk
            free = e + k if k < 10**9 else end - 1
            rows.append((ts[e], s, g, risk / px * 100, k + 1 if k < 10**9 else end - e))
        res.append(pd.DataFrame(rows, columns=["ts", "side", "g", "sl", "mins"]))
    return res


def report(name: str, x: pd.DataFrame, years: int) -> list[float]:
    dev = (x.g - x.g.mean()).groupby(x.ts // DAY).sum()
    net = [float((x.g - q / x.sl).mean()) for q in (0.005, 0.01, 0.02)]
    print(f"{name:40s} n={len(x):6d} {len(x) / years / 52:5.1f}/wk SL {x.sl.median():.2f}% hold {x.mins.median():3.0f}m win {(x.g > 0).mean():.0%} "
          f"gross {x.g.mean():+.3f}±{np.sqrt((dev ** 2).sum()) / len(x):.3f} net .005/.01/.02% " + " ".join(f"{v:+.3f}" for v in net), flush=True)
    return net


def main(argv: list[str]) -> None:
    with Pool(8) as pool:
        if argv[0] == "dev":
            years, tps = range(2010, 2019), (1.5, 2.0, 3.0)
            cases = [("5 steps, M1 confirm", FULL, "M1"), ("5 steps, M5 confirm", FULL, "M5"),
                     ("without trend (M1)", ("zone", "sweep", "confirm"), "M1"), ("without zone (M1)", ("trend", "sweep", "confirm"), "M1"),
                     ("without sweep (M1)", ("trend", "zone", "confirm"), "M1"), ("without confirm", ("trend", "zone", "sweep"), "M1")]
            jobs = [pool.starmap_async(trades, [(y, u, c, tps) for y in years]) for _, u, c in cases]
            for (name, _, _), job in zip(cases, jobs):
                got = job.get()
                for i, tp in enumerate(tps):
                    report(f"{name} TP {tp}R", pd.concat([g[i] for g in got]), len(years))
            return
        years, tp = range(2019, 2026), float(argv[2])
        x = pd.concat([g[0] for g in pool.starmap(trades, [(y, FULL, argv[1], (tp,)) for y in years])])
        cut = pd.Timestamp("2022-07-01", tz="UTC").value // 10**6
        nets = [report(n, z, w) for n, z, w in (("2019-2025", x, 7), ("  first half", x[x.ts < cut], 3.5), ("  second half", x[x.ts >= cut], 3.5))]
        for y, z in x.groupby(pd.to_datetime(x.ts, unit="ms").dt.year):
            report(f"  {y}", z, 1)
        print("GATE:", "PASS" if min(n[1] for n in nets) > 0 else "FAIL")


if __name__ == "__main__":
    main(sys.argv[1:])
