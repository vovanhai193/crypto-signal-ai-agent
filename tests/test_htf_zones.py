import numpy as np
import pandas as pd
import pytest

from shared.config import D1ZonesConfig
from toolkit.htf_zones import d1_zone_facts
from toolkit.indicators import atr

CFG = D1ZonesConfig()
ATR_P = 14


def frame(waypoints, leg=10, pad=0.5):
    """Piecewise-linear close path through `waypoints` (`leg` bars per segment);
    high/low = close +/- pad, so swings sit at the waypoints."""
    closes = [waypoints[0]]
    for a, b in zip(waypoints, waypoints[1:]):
        closes += list(np.linspace(a, b, leg + 1)[1:])
    c = np.array(closes, dtype=float)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=len(c), freq="D", tz="UTC"),
            "open": c,
            "high": c + pad,
            "low": c - pad,
            "close": c,
            "volume": 1.0,
        }
    )


def atr_of(d1):
    return float(atr(d1, ATR_P).iloc[-1])


# Downtrend: peaks 120 > 115 > 108 (lower highs), troughs 105 > 95 > 90. Ends 96, below EMA50.
DOWN = [100, 120, 105, 115, 95, 108, 90, 96]
LH = 108.5  # high of the last swing high


def facts(d1, entry, direction="LONG", cfg=CFG):
    return d1_zone_facts(d1, direction, entry, cfg, ATR_P)


def test_downtrend_entry_at_lower_high_is_blocked():
    d1 = frame(DOWN)
    f = facts(d1, LH - 0.1 * atr_of(d1))
    assert f["counter_trend"] is True
    assert f["blocked"] is True
    assert f["nearest"]["type"] == "lower_high"


def test_entry_just_above_lower_high_is_blocked():
    d1 = frame(DOWN)
    f = facts(d1, LH + 0.2 * atr_of(d1))
    assert f["blocked"] is True


def test_downtrend_entry_far_below_zone_not_blocked():
    d1 = frame(DOWN)
    f = facts(d1, LH - 1.0 * atr_of(d1))
    assert f["counter_trend"] is True
    assert f["blocked"] is False
    assert f["nearest"]["distance_atr"] == pytest.approx(1.0, abs=0.05)


def test_broken_support_counts():
    # Old swing low at 100 (never closed above since), broken by a drop to 80; price only nudges back to 99.8, below
    # that level + tolerance (no close beyond), entry 0.2 ATR under it.
    d1 = frame([200, 100, 100.1, 80, 90, 80, 99.8])
    level = 99.5  # low of the swing-low bar (close 100 - pad)
    f = facts(d1, level - 0.2 * atr_of(d1))
    assert f["counter_trend"] is True
    assert any(z["type"] == "broken_support" for z in f["zones"])
    assert f["blocked"] is True
    assert f["nearest"]["type"] == "broken_support"


def test_uptrend_near_high_not_blocked():
    up = [80, 90, 85, 100, 95, 112, 106, 125, 118, 130]
    d1 = frame(up)
    high = float(d1["high"].max())
    f = facts(d1, high - 0.05 * atr_of(d1))
    assert f["counter_trend"] is False
    assert f["blocked"] is False


def test_short_mirror():
    d1 = frame(DOWN)
    pivot = 200.0
    m = d1.copy()
    m["high"], m["low"] = pivot - d1["low"], pivot - d1["high"]
    m["close"] = pivot - d1["close"]
    m["open"] = pivot - d1["open"]
    entry = pivot - (LH - 0.1 * atr_of(d1))
    f = facts(m, entry, direction="SHORT")
    assert f["counter_trend"] is True
    assert f["blocked"] is True
    assert f["nearest"]["type"] == "lower_high"
    assert f["nearest"]["level"] == pytest.approx(pivot - LH)


def test_unconfirmed_swing_ignored():
    # Highest high sits 2 bars from the end: not confirmed (swing=3), so it is not a lower_high.
    d1 = frame([120, 100, 112, 90, 100, 85], leg=10)
    d1.loc[len(d1) - 3, "high"] = 125.0
    f = facts(d1, 110.0, cfg=D1ZonesConfig(zone_types=["lower_high"]))
    assert all(z["type"] != "lower_high" or z["level"] != 125.0 for z in f["zones"])
    assert f["zones"] == [] or all(z["level"] < 125.0 for z in f["zones"])


def test_zone_broken_by_close_not_blocked():
    # Lower high at 108.5, then a later close 0.6 ATR above it: that level is gone.
    d1 = frame(DOWN)
    a = atr_of(d1)
    d1.loc[len(d1) - 1, "close"] = LH + 0.6 * a
    d1.loc[len(d1) - 1, "high"] = LH + 0.6 * a + 0.5
    assert all(z["type"] != "lower_high" for z in facts(d1, LH - 0.1 * a)["zones"])


def test_counter_trend_setting():
    # Rising structure (HH/HL) but a final plunge below EMA50.
    d1 = frame([80, 100, 90, 110, 100, 120, 110, 130, 119, 119, 119, 60, 58])
    ema_only = facts(d1, 100.0, cfg=D1ZonesConfig(counter_trend="ema50"))
    struct = facts(d1, 100.0, cfg=D1ZonesConfig(counter_trend="structure"))
    any_ = facts(d1, 100.0, cfg=D1ZonesConfig(counter_trend="any"))
    assert "below_ema50" in any_["counter_reasons"]
    assert ema_only["counter_trend"] is True
    assert any_["counter_trend"] is True
    assert struct["counter_trend"] is False


def test_short_history_never_blocks():
    d1 = frame([100, 110, 100], leg=15)  # 31 bars
    assert len(d1) < 50
    for data in (d1, None):
        f = facts(data, 105.0)
        assert f["counter_trend"] is None
        assert f["blocked"] is False


def test_broken_support_survives_earlier_closes_above():
    # Price closed well above the low (130) before breaking it, then came back: still a zone.
    d1 = frame([200, 100, 130, 80, 90, 80, 99.8])
    f = facts(d1, 99.5 - 0.2 * atr_of(d1))
    assert any(z["type"] == "broken_support" and z["level"] == pytest.approx(99.5) for z in f["zones"])
    assert f["blocked"] is True


def test_broken_support_reclaimed_after_break_dropped():
    d1 = frame([200, 100, 130, 80, 90, 80, 99.8])
    a = atr_of(d1)
    d1.loc[len(d1) - 1, "close"] = 99.5 + 0.6 * a
    d1.loc[len(d1) - 1, "high"] = 99.5 + 0.6 * a + 0.5
    assert all(z["level"] != pytest.approx(99.5) for z in facts(d1, 99.5)["zones"])


def test_entry_above_ema50_not_blocked():
    from toolkit.indicators import ema

    d1 = frame(DOWN)
    e = float(ema(d1["close"], 50).iloc[-1])
    f = facts(d1, e + 0.15 * atr_of(d1), cfg=D1ZonesConfig(zone_types=["ema50"]))
    assert f["counter_trend"] is True
    assert f["zones"] == []
    assert f["nearest"] is None
    assert f["blocked"] is False
    below = facts(d1, e - 0.15 * atr_of(d1), cfg=D1ZonesConfig(zone_types=["ema50"]))
    assert below["blocked"] is True
