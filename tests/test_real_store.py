import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from service.real_store import ActiveTradeExists, RealTradeStore
from service.store import SignalStore
from shared.schemas import Direction, SignalPayload

NOW = datetime(2026, 12, 23, 10, 0, 30, tzinfo=timezone.utc)


def values(signal_id=1, status="PENDING", **over):
    v = dict(signal_id=signal_id, status=status, symbol="SOL/USDT:USDT", direction="LONG", method="trend-pullback",
             ltf="1h", entry=100.0, stop_loss=98.0, take_profits=[104.0, 108.0], risk_usd=20.0, qty=10.0,
             created_at=NOW, expires_at=NOW + timedelta(hours=4), fill_scan_from=NOW)
    v.update(over)
    return v


@pytest.fixture
def signals(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/t.db")


@pytest.fixture
def real(signals):
    return RealTradeStore(signals.engine)


def test_second_active_trade_on_a_signal_is_refused(real):
    first = real.create(**values())
    with pytest.raises(ActiveTradeExists):
        real.create(**values())
    assert real.active_for(1).id == first.id
    real.create(**values(signal_id=2))  # another signal is free


def test_new_trade_allowed_after_cancel(real):
    first = real.create(**values())
    real.update(first.id, first.version, status="CANCELLED")
    second = real.create(**values())
    assert real.active_for(1).id == second.id and len(real.list()) == 2


def test_reopening_a_cancelled_trade_while_another_is_active_is_refused(real):
    first = real.create(**values())
    first = real.update(first.id, first.version, status="CANCELLED")
    real.create(**values())
    with pytest.raises(ActiveTradeExists):
        real.update(first.id, first.version, status="OPEN")
    assert real.get(first.id).status == "CANCELLED"


def test_a_stale_version_writes_nothing(real):
    t = real.create(**values())
    assert t.version == 1
    assert real.update(t.id, 1, stop_loss=97.0).version == 2
    assert real.update(t.id, 1, stop_loss=90.0) is None
    assert real.get(t.id).stop_loss == 97.0


def test_update_of_a_missing_trade_is_none(real):
    assert real.update(99, 1, status="OPEN") is None and real.get(99) is None


def test_list_filters_by_status(real):
    real.create(**values())
    real.create(**values(signal_id=2, status="OPEN"))
    real.create(**values(signal_id=3, status="SKIPPED"))
    assert [t.signal_id for t in real.list(("PENDING", "OPEN"))] == [1, 2]


def test_datetimes_come_back_aware_and_json_lists_start_empty(real):
    t = real.get(real.create(**values()).id)
    assert t.created_at == NOW and t.expires_at.tzinfo is not None and t.filled_at is None
    assert (t.edits, t.exits, t.notified, t.partials_hit) == ([], [], {}, 0)


def test_messages_link_to_a_trade_and_fall_back_to_the_signal(signals, real):
    r = signals.save(SignalPayload(
        symbol="SOL/USDT:USDT", direction=Direction.LONG, entry=100, stop_loss=98, take_profits=[104], rr=2,
        confidence=0.6, reasons=["x"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000))
    signals.mark_notified(r.id, True, message_id=555)
    real.link_message("chat", 700, real_trade_id=3)
    real.link_message("chat", 700, real_trade_id=3)  # a repeat is harmless
    assert real.find_message("chat", 700) == (None, 3)
    assert real.find_message("chat", 555) == (r.id, None)
    assert real.find_message("chat", 1) == (None, None)
    assert real.find_message("other", 700) == (None, None)


def test_wal_is_on(signals):
    with signals.engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"


def test_an_old_database_gains_the_new_tables(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    SignalStore(url)
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("DROP TABLE real_trades")
    db.execute("DROP TABLE telegram_messages")
    db.execute("PRAGMA user_version = 0")  # as a database of then
    db.commit()
    db.close()
    real = RealTradeStore(SignalStore(url).engine)
    real.create(**values())
    with pytest.raises(ActiveTradeExists):
        real.create(**values())
