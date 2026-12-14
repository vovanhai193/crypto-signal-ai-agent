"""Binance public market data — no API key, no trade permission.

Every function takes an `exchange` object so tests never hit the network;
only `make_exchange()` (used by CLI entrypoints) builds a real ccxt client.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from shared.config import UniverseConfig

_TIMEFRAME_MS: dict[str, int] = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
    "1d": 24 * 60 * 60 * 1000,
}


def _timeframe_to_ms(timeframe: str) -> int:
    try:
        return _TIMEFRAME_MS[timeframe]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported timeframe '{timeframe}'. Supported: {sorted(_TIMEFRAME_MS)}"
        ) from exc


def fetch_ohlcv(
    exchange,
    symbol: str,
    timeframe: str,
    limit: int,
    since: int | None = None,
    now: datetime | None = None,
    include_open: bool = False,
) -> pd.DataFrame:
    """Fetch OHLCV and drop any candle that has not closed yet by `now`.

    `include_open=True` keeps the still-forming candle — only for the tracker,
    which records a TP/SL touch that already happened (a candle's high/low can
    only widen, never shrink back). Anything that *decides* must keep the
    default: indicators on a forming candle are still changing.

    `since` (epoch milliseconds) is passed straight through to the exchange —
    used by the tracker to fetch every candle since a signal's candle_ts,
    regardless of how long it's been since the tracker last ran.
    """
    rows = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=limit)
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])

    reference_now = now or datetime.now(timezone.utc)
    now_ms = int(reference_now.timestamp() * 1000)
    close_time_ms = df["timestamp"] + _timeframe_to_ms(timeframe)
    if not include_open:
        df = df[close_time_ms < now_ms].reset_index(drop=True)

    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df


def fetch_top_symbols(exchange, universe_cfg: UniverseConfig) -> list[str]:
    """Resolve the universe: top-N by 24h quote volume, plus always-include.
    With `underlying_types` set, only symbols whose Binance market info
    carries one of those `underlyingType`s qualify for the top-N (unknown
    type = excluded); `include` is an explicit choice and bypasses it."""
    tickers = exchange.fetch_tickers()
    suffix = f"/{universe_cfg.quote}:{universe_cfg.quote}"
    allowed_types = set(universe_cfg.underlying_types)
    markets = getattr(exchange, "markets", None) or {}

    def _type_ok(symbol: str) -> bool:
        if not allowed_types:
            return True
        info = (markets.get(symbol) or {}).get("info") or {}
        return info.get("underlyingType") in allowed_types

    candidates = [
        (symbol, data.get("quoteVolume", 0.0))
        for symbol, data in tickers.items()
        if symbol.endswith(suffix)
        and symbol not in universe_cfg.exclude
        and data.get("quoteVolume", 0.0) >= universe_cfg.min_quote_volume_24h
        and _type_ok(symbol)
    ]
    candidates.sort(key=lambda pair: pair[1], reverse=True)
    top = [symbol for symbol, _ in candidates[: universe_cfg.limit]]

    for symbol in universe_cfg.include:
        if symbol not in universe_cfg.exclude and symbol not in top:
            top.append(symbol)

    return top


def make_exchange():
    """Thin factory for a public (no API key) Binance USDT-M futures client."""
    import ccxt

    return ccxt.binanceusdm({"enableRateLimit": True})
