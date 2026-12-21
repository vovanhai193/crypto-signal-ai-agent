"""Replay of the D1 zone check (docs/superpowers/specs/2026-12-21-d1-zone-check-design.md):
does "D1 against the trade + entry already at a strong D1 zone" pick losing trades,
for trend-pullback and breakout-volume? Mechanical, no LLM.

Population = the live-rule events of the earlier replays (cached, not rebuilt):
  - trend-pullback: review_replay's "CHOSEN rules (2026-12-19)" mask, scored with
    `new_review` (SL/TP + management of the review). Approximates the live 20/12
    zone + confirmation rules (the cache predates them).
  - breakout-volume: 55-bar break, >= 1 ATR past the 20-bar extreme, volume >= 2x,
    ATR% H1 in the screener band, scored with `atr_fixed24` (2 ATR stop, all at 2R, 24h).
Event `ts` = close time of the decision H1 bar; entry = that bar's close. D1 facts
come from toolkit.htf_zones.d1_zone_facts on the D1 bars closed by `ts` (the last
`d1_zones.bars - 1`, as the live fetch drops the forming bar).

D1 history from Binance public API (ccxt binanceusdm, no key) since 2023-06-01, so
EMA50 + the 90-day lookback exist from the first 15m bar (2024-06).

Blocked / kept are each passed through dedupe on their own: kept = what the live
method would trade with the check on; blocked = what the shadow would score.
Splits dev < 2025-07-01 <= val; the holdout (data/research/recent) is spent.

  uv run python -m scripts.research.d1_zone_replay fetch    # cache D1 per coin
  uv run python -m scripts.research.d1_zone_replay report   # tables
  uv run python -m scripts.research.d1_zone_replay forward  # the real trades 34-48
"""

from __future__ import annotations

import contextlib
import io
import pickle
import sys
import time
from itertools import product
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research.review_replay import (
    OUT, RAW, SPLIT, _agg, _coins, _recompute_crowding, dedupe, line,
)
from shared.config import load_config
from toolkit import liquidity as L
from toolkit.htf_zones import d1_zone_facts

CFG = load_config()
D1 = Path("data/research/hist/d1")
DAY = 86_400_000
SINCE = int(pd.Timestamp("2023-06-01", tz="UTC").timestamp() * 1000)
ALL_TYPES = ["lower_high", "broken_support", "ema50"]
COUNTERS = {"ema50": {"below_ema50"}, "structure": {"lh_ll"}, "any": {"below_ema50", "lh_ll"}}
TOLS = (0.2, 0.3, 0.5)
TYPE_SETS = {"all": set(ALL_TYPES), **{t: {t} for t in ALL_TYPES}}
FACTS = OUT / "d1_zone_facts.pkl"


# ---------------------------------------------------------------- fetch

def _symbol(coin: str) -> str:
    return f"{coin}/USDT:USDT"


def fetch() -> None:
    import ccxt

    ex = ccxt.binanceusdm({"enableRateLimit": True})
    ex.load_markets()
    D1.mkdir(parents=True, exist_ok=True)
    done = 0
    for coin in _coins():
        path = D1 / f"{coin}.pkl"
        if path.exists():
            done += 1
            continue
        sym = _symbol(coin)
        if sym not in ex.markets:
            print(f"  {coin}: no market {sym}, skipped", flush=True)
            continue
        rows, since = [], SINCE
        while True:
            batch = ex.fetch_ohlcv(sym, "1d", since=since, limit=1000)
            if not batch:
                break
            rows += batch
            if len(batch) < 1000:
                break
            since = batch[-1][0] + DAY
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
        df = df[df.ts + DAY <= int(time.time() * 1000)].sort_values("ts").reset_index(drop=True)  # closed only
        df.to_pickle(path)
        done += 1
        print(f"  {coin}: {len(df)} D1 bars from {pd.Timestamp(df.ts.iloc[0], unit='ms'):%Y-%m-%d}", flush=True)
    print(f"{done}/{len(_coins())} coins cached in {D1}")


def load_d1(coin: str) -> pd.DataFrame | None:
    p = D1 / f"{coin}.pkl"
    if not p.exists():
        return None
    d = pd.read_pickle(p)
    return d.assign(timestamp=pd.to_datetime(d.ts, unit="ms", utc=True))


# ---------------------------------------------------------------- facts

