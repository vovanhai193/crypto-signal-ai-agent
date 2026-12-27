"""trend-pullback entered on M15: price touches the H1/H4 zone, then M15 turns
(CHoCH), the stop goes behind the M15 low it just made. Trader's choice, 2026-12-27.
Results: docs/research/trend-m15-entry.md.

PLAN, fixed before the first run.
Setup: the live conditions of trend-pullback on the closed H1 bar (H4 trend and its
strength, not extended, ATR%, distance to EMA50, age and depth of the pullback), and that
bar's wick is in a live setup zone (order block, prior high, EMA50). No H1 pattern, volume or
close beyond EMA50. Then the live CHoCH of liquidity-sweep (find_choch: newest swing of
M15 bodies, closed through by 0.1 ATR) within 16 M15 bars; cancelled when an H1 bar
closes 0.5 ATR H1 beyond the far side of the zone. Bars inside the touching hour are not
used, so the replay is up to 45 minutes later than live could be.
Variants:
  m15       entry at the CHoCH close, stop = extreme since the touch + 0.2 ATR H1, at least 0.5 ATR H1 away
  m15 ob    the same, order block or prior high only (not EMA50 alone)
  m15 wide  the same entry, stop = extreme + 0.6 ATR H1, at least 1.2 ATR H1 away
  touch     CONTROL: entry at the close of the touching hour, stop as m15 (no CHoCH)
Way out: MAIN = a third at 3R, the rest trailing 3 ATR H1, 120h. Also shown: TP 2R, TP 3R,
trailing 3 ATR. Cost: 0.1% fee + 0.1% slippage per round trip + 0.01% funding per 8h. A trade
weighs min(1, 2 / n) among the n of its hour and side (Desk). 6h dedupe, one open per coin and side.
GATE for m15 and m15 ob, on MAIN: better than the live entries with the live way out AND with
MAIN in old, dev, val and rec, |t| >= 2 on all, and better than touch. Else dropped.

  uv run python -m scripts.research.trend_m15_entry events [COIN,COIN]
  uv run python -m scripts.research.trend_m15_entry report    # needs exit_grid run
  uv run python -m scripts.research.trend_m15_entry why       # added after the first run: recount from raw bars, and where it loses
"""

from __future__ import annotations

import os
import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import exit_grid as G
from scripts.research import trend_ema50 as T
from toolkit.indicators import atr, ema
from toolkit.market import pullback_leg
from toolkit.setup_zones import setup_zone_facts

M, R, L, P, SC, CFG, PRE = G.M, G.R, G.L, T.P, T.SC, T.CFG, T.PRE
OUT = M.TRADES.with_name("trend_m15_entry.pkl")
H, Q = L.H1_MS, L.M15_MS
P1 = P.model_copy(update={"zone_reaction_bars": 1})
SHOW = ["third 3R + trail", "TP 2R", "TP 3R", "trail 3 ATR"]
MAIN = SHOW[0]
SLIP = .001
VARIANTS = ("m15", "m15 ob", "m15 wide", "touch")


def _zone(h4f, h1f, side, leg, slow, atrs):
    block = T.OB.touched_order_block(
        {PRE.htf: h4f, PRE.ltf: h1f}, h1f, side, leg["bars_since_trend_extreme"], P.order_block_break_bars,
        {PRE.htf: P.order_block_max_age_htf, PRE.ltf: P.order_block_max_age_ltf},
        include_breakers=P.order_block_breakers, rules=T.RULES, reaction_bars=1)
    return setup_zone_facts(h1f, side, leg, None, slow, atrs, P1, reacted_block=block)


