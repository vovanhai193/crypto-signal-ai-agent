from datetime import datetime, timezone

import pandas as pd
import pytest

from shared.schemas import Direction, SignalPayload
from service.store import SignalStore
from service.tracker import check_signal


def _record(store, **overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=100.0, stop_loss=95.0,
        take_profits=[110.0], rr=2.0, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return store.save(SignalPayload(**base))


def _candles(rows):
    # rows: list of (timestamp, high, low, close)
    return pd.DataFrame(rows, columns=["timestamp", "high", "low", "close"])


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")


def test_tp_hit_closes_as_win(store):
    record = _record(store)
    candles = _candles([(1, 105.0, 99.0, 104.0), (2, 112.0, 103.0, 111.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN"
    assert outcome.outcome_rr == record.rr


def test_sl_hit_closes_as_loss(store):
    record = _record(store)
    candles = _candles([(1, 101.0, 94.0, 96.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_LOSS"
    assert outcome.outcome_rr == -1.0


def test_candle_touching_both_sl_and_tp_counts_as_loss(store):
    # Trọng tâm review: conservative — SL thắng khi cùng một nến chạm cả hai.
    record = _record(store)
    candles = _candles([(1, 115.0, 90.0, 100.0)])  # high vượt TP, low vượt SL, cùng 1 nến
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_LOSS"


def test_neither_hit_and_window_not_elapsed_stays_active(store):
    record = _record(store)
    candles = _candles([(1, 102.0, 98.0, 101.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome is None


def test_neither_hit_after_window_expires_with_mark_to_market_rr(store):
    record = _record(store)  # entry=100, stop_loss=95 -> risk=5
    candles = _candles([(i, 102.0, 98.0, 100.0) for i in range(1, 6)])  # 5 nến, giá đứng yên ở 100
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "EXPIRED"
    assert outcome.outcome_rr == pytest.approx(0.0)  # (100-100)/5 = 0


def test_single_take_profit_does_not_crash(store):
    # Trọng tâm review: take_profits chỉ có 1 phần tử (không có TP2).
    record = _record(store, take_profits=[108.0])
    candles = _candles([(1, 109.0, 99.0, 108.5)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN"


def test_run_tracker_fetches_since_candle_ts_and_closes_in_store(store):
    # Trọng tâm review: tracker chạy trễ (cron trễ, VPS down một lúc) không
    # được bỏ sót nến — run_tracker phải gọi fetch_ohlcv với since đúng bằng
    # candle_ts (tính bằng mili-giây), không phải chỉ lấy N nến gần nhất kể
    # từ "bây giờ". Test này cũng là test duy nhất cho run_tracker — check_signal
    # ở các test trên chỉ test logic thuần, không test đường dây glue thật.
    from service.tracker import run_tracker
    from shared.config import load_config

    record = _record(store, candle_ts=1_700_000_000, stop_loss=95.0, take_profits=[110.0])

    class RecordingExchange:
        def __init__(self):
            self.last_call = None

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.last_call = {"symbol": symbol, "timeframe": timeframe, "since": since, "limit": limit}
            # Một nến chạm SL (low=94 <= stop_loss=95), timestamp (ms) >= since.
            # Cột đúng thứ tự [timestamp, open, high, low, close, volume].
            return [[since + 3_600_000, 101.0, 101.0, 94.0, 96.0, 10.0]]

    exchange = RecordingExchange()
    cfg = load_config("config/config.yaml")
    closed_ids = run_tracker(cfg, store, exchange)

    assert exchange.last_call["since"] == 1_700_000_000 * 1000
    assert closed_ids == [record.id]
    [updated] = store.list_all()
    assert updated.status == "CLOSED_LOSS"


def test_candle_at_candle_ts_itself_is_not_scanned(store):
    # Critical #1 (final review): candle_ts là nến XÁC NHẬN đã đóng TRƯỚC khi
    # entry được đặt — quét luôn nến đó là quét dữ liệu từ trước khi lệnh tồn
    # tại, có thể tạo loss giả có hệ thống (SL thường đặt ngay dưới/trên vùng
    # mà chính nến xác nhận đã chạm). run_tracker phải loại trừ đúng nến tại
    # candle_ts, chỉ quét nến sau nó.
    from service.tracker import run_tracker
    from shared.config import load_config

    record = _record(store, candle_ts=1_700_000_000, stop_loss=95.0, take_profits=[110.0])

    class RecordingExchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            # Nến đúng tại candle_ts (timestamp == since) chạm SL — phải bị
            # loại trừ khỏi vùng quét. Không có nến nào khác sau đó.
            return [[since, 101.0, 101.0, 94.0, 96.0, 10.0]]

    cfg = load_config("config/config.yaml")
    closed_ids = run_tracker(cfg, store, RecordingExchange())

    assert closed_ids == []
    [updated] = store.list_all()
    assert updated.status == "ACTIVE"


def test_check_signal_window_is_bounded_regardless_of_candles_passed_in():
    # Important #3 (final review): nếu tracker chạy trễ và được đưa nhiều nến
    # hơn expire_after_bars, kết quả phải GIỐNG như khi chạy đúng giờ — không
    # được quét vượt quá cửa sổ expire_after_bars, nếu không việc đóng signal
    # thành EXPIRED hay CLOSED_LOSS sẽ phụ thuộc vào uptime của cron.
    from service.store import SignalStore
    tmp_store = SignalStore("sqlite:///:memory:")
    record = _record(tmp_store)  # entry=100, stop_loss=95, take_profits=[110]
    rows = [(i, 102.0, 98.0, 100.0) for i in range(1, 6)]       # 5 nến đầu: không chạm gì
    rows.append((8, 102.0, 94.0, 96.0))                          # nến thứ 6: chạm SL (94<=95), NGOÀI cửa sổ 5 nến
    rows.append((9, 102.0, 98.0, 100.0))
    candles = _candles(rows)
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "EXPIRED"
    assert outcome.outcome_rr == pytest.approx(0.0)


def test_win_outcome_rr_is_recomputed_from_geometry_not_the_claimed_rr(store):
    # Important #4 (final review): claimed rr có thể lệch tới 10% so với hình
    # học thật (dung sai của validate.py lúc tạo signal) — outcome_rr của một
    # WIN phải dùng đúng hình học (reward/risk), không phải con số agent claim.
    record = _record(store, entry=100.0, stop_loss=95.0, take_profits=[110.0], rr=2.2)
    # risk=5, reward=10 -> RR hình học thật = 2.0, lệch ~10% so với claimed rr=2.2.
    candles = _candles([(1, 112.0, 103.0, 111.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN"
    assert outcome.outcome_rr == pytest.approx(2.0)


def test_run_tracker_continues_after_one_symbol_fails(store):
    # Important #6 (final review): một symbol lỗi (vd BadSymbol từ sàn khi
    # delist) không được làm cả lần chạy tracker crash — các signal khác vẫn
    # phải được xử lý đúng, nếu không tracker bị kẹt vĩnh viễn ở cùng 1 lỗi.
    from service.tracker import run_tracker
    from shared.config import load_config

    bad = _record(store, symbol="DOGE/USDT:USDT", candle_ts=1)
    good = _record(store, symbol="BTC/USDT:USDT", candle_ts=1)

    class FlakyExchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if symbol == "DOGE/USDT:USDT":
                raise RuntimeError("ccxt BadSymbol: delisted")
            return [[since + 3_600_000, 101.0, 101.0, 94.0, 96.0, 10.0]]

    cfg = load_config("config/config.yaml")
    closed_ids = run_tracker(cfg, store, FlakyExchange())

    assert closed_ids == [good.id]
    statuses = {r.id: r.status for r in store.list_all()}
    assert statuses[bad.id] == "ACTIVE"
    assert statuses[good.id] == "CLOSED_LOSS"
