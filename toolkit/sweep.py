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
from toolkit import liquidity as L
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


def latest_setups(h4, h1, m15, cfg: AppConfig) -> list[dict]:
    """Recent sweeps (both directions, newest first) with their CHoCH if any.
    A sweep counts while its CHoCH window is still open or its CHoCH happened.
    Each item: direction, sweep (toolkit.liquidity.Sweep), choch (Choch|None)."""
    p = cfg.liquidity
    h4, h1, m15 = _with_ts(h4), _with_ts(h1), _with_ts(m15)
    last_m15_close = int(m15["ts"].iloc[-1]) + L.M15_MS
    horizon = last_m15_close - (p.choch_window_bars * L.M15_MS + L.H1_MS)
    ts1 = h1["ts"].to_numpy(np.int64)
    out = []
    for direction in ("LONG", "SHORT"):
        pools = L.find_pools(h4, direction, swing=p.pool_swing, eq_tol_atr=p.equal_tol_atr)
        sweeps = L.find_sweeps(h1, pools, direction, max_age_h4=p.pool_max_age_htf)
        seen_pools: set[int] = set()
        for sw in reversed(sweeps):
            end_ts = int(ts1[sw.h1] + L.H1_MS)
            if end_ts < horizon:
                break
            if sw.pool.bar in seen_pools or sw.depth_atr > p.max_depth_atr:
                continue
            seen_pools.add(sw.pool.bar)
            choch = L.find_choch(m15, end_ts, sw.pool.level, sw.extreme, direction,
                                 fractal=p.choch_fractal, window=p.choch_window_bars)
            out.append({"direction": direction, "sweep": sw, "choch": choch, "sweep_end_ts": end_ts})
    out.sort(key=lambda x: x["sweep_end_ts"], reverse=True)
    return out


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


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None) -> list[SweepCandidate]:
    """CLI glue: universe → per-coin screen. Not unit tested. Fetches M15 only
    for coins with a recent H1 sweep, to keep the 15-minute run light."""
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
        candidate = screen_symbol(symbol, h4, h1, m15, cfg)
        if candidate is not None:
            found.append(candidate)
    return sorted(found, key=lambda c: (-c.choch_ts, -c.touches))


