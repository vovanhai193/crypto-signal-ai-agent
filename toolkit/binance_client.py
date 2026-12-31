"""Binance public market data — no API key, no trade permission.

Every function takes an `exchange` object so tests never hit the network;
only `make_exchange()` (used by CLI entrypoints) builds a real ccxt client.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from loguru import logger

from shared.config import UniverseConfig

_TIMEFRAME_MS: dict[str, int] = {
    "1m": 60 * 1000,
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
    "1d": 24 * 60 * 60 * 1000,
}


def timeframe_to_ms(timeframe: str) -> int:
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
    close_time_ms = df["timestamp"] + timeframe_to_ms(timeframe)
    if not include_open:
        df = df[close_time_ms < now_ms].reset_index(drop=True)

    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df


def fetch_ohlcv_taker(exchange, symbol: str, timeframe: str, limit: int, now: datetime | None = None) -> pd.DataFrame:
    """`fetch_ohlcv` with `taker_buy`: the part of `volume` bought by market
    orders, a column of Binance's own candles that ccxt drops. One request."""
    rows = exchange.fapiPublicGetKlines({"symbol": exchange.market(symbol)["id"], "interval": timeframe, "limit": limit})
    df = pd.DataFrame([(int(r[0]), *(float(x) for x in r[1:6]), float(r[9])) for r in rows],
                      columns=["timestamp", "open", "high", "low", "close", "volume", "taker_buy"])
    now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
    df = df[df["timestamp"] + timeframe_to_ms(timeframe) < now_ms].reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df


MAX_CANDLES = 1000  # Binance returns at most this many candles a call, whatever `limit` says


def fetch_ohlcv_range(
    exchange, symbol: str, timeframe: str, since_ms: int, until_ms: int,
    include_open: bool = False, now: datetime | None = None,
) -> pd.DataFrame:
    """fetch_ohlcv for every candle that opens in [since_ms, until_ms), over
    as many calls as it takes."""
    step = timeframe_to_ms(timeframe)
    now = now or datetime.now(timezone.utc)
    until_ms = min(until_ms, int(now.timestamp() * 1000) + 1)
    pages = []
    while True:
        page = fetch_ohlcv(exchange, symbol, timeframe, limit=MAX_CANDLES, since=since_ms, now=now, include_open=include_open)
        pages.append(page)
        if page.empty:
            break
        since_ms = int(page["timestamp"].iloc[-1].timestamp() * 1000) + step
        if since_ms >= until_ms:
            break
    df = pd.concat([p for p in pages if not p.empty] or pages[:1], ignore_index=True)
    return df[df["timestamp"] < pd.Timestamp(until_ms, unit="ms", tz="UTC")].reset_index(drop=True)


# Levels requested per side when measuring depth. 500 reaches ±2% on all but
# the deepest books (BTC/ETH), which pass any sane threshold regardless.
# Binance weight: 10 per call.
_DEPTH_BOOK_LEVELS = 500
_DAY_MS = 86_400_000


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def orderbook_depth_usd(order_book: dict, band_pct: float) -> float:
    """Quote-currency value resting within ±band_pct% of the mid price, on
    the THINNER side (what a stop or an exit actually has to eat through)."""
    bids, asks = order_book.get("bids") or [], order_book.get("asks") or []
    if not bids or not asks:
        return 0.0
    mid = (bids[0][0] + asks[0][0]) / 2
    band = band_pct / 100

    def side_value(levels) -> float:
        return sum(price * amount for price, amount, *_ in levels if abs(price - mid) / mid <= band)

    return min(side_value(bids), side_value(asks))


def fetch_top_symbols(exchange, universe_cfg: UniverseConfig) -> list[str]:
    """Resolve the universe: top-N by 24h quote volume, plus always-include.

    Exclusion only (screener rule): cheap filters first — `underlying_types`
    (Binance market info, unknown = excluded), `min_listing_days` (market
    `created`, unknown = excluded) — then, walking down by volume, an order
    book per symbol until `limit` pass `min_depth_usd` within ±`depth_band_pct`
    (a book that fails to load = excluded). `include` is an explicit choice
    and bypasses every filter (its book is never fetched)."""
    tickers = exchange.fetch_tickers()
    suffix = f"/{universe_cfg.quote}:{universe_cfg.quote}"
    allowed_types = set(universe_cfg.underlying_types)
    markets = getattr(exchange, "markets", None) or {}
    include = set(universe_cfg.include)
    min_created_ms = _now_ms() - universe_cfg.min_listing_days * _DAY_MS

    def _type_ok(symbol: str) -> bool:
        if not allowed_types:
            return True
        info = (markets.get(symbol) or {}).get("info") or {}
        return info.get("underlyingType") in allowed_types

    def _age_ok(symbol: str) -> bool:
        if universe_cfg.min_listing_days <= 0:
            return True
        created = (markets.get(symbol) or {}).get("created")
        return created is not None and created <= min_created_ms

    def _depth_ok(symbol: str) -> bool:
        if universe_cfg.min_depth_usd <= 0:
            return True
        try:
            book = exchange.fetch_order_book(symbol, limit=_DEPTH_BOOK_LEVELS)
        except Exception as exc:  # noqa: BLE001 — one bad book must not sink the scan
            logger.warning("universe: order book for {} failed ({}); excluded", symbol, exc)
            return False
        return orderbook_depth_usd(book, universe_cfg.depth_band_pct) >= universe_cfg.min_depth_usd

    candidates = [
        (symbol, data.get("quoteVolume", 0.0))
        for symbol, data in tickers.items()
        if symbol.endswith(suffix)
        and symbol not in universe_cfg.exclude
        and data.get("quoteVolume", 0.0) >= universe_cfg.min_quote_volume_24h
        and _type_ok(symbol)
        and _age_ok(symbol)
    ]
    candidates.sort(key=lambda pair: pair[1], reverse=True)

    top: list[str] = []
    for symbol, _ in candidates:
        if len(top) >= universe_cfg.limit:
            break
        if symbol in include or _depth_ok(symbol):
            top.append(symbol)

    for symbol in universe_cfg.include:
        if symbol not in universe_cfg.exclude and symbol not in top:
            top.append(symbol)

    return top


def make_exchange():
    """Thin factory for a public (no API key) Binance USDT-M futures client."""
    import ccxt

    return ccxt.binanceusdm({"enableRateLimit": True})