def _populations() -> dict[str, tuple[pd.DataFrame, str]]:
    """Live-rule events per method (before dedupe) and their score column."""
    tr = _recompute_crowding(pd.read_pickle(OUT / "trend_events.pkl"))
    ok = lambda *cs: np.logical_and.reduce([tr[c].fillna(False).astype(bool) for c in cs])  # noqa: E731
    chosen = (tr.touched_new.astype(bool).to_numpy()
              & ok("c_trend_strength", "c_reaction", "c_volatility", "c_not_crowded")
              & (tr.new_sl_atr <= 3.5).to_numpy())
    br = pd.read_pickle(OUT / "breakout_events.pkl")
    sc = CFG.screener
    live = br.brk55 & (br.break_atr >= 1) & (br.rv >= 2) & br.atr_pct.between(sc.min_atr_pct, sc.max_atr_pct)
    return {"trend-pullback": (tr[chosen].copy(), "new_review"),
            "breakout-volume": (br[live.to_numpy()].copy(), "atr_fixed24")}


def facts_for(d1: pd.DataFrame | None, side: str, entry: float, ts: int) -> dict:
    """Per tol: counter reasons + zones (all types). Variants are derived from these:
    zone_types only filters the zone list and counter_trend only reads the reasons."""
    out = {}
    cut = None
    if d1 is not None:
        k = int(np.searchsorted(d1.ts.to_numpy(np.int64) + DAY, ts, side="right"))
        cut = d1.iloc[max(0, k - (CFG.d1_zones.bars - 1)):k]
    for tol in TOLS:
        cfg = CFG.d1_zones.model_copy(update=dict(below_tol_atr=tol, above_tol_atr=tol, zone_types=ALL_TYPES,
                                                  counter_trend="any"))
        f = d1_zone_facts(cut, side, entry, cfg, CFG.risk.atr_period)
        out[tol] = (f["counter_trend"] is not None, tuple(f["counter_reasons"]),
                    tuple((z["type"], z["distance_atr"]) for z in f["zones"]))
    return out


def blocked(fx: dict, counter: str, tol: float, types: set[str]) -> bool:
    known, reasons, zones = fx[tol]
    if not known or not set(reasons) & COUNTERS[counter]:
        return False
    return any(t in types and -tol <= dist <= tol for t, dist in zones)


def _coin_facts(item) -> list[tuple]:
    coin, rows = item
    d1 = load_d1(coin)
    m = pd.read_pickle(RAW / f"{coin}.pkl").sort_values("ts").drop_duplicates("ts")
    h1 = _agg(m, L.H1_MS)
    close_at = dict(zip(h1.ts.to_numpy(np.int64) + L.H1_MS, h1.close.to_numpy(float)))
    return [(idx, close_at.get(int(ts)), facts_for(d1, side, close_at[int(ts)], int(ts)) if int(ts) in close_at else None)
            for idx, side, ts in rows]


def build_facts() -> dict:
    pops = _populations()
    out = {}
    for name, (ev, _) in pops.items():
        items = [(coin, list(zip(g.index, g.side, g.ts))) for coin, g in ev.groupby("sym")]
        res = {}
        with Procs() as procs:
            for part in procs.imap_unordered(_coin_facts, items):
                res.update({i: (e, f) for i, e, f in part})
        out[name] = res
        print(f"{name}: facts for {len(res)} events", flush=True)
    FACTS.write_bytes(pickle.dumps(out))
    return out


def _spot_check(ev: pd.DataFrame, fx: dict, n: int = 40) -> None:
    """Derived variants must equal calling d1_zone_facts with that variant."""
    rng = np.random.default_rng(0)
    bad = 0
    idx = rng.choice(ev.index.to_numpy(), size=min(n, len(ev)), replace=False)
    d1s = {}
    for i in idx:
        entry, f = fx[i]
        if f is None:
            continue
        coin, side, ts = ev.at[i, "sym"], ev.at[i, "side"], int(ev.at[i, "ts"])
        d1 = d1s.setdefault(coin, load_d1(coin))
        if d1 is None:
            continue
        k = int(np.searchsorted(d1.ts.to_numpy(np.int64) + DAY, ts, side="right"))
        cut = d1.iloc[max(0, k - (CFG.d1_zones.bars - 1)):k]
        for counter, tol, tname in product(COUNTERS, TOLS, TYPE_SETS):
            cfg = CFG.d1_zones.model_copy(update=dict(below_tol_atr=tol, above_tol_atr=tol, counter_trend=counter,
                                                      zone_types=[t for t in ALL_TYPES if t in TYPE_SETS[tname]]))
            bad += d1_zone_facts(cut, side, entry, cfg, CFG.risk.atr_period)["blocked"] != blocked(
                f, counter, tol, TYPE_SETS[tname])
    print(f"spot check: {bad} mismatches over {len(idx)} events x 36 variants")


# ---------------------------------------------------------------- report

def _fmt(p: dict) -> str:
    return f"{p['n']:4d} {p['win']:4.0%} {p['r']:+.3f}±{p['se']:.3f}" if p["n"] else "   0"