def coin_events(item) -> list[dict]:
    era, coin = item
    d = T.load(era, coin)
    if d is None:
        return []
    h1, h4 = R._with_timestamp(d["h1"]), R._with_timestamp(d["h4"])
    if len(h1) < PRE.ltf_bars + 50 or len(h4) < 260:
        return []
    m = d["m15"].reset_index(drop=True)
    ts, hi, lo, cl = m.ts.to_numpy(np.int64), *(m[k].to_numpy(float) for k in ("high", "low", "close"))
    ts1, ts4 = h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    hi1, lo1, c1 = (h1[x].to_numpy(float) for x in ("high", "low", "close"))
    c4 = h4.close.to_numpy(float)
    slow, atrs = ema(h1.close, SC.ema_slow), atr(h1, CFG.risk.atr_period)
    s1, a1 = slow.to_numpy(), atrs.to_numpy()
    f4, s4, a4 = ema(h4.close, SC.ema_fast).to_numpy(), ema(h4.close, SC.ema_slow).to_numpy(), atr(h4, CFG.risk.atr_period).to_numpy()
    k_of = np.searchsorted(ts4, ts1 + H - L.H4_MS, side="right") - 1
    rows, seen = [], set()

    def trade(name, at, entry, sign, extreme, a, buf, floor, zone, touch):
        """Entry at time `at`; the bars from there on."""
        s = int(np.searchsorted(ts, at))
        n = G.BARS
        if s + n > len(ts) or ts[s] != at or ts[s + n - 1] - at != (n - 1) * Q:
            return
        risk = max(sign * (entry - extreme) + buf * a, floor * a)
        up, down = ((x[s:s + n] - entry) * sign / risk for x in ((hi, lo) if sign > 0 else (lo, hi)))
        hours = np.maximum.accumulate(np.pad(up, (0, 0)).reshape(-1, 4).max(1))
        way = G._paths(up, down, (cl[s:s + n] - entry) * sign / risk, np.repeat(np.r_[-np.inf, hours[:-1]], 4), a / risk)
        cost, fund = (.001 + SLIP) * entry / risk, 1e-4 * entry / risk / 32
        row = dict(era=era, sym=coin, side="LONG" if sign > 0 else "SHORT", ts=int(at), v=name, zone=zone, touch=int(touch),
                   entry=entry, risk_pct=risk / entry * 100, risk_atr=risk / a, cost=cost)
        for w in SHOW:
            r, q = way[G.WAYS.index(w)][2]
            row[w] = r - cost - fund * (q + 1)
        row["out"] = int(at + (way[G.WAYS.index(MAIN)][2][1] + 1) * Q)
        rows.append(row)

    for t in range(PRE.ltf_bars, len(h1) - 2):
        k = k_of[t]
        if k < 200:
            continue
        sign = 1 if c4[k] > f4[k] > s4[k] else -1 if c4[k] < f4[k] < s4[k] else 0
        if not sign or sign * (f4[k] - s4[k]) / a4[k] < P.min_htf_ema_gap_atr or sign * (c1[t] - f4[k]) / a4[k] > P.max_htf_close_to_ema_atr \
                or not CFG.filters.atr_pct_h1[0] <= a1[t] / c1[t] * 100 <= CFG.filters.atr_pct_h1[1] \
                or abs(c1[t] - s1[t]) / a1[t] > SC.max_distance_to_ema_atr:
            continue
        side = "LONG" if sign > 0 else "SHORT"
        leg = pullback_leg(h1.iloc[t - 59:t + 1], side, P.leg_lookback_bars)
        if leg is None or leg["bars_since_trend_extreme"] < P.min_pullback_bars:
            continue
        peak = t - leg["bars_since_trend_extreme"]
        first = max(0, peak - P.fib_impulse_bars)
        start = lo1[first:peak + 1].min() if sign > 0 else hi1[first:peak + 1].max()
        size = sign * (leg["trend_extreme"] - start)
        low = lo1[peak + 1:t + 1].min() if sign > 0 else hi1[peak + 1:t + 1].max()
        if size <= 0 or round(sign * (leg["trend_extreme"] - low) / size, 3) < P.min_pullback_fib:
            continue
        b = max(0, t - PRE.ltf_bars + 1)
        h4f = h4.iloc[max(0, k - PRE.htf_bars + 1):k + 1]
        h4f.attrs["coin"] = f"{era}{coin}"
        z = _zone(h4f, h1.iloc[b:t + 1], side, leg, slow.iloc[b:t + 1], a1[b:t + 1])
        if not z["zone_type"]:
            continue
        end, a, zone = int(ts1[t] + H), a1[t], z["zone_type"]
        extreme = lo1[t] if sign > 0 else hi1[t]
        trade("touch", end, c1[t], sign, extreme, a, .2, .5, zone, end)
        far = min(q["low"] for q in z["zones"] if q["at_reaction"]) if sign > 0 else max(q["high"] for q in z["zones"] if q["at_reaction"])
        s = int(np.searchsorted(ts, end))
        cut = max(0, s - 100)
        ch = L.find_choch(m.iloc[cut:s + 17], end, -sign * (far - sign * .5 * a), -sign * extreme, side, fractal=CFG.liquidity.choch_fractal,
                          window=CFG.liquidity.choch_window_bars, break_atr=CFG.liquidity.choch_break_atr)
        if ch is None or (side, cut + ch.m15) in seen:
            continue
        j = cut + ch.m15
        seen.add((side, j))
        for name, buf, floor in (("m15", .2, .5), ("m15 wide", .6, 1.2)):
            trade(name, int(ts[j] + Q), cl[j], sign, -sign * ch.extreme, a, buf, floor, zone, end)
    return rows


