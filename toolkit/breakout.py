"""Facts for the `breakout-volume` method (.claude/skills/breakout-volume/SKILL.md).

The level that has to break comes from the H1 structure (the user's rule,
2026-12-22, replacing the 55-bar high/low): in a falling wave (lower highs and
lower lows) a LONG breaks the last lower high; in a sideways market (the last
`sideway_bars` bars no taller than `sideway_max_atr` ATR) it breaks the range
top. SHORT mirrored: the last higher low of a rising wave, the range bottom.
The bar must close beyond the level by `min_break_atr` ATR (a wave level fires
once), on
`min_rel_volume` x the mean volume of the previous `volume_mean_bars` bars, and
its body must be big (`min_body_atr`, `min_body_ratio`), and the trade must go
with the H4 trend (`require_htf_trend`). Compression, touches of the level and
the close position are facts only.
Replay: scripts/research/breakout_structure.py, docs/research/breakout-structure.md.

Facts only (CLAUDE.md rule 3): `breakout_facts` describes the last closed bar
and reports `checks`; the SKILL decides. `run_screener` only excludes coins
whose last closed H1 bar is not such a breakout (the screener exception).
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from shared.config import AppConfig, BreakoutConfig, ResolvedMethod, load_config
from toolkit import scorecard
from toolkit.htf_zones import d1_zone_facts
from toolkit.indicators import atr, ema

METHOD = "breakout-volume"
H1_MS = 3_600_000

REPLAY_NOTE = (
    "Replay 2 năm, 62 coin, phí 0.1% (docs/research/breakout-structure.md): luật này (phá đỉnh/đáy gần nhất của "
    "sóng ngược hoặc biên vùng đi ngang ≥ 0.5 ATR, volume ≥ 2×, thân nến ≥ 1.5 ATR, thuận xu hướng H4, SL 2 ATR, đóng hết ở 2R trong 24h) "
    "+0.04R/lệnh ở dev, +0.14R ở validation, winrate 39–44%: dương nhưng còn trong sai số. Từ 27/12/2026 không chốt ở 2R mà dời SL "
    "theo giá, cách 3 ATR (docs/research/exit-grid.md): 7/2022–12/2026 +0.019R so với +0.006R của cách cũ, chưa chứng minh là hơn."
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


def _last_two_pivots(x: np.ndarray, t: int, swing: int) -> list[int]:
    """Bars of the last two swing highs of `x` known before bar `t` closes (all
    `swing` bars on their right closed by t-1), newest first. Of equal highs
    the first one counts. Fewer than two found: a shorter list."""
    out: list[int] = []
    for i in range(t - 1 - swing, swing - 1, -1):
        if x[i] >= x[i + 1:i + swing + 1].max() and x[i] > x[i - swing:i].max():
            out.append(i)
            if len(out) == 2:
                break
    return out


def structure_level(high: np.ndarray, low: np.ndarray, close: np.ndarray, t: int, atr_t: float,
                    p: BreakoutConfig) -> tuple[str, float] | None:
    """What a LONG close at bar `t` has to break, from the bars before it:
    ("wave", last lower high) while the wave falls and no close since that high
    went beyond it, else ("sideway", range top) while the market is flat, else
    None. For SHORT pass (-low, -high, -close) and negate the level.

    A close beyond the wave level ended that wave: the level never fires
    again, and the bars that carry the same move on are not a range break
    either (the previous bar must be back inside the range before it). Without
    such a wave a second strong bar out of a range does count: in the replay
    those did as well as the first ones, and the service drops it when the
    first was already sent."""
    n = p.sideway_bars
    highs, lows = _last_two_pivots(high, t, p.swing), _last_two_pivots(-low, t, p.swing)
    broken_wave = False
    if len(highs) == 2 and len(lows) == 2 and high[highs[0]] < high[highs[1]] and low[lows[0]] < low[lows[1]]:
        level = float(high[highs[0]])
        if close[highs[0]:t].max() <= level:
            return "wave", level
        broken_wave = True
    top, bottom = float(high[t - n:t].max()), float(low[t - n:t].min())
    if top - bottom > p.sideway_max_atr * atr_t:
        return None
    if broken_wave and close[t - 1] > high[t - 1 - n:t - 1].max():
        return None
    return "sideway", top


def structure_break(high: np.ndarray, low: np.ndarray, close: np.ndarray, t: int, atr_t: float,
                    p: BreakoutConfig) -> dict | None:
    """Bar `t` closing beyond the structure level, either side."""
    if not atr_t > 0 or t <= p.sideway_bars:
        return None
    for direction, sign, h, l in (("LONG", 1, high, low), ("SHORT", -1, -low, -high)):
        c = sign * close
        found = structure_level(h, l, c, t, atr_t, p)
        if found is not None and c[t] > found[1]:
            kind, level = found
            return {"direction": direction, "level_type": kind, "level": sign * level,
                    "break_atr": float((c[t] - level) / atr_t)}
    return None


def break_quality(open_: np.ndarray, high: np.ndarray, low: np.ndarray, close: np.ndarray, t: int, atr_prev: float,
                  direction: str, level: float, p: BreakoutConfig) -> dict:
    """How the breakout at bar `t` looks, in the trade's direction. `atr_prev`:
    ATR of the bar before, so the breakout bar does not inflate its own unit.
    - `body_atr`, `body_ratio`: signed body in ATR / as a share of the range;
    - `close_position`: 1 = closed at the far end toward the trade;
    - `squeeze_ratio`: mean range of the `squeeze_bars` bars before `t` over
      that of the `squeeze_ref_bars` before them (< 1 = contracting);
    - `level_touches`: separate visits of a bar's extreme to within
      `touch_tol_atr` ATR of the level (either side) over the last
      `sideway_bars` bars."""
    sign = 1 if direction == "LONG" else -1
    rng = float(high[t] - low[t])
    body = float(sign * (close[t] - open_[t]))
    ranges = high[:t] - low[:t]
    ref = float(ranges[t - p.squeeze_bars - p.squeeze_ref_bars:t - p.squeeze_bars].mean())
    toward = (high if sign > 0 else -low)[t - p.sideway_bars:t]
    near = np.abs(toward - sign * level) <= p.touch_tol_atr * atr_prev
    return {
        "body_atr": body / atr_prev if atr_prev > 0 else 0.0,
        "body_ratio": body / rng if rng > 0 else 0.0,
        "close_position": float((close[t] - low[t]) / rng if sign > 0 else (high[t] - close[t]) / rng) if rng > 0 else None,
        "squeeze_ratio": float(ranges[t - p.squeeze_bars:].mean()) / ref if ref > 0 else None,
        "level_touches": int((near & ~np.r_[False, near[:-1]]).sum()),
    }


def strong_candle(q: dict, p: BreakoutConfig) -> bool:
    """`q`: break_quality."""
    return q["body_atr"] >= p.min_body_atr and q["body_ratio"] >= p.min_body_ratio


def breakout_facts(h1: pd.DataFrame, cfg: AppConfig, h4: pd.DataFrame | None = None) -> dict | None:
    """The last closed H1 bar as a breakout candidate, or None when it is not
    a close beyond a structure level. `h1`: closed bars only, oldest
    first. The replay (scripts/research/breakout_structure.py) uses the same
    `structure_break`."""
    p = cfg.breakout
    need = max(p.sideway_bars, p.volume_mean_bars, p.squeeze_bars + p.squeeze_ref_bars) + cfg.risk.atr_period + 1
    if len(h1) < need:
        return None
    hi, lo, c, v = (h1[k].to_numpy(float) for k in ("high", "low", "close", "volume"))
    t = len(h1) - 1
    atrs = atr(h1, cfg.risk.atr_period)
    a = float(atrs.iloc[-1])
    brk = structure_break(hi, lo, c, t, a, p)
    if brk is None:
        return None
    direction, sign = brk["direction"], 1 if brk["direction"] == "LONG" else -1
    vmean = float(v[t - p.volume_mean_bars:t].mean())
    quality = break_quality(h1["open"].to_numpy(float), hi, lo, c, t, float(atrs.iloc[-2]), direction, brk["level"], p)
    ema_fast = float(ema(h1["close"], p.ema_period).iloc[-1])
    rel_volume = v[t] / vmean if vmean > 0 else 0.0
    atr_pct = a / c[t] * 100
    sc = cfg.screener
    trend = _htf_trend(h4, direction, cfg)
    return {
        "direction": direction,
        "bar_ts": int(_ts_ms(h1)[t]),
        "close": float(c[t]),
        "level_type": brk["level_type"],
        "level": float(brk["level"]),
        "break_atr": brk["break_atr"],
        "rel_volume": float(rel_volume),
        **quality,
        "squeezed": quality["squeeze_ratio"] is not None and quality["squeeze_ratio"] <= p.squeeze_max_ratio,
        "clear_level": quality["level_touches"] >= p.clear_touches,
        "decisive_close": quality["close_position"] is not None and quality["close_position"] >= p.decisive_close,
        "atr": a,
        "atr_pct": float(atr_pct),
        "ema_fast": ema_fast,
        "ema_fast_distance_atr": sign * (c[t] - ema_fast) / a,
        "htf_trend": trend,
        "checks": {
            "range_break": bool(brk["break_atr"] >= p.min_break_atr),
            "volume": bool(rel_volume >= p.min_rel_volume),
            "candle": bool(strong_candle(quality, p)),
            "volatility": bool(sc.min_atr_pct <= atr_pct <= sc.max_atr_pct),
            "htf_trend": trend == "with" or not p.require_htf_trend,   # unknown trend fails
        },
    }


def breakout_geometry(facts: dict, entry: float, cfg: AppConfig, entry_source: str) -> dict:
    """Stop sl_atr ATR from entry, one target at tp_r R: a reference, the
    management in config runs past it.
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
        "back_inside_range": bool(entry <= facts["level"] if sign > 0 else entry >= facts["level"]),
        "stop_loss": stop,
        "sl_distance_atr": p.sl_atr,
        "take_profits": [tp],
        "rr": p.tp_r,
        "candle_ts": facts["bar_ts"] // 1000,
    }


