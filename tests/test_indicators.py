import pandas as pd
import pytest

from toolkit.indicators import adx, ema, rsi, atr, swing_highs, swing_lows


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


def test_adx_of_a_known_series():
    # period 2, by hand. +DM 1, 0, 3, 0; -DM 0, 2, 0, 1; the ranges as in `tr`
    df = pd.DataFrame({"high": [10.0, 11, 10, 13, 12.5], "low": [8.0, 9, 7, 9, 8], "close": [9.0, 10, 8, 12, 9]})
    tr, plus, minus = [2, 2, 3, 5, 4.5], [0, 1, 0, 3, 0], [0, 0, 2, 0, 1]
    a, p, m, dx = 2.0, 0.0, 0.0, []
    for i in range(1, 5):
        a, p, m = (a + tr[i]) / 2, (p + plus[i]) / 2, (m + minus[i]) / 2
        dx.append(100 * abs(p - m) / (p + m))
    want = dx[0]
    for x in dx[1:]:
        want = (want + x) / 2
    got = adx(df, period=2)
    assert got.isna().tolist() == [True] * 4 + [False] and got.iloc[-1] == pytest.approx(want)


def test_adx_of_a_straight_trend_is_100_either_way():
    up = pd.Series(range(1, 60), dtype=float)
    for s in (up, 100 - up):
        assert adx(pd.DataFrame({"high": s + 1, "low": s - 1, "close": s}), 14).iloc[-1] == pytest.approx(100)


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
