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


def test_mark_notified_updates_flag(store):
    record = store.save(_payload())
    assert record.telegram_notified is False  # default

    store.mark_notified(record.id, True)
    [reloaded] = store.list_all()
    assert reloaded.telegram_notified is True


def test_record_agent_run_accepted_and_rejected(store):
    store.record_agent_run("BTC/USDT:USDT", "trend-pullback", "ACCEPTED", signal_id=1)
    store.record_agent_run("ETH/USDT:USDT", "trend-pullback", "REJECTED", errors=["rr_below_min"])

    runs = store.list_agent_runs()
    assert len(runs) == 2
    accepted = next(r for r in runs if r.outcome == "ACCEPTED")
    rejected = next(r for r in runs if r.outcome == "REJECTED")
    assert accepted.signal_id == 1
    assert rejected.errors == ["rr_below_min"]


def test_list_agent_runs_filters_by_symbol_and_method(store):
    store.record_agent_run("BTC/USDT:USDT", "trend-pullback", "ACCEPTED", signal_id=1)
    store.record_agent_run("BTC/USDT:USDT", "smc-liquidity", "REJECTED", errors=["rr_below_min"])
    store.record_agent_run("ETH/USDT:USDT", "trend-pullback", "NO_SETUP", summary="sideway")

    [run] = store.list_agent_runs(symbol="BTC/USDT:USDT", method="trend-pullback")
    assert run.outcome == "ACCEPTED"


def test_list_agent_runs_orders_most_recent_first_and_respects_limit(store):
    # Agent reads this as "recent history" — latest conclusion must come
    # first, and the caller must be able to cap how far back it looks.
    for i in range(3):
        store.record_agent_run("BTC/USDT:USDT", "trend-pullback", "NO_SETUP", summary=f"run {i}")

    runs = store.list_agent_runs(symbol="BTC/USDT:USDT", method="trend-pullback", limit=2)
    assert len(runs) == 2
    assert runs[0].summary == "run 2"
    assert runs[1].summary == "run 1"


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


def test_store_adds_missing_columns_to_a_pre_existing_signals_table(tmp_path):
    # Critical #2 (final review): SignalStore.__init__ chỉ chạy create_all,
    # vốn chỉ tạo BẢNG còn thiếu, không tự thêm CỘT còn thiếu trên bảng đã
    # tồn tại — mở một signals.db có từ trước khi closed_at/outcome_rr được
    # thêm vào (ví dụ DB thật trên VPS, hoặc Docker volume cũ) sẽ crash ngay
    # ở list_open()/list_all() với "no such column". Dựng một bảng "cũ"
    # (thiếu 2 cột) bằng tay rồi mở SignalStore vào đúng file đó — phải tự
    # thêm cột, không crash.
    import sqlite3

    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol VARCHAR NOT NULL,
            direction VARCHAR NOT NULL,
            entry FLOAT NOT NULL,
            stop_loss FLOAT NOT NULL,
            take_profits JSON NOT NULL,
            rr FLOAT NOT NULL,
            confidence FLOAT NOT NULL,
            reasons JSON NOT NULL,
            method VARCHAR NOT NULL,
            htf VARCHAR NOT NULL,
            ltf VARCHAR NOT NULL,
            candle_ts INTEGER NOT NULL,
            status VARCHAR NOT NULL,
            created_at DATETIME
        )
        """
    )
    conn.execute(
        "INSERT INTO signals (symbol, direction, entry, stop_loss, take_profits, rr, "
        "confidence, reasons, method, htf, ltf, candle_ts, status, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("BTC/USDT:USDT", "LONG", 100.0, 95.0, "[110.0]", 2.0, 0.7, '["legacy"]',
         "trend-pullback", "4h", "1h", 1, "ACTIVE", "2026-01-01 00:00:00+00:00"),
    )
    conn.commit()
    conn.close()

    legacy_store = SignalStore(f"sqlite:///{db_path}")
    [record] = legacy_store.list_all()
    assert record.closed_at is None
    assert record.outcome_rr is None

    legacy_store.close_signal(record.id, "CLOSED_WIN", 2.0, datetime(2026, 1, 2, tzinfo=timezone.utc))
    [updated] = legacy_store.list_all()
    assert updated.status == "CLOSED_WIN"


def test_find_by_candle_can_be_scoped_to_one_method(store):
    store.save(_payload(candle_ts=1_700_000_000))
    assert store.find_by_candle("BTC/USDT:USDT", Direction.LONG, 1_700_000_000, "trend-pullback") is not None
    assert store.find_by_candle("BTC/USDT:USDT", Direction.LONG, 1_700_000_000, "liquidity-sweep") is None


def test_unique_key_is_per_method(store):
    from sqlalchemy.exc import IntegrityError

    store.save(_payload(candle_ts=42))
    store.save(_payload(candle_ts=42, method="liquidity-sweep", ltf="15m"))  # another strategy, same candle
    with pytest.raises(IntegrityError):
        store.save(_payload(candle_ts=42, method="liquidity-sweep", ltf="15m"))


def _old_schema_db(path):
    """A signals.db as created before several methods ran side by side:
    unique (symbol, direction, candle_ts), one row in it."""
    import sqlite3

    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE signals (
        id INTEGER NOT NULL PRIMARY KEY, symbol VARCHAR NOT NULL, direction VARCHAR NOT NULL,
        entry FLOAT NOT NULL, stop_loss FLOAT NOT NULL, take_profits JSON NOT NULL, rr FLOAT NOT NULL,
        confidence FLOAT NOT NULL, reasons JSON NOT NULL, method VARCHAR NOT NULL, htf VARCHAR NOT NULL,
        ltf VARCHAR NOT NULL, candle_ts INTEGER NOT NULL, status VARCHAR NOT NULL, created_at DATETIME,
        telegram_notified BOOLEAN NOT NULL,
        CONSTRAINT uq_signal_candle UNIQUE (symbol, direction, candle_ts))""")
    db.execute("""INSERT INTO signals VALUES (7, 'BTC/USDT:USDT', 'LONG', 100, 99, '[103]', 3, 0.6, '["r"]',
        'trend-pullback', '4h', '1h', 42, 'ACTIVE', '2026-12-01 00:00:00', 1)""")
    db.commit()
    db.close()


