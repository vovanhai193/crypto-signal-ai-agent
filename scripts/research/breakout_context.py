"""One-shot test of three extra breakout-volume conditions (2026-12-26, plan A)
on data/research/recent (40 coins, 2026-07-01 .. 2026-12-15). Written and
committed before the first run on that period.

NEW = the live rule plus, for a LONG (SHORT mirrored):
  room   no H4 swing high (+-3 bars, last 120 closed H4 bars) between entry and the 2R target
  btc    BTC's last closed H4 bar is not in a downtrend (close < EMA20 < EMA50)
  bar55  the H1 close is also beyond the high of the previous 55 bars
Entry at the close, stop 2 ATR, all out at 2R, 24h, fee 0.1%: as live.

PASS needs both, on `recent`: (1) mean R after fees of NEW > 0; (2) NEW's mean
above the live rule's mean. On failure the thresholds are not tuned on this period.

The conditions were picked from ~25 factors on dev/val (2024-07 .. 2026-06) and
after seeing the live trades of 2026-12-19..25, which are outside `recent`. The
period was already read by liquidity-sweep and break-pullback studies, not for
this rule.

  uv run python -m scripts.research.breakout_context
"""

from __future__ import annotations

from multiprocessing import Pool

import numpy as np
import pandas as pd

from scripts.research.breakout_replay import CFG, H24, MGMT
from scripts.research.review_replay import DAY, RAW, SPLIT, _agg, _coins, _m15_arrays, dedupe, score, se_by_day
from toolkit import liquidity as L
from toolkit.breakout import break_quality, strong_candle, structure_break
from toolkit.indicators import atr, ema

RECENT = RAW.parent.parent / "recent" / "m15.pkl"
COLS = ["ts", "open", "high", "low", "close", "volume"]
CONDITIONS = ("room", "btc", "bar55")
_recent, _btc = None, None


def _load(coin: str) -> tuple[pd.DataFrame, int]:
    """15m bars of history + recent joined (warm-up for the EMAs), and where recent starts."""
    global _recent
    if _recent is None:
        _recent = {k.split("/")[0]: v for k, v in pd.read_pickle(RECENT).items()}
    start = int(_recent["BTC"].ts.iloc[0])
    parts = [pd.read_pickle(RAW / f"{coin}.pkl")[COLS]] + ([_recent[coin][COLS]] if coin in _recent else [])
    return pd.concat(parts).sort_values("ts").drop_duplicates("ts").reset_index(drop=True), start


