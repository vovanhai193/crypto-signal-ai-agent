"""Market snapshot — a fact-only JSON bundle for one symbol.

Candles, indicator values, nearest swing high/low, funding rate, and
top-of-book, assembled for the agent to reason over. Returns facts only;
no trade decision is made here.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

from shared.config import AppConfig, load_config
from toolkit.indicators import atr, ema, rsi, swing_highs, swing_lows

# Descriptive context only (not a trading guardrail) — how many bars on each
# side define a swing point for the S/R summary. Not promoted to config.yaml
# because it doesn't affect any trading decision, only presentation.
_SWING_LOOKBACK = 5


def _nearest_swing(df, mask_series, last_close: float, side: str) -> float | None:
    """Nearest-in-PRICE swing high above (side='above') or low below (side='below')
    the last close — not the most recent in time. An agent placing a take-profit
    at the "nearest resistance" needs the closest price level, regardless of
    whether a farther, more recent swing exists."""
    points = df["close"][mask_series]
    if side == "above":
        candidates = points[points > last_close]
        return float(candidates.min()) if not candidates.empty else None
    candidates = points[points < last_close]
    return float(candidates.max()) if not candidates.empty else None


def _summarize_timeframe(df, cfg: AppConfig) -> dict:
    close = df["close"]
    last_close = float(close.iloc[-1])
    ema_fast = float(ema(close, cfg.screener.ema_fast).iloc[-1])
    ema_slow = float(ema(close, cfg.screener.ema_slow).iloc[-1])
    atr_value = float(atr(df, cfg.risk.atr_period).iloc[-1])
    rsi_value = float(rsi(close, 14).iloc[-1])

    highs_mask = swing_highs(close, _SWING_LOOKBACK)
    lows_mask = swing_lows(close, _SWING_LOOKBACK)
    nearest_resistance = _nearest_swing(df, highs_mask, last_close, side="above")
    nearest_support = _nearest_swing(df, lows_mask, last_close, side="below")

    # The deterministic source for SignalPayload.candle_ts — without this,
    # nothing in the snapshot tells the agent which closed candle it's
    # looking at, and a jittered scheduled run (CLAUDE.md rule 4) has
    # nothing but the wall clock to derive an idempotency key from.
    last_closed_ts = int(df["timestamp"].iloc[-1].timestamp())

    return {
        "last_close": last_close,
        "ema_fast": ema_fast,
        "ema_slow": ema_slow,
        "atr": atr_value,
        "rsi": rsi_value,
        "nearest_resistance": nearest_resistance,
        "nearest_support": nearest_support,
        "last_closed_ts": last_closed_ts,
    }


def build_snapshot(
    exchange,
    symbol: str,
    cfg: AppConfig,
    now: datetime | None = None,
) -> dict:
    from toolkit.binance_client import fetch_ohlcv

    preset = cfg.timeframes.presets[cfg.timeframes.active]
    htf_df = fetch_ohlcv(exchange, symbol, preset.htf, preset.htf_bars, now=now)
    ltf_df = fetch_ohlcv(exchange, symbol, preset.ltf, preset.ltf_bars, now=now)

    funding_rate = exchange.fetch_funding_rate(symbol)["fundingRate"]
    order_book = exchange.fetch_order_book(symbol, limit=5)

    return {
        "symbol": symbol,
        "timeframes": {
            "htf": _summarize_timeframe(htf_df, cfg),
            "ltf": _summarize_timeframe(ltf_df, cfg),
        },
        "funding_rate": funding_rate,
        "orderbook": {
            "best_bid": float(order_book["bids"][0][0]),
            "best_ask": float(order_book["asks"][0][0]),
        },
    }


if __name__ == "__main__":
    from toolkit.binance_client import make_exchange

    if len(sys.argv) < 3 or sys.argv[1] != "snapshot":
        print("usage: python -m toolkit.market snapshot <symbol>", file=sys.stderr)
        sys.exit(1)

    app_cfg = load_config()
    snapshot = build_snapshot(make_exchange(), sys.argv[2], app_cfg)
    print(json.dumps(snapshot, indent=2))
