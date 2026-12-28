"""Does the volume PoC of the impulse tell good trend-pullback trades from bad ones?
(trader's idea, 2026-12-28; docs/research/trend-poc.md)

The live rules' trades (H4/H1, facts, stop, targets, management and scoring by the live code),
split by the live label toolkit.setup_zones.impulse_poc. R after the 0.1% fee, entry at the
close, no slippage, funding or OI; standard errors clustered by week.

  uv run python -m scripts.research.trend_poc run      # needs data/research
  uv run python -m scripts.research.trend_poc report
"""

from __future__ import annotations

import collections
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import trend_ema50 as E
from toolkit import liquidity as L
from toolkit.indicators import atr, ema
from toolkit.market import _LEVELS_PER_SIDE, _swing_levels, pullback_leg, review_tp_plan, setup_geometry, stop_buffer, \
    volume_swing_levels
from toolkit.setup_zones import confirmation_candle, impulse_poc, pullback_fib

CFG, P, PRE = E.CFG, E.P, E.PRE
OUT = R.OUT / "trend_poc.pkl"
WEEK = 7 * R.DAY
PERIODS = {"old": 1719792000000, "dev": R.SPLIT, "val": 1782928800000, "rec": 1 << 62}  # each one's end
COLS = ["ts", "open", "high", "low", "close", "volume"]


def one(item) -> list[dict]:
    coin, eras = item
    parts = [d["m15"][COLS] for era in ("old", "hist", "recent") if era in eras and (d := E.load(era, coin)) is not None]
    if not parts:
        return []
    m = pd.concat(parts).drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
    m15, h1, h4 = (R._with_timestamp(x) for x in (m, R._agg(m, L.H1_MS), R._agg(m, L.H4_MS)))
    if len(h1) < PRE.ltf_bars + 50:
        return []
    arr, t15 = R._m15_arrays(m), m.ts.to_numpy(np.int64)
    ts1, ts4, c4 = h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64), h4.close.to_numpy(float)
    c1, slow, atrs = h1.close.to_numpy(float), ema(h1.close, 50), atr(h1, CFG.risk.atr_period)
    s1, a1 = slow.to_numpy(), atrs.to_numpy()
    f4, s4, a4 = ema(h4.close, 20).to_numpy(), ema(h4.close, 50).to_numpy(), atr(h4, CFG.risk.atr_period).to_numpy()
    median = h1.volume.shift(1).rolling(P.reaction_volume_bars).median()
    pct, band = a1 / c1 * 100, CFG.filters.atr_pct_h1
    trail = {"h": h1.high.to_numpy(float), "l": h1.low.to_numpy(float), "close_ts": ts1 + L.H1_MS}
    rows = []
    for t in np.nonzero((h1.volume >= P.reaction_volume * median).to_numpy() & (pct >= band[0]) & (pct <= band[1]))[0]:
        if not PRE.ltf_bars <= t < len(h1) - 2:
            continue
        end = int(ts1[t] + L.H1_MS)
        k = int(np.searchsorted(ts4, end - L.H4_MS, side="right")) - 1
        if k < 300:
            continue
        sign = 1 if c4[k] > f4[k] > s4[k] else -1 if c4[k] < f4[k] < s4[k] else 0
        if not sign or sign * (f4[k] - s4[k]) / a4[k] < P.min_htf_ema_gap_atr \
                or sign * (c1[t] - f4[k]) / a4[k] > P.max_htf_close_to_ema_atr:
            continue
        side, px, near = "LONG" if sign > 0 else "SHORT", c1[t], h1.iloc[t - 99:t + 1]
        if not confirmation_candle(near, side, a1[t], s1[t], P)["ok"]:
            continue
        leg = pullback_leg(near, side, P.leg_lookback_bars)
        if leg is None or leg["bars_since_trend_extreme"] < P.min_pullback_bars:
            continue
        fib = pullback_fib(near, side, leg, P.fib_impulse_bars, px)
        if fib is None or fib["pullback_depth"] < P.min_pullback_fib:
            continue
        a, b = max(0, t - PRE.ltf_bars + 1), t + 1
        h1f, h4f = h1.iloc[a:b], h4.iloc[max(0, k - PRE.htf_bars + 1):k + 1]
        h4f.attrs["coin"] = coin
        zone = E.zone_at(h4f, h1f, side, leg, slow.iloc[a:b], a1[a:b])
        if not zone["zone_type"] or zone["entry_to_zone_atr"] > P.max_entry_to_zone_atr:
            continue
        levels = _swing_levels(h4f, px, "above" if sign > 0 else "below", _LEVELS_PER_SIDE, P.htf_level_swing_lookback)
        buffer, floor = stop_buffer(px, a1[t], leg, P)
        g = setup_geometry(side, px, a1[t], leg, levels, P.sl_buffer_atr, buffer_price=buffer, min_distance=floor)
        if g["stop_loss"] is None or g["sl_distance_atr"] > 3.5:
            continue
        plan = review_tp_plan(side, px, g["stop_loss"], levels,
                              volume_swing_levels(h1f, side, P.tp1_swing_fractal, P.tp1_volume_ratio), P,
                              CFG.risk.min_rr, CFG.risk.max_rr)
        s = int(np.searchsorted(t15, end))
        if not plan or s >= len(t15) or t15[s] != end:
            continue
        res = R.score(side, px, g["stop_loss"], plan["take_profits"], E.METHOD.management, arr, s, E.HOLD, trail_src=trail)
        if res:
            poc = impulse_poc(near, m15.iloc[max(0, s - 320):s], side, leg, a1[t], px, P)
            rows.append(dict(sym=coin, side=side, ts=end, poc=None if poc is None else poc["at_poc"],
                             **{f"x_{q}": v for q, v in res.items()}))
    return rows