def test_old_database_is_migrated_once_and_keeps_its_rows(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    _old_schema_db(path)
    store = SignalStore(f"sqlite:///{path}")
    [row] = store.list_open()
    assert (row.id, row.symbol, row.candle_ts, row.take_profits, row.telegram_notified) == (7, "BTC/USDT:USDT", 42, [103], True)
    ddl = sqlite3.connect(path).execute("SELECT sql FROM sqlite_master WHERE name = 'signals'").fetchone()[0]
    assert "uq_signal_candle_method" in ddl
    # the same candle from another method now fits; a new row gets a fresh id
    other = store.save(_payload(candle_ts=42, method="liquidity-sweep", ltf="15m"))
    assert other.id == 8
    SignalStore(f"sqlite:///{path}")  # reopening is a no-op
    assert len(SignalStore(f"sqlite:///{path}").list_open()) == 2


def test_concurrent_stores_migrate_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "old.db"
    _old_schema_db(path)
    with ThreadPoolExecutor(8) as pool:
        stores = list(pool.map(lambda _: SignalStore(f"sqlite:///{path}"), range(8)))
    assert [r.id for r in stores[0].list_open()] == [7]


def test_every_datetime_comes_back_aware(store):
    r = store.save(_payload())
    now = datetime.now(timezone.utc)
    store.set_excursions(r.id, 1, 0, last_price=1.0, price_at=now, tp1_hit_at=now, be_hit_at=now)
    store.close_signal(r.id, "CLOSED_WIN", 1.0, now)
    got = store.get(r.id)
    for name in ("created_at", "closed_at", "price_at", "tp1_hit_at", "be_hit_at"):
        assert getattr(got, name).tzinfo is not None, name


def test_a_database_without_the_cost_columns_still_opens(tmp_path):
    import sqlite3

    url = f"sqlite:///{tmp_path}/old.db"
    r = SignalStore(url).save(_payload())
    db = sqlite3.connect(tmp_path / "old.db")
    for col in ("fee_r", "funding_r", "net_r"):
        db.execute(f"ALTER TABLE signals DROP COLUMN {col}")
        db.execute("PRAGMA user_version = 0")  # as a database of then
    db.commit()
    db.close()
    assert SignalStore(url).get(r.id).net_r is None