def _recent_sweep(h4, h1, cfg: AppConfig) -> bool:
    p = cfg.liquidity
    h4, h1 = _with_ts(h4), _with_ts(h1)
    horizon = int(h1["ts"].iloc[-1]) - p.choch_window_bars * L.M15_MS - L.H1_MS
    for direction in ("LONG", "SHORT"):
        pools = L.find_pools(h4, direction, swing=p.pool_swing, eq_tol_atr=p.equal_tol_atr)
        sweeps = L.find_sweeps(h1, pools, direction, max_age_h4=p.pool_max_age_htf)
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
        pools = L.find_pools(h4, direction, swing=p.pool_swing, eq_tol_atr=p.equal_tol_atr)
        for st in L.pool_states(h1, pools, direction, max_age_h4=p.pool_max_age_htf):
            pool = st["pool"]
            out.append({
                "side": side, "level": L.real_price(pool.level, direction), "ts": pool.formed_ts,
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
        "pool_age_h4": round(sw.pool_age_h4, 1),
        "rel_volume": bar.get("rel_volume"), "taker_buy_ratio": bar.get("taker_buy_ratio"),
    }


def sweep_geometry(s: dict, h4, h1, m15, cfg: AppConfig) -> dict:
    """Entry/SL/TP for one setup, the replay's base rules: entry = last closed
    M15 close; SL = extreme of the sweep cluster up to the CHoCH ± sl_buffer_atr
    × ATR H1; targets = opposite H4 pools, take-profits by the configured RR
    formula (same as trend-pullback). Real prices."""
    d, sw, ch = s["direction"], s["sweep"], s["choch"]
    p = cfg.liquidity
    _, hh, hl, hc = L.oriented(h1, d)
    a1 = float(L._atr(hh, hl, hc)[sw.h1])
    _, _, _, mc = L.oriented(m15, d)
    entry_o = float(mc[-1])
    extreme_o = ch.extreme if ch is not None else sw.extreme
    stop_o = extreme_o + p.sl_buffer_atr * a1
    risk = stop_o - entry_o
    last_close_ts = int(m15["ts"].iloc[-1]) + L.M15_MS
    levels = L.opposite_levels(h4, d, last_close_ts, swing=p.pool_swing, count=4)
    targets = [{"level": L.real_price(x, d), "rr": round((entry_o - x) / risk, 3) if risk > 0 else None}
               for x in levels if x < entry_o]
    plan = take_profit_plan(targets, cfg.risk.min_rr, cfg.risk.min_rr_tp2, cfg.risk.max_rr) if risk > 0 else None
    entry = L.real_price(entry_o, d)
    return {
        "direction": d,
        "cluster_extreme": L.real_price(extreme_o, d),
        "entry_reference": entry,
        "stop_loss": L.real_price(stop_o, d),
        "sl_distance_atr": round(risk / a1, 3) if a1 > 0 else None,
        "sl_pct": round(risk / abs(entry_o) * 100, 3),
        "valid_geometry": risk > 0,
        "targets": targets,
        "take_profits": plan["take_profits"] if plan else None,
        "rr": plan["rr"] if plan else None,
        "candle_ts": int(m15["ts"].iloc[-1]) // 1000,
        "params": {"sl_buffer_atr": p.sl_buffer_atr, "max_depth_atr": p.max_depth_atr,
                   "choch_window_bars": p.choch_window_bars, "pool_swing": p.pool_swing},
    }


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


REPLAY_NOTE = (
    "Replay 2024-07..2026-06, 62 coin (docs/research/liquidity-sweep.md): luật đảo chiều cơ học hơi lỗ "
    "sau phí (-0.1..-0.2R/lệnh, winrate 33-37%). Thua chủ yếu vì 'sai từ đầu' (27-33% mọi lệnh: cú quét "
    "thật ra là breakout, giá đi tiếp ~4-5 ATR qua SL); bị quét SL rồi mới chạy đúng chỉ 9-16%. CHoCH "
    "trong <= 4 nến M15 sau giờ quét tệ hơn rõ (-0.27R so với -0.08R; holdout 7-12/2026 cùng chiều). "
    "Nến M15 đóng lại vượt pool sau CHoCH = setup hỏng. Order flow chưa kiểm chứng."
)


def build_snapshot(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod | None = None,
                   now: datetime | None = None) -> dict:
    from toolkit.binance_client import fetch_ohlcv

    method = method or cfg.resolve_method(METHOD)
    pr = method.preset
    h4 = _with_ts(fetch_ohlcv(exchange, symbol, pr.htf, pr.htf_bars, now=now))
    h1 = _with_ts(fetch_ohlcv(exchange, symbol, pr.mid, pr.mid_bars, now=now))
    m15 = _with_ts(fetch_ohlcv(exchange, symbol, pr.ltf, pr.ltf_bars, now=now))
    price = float(m15["close"].iloc[-1])

    h1_all = _bars(h1, 200, _taker_ratios(exchange, symbol, pr.mid, 200))
    h1_bar_list = h1_all[-24:]
    h1_bars = {b["ts"]: b for b in h1_all}
    setups = latest_setups(h4, h1, m15, cfg)
    ts15 = m15["ts"].to_numpy(np.int64)
    # Same choice as screen_symbol: a CHoCH on the last FRESH_CHOCH_BARS bars
    # first, so the snapshot describes the setup the screener picked.
    fresh_from = len(m15) - FRESH_CHOCH_BARS
    best = next(
        (s for s in setups if s["choch"] is not None and s["choch"].m15 >= fresh_from),
        next((s for s in setups if s["choch"] is not None), setups[0] if setups else None),
    )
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
        funding = exchange.fetch_funding_rate(symbol)["fundingRate"]
    except Exception:
        funding = None
    try:
        depth = _depth(exchange.fetch_order_book(symbol, limit=500))
    except Exception:
        depth = None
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
        "sweep_geometry": sweep_geometry(best, h4, h1, m15, cfg) if best is not None else None,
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
