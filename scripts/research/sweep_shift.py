"""Replay of sweep-shift, the trader's spec of 2027-01-01: an H1 sweep of a day / week / H4 / D1 extreme, then an H1
close beyond the last H1 swing (CHoCH), only in the direction the H4/D1 regime allows; no target, the stop trails.
Mechanical, no LLM. Written from the spec alone, so its numbers are an independent check of the ones quoted there.

  uv run python -m scripts.research.sweep_shift run      # all coins -> data/research/long/sweep_shift.pkl
  uv run python -m scripts.research.sweep_shift cases    # the eight BTC trades the spec lists
  uv run python -m scripts.research.sweep_shift report
Needs data/research/long/<COIN>.pkl: {"m15": 15m candles since 2020, "funding": rates}.
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

from toolkit.indicators import adx, atr, ema

DATA = Path("data/research/long")
OUT = DATA / "sweep_shift.pkl"
DOC = "BTC ETH SOL BNB XRP ADA DOGE LINK LTC AVAX TRX DOT BCH ETC ATOM UNI AAVE NEAR".split()
M15, H1, H4, DAY = 900_000, 3_600_000, 14_400_000, 86_400_000
FEE = SLIP = 0.001        # round trip, of notional
HOLD = 20 * 96            # M15 bars
WAIT, AGO, SWING, DSWING = 48, 6, 5, 3
RANDOM = 40               # control entries per trade


def agg(m: pd.DataFrame, ms: int, offset: int = 0) -> pd.DataFrame:
    key = (m.ts - offset) // ms * ms + offset
    g = m.groupby(key)
    d = pd.DataFrame({"open": g.open.first(), "high": g.high.max(), "low": g.low.min(), "close": g.close.last()})
    return d[g.size() == ms // M15].rename_axis("ts").reset_index()


def swings(x: np.ndarray, n: int) -> np.ndarray:
    """Bars whose value is strictly below the n on each side."""
    v = np.lib.stride_tricks.sliding_window_view(x, 2 * n + 1)
    mid = v[:, n]
    return np.flatnonzero((np.delete(v, n, axis=1) > mid[:, None]).all(axis=1)) + n


def frames(coin: str) -> dict:
    d = pd.read_pickle(DATA / f"{coin}.pkl")
    m = d["m15"]
    out = {"m": m, "h1": agg(m, H1), "h4": agg(m, H4), "d1": agg(m, DAY), "w": agg(m, 7 * DAY, 4 * DAY), "funding": d["funding"]}
    h4, d1 = out["h4"], out["d1"]
    out["gap"] = ((ema(h4.close, 34) - ema(h4.close, 89)) / atr(h4, 14)).to_numpy()
    out["adx"] = adx(d1, 14).to_numpy()
    return out


def known(ts: np.ndarray, ms: int, at: np.ndarray) -> np.ndarray:
    """Index of the last candle closed by each time."""
    return np.searchsorted(ts, at - ms, side="right") - 1


def modes(f: dict, btc: dict, s: int, at: np.ndarray) -> np.ndarray:
    """0 out, 1 SIDEWAY, 2 TREND at each time, for side s."""
    def read(x):
        i, j = known(x["h4"].ts.to_numpy(), H4, at), known(x["d1"].ts.to_numpy(), DAY, at)
        warm = (i >= 300) & (j >= 45)
        return np.where(warm, s * x["gap"][i], np.nan), np.where(warm, x["adx"][j], np.nan)
    gap, a = read(f)
    gap_btc, a_btc = read(btc)
    trend = (gap > 0.3) & (a <= 30) & (a_btc <= 30) & (gap_btc <= 1.4)
    side = (a < 22) & (np.abs(gap) < 1)
    return np.where(trend, 2, np.where(side, 1, 0))


def pools(f: dict, s: int) -> list[tuple]:
    """(level in LONG space, known from, dies at, kind)."""
    out = []
    for kind, x, ms in (("day", f["d1"], DAY), ("week", f["w"], 7 * DAY)):
        lo = (x.low if s > 0 else -x.high).to_numpy()
        out += [(v, t + ms, t + 2 * ms, kind) for v, t in zip(lo, x.ts)]
    for kind, x, ms, n in (("h4", f["h4"], H4, SWING), ("d1", f["d1"], DAY, DSWING)):
        lo, ts = (x.low if s > 0 else -x.high).to_numpy(), x.ts.to_numpy()
        out += [(lo[i], ts[i + n] + ms, ts[i] + 61 * ms, kind) for i in swings(lo, n)]
    return out


def exits(entry: float, risk: float, s: int, q: int, a: dict, hold: int = HOLD) -> dict | None:
    """From M15 bar q. The stop in force is the one known at the bar's open; opened beyond it, the bar's open pays."""
    o, h, l, c = (a[k][q:q + hold] for k in "ohlc")
    if not len(o):
        return None
    if s < 0:
        o, h, l, c = -o, -l, -h, -c
    fav, adv, opened = (h - s * entry) / risk, (l - s * entry) / risk, (o - s * entry) / risk
    best = np.maximum.accumulate(np.maximum(fav, 0))
    after = np.where(best >= 1.5, np.maximum(0.5, best - 3), -1.0)
    stop = np.concatenate([[-1.0], after[:-1]])
    hit = np.flatnonzero(adv <= stop)
    k = int(hit[0]) if len(hit) else len(o) - 1
    gross = min(stop[k], opened[k]) if len(hit) else (c[k] - s * entry) / risk
    how = ("SL" if stop[k] < 0 else "trail") if len(hit) else ("time" if len(o) == hold else "open")
    end = int(a["ts"][q + k] + M15)
    i, j = np.searchsorted(a["ft"], [a["ts"][q] + 60_000, end])
    paid = s * float(a["fr"][i:j].sum()) * entry / risk
    seen = best[k - 1] if len(hit) and k else best[k]
    return {"gross": gross, "r": gross - (FEE + SLIP) * entry / risk - paid, "fund": paid, "end": end, "how": how, "mfe": seen, "exit": entry + s * gross * risk}


def one(coin: str, seed: int = 0) -> list[dict]:
    f, btc = frames(coin), frames("BTC")
    m, h1 = f["m"], f["h1"]
    a = {"o": m.open.to_numpy(), "h": m.high.to_numpy(), "l": m.low.to_numpy(), "c": m.close.to_numpy(), "ts": m.ts.to_numpy(np.int64),
         "ft": f["funding"].ts.to_numpy(np.int64), "fr": f["funding"].rate.to_numpy(float)}
    ts, close_at, at1 = h1.ts.to_numpy(np.int64), h1.ts.to_numpy(np.int64) + H1, atr(h1, 14).to_numpy()
    rng = np.random.default_rng([seed, sum(map(ord, coin))])
    rows = []
    for s in (1, -1):
        h, l, c = (h1.high, h1.low, h1.close) if s > 0 else (-h1.low, -h1.high, -h1.close)
        h, l, c = h.to_numpy(), l.to_numpy(), c.to_numpy()
        mode = modes(f, btc, s, close_at)
        highs = swings(-h, SWING)
        swept: dict[int, list] = {}
        for level, start, end, kind in pools(f, s):
            i, j = np.searchsorted(ts, [start, end])
            broken = np.flatnonzero(c[i:j] < level)
            j = i + int(broken[0]) if len(broken) else j
            for k in i + np.flatnonzero(l[i:j] < level):
                swept.setdefault(int(k), []).append((level, kind))
        ready: dict[int, list] = {}
        for j in sorted(swept):
            p = int(np.searchsorted(highs, j - AGO, side="right")) - 1
            if p < 0:
                continue
            line = h[highs[p]]
            over = np.flatnonzero(c[j + 1:j + 1 + WAIT] > line)
            if len(over):
                ready.setdefault(j + 1 + int(over[0]), []).append((j, line))
        busy = {"rule": 0, "off": 0}
        alive = at1 / np.abs(c) > 3e-4        # a halted coin has no ATR left, so no R
        in_mode = {v: np.flatnonzero((mode == v) & alive) for v in (1, 2)}
        for e in sorted(ready):
            for name, pick in (("rule", [x for x in ready[e] if mode[x[0]] > 0]), ("off", [x for x in ready[e] if mode[x[0]] == 0 and x[0] > 1300])):
                if not pick or close_at[e] < busy[name]:
                    continue
                j, line = min(pick, key=lambda x: (-mode[x[0]], x[0]))
                q = int(np.searchsorted(a["ts"], close_at[e]))
                dist = max(c[e] - (l[j:e + 1].min() - 0.3 * at1[e]), 0.4 * at1[e])
                if dist > 10 * at1[e] or q >= len(m) or a["ts"][q] != close_at[e]:
                    continue
                entry = s * c[e]
                res = exits(entry, dist, s, q, a)
                busy[name] = res["end"]
                row = dict(coin=coin, side="LONG" if s > 0 else "SHORT", set=name, mode=("OFF", "SIDEWAY", "TREND")[mode[j]], sweep=int(close_at[j]), ts=int(close_at[e]),
                           entry=entry, sl=entry - s * dist, risk=dist / entry, bars=e - j, sl_atr=dist / at1[e], pool="+".join(sorted({k for _, k in swept[j]})), choch=s * line, **res)
                if name == "rule":      # same coin, side, regime, year and stop width: only the moment is random
                    same = in_mode[mode[j]]
                    same = same[(np.abs(ts[same] - ts[e]) < 182 * DAY) & (same < len(ts) - 2)]
                    got = []
                    for k in rng.choice(same, RANDOM):
                        z = int(np.searchsorted(a["ts"], close_at[k]))
                        if z < len(m) and a["ts"][z] == close_at[k]:
                            got.append(exits(s * c[k], row["sl_atr"] * at1[k], s, z, a)["r"])
                    row["random"] = float(np.mean(got)) if got else np.nan
                rows.append(row)
    return rows


def run() -> None:
    coins = sorted(p.stem for p in DATA.glob("*.pkl") if p != OUT)
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        d = pd.DataFrame([x for r in procs.imap_unordered(one, coins) for x in r])
    d.sort_values(["ts", "coin"]).to_pickle(OUT)
    print(len(d), "trades,", len(coins), "coins ->", OUT)


def se(x: pd.Series, ts: pd.Series) -> float:
    """Clustered by entry month: trades run for days and coins move together."""
    e = (x - x.mean()).groupby(pd.to_datetime(ts, unit="ms").dt.strftime("%Y%m")).sum()
    return float(np.sqrt((e ** 2).sum()) / len(x))


def line(name: str, d: pd.DataFrame) -> None:
    if len(d) < 5:
        print(f"{name:30s} n={len(d)}")
        return
    x = d.random if "random" in d and d.random.notna().any() else None
    more = "" if x is None else f" | random {x.mean():+.3f}, diff {(d.r - x).mean():+.3f} ± {se((d.r - x).fillna(0), d.ts):.3f}"
    print(f"{name:30s} n={len(d):5d} {d.r.mean():+.3f} ± {se(d.r, d.ts):.3f} win {(d.r > 0).mean():.0%} gross {d.gross.mean():+.3f}{more}")


def report() -> None:
    d = pd.read_pickle(OUT)
    d = d[d.how != "open"]
    year = pd.to_datetime(d.ts, unit="ms").dt.year
    doc = d.coin.isin(DOC)
    old = d[(d.set == "rule") & doc]
    line("18 coins of the spec", old)
    for v, g in old.groupby("mode"):
        line(f"  {v}", g)
    for v, g in old.groupby("side"):
        line(f"  {v}", g)
    for name, coins in (("tuned on (4)", DOC[:4]), ("confirmed (6)", DOC[4:10]), ("last check (8)", DOC[10:])):
        line(f"  {name}", old[old.coin.isin(coins)])
    for v, g in old.groupby(year):
        line(f"  {v}", g)
    line("  without the regime (OFF)", d[(d.set == "off") & doc])
    new = d[(d.set == "rule") & ~doc]
    line("coins the spec never saw", new)
    for col in ("mode", "side"):
        for v, g in new.groupby(col):
            line(f"  {v}", g)
    for v, g in new.groupby(year):
        line(f"  {v}", g)
    line("  without the regime (OFF)", d[(d.set == "off") & ~doc])


def cases() -> None:
    d = pd.DataFrame([r for r in one("BTC") if r["set"] == "rule"])
    d = d[d.ts >= pd.Timestamp("2026-03-01").value // 10**6].sort_values("ts", ascending=False)
    for r in d.itertuples():
        t = [pd.to_datetime(x, unit="ms").strftime("%m-%d %H:%M") for x in (r.sweep, r.ts, r.end)]
        print(f"{r.mode:8s}{r.side:6s}", *t, f"{r.entry:.1f} {r.sl:.1f} {r.r:+.2f} {r.how} {r.pool}")


if __name__ == "__main__":
    {"run": run, "report": report, "cases": cases}[sys.argv[1]]()
