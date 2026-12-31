"""Self-implemented technical indicators.

Hand-rolled instead of pandas-ta: pandas-ta==0.3.14b breaks under numpy>=2
(`from numpy import NaN`). Each function here is pure and testable against a
known price sequence.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential moving average."""
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int) -> pd.Series:
    """Relative Strength Index (Wilder smoothing).

    Guards the zero-average-loss case to yield exactly 100 instead of a
    division error (RS = avg_gain / avg_loss is undefined when avg_loss == 0,
    but the correct RSI there is 100 — all movement in the window was gains).
    """
    delta = series.diff()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)

    avg_gain = gains.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss
    result = 100.0 - (100.0 / (1.0 + rs))
    # avg_loss == 0: no losses in the smoothed window -> RSI is 100, not NaN/inf.
    result = result.where(avg_loss != 0.0, 100.0)
    # avg_gain == 0 and avg_loss == 0 (flat series) -> no movement at all; conventionally 0.
    result = result.where(~((avg_gain == 0.0) & (avg_loss == 0.0)), 0.0)
    return result


def atr(df: pd.DataFrame, period: int) -> pd.Series:
    """Average True Range (Wilder smoothing) from high/low/close columns."""
    prev_close = df["close"].shift(1)
    true_range = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def adx(df: pd.DataFrame, period: int) -> pd.Series:
    """Average Directional Index (Wilder): how strong a trend is, either way.
    NaN for the first 2 x period bars."""
    def smooth(x: pd.Series, least: int) -> pd.Series:
        return x.ewm(alpha=1.0 / period, adjust=False, min_periods=least).mean()

    up, down = df["high"].diff(), -df["low"].diff()
    true_range = atr(df, period)
    plus = 100 * smooth(up.where((up > down) & (up > 0), 0.0), period) / true_range
    minus = 100 * smooth(down.where((down > up) & (down > 0), 0.0), period) / true_range
    return smooth(100 * (plus - minus).abs() / (plus + minus), 2 * period)


def _rolling_extreme_mask(series: pd.Series, lookback: int, mode: str) -> pd.Series:
    """True where a point is the strict local max/min in a centered window."""
    window = 2 * lookback + 1
    values = series.to_numpy(dtype=float)
    n = len(values)
    out = np.zeros(n, dtype=bool)
    for i in range(lookback, n - lookback):
        neighborhood = values[i - lookback : i + lookback + 1]
        center = values[i]
        if mode == "high":
            out[i] = center == neighborhood.max() and (neighborhood == center).sum() == 1
        else:
            out[i] = center == neighborhood.min() and (neighborhood == center).sum() == 1
    return pd.Series(out, index=series.index)


def swing_highs(series: pd.Series, lookback: int) -> pd.Series:
    """Boolean mask: True where the point is a local high over +/- lookback bars."""
    return _rolling_extreme_mask(series, lookback, mode="high")


def swing_lows(series: pd.Series, lookback: int) -> pd.Series:
    """Boolean mask: True where the point is a local low over +/- lookback bars."""
    return _rolling_extreme_mask(series, lookback, mode="low")
