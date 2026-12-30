"""wave-pullback: a pullback inside an H4 wave that never broke its old low,
read at the zones where price can turn (docs/research/wave-pullback.md). Facts
and price geometry only; the rules in words are .claude/skills/wave-pullback/SKILL.md.

Everything is computed as a LONG; a SHORT is the same on negated prices, so a
"low" below is a high there, a hammer a shooting star, and so on.

  uv run python -m toolkit.wave screen
  uv run python -m toolkit.wave snapshot STRK/USDT:USDT
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

import numpy as np
import pandas as pd

from shared.config import AppConfig, ResolvedMethod, load_config
from toolkit import scorecard
from toolkit.context import read_context
from toolkit.indicators import atr as atr_series
from toolkit.indicators import ema
from toolkit.order_blocks import BlockRules, find_breaker_blocks, find_order_blocks
from toolkit.setup_zones import _long_space, _volume_poc, confirmation_candle

METHOD = "wave-pullback"
H4 = pd.Timedelta(hours=4)
_FRACTAL = 3          # an H4 swing high/low: ± this many bars, known only once they closed
_WAVE_BARS = 60       # the wave's top is the highest of the last N H4 bars
_START_BARS = 90      # ...and the wave starts at most N H4 bars before it
_OLD_HIGH_BARS = 120  # an old high counts for this many H4 bars
_BLOCK_WINDOW = 250   # H4 bars searched for blocks
_REACTION_BARS = 6    # the zone must have been touched by one of the last N H1 candles
_VOLUME_BARS = 12

REPLAY_NOTE = ("Replay 2022–2026: hoà vốn (−0.017 ± 0.034R/lệnh), LONG lỗ, SHORT lãi, chưa chứng minh có lãi "
               "(docs/research/wave-pullback.md).")


# ------------------------------------------------------------------ the wave

def _swings(values: np.ndarray, high: bool) -> np.ndarray:
    n = _FRACTAL
    pick = np.max if high else np.min
    return np.array([i for i in range(n, len(values) - n) if values[i] == pick(values[i - n:i + n + 1])], dtype=int)


def wave_start(h: np.ndarray, l: np.ndarray, atr: np.ndarray, top: int, reset: float) -> int:
    """The candle the wave to `top` starts from: a lower low starts it again, and
    so does giving back more than `reset` of the rise so far."""
    start = max(0, top - _START_BARS)
    high = h[start]
    for i in range(start + 1, top + 1):
        rise = high - l[start]
        if l[i] < l[start] or (rise > 2 * atr[i] and high - l[i] > reset * rise):
            start, high = i, h[i]
        else:
            high = max(high, h[i])
    return start


def find_wave(h: np.ndarray, l: np.ndarray, c: np.ndarray, atr: np.ndarray, reset: float) -> dict | None:
    """{top, start, old_low} as indexes of closed H4 bars, or None without a wave.
    The old low is the last swing low whose rise CLOSED over the swing high before
    it. A top that only pokes over that high with its wick is a range, not a new
    leg: the low before it is taken instead (STRK, 7/9/2026)."""
    last = len(h) - 1
    first = max(0, last - _WAVE_BARS + 1)
    top = first + int(np.argmax(h[first:]))
    if top == last:
        return None
    lows, highs = _swings(l, high=False), _swings(h, high=True)
    for low in lows[lows < top - 1][::-1]:
        before = highs[highs < low]
        if top - low > _START_BARS or not len(before):
            return None
        if l[low] <= l[low:top + 1].min() and c[low:top + 1].max() > h[before[-1]]:
            return {"top": top, "start": min(wave_start(h, l, atr, top, reset), int(low)), "old_low": int(low)}
    return None


# --------------------------------------------------------------- the reaction

def reaction_candle(h1: pd.DataFrame, direction: str, atr: float, cfg: AppConfig) -> dict:
    """The last closed H1 candle: which reversal pattern it is (None = none) and
    its volume against the median of the 12 before."""
    p = cfg.wave
    o, h, l, c = _long_space(h1.iloc[-60:], direction)
    body, size = abs(c[-1] - o[-1]), max(h[-1] - l[-1], 1e-15)
    up = c[-1] > o[-1]
    n = p.engulf_bars
    before_o, before_c = o[-1 - n:-1], c[-1 - n:-1]
    swallows = (up and body >= p.engulf_min_body_atr * atr and (c[-1] - l[-1]) / size >= 0.67
                and c[-1] > np.maximum(before_o, before_c).max() and body >= np.abs(before_c - before_o).max()
                and (before_c < before_o).any())
    fall = o[-2] - c[-2]
    covers = up and fall >= 0.3 * atr and o[-1] <= c[-2] + 0.05 * atr and c[-1] >= o[-2]
    known = confirmation_candle(h1.iloc[-60:], direction, atr, 0.0, cfg.setup_geometry)["pattern"] if up else None
    wick, other = min(o[-1], c[-1]) - l[-1], h[-1] - max(o[-1], c[-1])
    pin = size >= 0.7 * atr and wick >= p.pin_wick_range * size and other <= 0.15 * size and wick >= 2 * body
    pierces = (up and fall >= 0.5 * atr and body >= 0.5 * atr and o[-1] <= c[-2] + 0.1 * atr
               and (o[-2] + c[-2]) / 2 <= c[-1] < o[-2])
    long = direction == "LONG"
    pattern = ("engulfing" if swallows or covers
               else ("morning_star" if long else "evening_star") if known in ("morning_star", "evening_star")
               else None)
    if pattern is None and pin:
        doji = body <= 0.1 * size
        pattern = (("dragonfly_doji" if long else "gravestone_doji") if doji
                   else ("hammer" if long else "shooting_star"))
    if pattern is None and pierces:
        pattern = "piercing" if long else "dark_cloud"
    volume = h1["volume"].to_numpy(float)
    median = float(np.median(volume[-1 - _VOLUME_BARS:-1]))
    ratio = float(volume[-1] / median) if median > 0 else 0.0
    return {"pattern": pattern, "volume_ratio": round(ratio, 2), "volume_ok": ratio >= p.min_volume}


# ------------------------------------------------------------------ the zones

def _blocks(found: list[dict], last: int, max_age: int) -> list[dict]:
    return [b for b in found if last - b["index"] <= max_age and last - b["formed_index"] <= max_age]


def _gap_atr(block: dict, h: np.ndarray, l: np.ndarray, atr: np.ndarray) -> float:
    """The largest gap (FVG) in ATR left by the move that made the block: from it
    to its break, or for a breaker from the low after it back up through it."""
    first, broke = block["index"], block["formed_index"]
    if block.get("kind") == "breaker":
        first += int(np.argmin(l[first:broke + 1]))
    return max(((l[i + 1] - h[i - 1]) / atr[i] for i in range(first + 1, broke + 1)
                if i + 1 < len(h)), default=0.0)


def zone_strength(kinds: dict[str, dict], cfg: AppConfig) -> dict:
    """{score 0..10, grade, count}: how strong the zone price turned at is. Points
    per kind come from what the zone means, not from the replay."""
    p = cfg.wave
    score = float(sum(p.zone_points[k] for k in kinds))
    block = kinds.get("order_block")
    if block:
        score += (block["gap_atr"] >= p.strong_gap_atr) + bool(block["fresh"])
    score = min(score, 10.0)
    grade = "very_strong" if score >= p.very_strong_score else "strong" if score >= p.strong_score else \
        "normal" if score >= p.normal_score else "weak"
    return {"score": score, "grade": grade, "count": len(kinds), "enough": len(kinds) >= p.min_zones}


def touched_zones(h4: pd.DataFrame, h1: pd.DataFrame, direction: str, wave: dict, atr_h1: float,
                  peak: int, m15: pd.DataFrame | None, cfg: AppConfig) -> dict[str, dict]:
    """The zones a wick of the last _REACTION_BARS H1 candles reached, by kind:
    order_block and breaker (only one whose move left an FVG), poc, fib_high (an old
    high inside Fibo 0.5-0.618 of the last low -> top: neither counts alone), old_low."""
    p, sg = cfg.wave, cfg.setup_geometry
    sign = 1 if direction == "LONG" else -1
    _, h, l, c = _long_space(h4, direction)
    atr = atr_series(h4, cfg.risk.atr_period).to_numpy(float)
    _, hh, hl, hc = _long_space(h1, direction)
    low, close, last = hl[-_REACTION_BARS:].min(), hc[-1], len(h4) - 1
    tol = p.level_tol_atr * atr_h1
    top, size = h[wave["top"]], h[wave["top"]] - l[wave["old_low"]]    # the Fibo ruler: the low that made the new high
    out: dict[str, dict] = {}

    offset = max(0, len(h4) - _BLOCK_WINDOW)
    window = h4.iloc[offset:].reset_index(drop=True)
    rules = BlockRules.from_config(sg, cfg.risk.atr_period)

    def newest(found: list[dict]) -> dict | None:
        """The newest one price is in: entered, not left behind by more than a hair, closed back over it."""
        for b in reversed(_blocks(found, len(window) - 1, sg.order_block_max_age_htf)):
            near, far = (b["high"], b["low"]) if sign > 0 else (-b["low"], -b["high"])
            if low <= near and low >= far - 0.25 * atr_h1 and close >= far:
                return b
        return None

    _, wh, wl, _ = _long_space(window, direction)
    watr = atr[offset:]

    def with_gap(found: list[dict]) -> list[dict]:
        return [b | {"gap_atr": g} for b in found if (g := _gap_atr(b, wh, wl, watr)) >= p.min_block_gap_atr]

    if block := newest(with_gap(find_order_blocks(window, direction, sg.order_block_break_bars, rules))):
        near = block["high"] if sign > 0 else -block["low"]
        since = wl[block["formed_index"] + 1:wave["top"] - offset + 1]
        out["order_block"] = {"low": block["low"], "high": block["high"], "gap_atr": round(float(block["gap_atr"]), 2),
                              "fresh": bool(not len(since) or since.min() > near)}
    if block := newest(with_gap(find_breaker_blocks(window, direction, sg.order_block_break_bars, rules))):
        out["breaker"] = {"low": block["low"], "high": block["high"], "gap_atr": round(float(block["gap_atr"]), 2)}

    def at(level: float) -> bool:
        recent = slice(-_REACTION_BARS, None)
        reached = ((hl[recent] <= level + tol) & (hh[recent] >= level - tol)).any()
        return bool(reached and low >= level - atr_h1 and close > level)

    if m15 is not None and len(m15):
        begin, end = h4["timestamp"].iloc[wave["start"]], h1["timestamp"].iloc[peak] + pd.Timedelta(hours=1)
        part = m15[(m15["timestamp"] >= begin) & (m15["timestamp"] < end)]
        if len(part) > 8 and part["timestamp"].iloc[0] == begin:
            step = p.poc_bin_atr * float(atr_series(h1, cfg.risk.atr_period).iloc[peak])
            level = _volume_poc(part["low"].to_numpy(float), part["high"].to_numpy(float),
                                part["volume"].to_numpy(float), step)
            if at(sign * level):
                out["poc"] = {"level": level}

    if size > 0:
        highs = [i for i in _swings(h, high=True) if last - _OLD_HIGH_BARS <= i < wave["top"] - _FRACTAL]
        lo, hi = p.fib_zone[0] - p.fib_tol, p.fib_zone[1] + p.fib_tol
        old = [(h[i], (top - h[i]) / size) for i in highs]
        old = [(x, f) for x, f in old if lo <= f <= hi and at(x)]
        if old:
            level, fib = old[-1]
            out["fib_high"] = {"level": float(sign * level), "fib": round(float(fib), 3)}
    if l[wave["old_low"]] < low <= l[wave["old_low"]] + p.old_low_tol_atr * atr[-1]:
        out["old_low"] = {"level": float(sign * l[wave["old_low"]])}
    return out


# --------------------------------------------------------------- all together

def wave_facts(h4: pd.DataFrame, h1: pd.DataFrame, cfg: AppConfig,
               load_m15: Callable[[pd.Timestamp], pd.DataFrame | None] = lambda since: None,
               price: float | None = None) -> dict | None:
    """Facts at the last closed candles, or None with too little history. `price`:
    what an entry would pay now (default: the last close). `load_m15(since)` is
    asked only when everything but the zones holds."""
    p, period = cfg.wave, cfg.risk.atr_period
    if len(h4) < p.ema_slow + 60 or len(h1) < 100:
        return None
    fast, slow = float(ema(h4["close"], p.ema_fast).iloc[-1]), float(ema(h4["close"], p.ema_slow).iloc[-1])
    direction = "LONG" if fast > slow else "SHORT"
    sign = 1 if direction == "LONG" else -1
    atr4 = atr_series(h4, period).to_numpy(float)
    atr1 = float(atr_series(h1, period).iloc[-1])
    if not (atr1 > 0 and atr4[-1] > 0):
        return None
    price = float(h1["close"].iloc[-1]) if price is None else float(price)
    _, h, l, c = _long_space(h4, direction)
    _, hh, hl, hc = _long_space(h1, direction)
    gap = abs(fast - slow) / float(atr4[-1])
    facts = {
        "direction": direction, "candle_ts": int(h1["timestamp"].iloc[-1].timestamp()),
        "ema_fast": fast, "ema_slow": slow, "ema_gap_atr": round(gap, 2), "late_wave": gap > p.late_gap_atr,
        "price": price, "atr_h1": atr1, "wave": None, "reaction": None, "zones": {}, "zone": None,
        "pullback_low": None, "reaction_low": None,
        "checks": {"structure": False},
    }
    wave = find_wave(h, l, c, atr4, p.wave_reset)
    if wave is None:
        return facts
    begin = h4["timestamp"].iloc[wave["top"]]
    hour = np.flatnonzero(((h1["timestamp"] >= begin) & (h1["timestamp"] < begin + H4)).to_numpy())
    if not len(hour):
        return facts
    peak = int(hour[np.argmax(hh[hour])])
    if len(h1) - 1 - peak < 3:
        return facts
    low = hl[peak + 1:].min()
    old_low, top, start = l[wave["old_low"]], h[wave["top"]], l[wave["start"]]
    if top <= start:
        return facts
    facts["wave"] = {
        "start": float(sign * start), "top": float(sign * top), "old_low": float(sign * old_low),
        "start_ts": int(h4["timestamp"].iloc[wave["start"]].timestamp()),
        "depth": round(float((top - low) / (top - old_low)), 3),
    }
    facts["pullback_low"] = float(sign * low)
    facts["reaction_low"] = float(sign * hl[max(peak + 1, len(hl) - _REACTION_BARS):].min())
    facts["checks"] = {
        "structure": bool(low > old_low and hc[-1] > sign * slow and sign * price > sign * slow),
        "ema_gap": gap >= p.min_ema_gap_atr,
        "depth": facts["wave"]["depth"] >= p.min_depth,
    }
    facts["reaction"] = reaction_candle(h1, direction, atr1, cfg)
    facts["checks"]["pattern"] = facts["reaction"]["pattern"] is not None
    if not all(facts["checks"].values()):
        return facts
    m15 = load_m15(h4["timestamp"].iloc[wave["start"]])
    facts["poc_measured"] = m15 is not None and len(m15) > 0
    facts["zones"] = touched_zones(h4, h1, direction, wave, atr1, peak, m15, cfg)
    facts["zone"] = zone_strength(facts["zones"], cfg)
    facts["distance_atr"] = round(float((sign * price - hl[-_REACTION_BARS:].min()) / atr1), 2)
    facts["checks"] |= {
        "zone": facts["zone"]["enough"],
        "volume": bool(facts["reaction"]["volume_ok"]),
        "fast_ema": bool(sign * price > sign * fast),
    }
    return facts


_SETUP_CHECKS = ("structure", "ema_gap", "depth", "pattern", "zone")  # without these there is no trade to follow


def _round(price: float) -> float:
    return float(f"{price:.6g}")


def wave_geometry(facts: dict | None, cfg: AppConfig, source: str) -> dict | None:
    """Entry, stop beyond the low price reacted from (the last _REACTION_BARS H1
    candles, not the whole pullback) and one target; None without a setup."""
    if not facts or not all(facts["checks"].get(name) for name in _SETUP_CHECKS):
        return None
    p, sign = cfg.wave, 1 if facts["direction"] == "LONG" else -1
    entry = _round(facts["price"])
    stop = _round(facts["reaction_low"] - sign * p.sl_buffer_atr * facts["atr_h1"])
    risk = sign * (entry - stop)
    if risk <= 0:
        return None
    target = _round(entry + sign * p.tp_r * risk)
    if target <= 0:
        return None
    sl_atr = risk / facts["atr_h1"]
    return {"direction": facts["direction"], "entry_reference": entry, "entry_source": source, "stop_loss": stop,
            "take_profits": [target], "rr": round(abs(target - entry) / risk, 2), "sl_atr": round(sl_atr, 2),
            "sl_in_range": p.sl_range_atr[0] <= sl_atr <= p.sl_range_atr[1], "candle_ts": facts["candle_ts"]}


def computed_setup(snapshot: dict, cfg: AppConfig) -> dict | None:
    """toolkit/strategies.py `setup`."""
    g = snapshot.get("geometry")
    if not g:
        return None
    return {"direction": g["direction"], "entry": g["entry_reference"], "stop_loss": g["stop_loss"],
            "take_profits": g["take_profits"], "candle_ts": g["candle_ts"], "sl_in_range": g["sl_in_range"],
            "confidence": cfg.wave.confidence, "invalidation_level": None}


@dataclass(frozen=True)
class WaveCandidate:
    symbol: str
    direction: str
    pattern: str
    zone_score: float
    full: bool = True     # every check holds on the closed candle, not just a note to watch


def _read(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod, now: datetime | None,
          price: float | None = None) -> tuple[dict | None, pd.DataFrame]:
    """The facts, and the H1 candles they were read from."""
    from toolkit.binance_client import fetch_ohlcv, fetch_ohlcv_range

    h4 = fetch_ohlcv(exchange, symbol, method.preset.htf, method.preset.htf_bars, now=now)
    h1 = fetch_ohlcv(exchange, symbol, method.preset.ltf, method.preset.ltf_bars, now=now)

    def load_m15(since: pd.Timestamp) -> pd.DataFrame | None:
        """Without them there is no PoC, which must not cost the coin its other zones."""
        end = h1["timestamp"].iloc[-1] + pd.Timedelta(hours=1)
        try:
            return fetch_ohlcv_range(exchange, symbol, "15m", int(since.timestamp() * 1000), int(end.timestamp() * 1000), now=now)
        except Exception as e:
            print(f"CẢNH BÁO: không tải được nến M15 của {symbol}: {type(e).__name__}: {e} — lượt này không có PoC.",
                  file=sys.stderr)
            return None

    return wave_facts(h4, h1, cfg, load_m15, price=price), h1


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None,
                 now: datetime | None = None) -> list[WaveCandidate]:
    """The coins with a setup on the last closed candle, full ones first, then the
    strongest zone: `max_candidates_per_run` must never cut a signal for a note.
    One without the volume or the fast EMA is kept: it is a note to watch."""
    from toolkit.binance_client import fetch_top_symbols, make_exchange

    method = method or cfg.resolve_method(METHOD)
    exchange, found, errors = make_exchange(), [], []
    symbols = fetch_top_symbols(exchange, cfg.universe)
    for symbol in symbols:
        try:
            f, _ = _read(exchange, symbol, cfg, method, now)
        except Exception as e:
            # "LỖI" at the start of a line is what scripts/monitor.py counts.
            print(f"LỖI khi đọc nến của {symbol}: {type(e).__name__}: {e} — bỏ qua coin này lượt này.")
            errors.append(e)
            continue
        if f and all(f["checks"].get(name) for name in _SETUP_CHECKS):
            found.append(WaveCandidate(symbol, f["direction"], f["reaction"]["pattern"], f["zone"]["score"], all(f["checks"].values())))
    if errors and len(errors) == len(symbols):
        raise errors[-1]    # Binance unreachable is not "no candidate"
    return sorted(found, key=lambda x: (not x.full, -x.zone_score))


def build_snapshot(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod | None = None,
                   now: datetime | None = None) -> dict:
    """The wave-pullback data contract (toolkit/strategies.py signature)."""
    method = method or cfg.resolve_method(METHOD)
    price, source = None, "last_close"
    if now is None:  # live: the price the trader would get now, so the service's drift check holds
        try:
            book = exchange.fetch_order_book(symbol, limit=5)
            price, source = (float(book["bids"][0][0]) + float(book["asks"][0][0])) / 2, "orderbook_mid"
        except Exception:
            pass
    facts, h1 = _read(exchange, symbol, cfg, method, now, price)
    geometry = wave_geometry(facts, cfg, source)
    context = read_context(exchange, symbol, facts["direction"], facts["price"], h1, cfg) if geometry and now is None else None
    context_lines = scorecard.context(context, facts["direction"]) if context else None
    zone = (facts or {}).get("zone")
    return {
        "symbol": symbol,
        "method": method.name,
        "timeframes": {"htf": method.preset.htf, "ltf": method.preset.ltf},
        "wave_pullback": facts,
        "geometry": geometry,
        # Stored with the signal or shadow (scripts/local_run.py), for GET /stats and the Sheet.
        "labels": {"zone_type": "+".join(facts["zones"]) or None, "setup_score": zone["score"],
                   "pattern": facts["reaction"]["pattern"]} if zone else None,
        "context": context,
        "context_lines": context_lines,
        "scorecard": scorecard.wave_pullback(facts, cfg.wave.min_volume),
        "watch_note": scorecard.wave_watch(facts, cfg.wave.min_volume, context_lines) if geometry else None,
        "confidence": {"score": cfg.wave.confidence, "note": "cố định, không xếp hạng lệnh"},
        "replay_note": REPLAY_NOTE,
    }


if __name__ == "__main__":
    app_cfg = load_config()
    if len(sys.argv) >= 2 and sys.argv[1] == "screen":
        for cand in run_screener(app_cfg):
            print(cand)
    elif len(sys.argv) >= 3 and sys.argv[1] == "snapshot":
        from toolkit.binance_client import make_exchange

        print(json.dumps(build_snapshot(make_exchange(), sys.argv[2], app_cfg), indent=2, ensure_ascii=False))
    else:
        raise SystemExit("usage: python -m toolkit.wave screen | snapshot <symbol>")