def events(only=None) -> None:
    parts = []
    with Procs(max(1, (os.cpu_count() or 4) - 3)) as procs:
        for r in procs.imap_unordered(coin_events, T.items(only), chunksize=1):
            parts += r
    ev = pd.DataFrame(parts)
    ev = ev[(ev.era != "old") | (ev.ts < M.X.OLD_END)]
    ev.to_pickle(OUT if not only else OUT.with_name("trend_m15_test.pkl"))
    print(len(ev), ev.groupby(["v", "era"]).size().to_dict())


def _pick(ev: pd.DataFrame, v: str) -> pd.DataFrame:
    d = ev[ev.v == v.replace(" ob", "")]
    if v.endswith(" ob"):
        d = d[d.zone != "ema50"]
    return pd.concat([R.dedupe(g.assign(x_r=g[MAIN], x_out=g.out), "x", hours=6) for _, g in d.groupby("era")]).reset_index(drop=True)


def _live() -> pd.DataFrame:
    """The live entries, with slippage: `live` = the live way out, the rest as for the variants."""
    _, d, x = next(G._load())
    d = d.copy()
    d["cost"] = d.fee * (1 + SLIP / .001)
    slip = SLIP * d.entry / (d.entry - d.stop).abs()
    for w in SHOW:
        d[w] = x[:, 2, G.WAYS.index(w), 2] - slip
    d["live"] = d.live - slip
    d["risk_pct"] = (d.entry - d.stop).abs() / d.entry * 100
    return d