def computed_setup(snapshot: dict, cfg: AppConfig) -> dict | None:
    """toolkit/strategies.py `setup`."""
    g = snapshot.get("geometry")
    if not g:
        return None
    return {"direction": g["direction"], "entry": g["entry_reference"], "stop_loss": g["stop_loss"],
            "take_profits": g["take_profits"], "candle_ts": g["candle_ts"], "sl_in_range": True,
            "confidence": cfg.breakout.confidence, "invalidation_level": None}


# ---------------------------------------------------------------- screener

@dataclass(frozen=True)
class BreakoutCandidate:
    symbol: str
    direction: str
    rel_volume: float
    break_atr: float


def screen_symbol(symbol: str, h1: pd.DataFrame, cfg: AppConfig,
                  fetch_h4: Callable[[], pd.DataFrame]) -> BreakoutCandidate | None:
    """Keep only a coin whose last closed H1 bar passes every breakout check.
    `fetch_h4` is called only when the H1 checks pass (one request saved per
    coin that is not breaking out)."""
    f = breakout_facts(h1, cfg)
    if f is None or not all(ok for name, ok in f["checks"].items() if name != "htf_trend"):
        return None
    if cfg.breakout.require_htf_trend and _htf_trend(fetch_h4(), f["direction"], cfg) != "with":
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
        candidate = screen_symbol(
            symbol, h1, cfg,
            lambda s=symbol: fetch_ohlcv(exchange, s, method.preset.htf, method.preset.htf_bars))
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
        "watch_note": scorecard.breakout_watch(facts),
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