def _trend(h4: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    c, f, s = h4.close, ema(h4.close, CFG.screener.ema_fast), ema(h4.close, CFG.screener.ema_slow)
    state = np.where((c > f) & (f > s), 1, np.where((c < f) & (f < s), -1, 0))
    return h4.ts.to_numpy(np.int64) + L.H4_MS, state


def _at(trend, end: int) -> int:
    k = int(np.searchsorted(trend[0], end, side="right")) - 1
    return int(trend[1][k]) if k >= 50 else 0


def coin_events(coin: str) -> pd.DataFrame:
    global _btc
    if _btc is None:
        _btc = _trend(_agg(_load("BTC")[0], L.H4_MS))
    m, start = _load(coin)
    if len(m) < 9000:
        return pd.DataFrame()
    p, sc = CFG.breakout, CFG.screener
    h1, h4, arr = _agg(m, L.H1_MS), _agg(m, L.H4_MS), _m15_arrays(m)
    o, hi, lo, c, v = (h1[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    ts, a = h1.ts.to_numpy(np.int64), atr(h1, CFG.risk.atr_period).to_numpy()
    vmean = h1.volume.rolling(p.volume_mean_bars).mean().shift(1).to_numpy()
    hh, ll = h1.high.rolling(55).max().shift(1).to_numpy(), h1.low.rolling(55).min().shift(1).to_numpy()
    own, end4 = _trend(h4), h4.ts.to_numpy(np.int64) + L.H4_MS
    h4h, h4l = h4.high.to_numpy(float), h4.low.to_numpy(float)
    rows = []
    for t in range(300, len(h1)):
        end = int(ts[t] + L.H1_MS)
        if not vmean[t] > 0 or v[t] < p.min_rel_volume * vmean[t] or not sc.min_atr_pct <= a[t] / c[t] * 100 <= sc.max_atr_pct:
            continue
        b = structure_break(hi, lo, c, t, a[t], p)
        if b is None or b["break_atr"] < p.min_break_atr:
            continue
        side, sign = b["direction"], 1 if b["direction"] == "LONG" else -1
        if _at(own, end) != sign or not strong_candle(break_quality(o, hi, lo, c, t, a[t - 1], side, b["level"], p), p):
            continue
        s = int(np.searchsorted(arr["ts"], end))
        if s + H24 > len(arr["ts"]) or arr["ts"][s] != end:   # a full 24h must follow
            continue
        entry, risk = c[t], p.sl_atr * a[t]
        res = score(side, entry, entry - sign * risk, [entry + sign * p.tp_r * risk], MGMT["fixed"][1], arr, s, H24)
        if not res:
            continue
        k = int(np.searchsorted(end4, end, side="right"))
        x = h4h if sign > 0 else -h4l
        ahead = [x[i] for i in range(max(3, k - 120), k - 3) if x[i] == x[i - 3:i + 4].max() and x[i] > sign * entry]
        rows.append(dict(sym=coin, side=side, ts=end, period="recent" if end > start else "dev" if end < SPLIT else "val",
                         room=min(ahead, default=np.inf) >= sign * entry + p.tp_r * risk, btc=_at(_btc, end) != -sign,
                         bar55=bool(c[t] > hh[t] if sign > 0 else c[t] < ll[t]),
                         **{f"x_{q}": res[q] for q in ("r", "gross", "out", "how")}))
    return pd.DataFrame(rows)


def _line(name: str, ev: pd.DataFrame) -> pd.DataFrame:
    d = dedupe(ev, "x")
    if len(d) < 2:
        print(f"{name:34s} n={len(d)}")
        return d
    print(f"{name:34s} n={len(d):4d} ({len(d) / ((ev.ts.max() - ev.ts.min()) / DAY / 7):4.1f}/wk)  R {d.x_r.mean():+.3f}±{se_by_day(d.x_r, d.ts):.3f}"
          f"  sum {d.x_r.sum():+7.1f}  TP {(d.x_how == 'TP').mean():.0%} SL {(d.x_how == 'STOP').mean():.0%}")
    return d


def _diff_se(new: pd.DataFrame, live: pd.DataFrame, n: int = 4000) -> float:
    """SE of mean(new) - mean(live), days resampled together."""
    days = np.union1d(new.ts // DAY, live.ts // DAY)
    tab = [d.groupby(d.ts // DAY).x_r.agg(["sum", "count"]).reindex(days, fill_value=0).to_numpy(float) for d in (new, live)]
    pick = np.random.default_rng(0).integers(0, len(days), (n, len(days)))
    means = [(t[pick, 0].sum(1) / np.maximum(t[pick, 1].sum(1), 1)) for t in tab]
    return float(np.std(means[0] - means[1]))


def main() -> None:
    with Pool(8) as procs:
        ev = pd.concat(procs.map(coin_events, _coins(), chunksize=1), ignore_index=True)
    for period in ("dev", "val", "recent"):
        e = ev[ev.period == period]
        ok = e[list(CONDITIONS)].all(axis=1)
        print(f"\n== {period}: {e.sym.nunique()} coins")
        live, new = _line("live rule", e), _line("NEW: room + btc + bar55", e[ok])
        _line("  dropped by NEW", e[~ok])
        for c in CONDITIONS:
            _line(f"  {c} yes", e[e[c]])
            _line(f"  {c} no", e[~e[c]])
        for side in ("LONG", "SHORT"):
            _line(f"  NEW {side}", e[ok & (e.side == side)])
        gap = new.x_r.mean() - live.x_r.mean()
        print(f"NEW - live: {gap:+.3f}±{_diff_se(new, live):.3f}")
        if period == "recent":
            a, b = new.x_r.mean() > 0, gap > 0
            print(f"\nGATE mean > 0: {a}; better than live: {b} -> {'PASS' if a and b else 'FAIL'}")


if __name__ == "__main__":
    main()
