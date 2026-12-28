"""Replay of docs/strategies-review.md for both methods: the rules before it, each
change alone, everything, and High-Q only. Mechanical, no LLM.

Facts come from the live toolkit code itself (toolkit.market / toolkit.sweep /
toolkit.liquidity on frames cut at the decision bar), and trades are scored by
service.management.walk_r, the tracker's own core. So a replay number is what
the live snapshot + management would have produced, minus the agent's judgment.

Data: data/research/hist/raw (15m, 64 coins, 2024-06 .. 2026-07) and
data/research/hist/orderflow (taker volume, funding, open interest for the days
with a setup: run `events` first, then `fetch_orderflow oi`, then `run`).
Splits as the liquidity-sweep replay: dev < 2025-07-01 <= validation.
The holdout (data/research/recent) was spent on 2026-12-19 and is not read.

  uv run python -m scripts.research.review_replay events sweep|trend   # cache candidate events
  uv run python -m scripts.research.review_replay days                 # coin-days needing OI -> csv
  uv run python -m scripts.research.review_replay report sweep|trend   # tables
"""

from __future__ import annotations

import os
import pickle
import sys
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

from service.management import mark, resolve, to_r, trail_levels, walk_r
from shared.config import ManagementConfig, load_config
from toolkit import liquidity as L

RAW = Path("data/research/hist/raw")
OF = Path("data/research/hist/orderflow")
OUT = Path(os.environ.get("REVIEW_REPLAY_OUT", "data/research/hist/review"))  # A/B runs write elsewhere
SPLIT = int(pd.Timestamp("2025-07-01", tz="UTC").timestamp() * 1000)
FEE = 0.001  # round trip, of notional
DAY = 86_400_000

CFG = load_config()
# The rules before docs/strategies-review.md: code defaults of each section.
OLD = CFG.model_copy(update={
    "setup_geometry": type(CFG.setup_geometry)(**{k: getattr(CFG.setup_geometry, k) for k in (
        "leg_lookback_bars", "sl_buffer_atr", "htf_level_swing_lookback", "min_pullback_bars", "small_body_atr",
        "long_wick_ratio", "order_block_break_bars", "order_block_max_age_htf", "order_block_max_age_ltf")}),
    "liquidity": type(CFG.liquidity)(**{k: getattr(CFG.liquidity, k) for k in (
        "pool_swing", "pool_max_age_htf", "equal_tol_atr", "max_depth_atr", "choch_fractal", "choch_window_bars",
        "sl_buffer_atr")}),
})
LEGACY = ManagementConfig()


# ---------------------------------------------------------------- data

