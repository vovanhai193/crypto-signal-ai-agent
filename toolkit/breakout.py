"""Facts for the `breakout-volume` method (.claude/skills/breakout-volume/SKILL.md).

An H1 bar that closes beyond the high (LONG) / low (SHORT) of the previous
`breakout.range_bars` bars, and at least `min_break_atr` ATR beyond the
previous `break_ref_bars` bars' high/low (as the replay measured it), on at least
`min_rel_volume` x the mean volume of the previous `volume_mean_bars` bars.
The rule, stop and target come from the H1 replay of 2026-12-19
(docs/research/breakout-volume.md, scripts/research/breakout_replay.py).

Facts only (CLAUDE.md rule 3): `breakout_facts` describes the last closed bar
and reports `checks`; the SKILL decides. `run_screener` only excludes coins
whose last closed H1 bar is not such a breakout (the screener exception).
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from shared.config import AppConfig, ResolvedMethod, load_config
from toolkit import scorecard
from toolkit.htf_zones import d1_zone_facts
from toolkit.indicators import atr, ema

METHOD = "breakout-volume"
H1_MS = 3_600_000

REPLAY_NOTE = (
    "Replay 2 năm, 62 coin, phí 0.1% (docs/research/breakout-volume.md): luật này (phá đỉnh/đáy 55 nến "
    "≥ 1 ATR, volume ≥ 2×, SL 2 ATR, đóng hết ở 2R trong 24h) +0.11R/lệnh ở cả dev lẫn validation, winrate "
    "42–44%, dương ở 7/9 quý, LONG và SHORT như nhau. Chưa có ý nghĩa thống kê chắc chắn (≈ 1.6 sai số). "
    "Không yếu tố nào (volume lớn hơn, xu hướng H4, khoảng cách EMA, nến phá đầu tiên) xếp hạng ổn định "
    "bên trong luật."
)


def _ts_ms(df: pd.DataFrame) -> np.ndarray:
    """Bar open times in epoch ms: `ts` (replay frames) or the tz-aware
    `timestamp` of fetch_ohlcv."""
    if "ts" in df:
        return df["ts"].to_numpy(np.int64)
    return df["timestamp"].dt.as_unit("ms").astype("int64").to_numpy(np.int64)


def _htf_trend(h4: pd.DataFrame | None, direction: str, cfg: AppConfig) -> str | None:
    """EMA fast/slow of the last closed HTF bar against the trade: with / against / mixed."""
    if h4 is None or len(h4) < cfg.screener.ema_slow:
        return None
    c = float(h4["close"].iloc[-1])
    f = float(ema(h4["close"], cfg.screener.ema_fast).iloc[-1])
    s = float(ema(h4["close"], cfg.screener.ema_slow).iloc[-1])
    up = direction == "LONG"
    if (c > f > s) if up else (c < f < s):
        return "with"
    if (f < s) if up else (f > s):
        return "against"
    return "mixed"


def breakout_facts(h1: pd.DataFrame, cfg: AppConfig, h4: pd.DataFrame | None = None) -> dict | None:
    """The last closed H1 bar as a breakout candidate, or None when it closed
    inside the previous range on both sides. `h1`: closed bars only, oldest
    first. Same arithmetic as scripts/research/breakout_replay.py."""
    p = cfg.breakout
    need = max(p.range_bars, p.volume_mean_bars) + cfg.risk.atr_period + 1
    if len(h1) < need:
        return None
    hi, lo, c, v = (h1[k].to_numpy(float) for k in ("high", "low", "close", "volume"))
    t = len(h1) - 1
    range_high = float(hi[t - p.range_bars:t].max())
    range_low = float(lo[t - p.range_bars:t].min())
    if c[t] > range_high:
        direction, level = "LONG", range_high
    elif c[t] < range_low:
        direction, level = "SHORT", range_low
    else:
        return None
    a = float(atr(h1, cfg.risk.atr_period).iloc[-1])
    vmean = float(v[t - p.volume_mean_bars:t].mean())
    sign = 1 if direction == "LONG" else -1
    rng = hi[t] - lo[t]
    ema_fast = float(ema(h1["close"], p.ema_period).iloc[-1])
    ref = float(hi[t - p.break_ref_bars:t].max()) if direction == "LONG" else float(lo[t - p.break_ref_bars:t].min())
    break_atr = sign * (c[t] - ref) / a if a > 0 else 0.0
    rel_volume = v[t] / vmean if vmean > 0 else 0.0
    atr_pct = a / c[t] * 100
    prev_inside = (c[t - 1] <= float(hi[t - 1 - p.range_bars:t - 1].max())) if direction == "LONG" \
        else (c[t - 1] >= float(lo[t - 1 - p.range_bars:t - 1].min()))
    sc = cfg.screener
    return {
        "direction": direction,
        "bar_ts": int(_ts_ms(h1)[t]),
        "close": float(c[t]),
        "range_bars": p.range_bars,
        "range_level": level,
        "beyond_range_atr": float(sign * (c[t] - level) / a) if a > 0 else 0.0,
        "break_ref_level": ref,
        "break_atr": float(break_atr),
        "rel_volume": float(rel_volume),
        "close_position": float((c[t] - lo[t]) / rng if sign > 0 else (hi[t] - c[t]) / rng) if rng > 0 else None,
        "atr": a,
        "atr_pct": float(atr_pct),
        "ema_fast": ema_fast,
        "ema_fast_distance_atr": sign * (c[t] - ema_fast) / a if a > 0 else None,
        "first_close_beyond": bool(prev_inside),
        "htf_trend": _htf_trend(h4, direction, cfg),
        "checks": {
            "range_break": bool(break_atr >= p.min_break_atr),
            "volume": bool(rel_volume >= p.min_rel_volume),
            "volatility": bool(sc.min_atr_pct <= atr_pct <= sc.max_atr_pct),
        },
    }


def breakout_geometry(facts: dict, entry: float, cfg: AppConfig, entry_source: str) -> dict:
    """Stop sl_atr ATR from entry, one target at tp_r R (the replay's plan).
    `entry`: the live price when known, else the breakout close."""
    p = cfg.breakout
    sign = 1 if facts["direction"] == "LONG" else -1
    a = facts["atr"]
    stop = entry - sign * p.sl_atr * a
    tp = entry + sign * p.tp_r * abs(entry - stop)
    return {
        "direction": facts["direction"],
        "entry_reference": entry,
        "entry_source": entry_source,
        "move_since_close_atr": sign * (entry - facts["close"]) / a if a > 0 else None,
        "back_inside_range": bool(entry <= facts["range_level"] if sign > 0 else entry >= facts["range_level"]),
        "stop_loss": stop,
        "sl_distance_atr": p.sl_atr,
        "take_profits": [tp],
        "rr": p.tp_r,
        "candle_ts": facts["bar_ts"] // 1000,
    }


# ---------------------------------------------------------------- screener

@dataclass(frozen=True)
class BreakoutCandidate:
    symbol: str
    direction: str
    rel_volume: float
    break_atr: float


def screen_symbol(symbol: str, h1: pd.DataFrame, cfg: AppConfig) -> BreakoutCandidate | None:
    """Keep only a coin whose last closed H1 bar passes every breakout check."""
    f = breakout_facts(h1, cfg)
    if f is None or not all(f["checks"].values()):
        return None
    return BreakoutCandidate(symbol, f["direction"], f["rel_volume"], f["break_atr"])


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None) -> list[BreakoutCandidate]:
    """CLI glue: universe → last closed H1 bar of each coin. Not unit tested.
    Ranked by relative volume (the replay found no ranking that holds; this
    one only decides which coins fit in max_candidates_per_run)."""
    from toolkit.binance_client import fetch_ohlcv, fetch_top_symbols, make_exchange

    method = method or cfg.resolve_method(METHOD)
    exchange = make_exchange()
    found = []
    for symbol in fetch_top_symbols(exchange, cfg.universe):
        h1 = fetch_ohlcv(exchange, symbol, method.preset.ltf, method.preset.ltf_bars)
        candidate = screen_symbol(symbol, h1, cfg)
        if candidate is not None:
            found.append(candidate)
    return sorted(found, key=lambda c: -c.rel_volume)


# ---------------------------------------------------------------- snapshot

def _bars(h1: pd.DataFrame, n: int) -> list[dict]:
    ts = _ts_ms(h1)
    return [
        {"ts": int(ts[i]), **{k: float(h1[k].iloc[i]) for k in ("open", "high", "low", "close", "volume")}}
        for i in range(max(0, len(h1) - n), len(h1))
    ]


def build_snapshot(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod | None = None,
                   now: datetime | None = None) -> dict:
    """The breakout-volume data contract (toolkit/strategies.py signature)."""
    from toolkit.binance_client import fetch_ohlcv

    method = method or cfg.resolve_method(METHOD)
    pr = method.preset
    h4 = fetch_ohlcv(exchange, symbol, pr.htf, pr.htf_bars, now=now)
    h1 = fetch_ohlcv(exchange, symbol, pr.ltf, pr.ltf_bars, now=now)
    facts = breakout_facts(h1, cfg, h4)
    geometry = None
    if facts is not None:
        entry, source = facts["close"], "breakout_close"
        if now is None:  # live: the price the trader would get now, so the service's drift check holds
            try:
                book = exchange.fetch_order_book(symbol, limit=5)
                entry, source = (float(book["bids"][0][0]) + float(book["asks"][0][0])) / 2, "orderbook_mid"
            except Exception:
                pass
        geometry = breakout_geometry(facts, entry, cfg, source)
        # D1 zone (2026-12-21): the breakout runs into a strong D1 zone against it. Fetched only
        # here (breakout_facts / screen_symbol stay D1-free); missing D1 passes by design.
        try:
            d1 = fetch_ohlcv(exchange, symbol, "1d", cfg.d1_zones.bars, now=now)
        except Exception as e:
            logging.getLogger(__name__).warning("D1 fetch failed for %s: %s", symbol, e)
            d1 = None
        facts["d1_zone"] = d1_zone_facts(d1, facts["direction"], geometry["entry_reference"],
                                         cfg.d1_zones, cfg.risk.atr_period)
        facts["checks"]["clear_of_d1_zone"] = not (method.d1_zone_check and facts["d1_zone"]["blocked"])
    try:
        funding = exchange.fetch_funding_rate(symbol)["fundingRate"]
    except Exception:
        funding = None
    return {
        "symbol": symbol,
        "method": method.name,
        "timeframes": {"htf": pr.htf, "ltf": pr.ltf},
        "last_closed_ts": int(_ts_ms(h1)[-1]),
        "breakout": facts,
        "geometry": geometry,
        "scorecard": scorecard.breakout_volume(facts),
        "confidence": {"score": cfg.breakout.confidence,
                       "note": "cố định: replay không tìm được yếu tố xếp hạng bên trong luật"},
        "recent_bars": _bars(h1, 12),
        "funding_rate": funding,
        "params": cfg.breakout.model_dump(),
        "replay_note": REPLAY_NOTE,
    }


if __name__ == "__main__":
    app_cfg = load_config()
    if len(sys.argv) >= 2 and sys.argv[1] == "screen":
        for cand in run_screener(app_cfg):
            print(cand)
    elif len(sys.argv) >= 3 and sys.argv[1] == "snapshot":
        from toolkit.binance_client import make_exchange

        print(json.dumps(build_snapshot(make_exchange(), sys.argv[2], app_cfg), indent=2, default=str))
    else:
        print("usage: python -m toolkit.breakout screen | snapshot <symbol>", file=sys.stderr)
        sys.exit(1)
