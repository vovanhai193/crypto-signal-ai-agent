"""trend-pullback: does the confirmation candle have to close beyond the H1 EMA50?
(STRK 2026-12-22: morning star at the H4 order block under EMA50, volume one candle
later, the close beyond EMA50 two candles later: no single candle had all three.)

Facts, stop, targets and scoring come from the live code (toolkit.*, review_replay.score).
Not modelled: funding/OI crowding (no data in two periods), the D1 line (off live), the LLM.

Variants, fixed before the first run (all keep: H4 trend, ATR% 0.8-2.8, age >= 3, depth >=
0.382, entry <= 1 ATR from the zone, SL <= 3.5 ATR, 12h dedupe):
  live      pattern + volume + close beyond EMA50 on one candle
  cluster   pattern at a zone within the last 3 candles, volume on any candle since, EMA50 now
  ob4_early live, or pattern + volume at an H4 order block without the EMA50 condition
  no_ema    pattern + volume at any zone, no EMA50 condition
  no_ema_cl no_ema with the 3-candle cluster
  pattern   pattern at any zone only (no volume, no EMA50) = what STRK 20:00 needed
Gate: better than live in dev, val and old, pooled day-clustered |t| >= 2 for the added trades.

  uv run python -m scripts.research.trend_ema50 events [COIN,COIN]
  uv run python -m scripts.research.trend_ema50 check     # facts == live snapshot on a sample
  uv run python -m scripts.research.trend_ema50 report
"""

from __future__ import annotations

import sys
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

import toolkit.order_blocks as OB
from scripts.research import review_replay as R
from scripts.research.sweep_smc import OLD_RAW, RECENT, load
from toolkit import liquidity as L
from toolkit.indicators import atr, ema
from toolkit.market import _swing_levels, _LEVELS_PER_SIDE, pullback_leg, review_tp_plan, setup_geometry, \
    stop_buffer, volume_swing_levels
from toolkit.setup_zones import confirmation_candle, setup_zone_facts

OUT = Path("data/research/hist/review/trend_ema50.pkl")
CFG = R.CFG
P = CFG.setup_geometry
SC = CFG.screener
METHOD = CFG.resolve_method("trend-pullback")
PRE = METHOD.preset
HOLD = METHOD.expire_after_bars * 4
RULES = OB.BlockRules.from_config(P, CFG.risk.atr_period)
H = L.H1_MS
CLUSTER = 3
WAIT = 6  # H1 bars to wait for a close beyond EMA50 in the "wait or enter now" test

# The H4 frame is the same for four H1 bars: remember its blocks.
_memo: dict = {}


def _memoised(fn):
    def inner(df, direction, break_bars, rules=OB.BlockRules()):
        if len(df) != PRE.htf_bars:
            return fn(df, direction, break_bars, rules)
        key = (fn.__name__, df.attrs["coin"], int(df["ts"].iloc[-1]), direction)
        if key not in _memo:
            if len(_memo) > 50:
                _memo.clear()
            _memo[key] = fn(df, direction, break_bars, rules)
        return _memo[key]
    return inner


OB.find_order_blocks = _memoised(OB.find_order_blocks)
OB.find_breaker_blocks = _memoised(OB.find_breaker_blocks)


def zone_at(h4f, h1f, side, leg, slow, atrs):
    block = OB.touched_order_block(
        {PRE.htf: h4f, PRE.ltf: h1f}, h1f, side, leg["bars_since_trend_extreme"], P.order_block_break_bars,
        {PRE.htf: P.order_block_max_age_htf, PRE.ltf: P.order_block_max_age_ltf},
        include_breakers=P.order_block_breakers, rules=RULES, reaction_bars=P.zone_reaction_bars)
    return setup_zone_facts(h1f, side, leg, None, slow, atrs, P, reacted_block=block)


