"""setup_geometry: deterministic SL/RR facts computed once in the toolkit so
the LLM no longer does the arithmetic (it was inconsistent run-to-run).
Formula chosen by the mechanical replay in docs/research/sl-geometry.md:
SL = pullback-leg extreme ∓ buffer×ATR(LTF); TP candidates = HTF swing levels."""

import pandas as pd
import pytest

from toolkit.market import pullback_leg, setup_geometry


def _df(highs, lows, closes=None):
    closes = closes or [(h + l) / 2 for h, l in zip(highs, lows)]
    ts = pd.date_range("2026-01-01", periods=len(highs), freq="h", tz="UTC")
    return pd.DataFrame({"timestamp": ts, "open": closes, "high": highs, "low": lows, "close": closes})


def test_long_leg_is_lowest_low_since_the_window_high():
    # Peak high 120 at index 3, then pullback down to 104 (index 6), recovering.
    highs = [101, 105, 110, 120, 115, 110, 108, 111, 113]
    lows = [99, 100, 104, 112, 108, 105, 104, 106, 109]
    leg = pullback_leg(_df(highs, lows), "LONG", window=30)
    assert leg["trend_extreme"] == 120
    assert leg["pullback_extreme"] == 104
    assert leg["bars_since_trend_extreme"] == 5


def test_short_leg_is_highest_high_since_the_window_low():
    highs = [110, 106, 102, 95, 100, 104, 105, 101]
    lows = [105, 100, 96, 88, 94, 98, 99, 96]
    leg = pullback_leg(_df(highs, lows), "SHORT", window=30)
    assert leg["trend_extreme"] == 88
    assert leg["pullback_extreme"] == 105


def test_no_leg_when_the_last_bar_is_the_window_extreme():
    # Price is making a new high right now: nothing has pulled back.
    highs = [100, 101, 102, 103, 104]
    lows = [99, 100, 101, 102, 103]
    assert pullback_leg(_df(highs, lows), "LONG", window=30) is None


def test_window_limits_how_far_back_the_trend_extreme_is_searched():
    highs = [200] + [101, 105, 110, 108, 107]
    lows = [190] + [99, 103, 106, 104, 103]
    leg = pullback_leg(_df(highs, lows), "LONG", window=5)  # 200 is outside
    assert leg["trend_extreme"] == 110


def test_geometry_long_sl_and_rr_per_level():
    g = setup_geometry(
        direction="LONG", entry=110.0, atr=2.0,
        leg={"trend_extreme": 120.0, "pullback_extreme": 104.0, "bars_since_trend_extreme": 5,
             "trend_extreme_ts": 0},
        htf_levels=[109.0, 122.0, 134.0], buffer_atr=0.5,
    )
    assert g["stop_loss"] == pytest.approx(103.0)          # 104 − 0.5×2
    assert g["sl_distance_atr"] == pytest.approx(3.5)      # 7 / 2
    # 109 is on the wrong side of entry for a LONG: listed nowhere.
    assert g["targets"] == [
        {"level": 122.0, "rr": pytest.approx(12 / 7)},
        {"level": 134.0, "rr": pytest.approx(24 / 7)},
    ]


def test_geometry_short_mirrors_long():
    g = setup_geometry(
        direction="SHORT", entry=100.0, atr=2.0,
        leg={"trend_extreme": 90.0, "pullback_extreme": 104.0, "bars_since_trend_extreme": 3,
             "trend_extreme_ts": 0},
        htf_levels=[95.0], buffer_atr=0.5,
    )
    assert g["stop_loss"] == pytest.approx(105.0)
    assert g["targets"] == [{"level": 95.0, "rr": pytest.approx(5 / 5)}]


def test_geometry_without_a_leg_has_no_sl_or_rr():
    g = setup_geometry(direction="LONG", entry=110.0, atr=2.0, leg=None,
                       htf_levels=[122.0], buffer_atr=0.5)
    assert g["stop_loss"] is None and g["sl_distance_atr"] is None
    assert g["targets"] == [{"level": 122.0, "rr": None}]


def test_geometry_with_sl_on_the_wrong_side_reports_no_rr():
    # Leg extreme above entry for a LONG (entry below the pullback low):
    # there is no valid stop below entry from this leg.
    g = setup_geometry(
        direction="LONG", entry=100.0, atr=2.0,
        leg={"trend_extreme": 120.0, "pullback_extreme": 105.0, "bars_since_trend_extreme": 2,
             "trend_extreme_ts": 0},
        htf_levels=[122.0], buffer_atr=0.5,
    )
    assert g["stop_loss"] is None
    assert g["targets"] == [{"level": 122.0, "rr": None}]


def test_snapshot_carries_geometry_for_the_htf_trend_direction():
    from datetime import datetime, timezone

    from shared.config import load_config
    from tests.test_market import FakeExchange, _rows
    from toolkit.market import build_snapshot

    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    # Steady uptrend: HTF EMA order is bullish -> LONG geometry; the last
    # bar is the window high, so there is no pullback leg (stop_loss None).
    rows = _rows(120, int(now.timestamp() * 1000) - 120 * hour_ms, hour_ms)
    cfg = load_config("config/config.yaml")
    snap = build_snapshot(FakeExchange(rows), "BTC/USDT:USDT", cfg, now=now)
    geo = snap["setup_geometry"]
    assert geo["direction"] == "LONG"
    assert geo["entry_reference"] == snap["timeframes"]["ltf"]["last_close"]
    assert geo["pullback_leg"] is None and geo["stop_loss"] is None
    assert geo["params"] == {
        "leg_lookback_bars": cfg.setup_geometry.leg_lookback_bars,
        "sl_buffer_atr": cfg.setup_geometry.sl_buffer_atr,
    }


def test_snapshot_geometry_is_null_without_an_htf_ema_order():
    from datetime import datetime, timezone

    from shared.config import load_config
    from tests.test_market import FakeExchange
    from toolkit.market import build_snapshot

    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    start = int(now.timestamp() * 1000) - 120 * hour_ms
    flat = [[start + i * hour_ms, 100.0, 101.0, 99.0, 100.0, 1.0] for i in range(120)]
    snap = build_snapshot(FakeExchange(flat), "BTC/USDT:USDT", load_config("config/config.yaml"), now=now)
    assert snap["setup_geometry"] is None


def test_htf_levels_use_the_configured_swing_lookback():
    from shared.config import load_config
    from toolkit.market import _summarize_timeframe

    cfg = load_config("config/config.yaml")
    # Two highs above the close: 130 is a swing over ±2 bars but not over ±8.
    highs = [100] * 10 + [110, 130, 110] + [100] * 3 + [150] + [100] * 10
    lows = [h - 5 for h in highs]
    df = _df(highs, lows, closes=[95.0] * len(highs))
    cfg.setup_geometry.htf_level_swing_lookback = 2
    assert 130 in _summarize_timeframe(df, cfg, level_lookback=2)["resistance_levels"]
    assert 130 not in _summarize_timeframe(df, cfg, level_lookback=8)["resistance_levels"]
