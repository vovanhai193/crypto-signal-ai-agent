from datetime import datetime, timezone

import pytest

from shared.config import UniverseConfig
from toolkit.binance_client import fetch_ohlcv, fetch_top_symbols


class FakeExchange:
    def __init__(self, rows, tickers=None):
        self._rows = rows
        self._tickers = tickers or {}

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        return self._rows

    def fetch_tickers(self):
        return self._tickers


def test_fetch_ohlcv_drops_still_forming_candle():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    closed_open_ms = int(datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
    forming_open_ms = int(datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc).timestamp() * 1000)
    rows = [
        [closed_open_ms, 1, 2, 0.5, 1.5, 100],
        [forming_open_ms, 1.5, 2.5, 1.0, 2.0, 50],
    ]
    df = fetch_ohlcv(FakeExchange(rows), "BTC/USDT:USDT", "1h", limit=2, now=now)
    assert len(df) == 1
    assert df.iloc[-1]["close"] == 1.5


def test_fetch_top_symbols_filters_and_sorts_by_volume():
    tickers = {
        "BTC/USDT:USDT": {"quoteVolume": 1_000_000_000},
        "ETH/USDT:USDT": {"quoteVolume": 800_000_000},
        "DUST/USDT:USDT": {"quoteVolume": 1_000},
        "BANNED/USDT:USDT": {"quoteVolume": 900_000_000},
    }
    cfg = UniverseConfig(
        mode="top_volume", limit=2, quote="USDT", min_quote_volume_24h=50_000_000,
        include=[], exclude=["BANNED/USDT:USDT"], static=[],
    )
    result = fetch_top_symbols(FakeExchange([], tickers), cfg)
    assert result == ["BTC/USDT:USDT", "ETH/USDT:USDT"]


def test_fetch_top_symbols_always_includes_include_list():
    tickers = {"BTC/USDT:USDT": {"quoteVolume": 1_000_000_000}}
    cfg = UniverseConfig(
        mode="top_volume", limit=1, quote="USDT", min_quote_volume_24h=50_000_000,
        include=["XRP/USDT:USDT"], exclude=[], static=[],
    )
    result = fetch_top_symbols(FakeExchange([], tickers), cfg)
    assert "XRP/USDT:USDT" in result


def test_fetch_ohlcv_passes_since_through_to_exchange():
    class RecordingExchange:
        def __init__(self):
            self.last_call = None

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.last_call = {"symbol": symbol, "timeframe": timeframe, "since": since, "limit": limit}
            return []

    exchange = RecordingExchange()
    fetch_ohlcv(exchange, "BTC/USDT:USDT", "1h", limit=10, since=1_700_000_000_000)
    assert exchange.last_call["since"] == 1_700_000_000_000


def test_fetch_ohlcv_include_open_keeps_still_forming_candle():
    # Tracker cần high/low của nến ĐANG chạy: một lần chạm TP/SL đã xảy ra
    # là sự thật không đổi được, chờ nến đóng chỉ làm chậm việc ghi nhận.
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    closed_open_ms = int(datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
    forming_open_ms = int(datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc).timestamp() * 1000)
    rows = [
        [closed_open_ms, 1, 2, 0.5, 1.5, 100],
        [forming_open_ms, 1.5, 2.5, 1.0, 2.0, 50],
    ]
    df = fetch_ohlcv(FakeExchange(rows), "BTC/USDT:USDT", "1h", limit=2, now=now, include_open=True)
    assert len(df) == 2
    assert df.iloc[-1]["low"] == 1.0


def test_fetch_top_symbols_keeps_only_configured_underlying_types():
    # Binance lists tokenized stocks/commodities (TRADIFI_PERPETUAL, e.g.
    # MU, SOXL, SKHYNIX) as USDT perps; the method is written for 24/7 crypto.
    tickers = {
        "BTC/USDT:USDT": {"quoteVolume": 900e6},
        "MU/USDT:USDT": {"quoteVolume": 800e6},
        "XAU/USDT:USDT": {"quoteVolume": 700e6},
        "ETH/USDT:USDT": {"quoteVolume": 600e6},
        "NEW/USDT:USDT": {"quoteVolume": 500e6},   # no market info -> unknown type
    }
    ex = FakeExchange([], tickers)
    ex.markets = {
        "BTC/USDT:USDT": {"info": {"underlyingType": "COIN"}},
        "MU/USDT:USDT": {"info": {"underlyingType": "EQUITY"}},
        "XAU/USDT:USDT": {"info": {"underlyingType": "COMMODITY"}},
        "ETH/USDT:USDT": {"info": {"underlyingType": "COIN"}},
    }
    cfg = UniverseConfig(mode="top_volume", limit=10, quote="USDT", min_quote_volume_24h=1,
                         underlying_types=["COIN"], include=["MU/USDT:USDT"])
    # include is an explicit operator choice: kept even though it's EQUITY.
    assert fetch_top_symbols(ex, cfg) == ["BTC/USDT:USDT", "ETH/USDT:USDT", "MU/USDT:USDT"]


