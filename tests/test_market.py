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


def _ohlc_df(closes, highs=None, lows=None):
    import pandas as pd

    return pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=len(closes), freq="h", tz="UTC"),
        "open": closes,
        "high": highs if highs is not None else [c + 1 for c in closes],
        "low": lows if lows is not None else [c - 1 for c in closes],
        "close": closes,
        "volume": [1.0] * len(closes),
    })


def test_swing_levels_use_wicks_and_list_nearest_first_on_each_side():
    # The close-based nearest_resistance sits right on top of the pullback's
    # origin, leaving the agent no structural TP2 candidate without extra
    # calls. resistance_levels/support_levels list several wick-based
    # (high/low) swing levels, nearest in price first.
    from toolkit.market import _swing_levels

    closes = [100.0] * 30
    highs = [101.0] * 30
    lows = [99.0] * 30
    highs[5], highs[15], highs[24] = 112.0, 132.0, 120.0   # swing highs above
    lows[8], lows[18] = 90.0, 80.0                          # swing lows below
    df = _ohlc_df(closes, highs, lows)

    assert _swing_levels(df, last_close=100.0, side="above", count=3, lookback=2) == [112.0, 120.0, 132.0]
    assert _swing_levels(df, last_close=100.0, side="above", count=2, lookback=2) == [112.0, 120.0]
    assert _swing_levels(df, last_close=100.0, side="below", count=3, lookback=2) == [90.0, 80.0]


def test_summary_exposes_recent_range_and_atr_normalized_distances():
    from shared.config import load_config
    from toolkit.market import _summarize_timeframe

    cfg = load_config("config/config.yaml")
    closes = [100.0 + i for i in range(80)]                 # steady uptrend
    lows = [c - 1 for c in closes]
    lows[-4] = 150.0                                        # lowest low of the last 10 bars
    df = _ohlc_df(closes, lows=lows)

    summary = _summarize_timeframe(df, cfg)

    assert summary["recent_range"] == {"bars": 10, "high": 180.0, "low": 150.0}
    # Uptrend: close above ema_fast above ema_slow -> both signed distances positive.
    expected_gap = (summary["ema_fast"] - summary["ema_slow"]) / summary["atr"]
    expected_dist = (summary["last_close"] - summary["ema_fast"]) / summary["atr"]
    assert summary["ema_gap_atr"] == expected_gap and expected_gap > 0
    assert summary["close_to_ema_fast_atr"] == expected_dist and expected_dist > 0
    assert isinstance(summary["resistance_levels"], list)
    assert isinstance(summary["support_levels"], list)


def test_htf_levels_are_relative_to_the_fresher_ltf_close():
    # Entry is the LTF close; the last HTF close can be hours old. An HTF
    # swing high between the two would be listed as "resistance" while it
    # already sits below entry -> a LONG TP on the wrong side.
    from shared.config import load_config
    from toolkit.market import _summarize_timeframe

    cfg = load_config("config/config.yaml")
    closes = [100.0] * 30
    highs = [100.5] * 30
    highs[10], highs[20] = 101.0, 106.0
    df = _ohlc_df(closes, highs=highs)

    by_own_close = _summarize_timeframe(df, cfg)
    by_ltf_close = _summarize_timeframe(df, cfg, level_reference=102.0)
    assert by_own_close["resistance_levels"][0] == 101.0
    assert by_ltf_close["resistance_levels"] == [106.0]
