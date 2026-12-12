from datetime import datetime, timezone

from toolkit.market import build_snapshot


class FakeExchange:
    def __init__(self, rows):
        self._rows = rows

    def fetch_ohlcv(self, symbol, timeframe, limit=None):
        return self._rows

    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[49990.0, 1.0]], "asks": [[50010.0, 1.0]]}


def _rows(n, start_ms, step_ms, start_price=100.0, step_price=1.0):
    return [
        [start_ms + i * step_ms, start_price + i * step_price, start_price + i * step_price + 1,
         start_price + i * step_price - 1, start_price + i * step_price, 10.0]
        for i in range(n)
    ]


def test_snapshot_has_expected_shape():
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    rows = _rows(60, int(now.timestamp() * 1000) - 60 * hour_ms, hour_ms)
    exchange = FakeExchange(rows)
    from shared.config import load_config
    cfg = load_config("config/config.yaml")
    snap = build_snapshot(exchange, "BTC/USDT:USDT", cfg, now=now)
    assert snap["symbol"] == "BTC/USDT:USDT"
    assert set(snap["timeframes"]) == {"htf", "ltf"}
    assert "ema_fast" in snap["timeframes"]["ltf"] and "atr" in snap["timeframes"]["ltf"] and "rsi" in snap["timeframes"]["ltf"]
    assert snap["funding_rate"] == 0.0001
    assert snap["orderbook"]["best_bid"] == 49990.0
    assert snap["orderbook"]["best_ask"] == 50010.0