def test_fetch_top_symbols_without_underlying_filter_keeps_everything():
    tickers = {"BTC/USDT:USDT": {"quoteVolume": 900e6}, "MU/USDT:USDT": {"quoteVolume": 800e6}}
    cfg = UniverseConfig(mode="top_volume", limit=10, quote="USDT", min_quote_volume_24h=1)
    assert fetch_top_symbols(FakeExchange([], tickers), cfg) == ["BTC/USDT:USDT", "MU/USDT:USDT"]


# --- liquidity / listing-age filters ------------------------------------------

DAY_MS = 86_400_000
NOW_MS = 1_800_000_000_000


def _book(mid, per_level_usd, levels=10, step_pct=0.25):
    """Symmetric book: `levels` price levels each side, `step_pct`% apart,
    each worth `per_level_usd` of quote."""
    bids = [[mid * (1 - step_pct / 100 * (i + 1)), per_level_usd / (mid * (1 - step_pct / 100 * (i + 1)))]
            for i in range(levels)]
    asks = [[mid * (1 + step_pct / 100 * (i + 1)), per_level_usd / (mid * (1 + step_pct / 100 * (i + 1)))]
            for i in range(levels)]
    return {"bids": bids, "asks": asks}


class _LiquidityExchange(FakeExchange):
    def __init__(self, tickers, books, created_days_ago):
        super().__init__([], tickers)
        self._books = books
        self.book_calls = []
        self.markets = {
            s: {"created": NOW_MS - days * DAY_MS, "info": {"underlyingType": "COIN"}}
            for s, days in created_days_ago.items()
        }

    def fetch_order_book(self, symbol, limit=None):
        self.book_calls.append(symbol)
        book = self._books[symbol]
        if isinstance(book, Exception):
            raise book
        return book


def test_orderbook_depth_counts_the_thinner_side_within_the_band():
    from toolkit.binance_client import orderbook_depth_usd

    book = _book(100.0, per_level_usd=1000.0, levels=10, step_pct=0.25)  # 8 levels inside ±2%
    assert orderbook_depth_usd(book, band_pct=2.0) == pytest.approx(8000.0)
    book["asks"] = book["asks"][:3]
    assert orderbook_depth_usd(book, band_pct=2.0) == pytest.approx(3000.0)
    assert orderbook_depth_usd({"bids": [], "asks": []}, band_pct=2.0) == 0.0


def test_thin_books_and_young_listings_are_dropped(monkeypatch):
    import toolkit.binance_client as bc

    monkeypatch.setattr(bc, "_now_ms", lambda: NOW_MS)
    tickers = {s: {"quoteVolume": v} for s, v in [
        ("BTC/USDT:USDT", 900e6), ("EDEN/USDT:USDT", 800e6), ("NEW/USDT:USDT", 700e6), ("ETH/USDT:USDT", 600e6),
    ]}
    ex = _LiquidityExchange(
        tickers,
        books={"BTC/USDT:USDT": _book(100, 1e6), "EDEN/USDT:USDT": _book(1, 20e3),
               "NEW/USDT:USDT": _book(5, 1e6), "ETH/USDT:USDT": _book(10, 1e6)},
        created_days_ago={"BTC/USDT:USDT": 2000, "EDEN/USDT:USDT": 400, "NEW/USDT:USDT": 30, "ETH/USDT:USDT": 2000},
    )
    cfg = UniverseConfig(mode="top_volume", limit=10, quote="USDT", min_quote_volume_24h=1,
                         underlying_types=["COIN"], min_depth_usd=300_000, depth_band_pct=2.0,
                         min_listing_days=90)
    assert fetch_top_symbols(ex, cfg) == ["BTC/USDT:USDT", "ETH/USDT:USDT"]
    # Listing age is checked before (and saves) the order-book call.
    assert "NEW/USDT:USDT" not in ex.book_calls


