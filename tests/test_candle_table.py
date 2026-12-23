"""toolkit/candle_table.py — the reviewer's only view of the market."""

from datetime import datetime, timedelta, timezone

import pytest

from toolkit.candle_table import closed_candles, table

AT = datetime(2026, 12, 20, 10, 7, tzinfo=timezone.utc)
HOUR = 3_600_000


class Exchange:
    """Hourly candles since `first`, served like Binance: from `since`, at most `limit`."""

    def __init__(self, count=500, price=100.0, step=0.1):
        end = int(AT.replace(minute=0).timestamp() * 1000) + 3 * HOUR  # also candles after AT
        self.rows = [[end - (count - i) * HOUR, price + i * step, price + i * step + 2 * step, price + i * step - 2 * step,
                      price + (i + 1) * step, 10.0 + i % 3] for i in range(count)]

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        return [r for r in self.rows if since is None or r[0] >= since][:limit]


def test_nothing_after_the_moment_of_the_signal_is_seen():
    df = closed_candles(Exchange(), "X", "1h", 120, AT)
    assert len(df) == 120
    assert df["timestamp"].iloc[-1].to_pydatetime() == datetime(2026, 12, 20, 9, tzinfo=timezone.utc)
    assert df["atr"].notna().all()


def test_a_young_coin_gives_the_candles_it_has():
    df = closed_candles(Exchange(count=30), "X", "1h", 120, AT)
    assert 20 < len(df) < 30 and "-1 " in table(df)


def test_no_candles_is_an_error_not_an_empty_table():
    with pytest.raises(ValueError):
        closed_candles(Exchange(count=0), "X", "1h", 120, AT)


def test_rows_are_numbered_back_from_the_newest_with_relative_volume():
    df = closed_candles(Exchange(), "X", "1h", 6, AT)
    lines = table(df).splitlines()
    assert lines[0].split() == ["nến", "O", "H", "L", "C", "KL"] and len(lines) == 7
    assert [l.split()[0] for l in lines[1:]] == ["-6", "-5", "-4", "-3", "-2", "-1"]
    volumes = [float(l.split()[5]) for l in lines[1:]]
    assert sum(volumes) / 6 == pytest.approx(1, abs=0.02)
    assert not any(str(y) in table(df) for y in (2026, "10:07"))


def test_tiny_prices_stay_distinguishable():
    df = closed_candles(Exchange(price=0.00001234, step=0.00000001), "X", "1h", 10, AT)
    closes = [l.split()[4] for l in table(df).splitlines()[1:]]
    assert len(set(closes)) == 10 and not any("e" in c for c in closes)