def coin_events(item) -> list[dict]:
    era, coin = item
    d = load(era, coin)
    if d is None:
        return []
    h1, h4 = R._with_timestamp(d["h1"]), R._with_timestamp(d["h4"])
    if len(h1) < PRE.ltf_bars + 50 or len(h4) < 60:
        return []
    arr = R._m15_arrays(d["m15"])
    ts1, ts4 = h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    o1, hi1, lo1, c1 = (h1[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    c4 = h4.close.to_numpy(float)
    slow, atrs = ema(h1.close, SC.ema_slow), atr(h1, CFG.risk.atr_period)
    s1, a1 = slow.to_numpy(), atrs.to_numpy()
    f4, s4 = ema(h4.close, SC.ema_fast).to_numpy(), ema(h4.close, SC.ema_slow).to_numpy()
    a4 = atr(h4, CFG.risk.atr_period).to_numpy()
    trail = {"h": hi1, "l": lo1, "close_ts": ts1 + H}
    pats: dict[int, dict] = {}  # bar -> what the pattern candle saw
    rows = []

    def trade(t, k, side, leg):
        """Entry at the close of bar t with the live stop/targets; None if no valid plan."""
        h1f = h1.iloc[max(0, t - PRE.ltf_bars + 1):t + 1]
        h4f = h4.iloc[max(0, k - PRE.htf_bars + 1):k + 1]
        px, a = c1[t], a1[t]
        levels = _swing_levels(h4f, px, "above" if side == "LONG" else "below", _LEVELS_PER_SIDE,
                               P.htf_level_swing_lookback)
        buf, floor = stop_buffer(px, a, leg, P)
        g = setup_geometry(side, px, a, leg, levels, P.sl_buffer_atr, buffer_price=buf, min_distance=floor)
        if g["stop_loss"] is None or g["sl_distance_atr"] > 3.5:
            return None
        plan = review_tp_plan(side, px, g["stop_loss"], levels,
                              volume_swing_levels(h1f, side, P.tp1_swing_fractal, P.tp1_volume_ratio), P,
                              CFG.risk.min_rr, CFG.risk.max_rr)
        s = int(np.searchsorted(arr["ts"], ts1[t] + H))
        if not plan or s >= len(arr["ts"]) or arr["ts"][s] != ts1[t] + H:
            return None
        res = R.score(side, px, g["stop_loss"], plan["take_profits"], METHOD.management, arr, s, HOLD, trail_src=trail)
        return None if res is None else {**{f"x_{q}": v for q, v in res.items()}, "sl_atr": g["sl_distance_atr"],
                                         "stop": g["stop_loss"], "tp1": plan["take_profits"][0]}

    for t in range(PRE.ltf_bars, len(h1) - 2):
        end = ts1[t] + H
        k = int(np.searchsorted(ts4, end - L.H4_MS, side="right")) - 1
        if k < 200:
            continue
        sign = 1 if c4[k] > f4[k] > s4[k] else -1 if c4[k] < f4[k] < s4[k] else 0
        if not sign or sign * (f4[k] - s4[k]) / a4[k] < P.min_htf_ema_gap_atr:
            continue
        side = "LONG" if sign > 0 else "SHORT"
        h1s = h1.iloc[t - 59:t + 1]  # enough for the leg and the candle facts
        conf = None
        recent = [p for p in range(t - CLUSTER + 1, t) if p in pats and pats[p]["side"] == side]
        conf = confirmation_candle(h1s, side, a1[t], s1[t], P)
        if conf["pattern"] is None and not recent:
            continue
        leg = pullback_leg(h1s, side, P.leg_lookback_bars)
        if leg is None or leg["bars_since_trend_extreme"] < P.min_pullback_bars:
            continue
        # every other gate, now
        gates = (P.min_htf_ema_gap_atr <= sign * (f4[k] - s4[k]) / a4[k]
                 and sign * (c1[t] - f4[k]) / a4[k] <= P.max_htf_close_to_ema_atr
                 and CFG.filters.atr_pct_h1[0] <= a1[t] / c1[t] * 100 <= CFG.filters.atr_pct_h1[1]
                 and abs(c1[t] - s1[t]) / a1[t] <= SC.max_distance_to_ema_atr)
        peak = t - leg["bars_since_trend_extreme"]
        lo, hi = lo1[max(0, peak - P.fib_impulse_bars):peak + 1], hi1[max(0, peak - P.fib_impulse_bars):peak + 1]
        start = lo.min() if sign > 0 else hi.max()
        size = sign * (leg["trend_extreme"] - start)
        ext = lo1[peak + 1:t + 1].min() if sign > 0 else hi1[peak + 1:t + 1].max()
        if size <= 0 or round(sign * (leg["trend_extreme"] - ext) / size, 3) < P.min_pullback_fib:
            continue
        base = dict(era=era, sym=coin, side=side, ts=int(end), bar=t, beyond=conf["close_beyond_ema_slow"],
                    ema_dist=sign * (c1[t] - s1[t]) / a1[t], vol=conf["volume_ratio"], vol_ok=conf["volume_ok"],
                    pattern=conf["pattern"], depth=sign * (leg["trend_extreme"] - ext) / size, gates=bool(gates))
        plan = None
        if conf["pattern"]:
            a, b = max(0, t - PRE.ltf_bars + 1), t + 1
            h1f, h4f = h1.iloc[a:b], h4.iloc[max(0, k - PRE.htf_bars + 1):k + 1]
            h4f.attrs["coin"] = f"{era}{coin}"
            z = zone_at(h4f, h1f, side, leg, slow.iloc[a:b], a1[a:b])
            types = z["zone_type"]
            if types:
                reacted = [q for q in z["zones"] if q["at_reaction"]]
                pats[t] = dict(side=side, vol_ok=conf["volume_ok"], zones=reacted)
                if gates and z["entry_to_zone_atr"] <= P.max_entry_to_zone_atr:
                    plan = trade(t, k, side, leg)
                    if plan:
                        ob4 = any(q["type"] == "order_block" and q["timeframe"] == PRE.htf for q in reacted)
                        row = {**base, **plan, "kind": "candle", "zone": types, "ob4": ob4,
                               "confluence": z["confluence"]}
                        if not base["beyond"]:  # wait for a close beyond EMA50, up to WAIT bars, stop not hit first
                            row["w_r"], row["w_filled"] = 0.0, False
                            for q in range(t + 1, min(t + 1 + WAIT, len(h1) - 2)):
                                if sign * (plan["stop"] - (lo1[q] if sign > 0 else hi1[q])) >= 0:
                                    break
                                if sign * (c1[q] - s1[q]) > 0:
                                    lq = pullback_leg(h1.iloc[q - 59:q + 1], side, P.leg_lookback_bars)
                                    kq = int(np.searchsorted(ts4, ts1[q] + H - L.H4_MS, side="right")) - 1
                                    tq = trade(q, kq, side, lq) if lq else None
                                    if tq:
                                        row["w_r"], row["w_filled"] = tq["x_r"], True
                                        row["w_later"] = q - t
                                        row["w_worse_atr"] = sign * (c1[q] - c1[t]) / a1[t]
                                    break
                        rows.append(row)
        if recent and gates and not (conf["pattern"] and t in pats and conf["volume_ok"]):
            p = recent[-1]
            vols = pats[p]["vol_ok"] or conf["volume_ok"] or any(
                confirmation_candle(h1.iloc[q - 59:q + 1], side, a1[q], s1[q], P)["volume_ok"] for q in range(p + 1, t))
            dist = min(max(0.0, sign * (c1[t] - (q["high"] if sign > 0 else q["low"])),
                           sign * ((q["low"] if sign > 0 else q["high"]) - c1[t])) for q in pats[p]["zones"]) / a1[t]
            if vols and dist <= P.max_entry_to_zone_atr:
                plan = plan or trade(t, k, side, leg)
                if plan:
                    ob4 = any(q["type"] == "order_block" and q["timeframe"] == PRE.htf for q in pats[p]["zones"])
                    rows.append({**base, **plan, "kind": "cluster", "ob4": ob4, "after": t - p,
                                 "zone": "+".join(dict.fromkeys(q["type"] for q in pats[p]["zones"]))})
    return rows


def items(only=None) -> list:
    out = [("hist", c) for c in R._coins()] + [("old", p.stem) for p in sorted(OLD_RAW.glob("*.pkl"))]
    if RECENT.exists():
        out += [("recent", s.split("/")[0]) for s in pd.read_pickle(RECENT)]
    return [i for i in out if not only or i[1] in only]


def events(only=None) -> None:
    parts = []
    with Procs(8) as procs:
        for r in procs.imap_unordered(coin_events, items(only)):
            parts += r
    ev = pd.DataFrame(parts)
    (OUT if not only else OUT.with_name("trend_ema50_test.pkl")).write_bytes(__import__("pickle").dumps(ev))
    print(len(ev), "rows;", ev.groupby(["era", "kind", "beyond"]).size().to_dict())


def check(n: int = 150) -> None:
    """The live snapshot functions on the same bars must say the same."""
    from toolkit.market import _snapshot_geometry, _summarize_timeframe, review_facts

    path = OUT if OUT.exists() else OUT.with_name("trend_ema50_test.pkl")
    ev = pd.read_pickle(path)
    ev = ev[(ev.kind == "candle") & (ev.era == "hist")]
    ev = ev[ev.sym.isin(ev.sym.drop_duplicates().sample(3, random_state=1))].sample(n, random_state=1)
    bad = 0
    for coin, g in ev.groupby("sym"):
        d = R.load_coin(coin)
        h1, h4 = R._with_timestamp(d["h1"]), R._with_timestamp(d["h4"])
        for r in g.itertuples():
            k = int(np.searchsorted(h4.ts.to_numpy(np.int64), r.ts - L.H4_MS, side="right")) - 1
            h4f = h4.iloc[max(0, k - PRE.htf_bars + 1):k + 1]
            h4f.attrs["coin"] = f"check{coin}"
            h1f = h1.iloc[r.bar - PRE.ltf_bars + 1:r.bar + 1]
            ltf = _summarize_timeframe(h1f, CFG)
            htf = _summarize_timeframe(h4f, CFG, level_reference=ltf["last_close"],
                                       level_lookback=P.htf_level_swing_lookback)
            g_ = _snapshot_geometry(htf, ltf, h4f, h1f, CFG, PRE)
            c = review_facts(htf, ltf, h4f, h1f, g_, CFG, PRE, None, None)["checks"]
            live = all(v for q, v in c.items())
            mine = bool(r.beyond and r.vol_ok)
            same = live == mine and g_["direction"] == r.side and g_["setup_zone"]["zone_type"] == r.zone \
                and abs(g_["stop_loss"] / r.stop - 1) < 1e-3 and abs(g_["tp_plan"]["take_profits"][0] / r.tp1 - 1) < 1e-3
            if not same:
                bad += 1
                print(coin, r.ts, "live", live, "mine", mine, c, g_["setup_zone"]["zone_type"], r.zone,
                      g_["stop_loss"], r.stop, g_["tp_plan"]["take_profits"], r.tp1)
    print(f"checked {len(ev)}: {bad} differ")


PERIODS = ["dev", "val", "old", "rec", "all"]


def stat(d: pd.DataFrame, col="x_r") -> str:
    if len(d) < 5:
        return f"{'n<5':>22s}"
    return f"{d[col].mean():+.3f}±{R.se_by_day(d[col], d.ts):.3f} n{len(d):5d}"


def report() -> None:
    ev = pd.read_pickle(OUT)
    ev["per"] = np.where(ev.era == "old", "old", np.where(ev.era == "recent", "rec", np.where(ev.ts < R.SPLIT, "dev", "val")))
    ev["x_ts"] = ev.ts
    cd = ev.kind == "candle"
    by, vo, b = cd & ev.vol_ok, ev.vol_ok, ev.beyond
    live = by & b
    variants = {
        "live": live, "cluster": live | ((ev.kind == "cluster") & b), "ob4_early": live | (by & ev.ob4),
        "no_ema": by, "no_ema_cl": by | (ev.kind == "cluster"), "pattern": cd,
    }
    weeks = {"dev": 50, "val": 52, "old": 100, "rec": None}

    def split(d):
        return " | ".join(stat(d if p == "all" else d[d.per == p]) for p in PERIODS)

    def ded(m):
        return pd.concat([R.dedupe(g, "x", hours=CFG.signals.dedupe_hours) for _, g in ev[m].groupby("per")])

    print(" " * 26, " | ".join(f"{p:>22s}" for p in PERIODS))
    for n, m in variants.items():
        d = ded(m)
        wk = " ".join(f"{p} {len(d[d.per == p]) / w:.0f}/wk" for p, w in weeks.items() if w)
        print(f"{n:26s} {split(d)}  win {(d.x_gross > 0).mean():.0%}  {wk}")
    print("\nOnly the trades each variant adds to live")
    for n, m in {"cluster, beyond EMA50": (ev.kind == "cluster") & b, "H4 OB, under EMA50": by & ~b & ev.ob4,
                 "any zone, under EMA50": by & ~b, "cluster, under EMA50": (ev.kind == "cluster") & ~b,
                 "pattern, no volume, under": cd & ~vo & ~b, "pattern, no volume, beyond": cd & ~vo & b,
                 "pattern, H4 OB, under": cd & ~b & ev.ob4}.items():
        print(f"{n:26s} {split(ded(m))}")
    print("\nLive rules by zone, and by distance of the close beyond EMA50")
    for z in ("ema50", "order_block", "prior_high"):
        print(f"  {z + ' only':24s} {split(ded(live & (ev.zone == z)))}")
    print(f"  {'2+ zones':24s} {split(ded(live & ev.zone.str.contains('+', regex=False)))}")
    for lo, hi in ((0, .5), (.5, 1), (1, 9)):
        print(f"  {f'{lo}-{hi} ATR':24s} {split(ded(live & ev.ema_dist.between(lo, hi)))}")
    print(f"\nPattern under EMA50: enter now, or wait <= {WAIT} bars for a close beyond it (no fill = 0R)")
    for n, m in {"with volume": by & ~b, "any volume": cd & ~b}.items():
        d = ded(m)
        f = d.w_filled == True  # noqa: E712
        print(f"  {n + ': now':24s} {split(d)}\n  {'  wait, per setup':24s} " + split(d.assign(x_r=d.w_r)))
        print(f"  {'  now, later crossed':24s} {split(d[f])}\n  {'  now, never crossed':24s} {split(d[~f])}")
        print(f"  crossed {f.mean():.0%}, {d.w_later.median():.0f} bars later, {d.w_worse_atr.median():.2f} ATR worse entry")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "events":
        events(set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None)
    elif cmd in ("check", "report"):
        globals()[cmd]()
    else:
        print(__doc__)
        sys.exit(1)