def _stat(d: pd.DataFrame, col: str) -> tuple[float, pd.Series]:
    """Mean under the Desk cap and each day's share of its error."""
    w = np.minimum(1, 2 / d.groupby([d.ts // H, d.side]).ts.transform("size"))
    mu = (d[col] * w).sum() / w.sum()
    return mu, ((d[col] - mu) * w / w.sum()).groupby(d.ts // R.DAY).sum()


def _versus(a, ca, b, cb) -> str:
    out = []
    for p in ("all", "old", "dev", "val", "rec"):
        x, y = (z if p == "all" else z[z.per == p] for z in (a, b))
        (m1, e1), (m2, e2) = _stat(x, ca), _stat(y, cb)
        se = np.sqrt((e1.sub(e2, fill_value=0) ** 2).sum())
        out.append(f"{m1 - m2:+.3f}±{se:.3f} t={(m1 - m2) / se:+.1f}" if p == "all" else f"{p} {m1 - m2:+.2f}")
    return " ".join(out)


def report() -> None:
    ev = pd.read_pickle(OUT)
    ev["per"] = np.where(ev.era == "old", "old", np.where(ev.era == "recent", "rec", np.where(ev.ts < R.SPLIT, "dev", "val")))
    live = _live()
    sets = {"live entries": live} | {v: _pick(ev, v) for v in VARIANTS}

    def line(name, d, col):
        mu, e = _stat(d, col)
        per = " ".join(f"{p} {_stat(d[d.per == p], col)[0]:+.3f}" for p in ("old", "dev", "val", "rec"))
        r = d[col]
        print(f"{name:14s} {col:18s} n={len(d):6d} {mu:+.3f}±{np.sqrt((e ** 2).sum()):.3f} | {per} | before costs {_stat(d.assign(g=r + d.cost), 'g')[0]:+.3f} | win {(r > 0).mean():.0%}"
              f" ≥2.9R {(r >= 2.7).mean():.0%} ≥5R {(r >= 5).mean():.1%} | LONG {_stat(d[d.side == 'LONG'], col)[0]:+.3f} SHORT {_stat(d[d.side == 'SHORT'], col)[0]:+.3f}")

    line("live entries", live, "live")
    for name, d in sets.items():
        print(f"-- {name}: stop {d.risk_pct.median():.2f}% of price, cost {d.cost.median():.3f}R")
        for col in SHOW:
            line(name, d, col)
    print("\nMAIN way out, against")
    for v in VARIANTS:
        print(f"{v:9s} live rule      {_versus(sets[v], MAIN, live, 'live')}")
        print(f"{'':9s} live entries   {_versus(sets[v], MAIN, live, MAIN)}")
        if v != "touch":
            print(f"{'':9s} touch          {_versus(sets[v], MAIN, sets['touch'], MAIN)}")


def why() -> None:
    ev = pd.read_pickle(OUT)
    ev["per"] = np.where(ev.era == "old", "old", np.where(ev.era == "recent", "rec", np.where(ev.ts < R.SPLIT, "dev", "val")))
    d = _pick(ev, "m15").assign(tp2=lambda z: z["TP 2R"])
    bad = checked = 0
    for (era, sym), g in d.groupby(["era", "sym"]):
        if checked >= 300:
            break
        m = T.load(era, sym)["m15"]
        for r in g.sample(min(20, len(g)), random_state=1).itertuples():
            sign, p, risk = 1 if r.side == "LONG" else -1, m[m.ts >= r.ts].head(480), r.risk_pct / 100 * r.entry
            before = m[m.ts < r.ts].tail(1).close.iloc[0]
            since = m[(m.ts >= r.touch - H) & (m.ts < r.ts)]
            low = since.low.min() if sign > 0 else since.high.max()
            result, stop, target = None, r.entry - sign * risk, r.entry + 2 * sign * risk
            for b in p.itertuples():
                if (b.low <= stop) if sign > 0 else (b.high >= stop):
                    result = -1
                elif (b.high >= target) if sign > 0 else (b.low <= target):
                    result = 2
                if result is not None:
                    break
            else:
                result = sign * (p.close.iloc[-1] - r.entry) / risk
            held = (b.ts - r.ts) / Q + 1
            mine = result - r.cost - 1e-4 * r.entry / risk / 32 * held
            bad += abs(mine - r.tp2) > 1e-3 or before != r.entry or sign * (r.entry - low) > risk
            checked += 1
    print(f"recounted {checked} trades from the raw bars: {bad} differ")
    t = pd.read_pickle(M.TRADES)
    t = t[t.method == "trend"]
    later = {k: np.sort(g.ts.to_numpy()) for k, g in t.groupby(["sym", "side"])}
    none = np.array([])
    d["confirmed"] = [np.searchsorted(e, ts + 12 * H, side="right") > np.searchsorted(e, ts) for e, ts in ((later.get((a, b), none), c) for a, b, c in zip(d.sym, d.side, d.ts))]
    for name, g in {"live H1 signal within 12h": d[d.confirmed], "none within 12h": d[~d.confirmed], "2+ zones": d[d.zone.str.contains("+", regex=False)],
                    "stop under 1 ATR": d[d.risk_atr < 1], "stop from 2 ATR": d[d.risk_atr >= 2]}.items():
        mu, e = _stat(g, MAIN)
        print(f"{name:26s} n={len(g):6d} ({len(g) / len(d):.0%}) {mu:+.3f}±{np.sqrt((e ** 2).sum()):.3f} before costs {_stat(g.assign(g=g[MAIN] + g.cost), 'g')[0]:+.3f} | "
              + " ".join(f"{p} {_stat(g[g.per == p], MAIN)[0]:+.2f}" for p in ("old", "dev", "val", "rec")))


if __name__ == "__main__":
    if sys.argv[1] == "events":
        events(set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None)
    else:
        {"report": report, "why": why}[sys.argv[1]]()
