from datetime import datetime, timezone

from toolkit.market import build_snapshot


class FakeExchange:
    def __init__(self, rows):
        self._rows = rows

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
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


def test_nearest_resistance_and_support_pick_closest_in_price_not_most_recent():
    # Regression (final review, Important #9): _nearest_swing picked the
    # most recent qualifying swing in time, not the nearest in price. Build
    # a series with an OLDER swing high closer to last_close (110) and a
    # NEWER one farther away (130); the nearest in price must win.
    import pandas as pd

    from toolkit.market import _nearest_swing
    from toolkit.indicators import swing_highs

    # Index 5 is a local peak at 110 (closer), index 15 at 130 (farther, more recent).
    closes = [100.0] * 5 + [100, 105, 110, 105, 100] + [100.0] * 5 + [100, 115, 130, 115, 100] + [100.0] * 5
    close = pd.Series(closes, dtype=float)
    df = pd.DataFrame({"close": close})
    mask = swing_highs(close, lookback=2)

    result = _nearest_swing(df, mask, last_close=100.0, side="above")
    assert result == 110.0


def test_snapshot_includes_last_closed_timestamp():
    # Regression (final review, Important #10): the snapshot never exposed
    # a candle timestamp, leaving the agent no deterministic source for
    # SignalPayload.candle_ts (and no way to tell a jittered-cron retry
    # apart from a genuinely new candle).
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    rows = _rows(60, int(now.timestamp() * 1000) - 60 * hour_ms, hour_ms)
    exchange = FakeExchange(rows)
    from shared.config import load_config
    cfg = load_config("config/config.yaml")
    snap = build_snapshot(exchange, "BTC/USDT:USDT", cfg, now=now)
    assert isinstance(snap["timeframes"]["ltf"]["last_closed_ts"], int)
    assert isinstance(snap["timeframes"]["htf"]["last_closed_ts"], int)