def _agg(m: pd.DataFrame, ms: int) -> pd.DataFrame:
    g = m.assign(b=m.ts // ms * ms).groupby("b")
    n = g.size()
    d = pd.DataFrame(dict(open=g.open.first(), high=g.high.max(), low=g.low.min(), close=g.close.last(),
                          volume=g.volume.sum()))
    return d[n == ms // L.M15_MS].rename_axis("ts").reset_index()


def _with_timestamp(df: pd.DataFrame) -> pd.DataFrame:
    return df.assign(timestamp=pd.to_datetime(df.ts, unit="ms", utc=True))


def load_coin(coin: str) -> dict | None:
    m = pd.read_pickle(RAW / f"{coin}.pkl").sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
    if len(m) < 9000:
        return None
    out = {"coin": coin, "m15": m, "h1": _agg(m, L.H1_MS), "h4": _agg(m, L.H4_MS)}
    taker = OF / f"{coin}_taker.pkl"
    if taker.exists():
        t = pd.read_pickle(taker)
        hour = t.assign(h=t.ts // L.H1_MS * L.H1_MS).groupby("h")[["volume", "taker_buy"]].sum()
        out["taker_h1"] = (hour.taker_buy / hour.volume).where(hour.volume > 0).dropna().to_dict()
    fund = OF / f"{coin}_funding.pkl"
    if fund.exists():
        f = pd.read_pickle(fund).sort_values("ts")
        out["funding"] = (f.ts.to_numpy(np.int64), f.rate.to_numpy(float))
    oi = OF / f"{coin}_oi.pkl"
    if oi.exists():
        o = pd.read_pickle(oi)
        ts = o.ts.astype("int64")
        ts = ts.where(ts > 10**11, ts * 1000)  # files from before 2026-12-19 hold seconds
        o = o.assign(ts=ts, oi=o.oi.astype(float)).sort_values("ts").drop_duplicates("ts")
        out["oi"] = (o.ts.to_numpy(np.int64), o.oi.to_numpy(float))
    return out


def _funding_at(d: dict, ts: int) -> float | None:
    if "funding" not in d:
        return None
    t, r = d["funding"]
    i = int(np.searchsorted(t, ts, side="right")) - 1
    return float(r[i]) if i >= 0 and ts - t[i] <= 9 * 3_600_000 else None


def _oi_pct(d: dict, start: int, end: int) -> float | None:
    if "oi" not in d:
        return None
    return L.oi_change_pct(*d["oi"], start, end)


# ---------------------------------------------------------------- scoring

def score(direction: str, entry: float, stop: float, tps: list[float], mgmt: ManagementConfig, m15: dict, s: int,
          hold: int, invalidation: float | None = None, trail_src: dict | None = None) -> dict | None:
    """One trade from M15 bar s (its open = entry time) for `hold` bars, by the
    tracker's core. Returns net R (after FEE), gross R, exit bar, how it ended."""
    risk = abs(entry - stop)
    if risk <= 0 or s >= len(m15["h"]):
        return None
    plan = resolve(direction, entry, stop, tps, mgmt, invalidation_level=invalidation)
    pr = to_r(plan, direction, entry, stop)
    e = min(s + hold, len(m15["h"]))
    hi, lo, cl = m15["h"][s:e], m15["l"][s:e], m15["c"][s:e]
    sign = 1 if direction == "LONG" else -1
    fav = (hi - entry) / risk if sign > 0 else (entry - lo) / risk
    adv = (lo - entry) / risk if sign > 0 else (entry - hi) / risk
    close = sign * (cl - entry) / risk
    trail = None
    if plan.trail and trail_src is not None:
        # only the H1 bars around the trade: swings confirmed before entry up to the end
        a = max(0, int(np.searchsorted(trail_src["close_ts"], m15["ts"][s])) - 60)
        b = int(np.searchsorted(trail_src["close_ts"], m15["ts"][e - 1] + L.M15_MS, side="right")) + 1
        trail = trail_levels(direction, trail_src["h"][a:b], trail_src["l"][a:b], trail_src["close_ts"][a:b],
                             m15["ts"][s:e] + L.M15_MS, mgmt.trail_fractal, entry, risk)
    res = walk_r(pr, fav, adv, close, trail=trail)
    gross = res.r if res.event is not None else mark(res, float(close[-1]))
    fee = FEE * entry / risk
    return {"r": gross - fee, "gross": gross, "fee": fee, "out": int(m15["ts"][s + (res.at if res.at is not None else e - s - 1)]),
            "how": res.event or "EXPIRED", "mfe": res.mfe, "mae": res.mae}


def _m15_arrays(m: pd.DataFrame) -> dict:
    return {"ts": m.ts.to_numpy(np.int64), "h": m.high.to_numpy(float), "l": m.low.to_numpy(float),
            "c": m.close.to_numpy(float)}


# ---------------------------------------------------------------- liquidity-sweep

def sweep_events(coin: str) -> list[dict]:
    from toolkit import sweep as S

    d = load_coin(coin)
    if d is None:
        return []
    m15, h1, h4 = d["m15"], d["h1"], d["h4"]
    arr = _m15_arrays(m15)
    ts15, ts1, ts4 = arr["ts"], h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    taker = d.get("taker_h1", {})
    lq = CFG.liquidity
    hold = CFG.resolve_method("liquidity-sweep").expire_after_bars
    mg_new = CFG.resolve_method("liquidity-sweep").management
    rows = []
    for side in ("SHORT", "LONG"):
        _, H4h, H4l, H4c = L.oriented(h4, side)
        a4 = L._atr(H4h, H4l, H4c)
        pools = S.all_pools(h4, h1, side, CFG)
        for sw in L.find_sweeps(h1, pools, side, max_age_h4=lq.pool_max_age_htf):
            j = sw.h1
            if j < 300 or sw.depth_atr > lq.max_depth_atr:
                continue
            end_ts = int(ts1[j] + L.H1_MS)
            k4 = int(np.searchsorted(ts4, end_ts - L.H4_MS, side="right")) - 1
            atr_pct4 = a4[k4] / abs(H4c[k4]) * 100
            if not CFG.screener.min_atr_pct <= atr_pct4 <= CFG.screener.max_atr_pct:
                continue
            ch = L.find_choch(m15, end_ts, sw.pool.level, sw.extreme, side, fractal=lq.choch_fractal,
                              window=lq.choch_window_bars)
            if ch is None:
                continue
            s = ch.m15 + 1
            if s + 4 >= len(ts15):
                continue
            setup = {"direction": side, "sweep": sw, "choch": ch, "sweep_end_ts": end_ts, "pools": pools}
            cut = m15.iloc[:s]
            now = int(ts15[s])  # decision time: close of the CHoCH bar
            quality = L.sweep_quality(h1, sw, side, taker.get(int(ts1[j])), lq)
            g_new = S.sweep_geometry(setup, h4, h1, cut, CFG, quality)
            g_old = S.sweep_geometry(setup, h4, h1, cut, OLD, L.sweep_quality(h1, sw, side, None, OLD.liquidity))
            funding = _funding_at(d, now)
            oi_after = _oi_pct(d, end_ts, min(end_ts + lq.oi_after_bars * L.H1_MS, now))
            rv = S.review_facts(setup, h4, h1, cut, CFG, g_new, taker, oi_after, funding)
            oi4 = _oi_pct(d, now - 4 * L.H1_MS, now)
            from toolkit.filters import crowding, session, volatility
            h1_cut = h1[h1.ts + L.H1_MS <= now]
            _, hh, hl, hc = L.oriented(h1_cut, side)
            vol = volatility(float(L._atr(hh, hl, hc)[-1]), float(h1_cut.close.iloc[-1]), CFG.filters.atr_pct_h1)
            row = dict(sym=coin, side=side, ts=now, pool=sw.pool.kind, pool_key=f"{sw.pool.kind}{sw.pool.bar}",
                       number=sw.number, choch_bars=ch.bars, confidence=rv["confidence"]["score"],
                       pool_score=rv["pool_score"]["score"], rel_volume=rv["sweep_quality"]["rel_volume"],
                       wick=rv["sweep_quality"]["wick_beyond_pool_atr"], absorbed=rv["sweep_quality"]["absorbed"],
                       close_pos=rv["sweep_quality"]["close_position"], entry_pool=rv["entry_to_pool_atr"],
                       oi_after=oi_after, oi4=oi4, funding=funding, high_q=rv["high_q"]["passed"],
                       session=session(now, CFG.filters.session_prime_utc7, CFG.filters.session_thin_utc7)["label"],
                       hour_utc7=session(now, CFG.filters.session_prime_utc7, CFG.filters.session_thin_utc7)["hour_utc7"],
                       vol_ok=vol["ok"], atr_pct_h1=vol["atr_pct_h1"],
                       crowded=crowding(side, funding, oi4, CFG.filters)["crowded"],
                       **{f"c_{k}": v for k, v in rv["checks"].items()},
                       **{f"hq_{k}": v for k, v in rv["high_q"].items() if k != "passed"})
            inval = rv["invalidation_level"]
            for gname, g in (("old", g_old), ("new", g_new)):
                if not g["valid_geometry"] or not g["take_profits"]:
                    continue
                row[f"{gname}_sl_atr"] = g["sl_distance_atr"]
                row[f"{gname}_rr1"] = g.get("rr1") or (abs(g["take_profits"][0] - g["entry_reference"])
                                                       / abs(g["stop_loss"] - g["entry_reference"]))
                for mname, mg, inv in (("legacy", LEGACY, None), ("review", mg_new, inval),
                                       ("review_noinv", mg_new, None)):
                    res = score(side, g["entry_reference"], g["stop_loss"], g["take_profits"], mg, arr, s, hold, inv)
                    if res:
                        row.update({f"{gname}_{mname}_{k}": v for k, v in res.items()})
            # Conservative entry (review, test only): after the CHoCH bar, the next M15
            # bar must not break its far end; then a limit at 50% of its body, filled
            # within 4 bars. New geometry, review management, same stop and targets.
            g = g_new
            if g["valid_geometry"] and g["take_profits"]:
                o_, h_, l_, c_ = (m15[x].to_numpy(float) for x in ("open", "high", "low", "close"))
                k = ch.m15
                mid = (o_[k] + c_[k]) / 2
                broke = h_[k + 1] > h_[k] if side == "SHORT" else l_[k + 1] < l_[k]
                fill = None
                if not broke:
                    for q in range(k + 2, min(k + 6, len(ts15))):
                        if (side == "SHORT" and h_[q] >= mid) or (side == "LONG" and l_[q] <= mid):
                            fill = q
                            break
                if fill is not None:
                    tps = g["take_profits"]
                    ok = (side == "SHORT" and g["stop_loss"] > mid > tps[0]) or (side == "LONG" and g["stop_loss"] < mid < tps[0])
                    res = score(side, mid, g["stop_loss"], tps, mg_new, arr, fill, hold, inval) if ok else None
                    if res:
                        row.update({f"cons_{k2}": v for k2, v in res.items()})
            rows.append(row)
    return rows


# ---------------------------------------------------------------- trend-pullback

def trend_events(coin: str) -> list[dict]:
    from toolkit.filters import crowding, session, volatility
    from toolkit.indicators import atr, ema
    from toolkit.market import _snapshot_geometry, _summarize_timeframe, review_facts

    d = load_coin(coin)
    if d is None:
        return []
    m15, h1, h4 = d["m15"], _with_timestamp(d["h1"]), _with_timestamp(d["h4"])
    arr = _m15_arrays(m15)
    method = CFG.resolve_method("trend-pullback")
    preset = method.preset
    hold = method.expire_after_bars * 4
    sc = CFG.screener
    ts1, ts4 = h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    c1, c4 = h1.close.to_numpy(float), h4.close.to_numpy(float)
    f1, s1, a1 = (x.to_numpy() for x in (ema(h1.close, sc.ema_fast), ema(h1.close, sc.ema_slow), atr(h1, CFG.risk.atr_period)))
    f4, s4 = ema(h4.close, sc.ema_fast).to_numpy(), ema(h4.close, sc.ema_slow).to_numpy()
    trail_src = {"h": h1.high.to_numpy(float), "l": h1.low.to_numpy(float), "close_ts": ts1 + L.H1_MS}
    rows = []
    for t in range(preset.ltf_bars, len(h1) - 2):
        end = int(ts1[t] + L.H1_MS)
        k = int(np.searchsorted(ts4, end - L.H4_MS, side="right")) - 1
        if k < preset.htf_bars:
            continue
        # the live screener (toolkit/screener.py), vectorised inputs
        if c4[k] > f4[k] > s4[k]:
            side = "LONG"
        elif c4[k] < f4[k] < s4[k]:
            side = "SHORT"
        else:
            continue
        pct = a1[t] / c1[t] * 100
        if not sc.min_atr_pct <= pct <= sc.max_atr_pct:
            continue
        # since 2026-12-20: LTF close beyond EMA50 only, distance measured to EMA50
        aligned = c1[t] > s1[t] if side == "LONG" else c1[t] < s1[t]
        if sc.require_ltf_alignment and not aligned or abs(c1[t] - s1[t]) / a1[t] > sc.max_distance_to_ema_atr:
            continue
        htf_df = h4.iloc[k - preset.htf_bars + 1:k + 1]
        ltf_df = h1.iloc[t - preset.ltf_bars + 1:t + 1]
        rows += _trend_at(coin, d, side, end, htf_df, ltf_df, arr, hold, method, trail_src,
                          _summarize_timeframe, _snapshot_geometry, review_facts, preset, crowding, session, volatility)
    return rows


def _trend_at(coin, d, side, end, htf_df, ltf_df, arr, hold, method, trail_src, summarize, snap, review_facts,
              preset, crowding, session, volatility):
    out = {}
    for name, cfg in (("old", OLD), ("new", CFG)):
        ltf = summarize(ltf_df, cfg)
        htf = summarize(htf_df, cfg, level_reference=ltf["last_close"],
                        level_lookback=cfg.setup_geometry.htf_level_swing_lookback)
        out[name] = (htf, ltf, snap(htf, ltf, htf_df, ltf_df, cfg, preset))
    g_old, g_new = out["old"][2], out["new"][2]
    if g_old is None or g_old["direction"] != side:
        return []
    from toolkit.market import pullback_reaction, reaction_quality

    leg = g_old["pullback_leg"]
    ltf_atr = out["old"][1]["atr"]
    # the entry rules of 2026-12-15..19 (pullback age, OB touch, LTF reaction); the
    # reaction facts left the snapshot on 2026-12-20, so they are computed here.
    reacted = leg is not None and pullback_reaction(
        ltf_df, side, ltf_atr, leg["bars_since_trend_extreme"], OLD.setup_geometry.small_body_atr,
        OLD.setup_geometry.long_wick_ratio) is not None
    base = leg is not None and leg["bars_since_trend_extreme"] >= OLD.setup_geometry.min_pullback_bars and reacted
    touched_old = g_old.get("order_block_touch") is not None
    touched_new = g_new.get("order_block_touch") is not None
    # the new rules also take prior-swing and EMA50 zones: keep any candidate
    # with a reacted zone, not only OB touches
    zoned_new = bool((g_new.get("setup_zone") or {}).get("zone_type"))
    if not (base and (touched_old or touched_new)) and not zoned_new:
        return []
    funding = _funding_at(d, end)
    oi4 = _oi_pct(d, end - 4 * L.H1_MS, end)
    oi = None if oi4 is None else {"1h": _oi_pct(d, end - L.H1_MS, end), "4h": oi4}
    htf_n, ltf_n, _ = out["new"]
    # The M15 candles closed by `end`, for the PoC (a High-Q condition): as many as trend_poc.py reads.
    cut = int(np.searchsorted(arr["ts"], end))
    rv = review_facts(htf_n, ltf_n, htf_df, ltf_df, g_new, CFG, preset, funding, oi,
                      m15=_with_timestamp(d["m15"].iloc[max(0, cut - 320):cut]))
    rq = reaction_quality(ltf_df, side, ltf_n["atr"], ltf_n["ema_fast"], leg["bars_since_trend_extreme"],
                          CFG.setup_geometry)
    zone = g_new.get("setup_zone") or {}
    s = int(np.searchsorted(arr["ts"], end))
    if s >= len(arr["ts"]) or arr["ts"][s] != end:
        return []
    ses = rv["filters"]["session"]
    row = dict(sym=coin, side=side, ts=end, touched_old=touched_old, touched_new=touched_new,
               ob_kind=(g_new.get("order_block_touch") or {}).get("kind"),
               ob_tf=(g_new.get("order_block_touch") or {}).get("timeframe"),
               ob_score=rv["ob_score"]["score"] if rv["ob_score"] else None,
               reaction=rq["count"], c_reaction=rq["count"] >= CFG.setup_geometry.min_reaction_count,
               zone_type=zone.get("zone_type"), confluence=zone.get("confluence"),
               depth=(zone.get("pullback_fib") or {}).get("pullback_depth"),
               confirm_pattern=rv["confirmation"]["pattern"], confirm_volume=rv["confirmation"]["volume_ratio"],
               high_q=rv["high_q"]["passed"], session=ses["label"], hour_utc7=ses["hour_utc7"],
               atr_pct_h1=rv["filters"]["volatility"]["atr_pct_h1"], funding=funding, oi4=oi4,
               **{f"c_{k}": v for k, v in rv["checks"].items()},
               **{f"hq_{k}": v for k, v in rv["high_q"].items() if k != "passed"})
    for gname, g in (("old", g_old), ("new", g_new)):
        plan = g.get("tp_plan")
        if g["stop_loss"] is None or not plan:
            continue
        e = g["entry_reference"]
        row[f"{gname}_sl_atr"] = g["sl_distance_atr"]
        row[f"{gname}_rr1"] = plan.get("rr1", (abs(plan["take_profits"][0] - e) / abs(g["stop_loss"] - e)))
        row[f"{gname}_ntp"] = len(plan["take_profits"])
        for mname, mg in (("legacy", LEGACY), ("review", method.management)):
            res = score(side, e, g["stop_loss"], plan["take_profits"], mg, arr, s, hold, trail_src=trail_src)
            if res:
                row.update({f"{gname}_{mname}_{k}": v for k, v in res.items()})
        if gname == "new":
            notrail = method.management.model_copy(update={"trail": "none"})
            res = score(side, e, g["stop_loss"], plan["take_profits"], notrail, arr, s, hold)
            if res:
                row.update({f"new_notrail_{k}": v for k, v in res.items()})
    return [row]


# ---------------------------------------------------------------- report

def dedupe(d: pd.DataFrame, col: str, hours: float = 0, per_pool: bool = False) -> pd.DataFrame:
    """One open trade per (coin, side), as the service's dedupe + tracker: a
    setup while the previous one is open (or within `hours`) is dropped."""
    d = d.dropna(subset=[f"{col}_r"]).sort_values("ts")
    keep, busy, pools = [], {}, set()
    for idx, sym, side, ts, out, pk in zip(d.index, d.sym, d.side, d.ts, d[f"{col}_out"],
                                           d.pool_key if per_pool else d.sym):
        key = (sym, side)
        if ts <= busy.get(key, -1) or (per_pool and (sym, side, pk) in pools):
            continue
        busy[key] = max(out, ts + hours * 3_600_000)
        pools.add((sym, side, pk))
        keep.append(idx)
    return d.loc[keep]


def se_by_day(x: pd.Series, ts: pd.Series) -> float:
    day = x.groupby(ts // DAY).agg(["sum", "count"])
    return float(np.sqrt(((day["sum"] - x.mean() * day["count"]) ** 2).sum()) / len(x)) if len(x) else np.nan


def line(name: str, d: pd.DataFrame, col: str) -> dict:
    out = {"name": name}
    for part, g in (("dev", d[d.ts < SPLIT]), ("val", d[d.ts >= SPLIT])):
        r = g[f"{col}_r"]
        weeks = 50.0 if part == "dev" else 52.0
        out[part] = dict(n=len(g), per_wk=len(g) / weeks, win=float((g[f"{col}_gross"] > 0).mean()) if len(g) else np.nan,
                         r=float(r.mean()) if len(g) else np.nan, se=se_by_day(r, g.ts) if len(g) else np.nan)
    f = lambda p: (f"n={p['n']:5d} {p['per_wk']:4.1f}/wk win {p['win']:4.0%} {p['r']:+.3f}±{p['se']:.3f}"
                   if p["n"] else "n=    0")
    print(f"{name:44s} DEV {f(out['dev'])} | VAL {f(out['val'])}", flush=True)
    return out


def report_sweep(ev: pd.DataFrame) -> list[dict]:
    ev = ev.assign(c_choch_bars=ev.choch_bars >= 5)  # a live check until 2026-12-22
    ok = lambda *cs: np.logical_and.reduce([ev[c].fillna(False).astype(bool) for c in cs])
    sl_old = ev.old_sl_atr.between(0.5, 3.0).to_numpy()  # the SKILL's range before the review
    swing = (ev.pool == "swing").to_numpy() & sl_old
    checks = ["c_pool_score", "c_wick", "c_sweep_volume", "c_choch_bars", "c_entry_near_pool", "c_room"]
    rows = []

    def go(name, mask, col, **kw):
        rows.append(line(name, dedupe(ev[mask], col, per_pool=True, **kw), col))

    print("\nliquidity-sweep — entry at the CHoCH close, 24h, fee 0.1%; ±: SE clustered by day")
    print(f"new SL distance (ATR H1): {ev.new_sl_atr.describe(percentiles=[.1, .5, .9]).round(2).to_dict()}")
    go("OLD rules (swing pools, old SL/TP, old mgmt)", swing, "old_legacy")
    go("  + PDH/PWH pools", np.ones(len(ev), bool), "old_legacy")
    go("  + new SL/TP only", swing, "new_legacy")
    go("  + new management only", swing, "old_review")
    go("  + new SL/TP + management", swing, "new_review")
    go("  + new SL/TP + management, no early exit", swing, "new_review_noinv")
    for c in checks + ["c_confidence"]:
        go(f"  + check {c[2:]}", swing & ok(c), "old_legacy")
    go("  + all mandatory checks", swing & ok(*checks), "old_legacy")
    go("ALL of the review (checks + conf >= 0.70)", ok(*checks, "c_confidence"), "new_review")
    go("ALL, without the confidence bar", ok(*checks), "new_review")
    go("High-Q only", ev.high_q.fillna(False).astype(bool), "new_review")
    go("New geometry+mgmt, no entry filter", np.ones(len(ev), bool), "new_review")
    go("  same, new SL <= 3.5 ATR", (ev.new_sl_atr <= 3.5).to_numpy(), "new_review")
    go("  same, + CHoCH >= 5 + sweep volume", ok("c_choch_bars", "c_sweep_volume"), "new_review")
    go("  same, + CHoCH >= 5 + volume + conf >= 0.70", ok("c_choch_bars", "c_sweep_volume", "c_confidence"),
       "new_review")
    go("  same, + no-harm checks (all but pool score, entry dist)",
       ok("c_wick", "c_sweep_volume", "c_choch_bars", "c_room", "c_confidence"), "new_review")
    # The rules chosen on 2026-12-19 (docs/research/strategies-review-replay.md):
    # mandatory CHoCH >= 5, sweep volume >= 1.7x, conf >= 0.40, SL 0.5-3.5 ATR.
    chosen = ok("c_choch_bars", "c_sweep_volume") & (ev.confidence >= 0.40).to_numpy() \
        & ev.new_sl_atr.between(0.5, 3.5).to_numpy()
    go("CHOSEN rules (2026-12-19)", chosen, "new_review")
    go("  CHOSEN, High-Q", chosen & ev.high_q.fillna(False).astype(bool).to_numpy(), "new_review")
    go("  CHOSEN, conf >= 0.75", chosen & (ev.confidence >= 0.75).to_numpy(), "new_review")
    go("Conservative entry (50% CHoCH body), all checks", ok(*checks, "c_confidence"), "cons")
    go("Conservative entry, no entry filter", np.ones(len(ev), bool), "cons")
    print("\nBy fact (new geometry + management, no entry filter)")
    base = ev
    for name, mask in [
        ("confidence >= 0.70", base.confidence >= 0.70), ("confidence < 0.70", base.confidence < 0.70),
        ("confidence >= 0.75", base.confidence >= 0.75),
        ("pool score >= 2.5", base.pool_score >= 2.5), ("pool score < 2.5", base.pool_score < 2.5),
        ("CHoCH >= 5 bars", base.choch_bars >= 5), ("CHoCH < 5 bars", base.choch_bars < 5),
        ("sweep volume >= 1.7x", base.rel_volume >= 1.7), ("sweep volume < 1.7x", base.rel_volume < 1.7),
        ("absorbed", base.absorbed == True), ("not absorbed", base.absorbed == False),  # noqa: E712
        ("OI after sweep <= -0.8%", base.oi_after <= -0.8), ("OI after sweep >= +2%", base.oi_after >= 2.0),
        ("OI unknown", base.oi_after.isna()),
        ("session prime", base.session == "prime"), ("session thin", base.session == "thin"),
        ("session normal", base.session == "normal"),
        ("ATR% H1 in 0.8..2.8", base.vol_ok == True), ("ATR% H1 outside", base.vol_ok == False),  # noqa: E712
        ("crowded", base.crowded == True),  # noqa: E712
        ("pool = day", base.pool == "day"), ("pool = week", base.pool == "week"), ("pool = swing", base.pool == "swing"),
    ]:
        go("  " + name, mask.fillna(False).to_numpy(bool), "new_review")
    return rows


def _recompute_crowding(ev: pd.DataFrame) -> pd.DataFrame:
    """OI 4h change and the crowding check from the OI files as they are now
    (events may have been built before their OI was downloaded)."""
    from toolkit.filters import crowding

    oi4 = np.full(len(ev), np.nan)
    for coin, idx in ev.groupby("sym").groups.items():
        p = OF / f"{coin}_oi.pkl"
        if not p.exists():
            continue
        o = pd.read_pickle(p)
        ts = o.ts.astype("int64")
        ts = ts.where(ts > 10**11, ts * 1000)
        o = o.assign(ts=ts, oi=o.oi.astype(float)).sort_values("ts").drop_duplicates("ts")
        t, v = o.ts.to_numpy(np.int64), o.oi.to_numpy(float)
        for i in idx:
            x = L.oi_change_pct(t, v, int(ev.at[i, "ts"]) - 4 * L.H1_MS, int(ev.at[i, "ts"]))
            oi4[ev.index.get_loc(i)] = np.nan if x is None else x
    ev = ev.assign(oi4=oi4)
    crowded = [crowding(sd, None if pd.isna(f) else f, None if np.isnan(o) else o, CFG.filters)["crowded"]
               for sd, f, o in zip(ev.side, ev.funding, ev.oi4)]
    return ev.assign(crowded=crowded, c_not_crowded=[c is not True for c in crowded])


def report_trend(ev: pd.DataFrame) -> list[dict]:
    ev = _recompute_crowding(ev)
    print(f"OI known for {ev.oi4.notna().mean():.0%} of events; crowded {np.mean([c is True for c in ev.crowded]):.1%}")
    ok = lambda *cs: np.logical_and.reduce([ev[c].fillna(False).astype(bool) for c in cs])
    old_touch = ev.touched_old.astype(bool).to_numpy() & ev.old_sl_atr.between(0.5, 2.5).to_numpy()
    checks = ["c_trend_strength", "c_ob_score", "c_reaction", "c_volatility", "c_not_crowded"]
    rows = []

    def go(name, mask, col):
        rows.append(line(name, dedupe(ev[mask], col, hours=CFG.signals.dedupe_hours), col))

    print("\ntrend-pullback — entry at the H1 close, 24h, fee 0.1%; ±: SE clustered by day")
    print(f"new SL distance (ATR H1): {ev.new_sl_atr.describe(percentiles=[.1, .5, .9]).round(2).to_dict()}")
    go("OLD rules (deployed SKILL, old SL/TP, old mgmt)", old_touch, "old_legacy")
    go("  + breaker blocks", ev.touched_new.astype(bool), "old_legacy")
    go("  + new SL/TP only", old_touch, "new_legacy")
    go("  + new management only", old_touch, "old_review")
    go("  + new SL/TP + management", old_touch, "new_review")
    go("  + new SL/TP + management, no trailing", old_touch, "new_notrail")
    any_touch = ev.touched_old.astype(bool).to_numpy()
    go("  same, without the old 0.5-2.5 ATR SL range", any_touch, "new_review")
    go("  same, new SL capped at 3.5 ATR", any_touch & (ev.new_sl_atr <= 3.5).to_numpy(), "new_review")
    for c in checks:
        go(f"  + check {c[2:]}", old_touch & ok(c), "old_legacy")
    go("  + all checks", old_touch & ok(*checks), "old_legacy")
    go("ALL of the review", ev.touched_new.astype(bool) & ok(*checks), "new_review")
    go("ALL of the review, SL <= 3.5 ATR", ev.touched_new.astype(bool) & ok(*checks) & (ev.new_sl_atr <= 3.5).to_numpy(),
       "new_review")
    go("High-Q only", ev.high_q.fillna(False).astype(bool), "new_review")
    # The rules chosen on 2026-12-19: every review check but the OB score, SL <= 3.5 ATR.
    chosen_checks = [c for c in checks if c != "c_ob_score"]
    go("CHOSEN rules (2026-12-19)", ev.touched_new.astype(bool).to_numpy() & ok(*chosen_checks)
       & (ev.new_sl_atr <= 3.5).to_numpy(), "new_review")
    print("\nBy fact (new geometry + management, deployed entry rules)")
    for name, mask in [
        ("OB score >= 3.5", ev.ob_score >= 3.5), ("OB score < 3.5", ev.ob_score < 3.5),
        ("OB score >= 4", ev.ob_score >= 4),
        ("reaction 0", ev.reaction == 0), ("reaction 1", ev.reaction == 1), ("reaction >= 2", ev.reaction >= 2),
        ("trend strong", ev.c_trend_strength == True), ("trend weak", ev.c_trend_strength == False),  # noqa: E712
        ("ATR% H1 in band", ev.c_volatility == True), ("ATR% H1 outside", ev.c_volatility == False),  # noqa: E712
        ("crowded", ev.c_not_crowded == False),  # noqa: E712
        ("block = breaker", ev.ob_kind == "breaker"), ("block H4", ev.ob_tf == "4h"), ("block H1", ev.ob_tf == "1h"),
        ("session prime", ev.session == "prime"), ("session thin", ev.session == "thin"),
        ("session normal", ev.session == "normal"),
    ]:
        go("  " + name, (old_touch | ev.touched_new.astype(bool)) & mask.fillna(False).to_numpy(bool), "new_review")
    return rows


# ---------------------------------------------------------------- CLI

def _coins() -> list[str]:
    return sorted(f.stem for f in RAW.glob("*.pkl"))


def _cached(item):
    """One coin's events, cached on disk so a crashed or stopped run resumes."""
    what, coin = item
    path = OUT / "parts" / f"{what}_{coin}.pkl"
    if path.exists():
        return pd.read_pickle(path)
    df = pd.DataFrame({"sweep": sweep_events, "trend": trend_events}[what](coin))
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(path)
    return df


def events(what: str) -> None:
    parts = []
    with Procs(maxtasksperchild=4) as procs:
        for i, df in enumerate(procs.imap_unordered(_cached, [(what, c) for c in _coins()]), 1):
            parts.append(df)
            print(f"  {i} coins done", flush=True)
    ev = pd.concat([p for p in parts if len(p)], ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    ev.to_pickle(OUT / f"{what}_events.pkl")
    print(f"{what}: {len(ev)} events, {ev.sym.nunique() if len(ev) else 0} coins -> {OUT / f'{what}_events.pkl'}")


def days() -> None:
    """Coin-days around every cached event (the day before too: 4h windows cross midnight)."""
    out = set()
    for what in ("sweep", "trend"):
        p = OUT / f"{what}_events.pkl"
        if not p.exists():
            continue
        ev = pd.read_pickle(p)
        for sym, ts in zip(ev.sym, ev.ts):
            for back in (0, 1):
                out.add((sym, pd.Timestamp((ts // DAY - back) * DAY, unit="ms").strftime("%Y-%m-%d")))
    df = pd.DataFrame(sorted(out), columns=["coin", "day"])
    df.to_csv(OUT / "oi_days.csv", index=False)
    print(f"{len(df)} coin-days -> {OUT / 'oi_days.csv'}")


def report(what: str) -> None:
    ev = pd.read_pickle(OUT / f"{what}_events.pkl")
    rows = (report_sweep if what == "sweep" else report_trend)(ev)
    (OUT / f"{what}_report.pkl").write_bytes(pickle.dumps(rows))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "events":
        events(sys.argv[2])
    elif cmd == "days":
        days()
    elif cmd == "report":
        report(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
