"""liquidity-sweep live facts (toolkit/sweep.py) on a hand-built chart: an H4
swing high at 110, an H1 bar that wicks to 110.3 and closes back at 109.5,
then an M15 close below the last M15 swing low (CHoCH)."""

import numpy as np
import pandas as pd
import pytest

from shared.config import load_config
from toolkit import sweep as S
from toolkit.liquidity import H1_MS, H4_MS, M15_MS

T0 = 1_700_000_000_000 // H4_MS * H4_MS


def frame(highs, lows, closes, step, t0):
    highs, lows, closes = (np.asarray(x, float) for x in (highs, lows, closes))
    opens = np.concatenate([[closes[0]], closes[:-1]])
    return pd.DataFrame({"ts": t0 + step * np.arange(len(highs)), "open": opens, "high": highs,
                         "low": lows, "close": closes, "volume": 100.0})


def mirror(df):
    """Upside down around 100 (prices stay positive for the ATR% band)."""
    return df.assign(open=200 - df.open, high=200 - df.low, low=200 - df.high, close=200 - df.close)


@pytest.fixture
def cfg():
    """config.yaml with the stop and targets from before docs/strategies-review.md
    (the review's rules: tests/test_review_sweep.py)."""
    c = load_config()
    return c.model_copy(update={"liquidity": c.liquidity.model_copy(update={"sl_min_atr": None, "tp1_r": None})})


def chart(choch=True):
    h4_highs = [100, 101, 102, 103, 104, 110, 104, 103, 102, 101, 100, 99, 99, 99, 99]
    h4_lows = [h - 1.5 for h in h4_highs]
    h4_lows[6] = 95.0  # an opposite pool (swing low) for the target
    h4 = frame(h4_highs, h4_lows, [h - 0.7 for h in h4_highs], H4_MS, T0)
    confirmed = T0 + 11 * H4_MS
    h1_highs = [105.0] * 18 + [110.3, 109.0]
    h1_closes = [104.0] * 18 + [109.5, 107.5]
    h1 = frame(h1_highs, [c - 1 for c in h1_closes], h1_closes, H1_MS, confirmed)
    sweep_end = confirmed + 19 * H1_MS
    m15_highs = [105, 106, 105.5, 107, 108, 109, 110.3, 109.5, 109, 108.5, 107.5, 106]
    m15_lows = [104.6, 105, 104.5, 106, 107, 108, 109, 108.5, 108, 107, 106.5, 105]
    m15_closes = [105, 105.5, 105, 106.5, 107.5, 108.5, 109, 109, 108.5, 107.5, 106, 105.5]
    if choch:
        m15_lows[-1], m15_closes[-1] = 103.5, 104.0
    m15 = frame(m15_highs, m15_lows, m15_closes, M15_MS, sweep_end - 8 * M15_MS)
    return h4, h1, m15


def test_screen_keeps_a_fresh_choch(cfg):
    c = S.screen_symbol("X/USDT:USDT", *chart(), cfg)
    assert c is not None and c.direction == "SHORT" and c.pool_level == 110
    assert c.sweep_number == 1


def test_screen_drops_without_choch(cfg):
    assert S.screen_symbol("X/USDT:USDT", *chart(choch=False), cfg) is None


def test_screen_long_is_the_mirror(cfg):
    h4, h1, m15 = (mirror(x) for x in chart())
    c = S.screen_symbol("X/USDT:USDT", h4, h1, m15, cfg)
    assert c is not None and c.direction == "LONG" and c.pool_level == 90


def test_screen_drops_a_stale_choch(cfg):
    h4, h1, m15 = chart()
    later = frame([104.5] * 3, [103.8] * 3, [104.2] * 3, M15_MS, int(m15.ts.iloc[-1]) + M15_MS)
    assert S.screen_symbol("X/USDT:USDT", h4, h1, pd.concat([m15, later], ignore_index=True), cfg) is None


def test_geometry_short(cfg):
    h4, h1, m15 = chart()
    [setup] = [s for s in S.latest_setups(h4, h1, m15, cfg) if s["choch"] is not None]
    g = S.sweep_geometry(setup, h4, h1, m15, cfg)
    assert g["direction"] == "SHORT" and g["entry_reference"] == 104.0
    assert g["cluster_extreme"] == 110.3
    assert g["stop_loss"] > 110.3  # beyond the wick by sl_buffer_atr x ATR H1
    risk = g["stop_loss"] - g["entry_reference"]
    assert g["targets"][0]["level"] == 95.0
    assert g["targets"][0]["rr"] == pytest.approx((104.0 - 95.0) / risk, abs=1e-3)
    assert g["take_profits"] == [95.0] and g["candle_ts"] == int(m15.ts.iloc[-1]) // 1000


def test_geometry_long_mirror(cfg):
    h4, h1, m15 = (mirror(x) for x in chart())
    [setup] = [s for s in S.latest_setups(h4, h1, m15, cfg) if s["choch"] is not None]
    g = S.sweep_geometry(setup, h4, h1, m15, cfg)
    assert g["direction"] == "LONG" and g["entry_reference"] == 96.0
    assert g["stop_loss"] < 89.7 and g["take_profits"] == [105.0]


def test_with_ts_from_fetch_ohlcv_frames():
    df = pd.DataFrame({"timestamp": pd.to_datetime([1_700_000_000_000], unit="ms", utc=True),
                       "open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [1.0]})
    assert S._with_ts(df)["ts"].tolist() == [1_700_000_000_000]


@pytest.mark.parametrize("flip", [False, True])
def test_closed_back_beyond_pool_after_the_choch(cfg, flip):
    h4, h1, m15 = chart()
    back = frame([111.0], [104.0], [110.5], M15_MS, int(m15.ts.iloc[-1]) + M15_MS)  # closes above pool 110
    stay = frame([106.0], [104.0], [105.0], M15_MS, int(m15.ts.iloc[-1]) + M15_MS)
    m15b, m15s = (pd.concat([m15, x], ignore_index=True) for x in (back, stay))
    if flip:
        h4, h1, m15b, m15s = (mirror(x) for x in (h4, h1, m15b, m15s))
    for m, expected in ((m15b, True), (m15s, False)):
        [setup] = [s for s in S.latest_setups(h4, h1, m, cfg) if s["choch"] is not None]
        assert S.closed_back_beyond_pool(m, setup) is expected
