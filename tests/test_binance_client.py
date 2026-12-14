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
