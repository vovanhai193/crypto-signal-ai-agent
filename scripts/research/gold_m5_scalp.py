"""One-shot test of the gold M5 pullback rule (plan A of
docs/superpowers/specs/2026-12-26-gold-m5-scalp-design.md) on spot XAUUSD before
Binance listed gold. Written and committed before the first run on `spot`.

Rule (LONG; SHORT mirrored), found on Binance XAUUSDT 2025-12-11 .. 2026-12-26:
  last closed M15 bar: close > EMA20 > EMA50; M5 close above EMA20 and above the
  day's VWAP (day starts 18:00 New York); one of the last 3 bars touched EMA20 or
  VWAP; the bar is up and closes above the previous high; 19:00-23:59 Vietnam
  time and before 16:00 New York. Entry next bar's open, stop 0.2 ATR beyond the
  3-bar low but at least 0.5% (skip > 1.5%), all out at 2R, 4h, one trade at a time.

PASS on 2015-01 .. 2025-11, at a 0.02% round trip (spread + commission + slippage):
at least 300 trades, and mean net R > 0 over the whole period AND in each half.
On failure the thresholds are not tuned on this data.

Data (data/research/gold, not in git): huggingface emjeh/xauusddatam5, MT server
time = New York + 7h (NFP is at 15:30 in both seasons), tick volume; M5 returns
correlate 0.99+ with HistData in 2021 and 2025.

  uv run python -m scripts.research.gold_m5_scalp binance|spot
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from toolkit.indicators import atr, ema

DIR = Path("data/research/gold")
M5, M15, DAY = 300_000, 900_000, 86_400_000
MIN_STOP, MAX_STOP, TP_R, HOLD = 0.5, 1.5, 2.0, 48
COSTS = (0.01, 0.02, 0.03, 0.04, 0.1)
GATE_COST = 0.02


def load(source: str) -> pd.DataFrame:
    if source == "binance":
        d = pd.read_pickle(DIR / "XAUUSDT_binance_m5.pkl")[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
        utc = pd.to_datetime(d.ts, unit="ms", utc=True)
    else:
        raw = pd.read_csv(DIR / "xauusd_m5_2004_2025.csv.gz", sep=";")
        ny = pd.to_datetime(raw.Date, format="%Y.%m.%d %H:%M") - pd.Timedelta(hours=7)
        utc = ny.dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
        d = raw.drop(columns="Date").rename(columns=str.lower)
        d["ts"] = (utc - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)
        keep = utc.notna() & (utc >= pd.Timestamp("2009-12-01", tz="UTC"))
        d, utc = d[keep].reset_index(drop=True), utc[keep].reset_index(drop=True)
        d["ts"] = d.ts.astype("int64")
    ny, ld = utc.dt.tz_convert("America/New_York"), utc.dt.tz_convert("Europe/London")
    nym, wd = ny.dt.hour * 60 + ny.dt.minute, ny.dt.dayofweek
    is_open = ~((wd == 5) | ((wd == 4) & (nym >= 1020)) | ((wd == 6) & (nym < 1080)) | nym.between(1020, 1079))
    d["window"] = is_open & (ld.dt.hour >= 8) & nym.between(120, 959) & ((utc.dt.hour + 7) % 24 >= 19)
    day = (ny + pd.Timedelta(hours=6)).dt.strftime("%Y%m%d")
    typical = (d.high + d.low + d.close) / 3
    d["vwap"] = (typical * d.volume).groupby(day).cumsum() / d.volume.groupby(day).cumsum()
    d["atr"], d["ema20"] = atr(d, 14), ema(d.close, 20)
    m = d.close.groupby(d.ts // M15).last()
    f, s = ema(m, 20), ema(m, 50)
    state = pd.Series(np.where((m > f) & (f > s), 1, np.where((m < f) & (f < s), -1, 0)), index=m.index)
    prev = state.shift(1).fillna(0)          # the M15 bar before the running one
    d["trend"] = (d.ts // M15).map(prev).astype(int)
    if source == "binance":                  # as first measured: gaps count as "no trend"
        d["trend"] = (d.ts // M15 - 1).map(state).fillna(0).astype(int)
    d["year"] = utc.dt.year
    return d


def trades(d: pd.DataFrame) -> pd.DataFrame:
    o, h, l, c, a, e20, vw = (d[k].to_numpy(float) for k in ("open", "high", "low", "close", "atr", "ema20", "vwap"))
    trend, ts, out, free = d.trend.to_numpy(), d.ts.to_numpy(np.int64), [], -1
    for j in np.flatnonzero(d.window.to_numpy()):
        s = trend[j]
        if j < 100 or j <= free or j + 1 >= len(d) or s == 0:
            continue
        lo3, hi3 = l[j - 2:j + 1].min(), h[j - 2:j + 1].max()
        if s > 0:
            ok = c[j] > vw[j] and c[j] > e20[j] and c[j] > o[j] and c[j] > h[j - 1] and lo3 <= max(e20[j], vw[j])
            stop = lo3 - 0.2 * a[j]
        else:
            ok = c[j] < vw[j] and c[j] < e20[j] and c[j] < o[j] and c[j] < l[j - 1] and hi3 >= min(e20[j], vw[j])
            stop = hi3 + 0.2 * a[j]
        entry = o[j + 1]
        if not ok or s * (entry - stop) <= 0:
            continue
        risk = max(abs(entry - stop), entry * MIN_STOP / 100)
        if risk / entry * 100 > MAX_STOP:
            continue
        end = j + 1 + int(np.searchsorted(ts[j + 1:j + 1 + HOLD], ts[j + 1] + HOLD * M5))   # 4 clock hours
        r = None
        for k in range(j + 1, end):
            fav, adv = (h[k], l[k]) if s > 0 else (l[k], h[k])
            if s * (adv - entry) <= -risk:
                r = min(-1.0, s * (o[k] - entry) / risk) if k > j + 1 else -1.0   # a gap through the stop fills at the open
                break
            if s * (fav - entry) >= TP_R * risk:
                r = TP_R
                break
        if r is None:
            r = s * (c[end - 1] - entry) / risk
        free = k
        out.append((ts[j], s, r, risk / entry * 100, d.year.iat[j]))
    return pd.DataFrame(out, columns=["ts", "side", "gross", "stop_pct", "year"])


def line(name: str, x: pd.DataFrame) -> list[float]:
    if len(x) < 2:
        print(f"{name:16s} n={len(x)}")
        return []
    dev = (x.gross - x.gross.mean()).groupby(x.ts // DAY).sum()
    net = [float((x.gross - q / x.stop_pct).mean()) for q in COSTS]
    print(f"{name:16s} n={len(x):5d} gross {x.gross.mean():+.3f}±{np.sqrt((dev ** 2).sum()) / len(x):.3f}  net "
          + "  ".join(f"{q}%: {v:+.3f}" for q, v in zip(COSTS, net)) + f"  TP {(x.gross >= TP_R).mean():.0%} SL {(x.gross <= -1).mean():.0%}")
    return net


def main(source: str) -> None:
    x = trades(load(source))
    if source == "binance":
        line("binance", x)
        return
    x = x[x.ts < pd.Timestamp("2025-12-01", tz="UTC").value // 10**6]
    main_ = x[x.year >= 2015]
    lo, hi = (pd.Timestamp(t, tz="UTC").value // 10**6 for t in ("2015-01-01", "2025-12-01"))
    mid, g = (lo + hi) // 2, COSTS.index(GATE_COST)
    whole, a, b = line("2015-2025", main_), line("  first half", main_[main_.ts < mid]), line("  second half", main_[main_.ts >= mid])
    line("  LONG", main_[main_.side > 0])
    line("  SHORT", main_[main_.side < 0])
    line("2010-2014", x[x.year < 2015])
    for y, z in x.groupby("year"):
        line(f"  {y}", z)
    print("GATE:", "PASS" if len(main_) >= 300 and whole[g] > 0 and a[g] > 0 and b[g] > 0 else "FAIL")


if __name__ == "__main__":
    main(sys.argv[1])
