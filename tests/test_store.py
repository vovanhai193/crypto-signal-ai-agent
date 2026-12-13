from datetime import datetime, timezone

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


def test_list_open_info_returns_timezone_aware_opened_at(store):
    # Regression: SQLite drops tzinfo through DateTime(timezone=True), so a
    # created_at round-tripped through the DB came back naive — crashing
    # validate_signal's aware-datetime subtraction the moment a prior signal
    # actually existed (caught only by the Docker end-to-end smoke test, not
    # by any test using a synthetic OpenSignalInfo or an empty open_signals
    # list). See ledger "Task 12: debugged via systematic-debugging".
    store.save(_payload())
    info = store.list_open_info()
    assert len(info) == 1
    assert info[0].opened_at.tzinfo is not None


def test_list_open_returns_timezone_aware_created_at(store):
    # Regression (final review, Important #11): the naive-datetime fix from
    # Task 12 was applied only in list_open_info(); GET /signals serializes
    # list_open()'s records directly, so its created_at stayed naive. Fixed
    # at the boundary where the bug actually enters (the DB round-trip
    # inside list_open()), so every consumer gets an aware datetime.
    store.save(_payload())
    records = store.list_open()
    assert records[0].created_at.tzinfo is not None


def test_concurrent_identical_signal_raises_integrity_error(store):
    # Regression (final review, Important #8): two POSTs for the same
    # (symbol, direction, candle_ts) that both miss the find_by_candle
    # check (a real network-retry race) must not silently create two rows.
    from sqlalchemy.exc import IntegrityError

    store.save(_payload(candle_ts=42))
    with pytest.raises(IntegrityError):
        store.save(_payload(candle_ts=42))


def test_close_signal_updates_status_rr_and_closed_at(store):
    saved = store.save(_payload())
    closed_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    store.close_signal(saved.id, "CLOSED_WIN", 1.5, closed_at)
    [record] = store.list_all()
    assert record.status == "CLOSED_WIN"
    assert record.outcome_rr == 1.5
    assert record.closed_at == closed_at


def test_list_all_includes_closed_and_active(store):
    a = store.save(_payload(candle_ts=1))
    b = store.save(_payload(candle_ts=2, symbol="ETH/USDT:USDT"))
    store.close_signal(a.id, "CLOSED_LOSS", -1.0, datetime(2026, 1, 1, tzinfo=timezone.utc))
    all_records = store.list_all()
    assert {r.id for r in all_records} == {a.id, b.id}
    assert len(store.list_all(status="ACTIVE")) == 1


def test_closed_at_is_timezone_aware_after_round_trip(store):
    # Cùng lớp lỗi với Task 12 của Phase 0 (SQLite làm mất tzinfo) — lần này
    # phải đúng ngay từ đầu cho cột closed_at mới thêm, không lặp lại lỗi.
    saved = store.save(_payload())
    store.close_signal(saved.id, "CLOSED_WIN", 1.0, datetime(2026, 1, 1, tzinfo=timezone.utc))
    [record] = store.list_all()
    assert record.closed_at.tzinfo is not None
