import pandas as pd
import pytest

from toolkit.indicators import ema, rsi, atr, swing_highs, swing_lows


def test_ema_of_constant_series_is_constant():
    s = pd.Series([5.0] * 20)
    result = ema(s, period=5).dropna()
    assert (result == 5.0).all()


def test_ema_responds_less_than_full_step():
    s = pd.Series([0.0] * 10 + [10.0] * 10)
    result = ema(s, period=5)
    assert 0.0 < result.iloc[10] < 10.0


def test_rsi_all_gains_is_100():
    s = pd.Series(range(1, 21), dtype=float)   # strictly increasing, no losses
    result = rsi(s, period=14)
    assert result.iloc[-1] == pytest.approx(100.0)


def test_rsi_all_losses_is_0():
    s = pd.Series(range(20, 0, -1), dtype=float)   # strictly decreasing, no gains
    result = rsi(s, period=14)
    assert result.iloc[-1] == pytest.approx(0.0)


def test_atr_constant_true_range():
    n = 20
    df = pd.DataFrame({
        "high": [101.0] * n, "low": [99.0] * n, "close": [100.0] * n,
    })
    result = atr(df, period=14).dropna()
    assert result.iloc[-1] == pytest.approx(2.0, abs=0.01)


def test_swing_high_detected_at_single_peak():
    s = pd.Series([1, 2, 3, 5, 3, 2, 1], dtype=float)
    result = swing_highs(s, lookback=2)
    assert bool(result.iloc[3]) is True
    assert bool(result.iloc[2]) is False
    assert bool(result.iloc[4]) is False


def test_swing_low_detected_at_single_trough():
    s = pd.Series([5, 4, 3, 1, 3, 4, 5], dtype=float)
    result = swing_lows(s, lookback=2)
    assert bool(result.iloc[3]) is True