def test_depth_is_only_fetched_until_limit_symbols_pass(monkeypatch):
    import toolkit.binance_client as bc

    monkeypatch.setattr(bc, "_now_ms", lambda: NOW_MS)
    syms = [f"C{i}/USDT:USDT" for i in range(5)]
    tickers = {s: {"quoteVolume": 1e9 - i} for i, s in enumerate(syms)}
    ex = _LiquidityExchange(tickers, {s: _book(1, 1e6) for s in syms}, {s: 1000 for s in syms})
    cfg = UniverseConfig(mode="top_volume", limit=2, quote="USDT", min_quote_volume_24h=1,
                         underlying_types=["COIN"], min_depth_usd=300_000)
    assert fetch_top_symbols(ex, cfg) == syms[:2]
    assert ex.book_calls == syms[:2]


def test_order_book_failure_excludes_that_symbol_only(monkeypatch):
    import toolkit.binance_client as bc

    monkeypatch.setattr(bc, "_now_ms", lambda: NOW_MS)
    tickers = {"A/USDT:USDT": {"quoteVolume": 2e9}, "B/USDT:USDT": {"quoteVolume": 1e9}}
    ex = _LiquidityExchange(tickers, {"A/USDT:USDT": RuntimeError("boom"), "B/USDT:USDT": _book(1, 1e6)},
                            {"A/USDT:USDT": 1000, "B/USDT:USDT": 1000})
    cfg = UniverseConfig(mode="top_volume", limit=5, quote="USDT", min_quote_volume_24h=1,
                         min_depth_usd=300_000)
    assert fetch_top_symbols(ex, cfg) == ["B/USDT:USDT"]


def test_include_bypasses_liquidity_and_age_filters(monkeypatch):
    import toolkit.binance_client as bc

    monkeypatch.setattr(bc, "_now_ms", lambda: NOW_MS)
    tickers = {"PUMP/USDT:USDT": {"quoteVolume": 1e9}}
    ex = _LiquidityExchange(tickers, {"PUMP/USDT:USDT": _book(1, 10)}, {"PUMP/USDT:USDT": 10})
    cfg = UniverseConfig(mode="top_volume", limit=5, quote="USDT", min_quote_volume_24h=1,
                         min_depth_usd=300_000, min_listing_days=90, include=["PUMP/USDT:USDT"])
    assert fetch_top_symbols(ex, cfg) == ["PUMP/USDT:USDT"]
    assert ex.book_calls == []  # include is never probed


def test_unknown_listing_date_is_excluded_when_age_filter_is_on(monkeypatch):
    import toolkit.binance_client as bc

    monkeypatch.setattr(bc, "_now_ms", lambda: NOW_MS)
    ex = _LiquidityExchange({"X/USDT:USDT": {"quoteVolume": 1e9}}, {}, {})
    cfg = UniverseConfig(mode="top_volume", limit=5, quote="USDT", min_quote_volume_24h=1, min_listing_days=90)
    assert fetch_top_symbols(ex, cfg) == []


class _MinuteExchange:
    """One candle a minute from 0 to `last_min`, at most 1000 per call (what Binance really returns)."""

    def __init__(self, last_min):
        self.last_min, self.calls = last_min, 0

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        self.calls += 1
        first = -(-since // 60_000)
        stop = min(first + min(limit, 1000), self.last_min)
        return [[m * 60_000, 1.0, 1.0, 1.0, 1.0, 1.0] for m in range(first, stop)]


_LATER = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_range_pages_past_the_1000_row_cap():
    from toolkit.binance_client import fetch_ohlcv_range

    df = fetch_ohlcv_range(_MinuteExchange(9999), "SOL/USDT:USDT", "1m", 0, 2500 * 60_000, now=_LATER)
    assert len(df) == 2500 and df["timestamp"].is_unique and df["timestamp"].is_monotonic_increasing


def test_range_stops_when_the_exchange_returns_nothing():
    from toolkit.binance_client import fetch_ohlcv_range

    ex = _MinuteExchange(1200)
    df = fetch_ohlcv_range(ex, "SOL/USDT:USDT", "1m", 0, 5000 * 60_000, now=_LATER)
    assert len(df) == 1200 and ex.calls <= 3
    empty = fetch_ohlcv_range(_MinuteExchange(0), "SOL/USDT:USDT", "1m", 0, 5000 * 60_000, now=_LATER)
    assert len(empty) == 0 and list(empty.columns) == ["timestamp", "open", "high", "low", "close", "volume"]


def test_range_keeps_the_forming_candle_only_when_asked():
    from toolkit.binance_client import fetch_ohlcv_range

    now = datetime.fromtimestamp(10 * 60 + 30, tz=timezone.utc)  # minute 10 is forming
    args = ("SOL/USDT:USDT", "1m", 0, 11 * 60_000)
    assert len(fetch_ohlcv_range(_MinuteExchange(11), *args, now=now)) == 10
    assert len(fetch_ohlcv_range(_MinuteExchange(11), *args, now=now, include_open=True)) == 11