def report() -> None:
    fxs = pickle.loads(FACTS.read_bytes()) if FACTS.exists() else build_facts()
    pops = _populations()
    rows = []
    for name, (ev, col) in pops.items():
        fx = fxs[name]
        ev = ev[[fx.get(i, (None, None))[1] is not None for i in ev.index]]
        known = np.array([fx[i][1][0.3][0] for i in ev.index])
        print(f"\n===== {name} — score {col}, fee 0.1%; ±: SE clustered by day; "
              f"{len(ev)} events, D1 known for {known.mean():.0%}")
        _spot_check(ev, fx)
        print(f"{'variant':34s} | {'DEV kept':24s} {'DEV blocked':24s} | {'VAL kept':24s} {'VAL blocked':24s}"
              f" | totR kept/blk/base")
        base = line("CURRENT rule (no D1 check)", dedupe(ev, col, hours=CFG.signals.dedupe_hours), col)
        for counter, tol, tname in product(COUNTERS, TOLS, TYPE_SETS):
            b = np.array([blocked(fx[i][1], counter, tol, TYPE_SETS[tname]) for i in ev.index])
            kept = dedupe(ev[~b], col, hours=CFG.signals.dedupe_hours)
            blk = dedupe(ev[b], col, hours=CFG.signals.dedupe_hours)
            with contextlib.redirect_stdout(io.StringIO()):
                lk, lb = line("", kept, col), line("", blk, col)
            vname = f"{counter}/{tol}/{tname}"
            tot = (kept[f"{col}_r"].sum(), blk[f"{col}_r"].sum())
            print(f"{vname:34s} | {_fmt(lk['dev'])} {_fmt(lb['dev'])} | {_fmt(lk['val'])} {_fmt(lb['val'])}"
                  f" | {tot[0]:+.0f}/{tot[1]:+.0f}", flush=True)
            rows.append(dict(method=name, counter=counter, tol=tol, types=tname, kept=lk, blocked=lb,
                             kept_total=tot[0], blocked_total=tot[1], base=base))
        print(f"  base total R: {dedupe(ev, col, hours=CFG.signals.dedupe_hours)[f'{col}_r'].sum():+.0f}")
        d = CFG.d1_zones
        print(f"  by side, config variant {d.counter_trend}/{d.below_tol_atr}/{'+'.join(d.zone_types)}")
        b = np.array([blocked(fx[i][1], d.counter_trend, d.below_tol_atr, set(d.zone_types)) for i in ev.index])
        for side in ("LONG", "SHORT"):
            s = (ev.side == side).to_numpy()
            line(f"    {side} kept", dedupe(ev[s & ~b], col, hours=CFG.signals.dedupe_hours), col)
            line(f"    {side} blocked", dedupe(ev[s & b], col, hours=CFG.signals.dedupe_hours), col)
    (OUT / "d1_zone_report.pkl").write_bytes(pickle.dumps(rows))


# ---------------------------------------------------------------- forward

def forward() -> None:
    """The real trades 34-48 (.superpowers/sdd/2026-12-21-d1-zone-check/forward-trades.txt):
    which variants block which trade. D1 fetched live (public), decision = candle_ts + 1h."""
    import ccxt

    from toolkit.binance_client import fetch_ohlcv

    ex = ccxt.binanceusdm({"enableRateLimit": True})
    path = Path(".superpowers/sdd/2026-12-21-d1-zone-check/forward-trades.txt")
    trades = [ln.split("|") for ln in path.read_text().splitlines() if ln and not ln.startswith("#")]
    cache = {}
    res = {}
    for tid, sym, side, entry, _sl, cts, r, _mfe in trades:
        ts = (int(cts) + 3600) * 1000
        if sym not in cache:
            d = fetch_ohlcv(ex, sym, "1d", 400)
            cache[sym] = d.assign(ts=(d.timestamp - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1))
        res[tid] = (r, facts_for(cache[sym], side, float(entry), ts))
    ids = list(res)
    print("variant".ljust(34) + " ".join(f"{i:>3s}" for i in ids))
    print("R".ljust(34) + " ".join(f"{('exp' if r == 'None' else f'{float(r):+.0f}'):>3s}" for i, (r, _) in res.items()))
    for counter, tol, tname in product(COUNTERS, TOLS, TYPE_SETS):
        marks = " ".join(f"{'X' if blocked(f, counter, tol, TYPE_SETS[tname]) else '.':>3s}" for _, f in res.values())
        print(f"{counter}/{tol}/{tname}".ljust(34) + marks)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch()
    elif cmd == "facts":
        build_facts()
    elif cmd == "report":
        report()
    elif cmd == "forward":
        forward()
    else:
        print(__doc__)
        sys.exit(1)