def run() -> None:
    coins = collections.defaultdict(list)
    for era, coin in E.items():
        coins[coin].append(era)
    with Procs(8) as procs:
        rows = [r for part in procs.imap_unordered(one, list(coins.items()), chunksize=1) for r in part]
    pd.DataFrame(rows).to_pickle(OUT)
    print(len(rows), "->", OUT)


def _se(parts: pd.Series, ts: pd.Series) -> float:
    return float(np.sqrt((parts.groupby(ts // WEEK).sum() ** 2).sum()))


def report() -> None:
    d = R.dedupe(pd.read_pickle(OUT), "x", hours=6)
    d["period"] = np.select([d.ts < end for end in PERIODS.values()], list(PERIODS), "")
    print(f"{len(d)} trades, without a measurable PoC: {d.poc.isna().sum()}")
    groups = {"PoC": d[d.poc.eq(True)], "no PoC": d[d.poc.eq(False)]}
    for name, x in groups.items():
        dead = (x.x_gross < 0) & (x.x_mfe < 0.25)
        print(f"{name:7s} n {len(x):4d} net {x.x_r.mean():+.3f}±{_se((x.x_r - x.x_r.mean()) / len(x), x.ts):.3f} "
              + " ".join(f"{p} {x.x_r[x.period == p].mean():+.2f}" for p in PERIODS)
              + f" | LONG {x.x_r[x.side == 'LONG'].mean():+.3f} SHORT {x.x_r[x.side == 'SHORT'].mean():+.3f}"
              f" | win {(x.x_gross >= 0.5).mean():.0%}, lost before +0.25R {dead.mean():.0%}")
    a, b = groups.values()
    parts = pd.concat([(a.x_r - a.x_r.mean()) / len(a), -(b.x_r - b.x_r.mean()) / len(b)])
    diff, se = a.x_r.mean() - b.x_r.mean(), _se(parts, d.ts.loc[parts.index])
    print(f"difference {diff:+.3f}±{se:.3f} t={diff / se:+.1f}")


if __name__ == "__main__":
    {"run": run, "report": report}[sys.argv[1]]()
