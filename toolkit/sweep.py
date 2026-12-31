"""Live screener and snapshot of the `liquidity-sweep` method.

Facts only (rule 3 of CLAUDE.md). The screener only EXCLUDES: a coin stays a
candidate when one of its H4 pools was swept within the last few hours and
the M15 change of character (CHoCH) just confirmed — the moment the method's
SKILL.md asks the agent to look. The snapshot is the data contract of that
SKILL; `sweep_geometry` is computed here so the agent never does arithmetic.

Same event code as the replay (toolkit/liquidity.py); see
docs/research/liquidity-sweep.md for what the replay found.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from shared.config import AppConfig, ResolvedMethod, load_config
from toolkit import scorecard
from toolkit import liquidity as L
from toolkit.filters import crowding, session, volatility
from toolkit.indicators import ema
from toolkit.market import take_profit_plan

METHOD = "liquidity-sweep"
FRESH_CHOCH_BARS = 2  # the CHoCH bar must be one of the last N closed M15 bars (cron may run late)


def _with_ts(df: pd.DataFrame) -> pd.DataFrame:
    """fetch_ohlcv frames carry a tz-aware `timestamp`; toolkit.liquidity wants
    `ts` in epoch ms."""
    if "ts" in df:
        return df
    return df.assign(ts=df["timestamp"].dt.as_unit("ms").astype("int64"))


def _atr_last(df: pd.DataFrame, direction: str = "SHORT") -> float:
    _, h, l, c = L.oriented(df, direction)
    return float(L._atr(h, l, c)[-1])


@dataclass(frozen=True)
class SweepCandidate:
    symbol: str
    direction: str
    pool_level: float
    sweep_ts: int        # ms, open time of the sweep H1 bar
    choch_ts: int        # ms, open time of the confirming M15 bar
    sweep_number: int
    touches: int


def all_pools(h4, h1, direction: str, cfg: AppConfig) -> list[L.Pool]:
    """H4 swing pools, plus previous day/week levels when liquidity.period_pools."""
    p = cfg.liquidity
    pools = L.find_pools(h4, direction, swing=p.pool_swing, eq_tol_atr=p.equal_tol_atr)
    if p.period_pools:
        pools = pools + L.period_pools(h1, direction)
    return pools


def latest_setups(h4, h1, m15, cfg: AppConfig) -> list[dict]:
    """Recent sweeps (both directions, newest first) with their CHoCH if any.
    A sweep counts while its CHoCH window is still open or its CHoCH happened.
    Repeated sweeps of one pool are separate items, as in the replay: an
    earlier, heavier one may qualify where the last does not.
    Each item: direction, sweep (toolkit.liquidity.Sweep), choch (Choch|None)."""
    p = cfg.liquidity
    h4, h1, m15 = _with_ts(h4), _with_ts(h1), _with_ts(m15)
    last_m15_close = int(m15["ts"].iloc[-1]) + L.M15_MS
    horizon = last_m15_close - (p.choch_window_bars * L.M15_MS + L.H1_MS)
    ts1 = h1["ts"].to_numpy(np.int64)
    out = []
    for direction in ("LONG", "SHORT"):
        pools = all_pools(h4, h1, direction, cfg)
        sweeps = L.find_sweeps(h1, pools, direction, max_age_h4=p.pool_max_age_htf)
        for sw in reversed(sweeps):
            end_ts = int(ts1[sw.h1] + L.H1_MS)
            if end_ts < horizon:
                break
            if sw.depth_atr > p.max_depth_atr:
                continue
            choch = L.find_choch(m15, end_ts, sw.pool.level, sw.extreme, direction,
                                 fractal=p.choch_fractal, window=p.choch_window_bars,
                                 break_atr=p.choch_break_atr, break_wick=p.choch_break_wick)
            out.append({"direction": direction, "sweep": sw, "choch": choch, "sweep_end_ts": end_ts, "pools": pools})
    out.sort(key=lambda x: x["sweep_end_ts"], reverse=True)
    return out


def waiting_sweeps(h4, h1, m15, cfg: AppConfig) -> list[dict]:
    """For /scan: per direction, the newest sweep still waiting for its CHoCH.
    An hour that closed beyond the pool, or the end of the window, ends the wait
    (as in toolkit.liquidity.find_choch)."""
    m15 = _with_ts(m15)
    ts = m15["ts"].to_numpy(np.int64)
    out: dict[str, dict] = {}
    for s in latest_setups(h4, h1, m15, cfg):
        d, pool, end_ts = s["direction"], s["sweep"].pool, s["sweep_end_ts"]
        until = end_ts + cfg.liquidity.choch_window_bars * L.M15_MS
        if s["choch"] is not None or d in out or int(ts[-1]) + L.M15_MS >= until:
            continue
        _, _, _, close = L.oriented(m15, d)
        if ((ts >= end_ts) & ((ts + L.M15_MS) % L.H1_MS == 0) & (close > pool.level)).any():
            continue
        out[d] = {"direction": d, "kind": pool.kind, "pool": float(L.real_price(pool.level, d)), "until_ts": until // 1000}
    return list(out.values())


def closed_back_beyond_pool(m15, setup: dict) -> bool:
    """Has any M15 bar after the CHoCH closed back beyond the swept pool? In the
    replay (docs/research/liquidity-sweep.md, loss anatomy) that is how most
    losers start: the sweep was a breakout after all."""
    ch = setup["choch"]
    if ch is None:
        return False
    _, _, _, c = L.oriented(_with_ts(m15), setup["direction"])
    return bool((c[ch.m15 + 1:] > setup["sweep"].pool.level).any())


def screen_symbol(symbol: str, h4, h1, m15, cfg: AppConfig) -> SweepCandidate | None:
    """Exclude unless a sweep's CHoCH confirmed on one of the last
    FRESH_CHOCH_BARS closed M15 bars, on a coin inside the ATR band."""
    h4 = _with_ts(h4)
    atr_pct = _atr_last(h4) / float(h4["close"].iloc[-1]) * 100
    if not cfg.screener.min_atr_pct <= atr_pct <= cfg.screener.max_atr_pct:
        return None
    m15 = _with_ts(m15)
    fresh_from = len(m15) - FRESH_CHOCH_BARS
    ts15 = m15["ts"].to_numpy(np.int64)
    for s in latest_setups(h4, h1, m15, cfg):
        ch = s["choch"]
        if ch is not None and ch.m15 >= fresh_from:
            sw = s["sweep"]
            return SweepCandidate(
                symbol=symbol, direction=s["direction"], pool_level=L.real_price(sw.pool.level, s["direction"]),
                sweep_ts=s["sweep_end_ts"] - L.H1_MS, choch_ts=int(ts15[ch.m15]),
                sweep_number=sw.number, touches=sw.pool.touches,
            )
    return None


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None, seen: list[dict] | None = None) -> list[SweepCandidate]:
    """CLI glue: universe → per-coin screen. Not unit tested. Fetches M15 only
    for coins with a recent H1 sweep, to keep the 15-minute run light. `seen`:
    gets the coins that wait for their CHoCH, for /scan."""
    from toolkit.binance_client import fetch_ohlcv, fetch_top_symbols, make_exchange

    method = method or cfg.resolve_method(METHOD)
    preset = method.preset
    exchange = make_exchange()
    found = []
    for symbol in fetch_top_symbols(exchange, cfg.universe):
        h4 = fetch_ohlcv(exchange, symbol, preset.htf, preset.htf_bars)
        h1 = fetch_ohlcv(exchange, symbol, preset.mid, preset.mid_bars)
        if not _recent_sweep(h4, h1, cfg):
            continue
        m15 = fetch_ohlcv(exchange, symbol, preset.ltf, preset.ltf_bars)
        if seen is not None and (waiting := waiting_sweeps(h4, h1, m15, cfg)):
            seen.append({"symbol": symbol, "waiting": waiting})
        candidate = screen_symbol(symbol, h4, h1, m15, cfg)
        if candidate is not None:
            found.append(candidate)
    return sorted(found, key=lambda c: (-c.choch_ts, -c.touches))


def _recent_sweep(h4, h1, cfg: AppConfig) -> bool:
    p = cfg.liquidity
    h4, h1 = _with_ts(h4), _with_ts(h1)
    horizon = int(h1["ts"].iloc[-1]) - p.choch_window_bars * L.M15_MS - L.H1_MS
    for direction in ("LONG", "SHORT"):
        sweeps = L.find_sweeps(h1, all_pools(h4, h1, direction, cfg), direction, max_age_h4=p.pool_max_age_htf)
        if sweeps and int(h1["ts"].iloc[sweeps[-1].h1]) >= horizon:
            return True
    return False


# ---------------------------------------------------------------- snapshot

def _bars(df: pd.DataFrame, n: int, taker: dict[int, float] | None = None) -> list[dict]:
    df = _with_ts(df)
    vol = df["volume"].to_numpy(float)
    med = pd.Series(vol).shift(1).rolling(20, min_periods=5).median().to_numpy()
    out = []
    for i in range(max(0, len(df) - n), len(df)):
        r = df.iloc[i]
        rng = r.high - r.low
        out.append({
            "ts": int(r.ts), "open": float(r.open), "high": float(r.high), "low": float(r.low),
            "close": float(r.close), "volume": float(r.volume),
            "rel_volume": round(float(vol[i] / med[i]), 2) if med[i] and med[i] > 0 else None,
            "taker_buy_ratio": (taker or {}).get(int(r.ts)),
            "close_position": round(float((r.close - r.low) / rng), 2) if rng > 0 else None,
        })
    return out


def _structure(h4: pd.DataFrame, swing: int) -> dict:
    """Last H4 swing highs/lows (confirmed), labelled HH/LH and HL/LL, and a
    bias: up when the last high and low both rose, down when both fell."""
    _, h, l, _ = L.oriented(h4, "SHORT")
    ts = h4["ts"].to_numpy(np.int64)
    highs, lows = [], []
    for i in range(swing, len(h) - swing):
        if h[i] == h[i - swing:i + swing + 1].max():
            highs.append((int(ts[i]), float(h[i])))
        if l[i] == l[i - swing:i + swing + 1].min():
            lows.append((int(ts[i]), float(l[i])))

    def label(points, up, down):
        return [{"ts": t, "level": v, "label": None if k == 0 else (up if v > points[k - 1][1] else down)}
                for k, (t, v) in enumerate(points)][-3:]

    hs, ls = label(highs, "HH", "LH"), label(lows, "HL", "LL")
    last_h = hs[-1]["label"] if hs else None
    last_l = ls[-1]["label"] if ls else None
    bias = "up" if (last_h, last_l) == ("HH", "HL") else "down" if (last_h, last_l) == ("LH", "LL") else "range"
    return {"swing_highs": hs, "swing_lows": ls, "bias": bias}


def _pools(h4, h1, cfg: AppConfig, price: float) -> list[dict]:
    p = cfg.liquidity
    out = []
    for direction, side in (("SHORT", "high"), ("LONG", "low")):
        pools = all_pools(h4, h1, direction, cfg)
        for st in L.pool_states(h1, pools, direction, max_age_h4=p.pool_max_age_htf):
            pool = st["pool"]
            out.append({
                "side": side, "kind": pool.kind, "level": L.real_price(pool.level, direction), "ts": pool.formed_ts,
                "touches": pool.touches, "equal": pool.touches > 0, "status": st["status"], "sweeps": st["sweeps"],
            })
    return sorted(out, key=lambda x: abs(x["level"] - price))[:8]


def _sweep_fact(s: dict, h1: pd.DataFrame, h1_bars: dict[int, dict]) -> dict:
    sw, d = s["sweep"], s["direction"]
    bar_ts = int(h1["ts"].iloc[sw.h1])
    bar = h1_bars.get(bar_ts, {})
    return {
        "direction": d, "pool_side": "low" if d == "LONG" else "high",
        "pool_level": L.real_price(sw.pool.level, d), "bar_ts": bar_ts,
        "wick_extreme": L.real_price(sw.extreme, d), "wick_depth_atr": round(sw.depth_atr, 3),
        "closed_back_inside": True, "sweep_index": sw.number, "pool_touches": sw.pool.touches,
        "pool_kind": sw.pool.kind,
        "pool_age_h4": round(sw.pool_age_h4, 1),
        "rel_volume": bar.get("rel_volume"), "taker_buy_ratio": bar.get("taker_buy_ratio"),
    }


def sweep_geometry(s: dict, h4, h1, m15, cfg: AppConfig, quality: dict | None = None,
                   live_price: float | None = None) -> dict:
    """Entry/SL/TP for one setup: entry = `live_price`, or the last closed M15
    close without it (replay); SL = extreme
    of the sweep cluster up to the CHoCH + a buffer (toolkit.liquidity.review_stop:
    the old fixed sl_buffer_atr × ATR H1, or the review's wick-based buffer);
    targets = opposite H4 pools. Take-profits by the configured RR formula
    (same as trend-pullback), or with liquidity.tp1_r the review's fixed TP1
    + pool TP2 (review_targets). Real prices."""
    d, sw, ch = s["direction"], s["sweep"], s["choch"]
    p = cfg.liquidity
    quality = quality or L.sweep_quality(h1, sw, d, None, p)
    a1 = quality["atr_h1"]
    _, _, _, mc = L.oriented(m15, d)
    entry_o = float(mc[-1]) if live_price is None else L.real_price(live_price, d)
    extreme_o = ch.extreme if ch is not None else sw.extreme
    stop_o = L.review_stop(extreme_o, quality, p)
    risk = stop_o - entry_o
    last_close_ts = int(m15["ts"].iloc[-1]) + L.M15_MS
    levels = L.opposite_levels(h4, d, last_close_ts, swing=p.pool_swing, count=4,
                               standing_only=p.standing_levels_only)
    targets = [{"level": L.real_price(x, d), "rr": round((entry_o - x) / risk, 3) if risk > 0 else None}
               for x in levels if x < entry_o]
    room_r = None
    if risk <= 0:
        plan = None
    elif p.tp1_r is None:
        plan = take_profit_plan(targets, cfg.risk.min_rr, cfg.risk.min_rr_tp2, cfg.risk.max_rr)
    else:
        raw = L.review_targets(entry_o, stop_o, levels, p, cfg.risk.min_rr, cfg.risk.max_rr)
        room_r = raw["room_r"]
        plan = {"take_profits": [L.real_price(x, d) for x in raw["take_profits"]], "rr": raw["rr"], "rr1": raw["rr1"]}
    if plan is not None and room_r is None and targets:
        room_r = min(t["rr"] for t in targets)
    entry = L.real_price(entry_o, d)
    return {
        "direction": d,
        "cluster_extreme": L.real_price(extreme_o, d),
        "entry_reference": entry,
        "entry_source": "close" if live_price is None else "orderbook_mid",
        "stop_loss": L.real_price(stop_o, d),
        "sl_distance_atr": round(risk / a1, 3) if a1 > 0 else None,
        "sl_pct": round(risk / abs(entry_o) * 100, 3),
        "valid_geometry": risk > 0,
        "targets": targets,
        "take_profits": plan["take_profits"] if plan else None,
        "rr": plan["rr"] if plan else None,
        "rr1": (plan.get("rr1") if plan else None),
        "room_to_first_pool_r": room_r,
        "sl_buffer_atr_used": round((stop_o - extreme_o) / a1, 3) if a1 > 0 else None,
        "candle_ts": int(m15["ts"].iloc[-1]) // 1000,
        "params": {"sl_buffer_atr": p.sl_buffer_atr, "max_depth_atr": p.max_depth_atr,
                   "choch_window_bars": p.choch_window_bars, "pool_swing": p.pool_swing},
    }


def review_facts(s: dict, h4, h1, m15, cfg: AppConfig, geometry: dict, taker: dict[int, float],
                 oi_after_pct: float | None, funding_rate: float | None) -> dict:
    """docs/strategies-review.md facts for one setup: pool score, sweep
    quality, CHoCH timing, the gap (FVG) left by the move to the CHoCH, weekend, distance entry → pool, the fail-hard rule (an M15
    close back beyond the pool within fail_close_back_bars after the CHoCH),
    the confidence score, the review's mandatory `checks` and the High-Q
    label. `invalidation_level` = the pool: an M15 close back beyond it early
    in the trade ends it (the management plan reads it). Facts only."""
    d, sw, ch = s["direction"], s["sweep"], s["choch"]
    p = cfg.liquidity
    sweep_ts = int(h1["ts"].iloc[sw.h1])
    quality = L.sweep_quality(h1, sw, d, taker.get(sweep_ts), p)
    score = L.pool_score(sw.pool, s.get("pools") or [sw.pool], h4, h1, sweep_ts, d, p)
    _, _, _, mc = L.oriented(m15, d)
    a1 = quality["atr_h1"]
    entry_to_pool = abs(L.real_price(geometry["entry_reference"], d) - sw.pool.level) / a1 if a1 > 0 else None
    closed_back = False
    if ch is not None:
        window = mc[ch.m15 + 1:ch.m15 + 1 + p.fail_close_back_bars]
        closed_back = bool((window > sw.pool.level).any())
    fvg = L.leg_fvg(m15, sweep_ts, ch.m15, d, after=1) if ch is not None else None
    weekend = L.is_weekend(sweep_ts)
    room = geometry.get("room_to_first_pool_r")
    confidence = L.sweep_confidence(d, fvg["size_atr"] if fvg else None, quality, oi_after_pct, funding_rate, p, cfg.filters,
                                    room_r=room)
    rr1 = geometry.get("rr1") or geometry.get("rr")
    # Mandatory: heavy sweep volume, a gap (FVG) left by the CHoCH, the fail-hard rule, a confidence floor and
    # a weekday (last, so a `weekend` shadow failed nothing else). CHoCH timing
    # stopped being one on 2026-12-22: no effect over four periods once volume
    # is required (docs/research/sweep-smc.md). The rest of the
    # review's bars are facts (`flags`) feeding High-Q; pool score and entry
    # distance made results worse (docs/research/strategies-review-replay.md).
    checks = {
        "no_close_back": not closed_back,
        "sweep_volume": quality["rel_volume"] is not None and quality["rel_volume"] >= p.min_sweep_volume,
        "internal_fvg": p.choch_min_fvg_atr is None or (fvg is not None and fvg["size_atr"] >= p.choch_min_fvg_atr),
        "confidence": confidence["score"] >= p.min_confidence,
        "weekday": not (p.weekdays_only and weekend),
    }
    flags = {
        "pool_score": score["score"] >= p.min_pool_score,
        "wick": quality["wick_beyond_pool_atr"] >= p.min_wick_atr,
        "rejection_wick": quality["wick_ratio"] >= p.min_wick_ratio,  # a warning, blocks nothing (STRK #102)
        "entry_near_pool": entry_to_pool is not None and entry_to_pool <= p.max_entry_to_pool_atr,
        "room": room is not None and room >= p.min_room_r,
    }
    hq = {
        "confidence": confidence["score"] >= p.high_q_confidence,
        "sweep_volume": quality["rel_volume"] is not None and quality["rel_volume"] >= p.high_q_volume,
        "rr1": rr1 is not None and rr1 >= p.high_q_min_rr1,
        "wick": flags["wick"],
        "rejection_wick": flags["rejection_wick"],
        "room": flags["room"],
    }
    hq["passed"] = all(hq.values()) and all(checks.values())
    quality = {k: v for k, v in quality.items() if k not in ("wick", "atr_h1")}
    return {
        "pool_score": {k: v for k, v in score.items() if k != "atr_h4"},
        "sweep_quality": quality,
        "sweep": {"pool": L.real_price(sw.pool.level, d), "kind": sw.pool.kind, "number": sw.number,
                  "extreme": geometry["cluster_extreme"]},
        "choch_level": L.real_price(ch.level, d) if ch else None,
        "choch_bars": ch.bars if ch else None,
        "displacement_fvg": fvg,
        "weekend": weekend,
        "h4_against": _h4_against(h4, d),
        "direction": d,
        "pool_kind": sw.pool.kind,  # swing | day | week — stamped as the record's zone_type (scripts/local_run.py)
        "nearest_obstacle": None if room is None or not geometry.get("sl_pct") else {
            "side": "resistance" if d == "LONG" else "support", "r": round(room, 3),
            "pct": round(room * geometry["sl_pct"], 3),
            "level": geometry["targets"][0]["level"] if geometry.get("targets") else None},
        "entry_to_pool_atr": None if entry_to_pool is None else round(entry_to_pool, 3),
        "closed_back_within_fail_bars": closed_back,
        "oi_change_after_sweep_pct": None if oi_after_pct is None else round(oi_after_pct, 3),
        "confidence": confidence,
        "checks": checks,
        "flags": flags,
        "high_q": hq,
        "invalidation_level": L.real_price(sw.pool.level, d),
        "invalidation_bars": p.fail_close_back_bars,
    }


def _h4_against(h4, direction: str) -> bool:
    """H4 closed on the wrong side of its EMA50 for this trade."""
    close = h4["close"].astype(float)
    return bool(close.iloc[-1] > ema(close, 50).iloc[-1]) == (direction == "SHORT")


def d1_level_fact(s: dict, d1, h4, entry: float, cfg: AppConfig) -> dict | None:
    """Where the sweep happened on D1: liquidity.old_d1_level + `pct` (entry to
    the level) and `h4_against` (H4 closed on the wrong side of its EMA50 for
    this trade). A line for the trader and a label on the record, never a
    check (docs/research/sweep-d1-level.md)."""
    p, d = cfg.liquidity, s["direction"]
    extreme = s["choch"].extreme if s["choch"] is not None else s["sweep"].extreme
    fact = L.old_d1_level(None if d1 is None else _with_ts(d1), d, extreme, p.d1_near_atr, p.d1_swing)
    if fact is None:
        return None
    return {**fact, "pct": round(abs(fact["level"] - entry) / entry * 100, 3), "h4_against": _h4_against(h4, d)}


def pick_setup(evaluated: list[tuple[dict, dict, dict]], cfg: AppConfig) -> tuple[dict, dict, dict]:
    """The setup a snapshot describes when several sweeps of one coin confirmed
    together: (setup, geometry, review) items, newest first. The one that gets
    furthest through the mandatory `checks` (in their order), then the SL
    range; the newest among equals. Until 2026-12-22 it was always the newest,
    which hid a qualifying sweep behind a weaker one (TAO, 2026-12-21)."""
    lo, hi = cfg.liquidity.sl_range_atr

    def passed(item) -> int:
        _, geometry, review = item
        if not geometry["valid_geometry"]:
            return -1
        sl = geometry["sl_distance_atr"]
        results = [*review["checks"].values(), sl is not None and lo <= sl <= hi]
        return next((i for i, ok in enumerate(results) if not ok), len(results))

    return max(evaluated, key=passed)


def _oi_5m(exchange, symbol: str) -> tuple[np.ndarray, np.ndarray] | None:
    try:
        rows = exchange.fetch_open_interest_history(symbol, "5m", limit=500)
        return (np.array([int(r["timestamp"]) for r in rows], np.int64),
                np.array([float(r["openInterestAmount"]) for r in rows]))
    except Exception:
        return None


def _taker_ratios(exchange, symbol: str, timeframe: str, limit: int) -> dict[int, float]:
    """Taker-buy share per bar from Binance's raw klines (ccxt's fetch_ohlcv
    drops that column). {} when unavailable — the field is then null."""
    try:
        rows = exchange.fapiPublicGetKlines({"symbol": exchange.market(symbol)["id"], "interval": timeframe,
                                             "limit": limit})
        return {int(r[0]): round(float(r[9]) / float(r[5]), 3) for r in rows if float(r[5]) > 0}
    except Exception:
        return {}


def _oi_change(exchange, symbol: str) -> dict | None:
    try:
        rows = exchange.fetch_open_interest_history(symbol, "1h", limit=5)
        oi = [float(r["openInterestAmount"]) for r in rows]
        return {"1h": round((oi[-1] / oi[-2] - 1) * 100, 3), "4h": round((oi[-1] / oi[0] - 1) * 100, 3)}
    except Exception:
        return None


def _depth(order_book: dict) -> dict:
    bids, asks = order_book["bids"], order_book["asks"]
    mid = (bids[0][0] + asks[0][0]) / 2

    def side(levels, band):
        return round(sum(px * q for px, q, *_ in levels if abs(px - mid) / mid <= band / 100))

    out = {f"{b}pct": {"bid_usd": side(bids, b), "ask_usd": side(asks, b)} for b in (0.5, 1, 2)}
    ask1 = out["1pct"]["ask_usd"]
    out["imbalance_1pct"] = round(out["1pct"]["bid_usd"] / ask1, 3) if ask1 else None
    return out


def computed_setup(snapshot: dict, cfg: AppConfig) -> dict | None:
    """toolkit/strategies.py `setup`. None: no valid geometry, no CHoCH on the
    last FRESH_CHOCH_BARS bars, or no target."""
    g, trigger = snapshot.get("sweep_geometry"), snapshot["trigger_15m"]
    choch, review = trigger.get("choch"), snapshot.get("review")
    if not g or not review or not g["valid_geometry"] or not choch or not choch["confirmed"]:
        return None
    if choch["confirm_bar_ts"] <= trigger["last_closed_ts"] - FRESH_CHOCH_BARS * L.M15_MS:
        return None
    entry = g["entry_reference"]
    nearest = sorted((t["level"] for t in g["targets"]), key=lambda x: abs(x - entry))[:1]
    if not (g["take_profits"] or nearest):
        return None
    lo, hi = cfg.liquidity.sl_range_atr
    sl = g["sl_distance_atr"]
    return {"direction": g["direction"], "entry": entry, "stop_loss": g["stop_loss"],
            "take_profits": g["take_profits"] or nearest, "candle_ts": g["candle_ts"],
            "sl_in_range": sl is not None and lo <= sl <= hi, "confidence": review["confidence"]["score"],
            "invalidation_level": review["invalidation_level"]}


REPLAY_NOTE = (
    "Replay 7/2022..12/2026 (docs/research/sweep-smc.md): luật đảo chiều cơ học quanh hoà vốn, hơi lỗ sau phí "
    "(khoảng -0.04R/lệnh với luật đang chạy). Thua chủ yếu vì 'sai từ đầu' (27-33% mọi lệnh: cú quét thật ra là "
    "breakout). Giúp nhẹ: volume quét >= 1.7x, FVG >= 0.5 ATR trong nhịp tới CHoCH. Cuối tuần (UTC) kém ngày thường "
    "~0.1R. Tốc độ CHoCH, killzone, premium/discount, OB/FVG khung lớn không phân biệt được thắng/thua. Không khuyên "
    "chờ giá hồi về FVG hay pool: lệnh khớp là lệnh xấu, lệnh lỡ mới là lệnh tốt. Nến M15 đóng lại vượt pool sau "
    "CHoCH = setup hỏng."
)


def build_snapshot(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod | None = None,
                   now: datetime | None = None, waiting: list | None = None) -> dict:
    """`waiting`: filled with waiting_sweeps, from the same candles."""
    from toolkit.binance_client import fetch_ohlcv

    method = method or cfg.resolve_method(METHOD)
    pr = method.preset
    h4 = _with_ts(fetch_ohlcv(exchange, symbol, pr.htf, pr.htf_bars, now=now))
    h1 = _with_ts(fetch_ohlcv(exchange, symbol, pr.mid, pr.mid_bars, now=now))
    m15 = _with_ts(fetch_ohlcv(exchange, symbol, pr.ltf, pr.ltf_bars, now=now))
    price = float(m15["close"].iloc[-1])
    if waiting is not None:
        waiting += waiting_sweeps(h4, h1, m15, cfg)
    try:
        book = exchange.fetch_order_book(symbol, limit=500)
        # Live: enter at the price of the moment, so the scan's own delay does not end in
        # price_drift_exceeded. A replay (`now`) has no order book of that time.
        live_price = (float(book["bids"][0][0]) + float(book["asks"][0][0])) / 2 if now is None else None
    except Exception:
        book = live_price = None

    h1_all = _bars(h1, 200, _taker_ratios(exchange, symbol, pr.mid, 200))
    h1_bar_list = h1_all[-24:]
    h1_bars = {b["ts"]: b for b in h1_all}
    setups = latest_setups(h4, h1, m15, cfg)
    ts15 = m15["ts"].to_numpy(np.int64)
    # Setups the screener would keep (a CHoCH on the last FRESH_CHOCH_BARS bars),
    # else the newest with a CHoCH, else the newest sweep.
    fresh_from = len(m15) - FRESH_CHOCH_BARS
    pool = [s for s in setups if s["choch"] is not None and s["choch"].m15 >= fresh_from] \
        or [s for s in setups if s["choch"] is not None][:1] or setups[:1]
    try:
        funding = exchange.fetch_funding_rate(symbol)["fundingRate"]
    except Exception:
        funding = None
    taker_h1 = {b["ts"]: b["taker_buy_ratio"] for b in h1_all if b["taker_buy_ratio"] is not None}
    now_ts = int(m15["ts"].iloc[-1]) + L.M15_MS
    best = geometry = review = None
    if pool:
        oi_5m = _oi_5m(exchange, symbol)
        evaluated = []
        for s in pool:
            quality = L.sweep_quality(h1, s["sweep"], s["direction"], taker_h1.get(int(h1["ts"].iloc[s["sweep"].h1])),
                                      cfg.liquidity)
            geo = sweep_geometry(s, h4, h1, m15, cfg, quality, live_price)
            start = s["sweep_end_ts"]
            oi_after = None if oi_5m is None else L.oi_change_pct(
                *oi_5m, start, min(start + cfg.liquidity.oi_after_bars * L.H1_MS, now_ts))
            evaluated.append((s, geo, review_facts(s, h4, h1, m15, cfg, geo, taker_h1, oi_after, funding)))
        best, geometry, review = pick_setup(evaluated, cfg)
        try:
            d1 = fetch_ohlcv(exchange, symbol, "1d", cfg.d1_zones.bars, now=now)
        except Exception:  # only a fact: the setup stands without it
            d1 = None
        review["d1_level"] = d1_level_fact(best, d1, h4, geometry["entry_reference"], cfg)
    choch = None
    if best is not None:
        ch = best["choch"]
        choch = {
            "direction": best["direction"],
            "level": L.real_price(ch.level, best["direction"]) if ch else None,
            "confirmed": ch is not None,
            "confirm_bar_ts": int(ts15[ch.m15]) if ch else None,
            "bars_since_sweep": ch.bars if ch else int((ts15[-1] + L.M15_MS - best["sweep_end_ts"]) // L.M15_MS),
            "closed_back_beyond_pool": closed_back_beyond_pool(m15, best),
        }
    try:
        depth = _depth(book)
    except Exception:
        depth = None
    if best is not None:
        oi = _oi_change(exchange, symbol)
        review["filters"] = {
            "volatility": volatility(_atr_last(h1), float(h1["close"].iloc[-1]), cfg.filters.atr_pct_h1),
            "session": session(now_ts, cfg.filters.session_prime_utc7, cfg.filters.session_thin_utc7),
            "crowding": crowding(best["direction"], funding, oi.get("4h") if oi else None, cfg.filters),
        }
    return {
        "symbol": symbol,
        "method": method.name,
        "timeframes": {"context": pr.htf, "setup": pr.mid, "trigger": pr.ltf},
        "context_4h": {
            "atr": _atr_last(h4), "last_closed_ts": int(h4["ts"].iloc[-1]),
            "liquidity_pools": _pools(h4, h1, cfg, price),
            "structure": _structure(h4, cfg.liquidity.pool_swing),
        },
        "setup_1h": {
            "atr": _atr_last(h1), "last_closed_ts": int(h1["ts"].iloc[-1]),
            "bars": h1_bar_list,
            "sweeps": [_sweep_fact(s, h1, h1_bars) for s in setups],
        },
        "trigger_15m": {
            "atr": _atr_last(m15), "last_closed_ts": int(m15["ts"].iloc[-1]),
            "bars": _bars(m15, 16, _taker_ratios(exchange, symbol, pr.ltf, 20)),
            "choch": choch,
        },
        "orderbook_depth": depth,
        "funding_rate": funding,
        "open_interest_change": _oi_change(exchange, symbol),
        "sweep_geometry": geometry,
        "review": review,
        "scorecard": scorecard.liquidity_sweep(review),
        "replay_note": REPLAY_NOTE,
    }


if __name__ == "__main__":
    from toolkit.binance_client import make_exchange

    app_cfg = load_config()
    if len(sys.argv) >= 3 and sys.argv[1] == "snapshot":
        print(json.dumps(build_snapshot(make_exchange(), sys.argv[2], app_cfg), indent=2, default=str))
    elif len(sys.argv) >= 2 and sys.argv[1] == "screen":
        print(json.dumps([c.__dict__ for c in run_screener(app_cfg)], indent=2))
    else:
        print("usage: python -m toolkit.sweep screen | snapshot <symbol>", file=sys.stderr)
        sys.exit(1)
