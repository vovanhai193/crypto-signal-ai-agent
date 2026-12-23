"""Candles as text for the Trade Reviewer (scripts/chart_review.py): closed
candles up to one moment, numbered back from the newest. Raw prices and volume
only; the reading is the reviewer's."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pandas as pd

from toolkit.binance_client import _timeframe_to_ms, fetch_ohlcv
from toolkit.indicators import atr

_ATR_PERIOD = 14
_WARMUP = 30  # extra candles so the ATR of the first row shown exists


def closed_candles(exchange, symbol: str, timeframe: str, bars: int, at: datetime) -> pd.DataFrame:
    """The last `bars` candles closed by `at` (fewer for a young coin), with
    their ATR14 as column `atr`."""
    step = timedelta(milliseconds=_timeframe_to_ms(timeframe))
    wanted = bars + _WARMUP
    since = int((at - step * (wanted + 1)).timestamp() * 1000)
    df = fetch_ohlcv(exchange, symbol, timeframe, limit=wanted + 2, since=since, now=at)
    if df.empty:
        raise ValueError(f"không có nến {timeframe} của {symbol} trước {at.isoformat()}")
    df["atr"] = atr(df, _ATR_PERIOD)
    return df.tail(bars).reset_index(drop=True)


def _decimals(df: pd.DataFrame) -> int:
    """Enough to see a hundredth of a normal candle."""
    size = float((df["high"] - df["low"]).median()) or float(df["close"].iloc[-1]) * 0.001
    return max(0, 2 - math.floor(math.log10(size)))


def table(df: pd.DataFrame) -> str:
    nd = _decimals(df)
    mean_volume = float(df["volume"].mean()) or 1.0
    n = len(df)
    lines = ["nến O H L C KL"]
    for i, row in enumerate(df.itertuples(index=False)):
        prices = " ".join(f"{p:.{nd}f}" for p in (row.open, row.high, row.low, row.close))
        lines.append(f"{i - n} {prices} {row.volume / mean_volume:.2f}")
    return "\n".join(lines)
