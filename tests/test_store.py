import pytest

from shared.schemas import Direction, SignalPayload
from service.store import SignalStore


def _payload(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return SignalPayload(**base)


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")


def test_save_and_list_open(store):
    store.save(_payload())
    open_signals = store.list_open()
    assert len(open_signals) == 1
    assert open_signals[0].symbol == "BTC/USDT:USDT"
    assert open_signals[0].status == "ACTIVE"


def test_find_by_candle_matches_exact_signal(store):
    saved = store.save(_payload(candle_ts=1_700_000_000))
    found = store.find_by_candle("BTC/USDT:USDT", Direction.LONG, 1_700_000_000)
    assert found is not None
    assert found.id == saved.id


def test_find_by_candle_misses_different_candle(store):
    store.save(_payload(candle_ts=1_700_000_000))
    found = store.find_by_candle("BTC/USDT:USDT", Direction.LONG, 1_700_003_600)
    assert found is None


def test_count_active_counts_saved_signals(store):
    store.save(_payload(candle_ts=1))
    store.save(_payload(candle_ts=2, symbol="ETH/USDT:USDT"))
    assert store.count_active() == 2
