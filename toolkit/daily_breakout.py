"""daily-breakout: a daily close far from the previous close, on high volume
(docs/research/daily-breakout.md). Facts and price geometry only; the rules in
words are .claude/skills/daily-breakout/SKILL.md.

The rule was replayed on BTC and ETH and does not work on other coins, so the
screener reads `daily_breakout.symbols`, not the universe.

  uv run python -m toolkit.daily_breakout screen
  uv run python -m toolkit.daily_breakout snapshot BTC/USDT:USDT
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from shared.config import AppConfig, ResolvedMethod, load_config
from toolkit import scorecard

METHOD = "daily-breakout"
DAY = timedelta(days=1)
FETCH_TRIES = 3
RETRY_PAUSE_SECONDS = 10

REPLAY_NOTE = ("Replay BTC 6/2022–12/2026: +0.43 ± 0.22R/lệnh, thắng 27% (docs/research/daily-breakout.md). "
               "Lãi đến từ vài lệnh chạy xa.")


def daily_facts(d1: pd.DataFrame, cfg: AppConfig, now: datetime) -> dict | None:
    """The last closed D1 bar against the day before it. `d1`: closed bars.
    None without enough days in a row, or after a day with no range."""
    p = cfg.daily_breakout
    n = p.volume_mean_bars
    if len(d1) <= n:
        return None
    last = d1.iloc[-(n + 1):]
    ts, close = last["timestamp"], last["close"].astype(float)
    if not (ts.diff().iloc[1:] == DAY).all():
        return None
    before = last.iloc[-2]
    day_range = float(before["high"]) - float(before["low"])
    volume = last["volume"].astype(float).iloc[1:]     # the mean includes the breakout day
    if day_range <= 0 or not volume.mean() > 0:
        return None
    move = float(close.iloc[-1] - close.iloc[-2])
    bar_ts = ts.iloc[-1]
    late = (now - (bar_ts.to_pydatetime() + DAY)).total_seconds() / 60
    rel_volume = float(volume.iloc[-1] / volume.mean())
    return {
        "direction": "LONG" if move > 0 else "SHORT",
        "bar_ts": int(bar_ts.timestamp() * 1000),
        "close": float(close.iloc[-1]),
        "previous_close": float(close.iloc[-2]),
        "previous_range": day_range,
        "break_ratio": abs(move) / day_range,
        "rel_volume": rel_volume,
        "volume_days": n,
        "minutes_since_close": round(late, 1),
        "checks": {
            # Same comparison as the replay, not the ratio (float rounding at the threshold).
            "range_break": abs(move) > p.break_ratio * day_range,
            "volume": rel_volume > p.min_rel_volume,
            "fresh": late <= p.max_delay_minutes,
        },
    }


def _round(price: float) -> float:
    return float(f"{price:.6g}")


def daily_geometry(facts: dict | None, entry: float, cfg: AppConfig, source: str) -> dict | None:
    """Entry, stop and the one far target; None unless every check holds."""
    if not facts or not all(facts["checks"].values()):
        return None
    p, sign = cfg.daily_breakout, 1 if facts["direction"] == "LONG" else -1
    entry = _round(entry)
    stop = _round(entry * (1 - sign * p.sl_pct / 100))
    target = _round(entry + sign * p.tp_r * abs(entry - stop))
    return {
        "direction": facts["direction"],
        "entry_reference": entry,
        "entry_source": source,
        "stop_loss": stop,
        "take_profits": [target],
        "rr": round(abs(target - entry) / abs(entry - stop), 2),
        "move_since_close_pct": sign * (entry / facts["close"] - 1) * 100,
        "candle_ts": facts["bar_ts"] // 1000,
    }


def computed_setup(snapshot: dict, cfg: AppConfig) -> dict | None:
    """toolkit/strategies.py `setup`."""
    g = snapshot.get("geometry")
    if not g:
        return None
    return {"direction": g["direction"], "entry": g["entry_reference"], "stop_loss": g["stop_loss"],
            "take_profits": g["take_profits"], "candle_ts": g["candle_ts"], "sl_in_range": True,
            "confidence": cfg.daily_breakout.confidence, "invalidation_level": None}


@dataclass(frozen=True)
class DailyCandidate:
    symbol: str
    direction: str
    break_ratio: float
    rel_volume: float


def _fetch_days(exchange, symbol: str, method: ResolvedMethod, now: datetime | None) -> pd.DataFrame:
    """Asked again on failure: no later run picks up a day missed here."""
    from toolkit.binance_client import fetch_ohlcv

    for left in reversed(range(FETCH_TRIES)):
        try:
            return fetch_ohlcv(exchange, symbol, method.preset.ltf, method.preset.ltf_bars, now=now)
        except Exception:
            if not left:
                raise
            time.sleep(RETRY_PAUSE_SECONDS)


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None,
                 now: datetime | None = None) -> list[DailyCandidate]:
    """The configured coins whose last closed day passes every check."""
    from toolkit.binance_client import make_exchange

    method = method or cfg.resolve_method(METHOD)
    exchange, found, errors = make_exchange(), [], []
    symbols = cfg.daily_breakout.symbols
    for symbol in symbols:
        try:
            f = daily_facts(_fetch_days(exchange, symbol, method, now), cfg, now or datetime.now(timezone.utc))
        except Exception as e:
            # "LỖI" at the start of a line is what scripts/monitor.py counts.
            print(f"LỖI khi đọc nến ngày của {symbol}: {type(e).__name__}: {e} — bỏ qua coin này hôm nay.")
            errors.append(e)
            continue
        if f is not None and all(f["checks"].values()):
            found.append(DailyCandidate(symbol, f["direction"], f["break_ratio"], f["rel_volume"]))
    if len(errors) == len(symbols):
        raise errors[-1]    # Binance unreachable is not "no candidate today"
    return found


def build_snapshot(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod | None = None,
                   now: datetime | None = None) -> dict:
    """The daily-breakout data contract (toolkit/strategies.py signature)."""
    method = method or cfg.resolve_method(METHOD)
    pr = method.preset
    d1 = _fetch_days(exchange, symbol, method, now)
    facts = daily_facts(d1, cfg, now or datetime.now(timezone.utc))
    entry, source = float(d1["close"].iloc[-1]), "daily_close"
    if now is None:  # live: the price the trader would get now, so the service's drift check holds
        try:
            book = exchange.fetch_order_book(symbol, limit=5)
            entry, source = (float(book["bids"][0][0]) + float(book["asks"][0][0])) / 2, "orderbook_mid"
        except Exception:
            pass
    try:
        funding = exchange.fetch_funding_rate(symbol)["fundingRate"]
    except Exception:
        funding = None
    return {
        "symbol": symbol,
        "method": method.name,
        "timeframes": {"htf": pr.htf, "ltf": pr.ltf},
        "last_closed_ts": int(d1["timestamp"].iloc[-1].timestamp() * 1000),
        "daily_breakout": facts,
        "geometry": daily_geometry(facts, entry, cfg, source),
        "scorecard": scorecard.daily_breakout(facts),
        "watch_note": scorecard.daily_watch(facts, method.expire_after_bars),
        "confidence": {"score": cfg.daily_breakout.confidence, "note": "cố định, không xếp hạng lệnh"},
        "funding_rate": funding,
        "params": cfg.daily_breakout.model_dump(),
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
        raise SystemExit("usage: python -m toolkit.daily_breakout screen | snapshot <symbol>")
