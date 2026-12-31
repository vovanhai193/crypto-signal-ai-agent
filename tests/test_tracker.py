from datetime import datetime, timezone

import pandas as pd
import pytest

from shared.schemas import Direction, SignalPayload
from service.store import SignalStore
from service.tracker import check_signal

pytestmark = pytest.mark.usefixtures("sent_as_a_candle_opens")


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


def _recent_candle_ts(cfg):
    # Nến LTF vừa đóng gần nhất (epoch giây) — như candle_ts thật lúc agent ra
    # signal, để cửa sổ expire_after_bars còn mở so với created_at = bây giờ.
    from toolkit.binance_client import _timeframe_to_ms
    ltf_ms = _timeframe_to_ms(cfg.timeframes.presets[cfg.timeframes.active].ltf)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    return ((now_ms // ltf_ms) * ltf_ms - ltf_ms) // 1000


def _sl_hit_on_tracker_tf(cfg, ltf_rows=None):
    # Exchange giả: nến tracker_timeframe (đang chạy) chạm SL; nến LTF trả ltf_rows.
    tf = cfg.signals.tracker_timeframe

    class Exchange:
        def __init__(self):
            self.calls = {}

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.calls[timeframe] = since
            if timeframe == tf:
                return [[since, 101.0, 101.0, 94.0, 96.0, 10.0]]
            return ltf_rows(since) if ltf_rows else []

    return Exchange()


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
    assert (outcome.status, outcome.close_reason) == ("CLOSED_BE", "EXPIRED")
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

    cfg = load_config("config/config.yaml")
    candle_ts = _recent_candle_ts(cfg)
    record = _record(store, candle_ts=candle_ts, stop_loss=95.0, take_profits=[110.0])

    exchange = _sl_hit_on_tracker_tf(cfg)
    closed_ids = run_tracker(cfg, store, exchange)

    ltf = cfg.timeframes.presets[cfg.timeframes.active].ltf
    assert exchange.calls[ltf] == candle_ts * 1000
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

    cfg = load_config("config/config.yaml")

    class RecordingExchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            # Nến LTF đúng tại candle_ts (timestamp == since) chạm SL — phải bị
            # loại trừ khỏi vùng quét. Nến tracker_timeframe (từ created_at)
            # không chạm gì.
            if timeframe == cfg.signals.tracker_timeframe:
                return []
            return [[since, 101.0, 101.0, 94.0, 96.0, 10.0]]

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
    assert (outcome.status, outcome.close_reason) == ("CLOSED_BE", "EXPIRED")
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

    cfg = load_config("config/config.yaml")
    bad = _record(store, symbol="DOGE/USDT:USDT", candle_ts=_recent_candle_ts(cfg))
    good = _record(store, symbol="BTC/USDT:USDT", candle_ts=_recent_candle_ts(cfg))
    inner = _sl_hit_on_tracker_tf(cfg)

    class FlakyExchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if symbol == "DOGE/USDT:USDT":
                raise RuntimeError("ccxt BadSymbol: delisted")
            return inner.fetch_ohlcv(symbol, timeframe, since, limit)

    closed_ids = run_tracker(cfg, store, FlakyExchange())

    assert closed_ids == [good.id]
    statuses = {r.id: r.status for r in store.list_all()}
    assert statuses[bad.id] == "ACTIVE"
    assert statuses[good.id] == "CLOSED_LOSS"


# ---------------------------------------------------------------------------
# Xét chạm SL/TP bằng nến nhỏ (signals.tracker_timeframe, có cả nến đang chạy),
# còn EXPIRED vẫn đếm theo nến LTF đã đóng.
# ---------------------------------------------------------------------------

def test_tp_hit_on_fine_candles_closes_as_win_before_ltf_candle_closes(store):
    # Ca EVAA thật: giá chạm TP trong nến 1h chưa đóng. Nến LTF đã đóng không
    # chạm gì, nhưng nến 15m (kể cả nến đang chạy) đã chạm TP -> phải WIN ngay.
    record = _record(store)  # LONG entry=100, SL=95, TP=110
    ltf = _candles([(1, 105.0, 99.0, 104.0)])
    fine = _candles([(5, 104.0, 101.0, 103.0), (6, 111.0, 102.0, 110.5)])
    outcome = check_signal(record, ltf, expire_after_bars=5, hit_candles=fine, window_end=100)
    assert outcome.status == "CLOSED_WIN"
    assert outcome.closed_at == 6


def test_fine_candle_at_or_after_window_end_is_ignored(store):
    # Nến 15m nằm sau khi cửa sổ expire_after_bars nến LTF đã kết thúc không
    # được tính — nếu không, cron chạy trễ sẽ đổi kết quả của lệnh hết giờ.
    record = _record(store)
    ltf = _candles([(i, 102.0, 98.0, 100.0) for i in range(1, 6)])  # đủ 5 nến -> hết hạn
    fine = _candles([(10, 102.0, 98.0, 100.0), (50, 112.0, 99.0, 111.0)])
    outcome = check_signal(record, ltf, expire_after_bars=5, hit_candles=fine, window_end=50)
    assert (outcome.status, outcome.close_reason) == ("CLOSED_BE", "EXPIRED")


def test_run_tracker_uses_forming_tracker_timeframe_candle_since_created_at(store):
    # run_tracker phải lấy nến signals.tracker_timeframe từ cây chứa created_at
    # (không phải từ candle_ts — nến đầu tiên sau candle_ts có cả phần giá
    # trước lúc signal được tạo), KHÔNG bỏ nến đang chạy.
    from service.tracker import run_tracker
    from shared.config import load_config
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    # candle_ts = nến LTF vừa đóng (giống production): không có nến LTF đóng nào sau nó.
    ltf_ms = _timeframe_to_ms(cfg.timeframes.presets[cfg.timeframes.active].ltf)
    candle_ts = (now_ms // ltf_ms) * ltf_ms // 1000 - ltf_ms // 1000
    record = _record(store, candle_ts=candle_ts, stop_loss=95.0, take_profits=[110.0])
    # Đọc lại qua list_open() như run_tracker — store.save() trả created_at
    # naive (UTC), .timestamp() trên đó sẽ hiểu nhầm là giờ máy.
    [stored] = store.list_open()
    created_floor_ms = (int(stored.created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        def __init__(self):
            self.calls = {}

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.calls[timeframe] = since
            if timeframe == tf:
                # Nến đang chạy (chưa đóng) chạm TP.
                return [[created_floor_ms, 101.0, 111.0, 100.0, 110.5, 10.0]]
            return []

    exchange = Exchange()
    closed_ids = run_tracker(cfg, store, exchange)

    assert exchange.calls[tf] == created_floor_ms
    assert closed_ids == [record.id]
    [updated] = store.list_all()
    assert updated.status == "CLOSED_WIN"


# --- MFE / MAE ---------------------------------------------------------------
# Max favorable / adverse excursion in R, over the same candles the outcome is
# scored on. Recorded so TP/SL placement can be tuned from real data (would a
# closer TP have been hit? how deep do winners dip?).

def test_excursions_on_a_win(store):
    from service.tracker import excursions

    record = _record(store, entry=100.0, stop_loss=95.0, take_profits=[110.0])  # 1R = 5
    candles = _candles([(1, 104.0, 98.0, 103.0), (2, 111.0, 101.0, 110.0)])
    assert excursions(record, candles) == (pytest.approx(11 / 5), pytest.approx(2 / 5))


def test_excursions_stop_at_the_closing_candle_and_skip_its_favorable_side_on_a_loss(store):
    from service.tracker import excursions

    record = _record(store, entry=100.0, stop_loss=95.0, take_profits=[110.0])
    # Bar 2 touches both 108 and the SL: ordering unknown -> scored as loss,
    # so its 108 high must not count as favorable excursion. Bar 3 is after
    # the close and must be ignored entirely.
    candles = _candles([(1, 103.0, 99.0, 101.0), (2, 108.0, 94.0, 95.0), (3, 130.0, 90.0, 120.0)])
    mfe, mae = excursions(record, candles)
    assert mfe == pytest.approx(3 / 5)
    assert mae == pytest.approx(6 / 5)


def test_excursions_for_a_short(store):
    from service.tracker import excursions

    record = _record(store, direction=Direction.SHORT, entry=100.0, stop_loss=105.0, take_profits=[90.0])
    candles = _candles([(1, 102.0, 96.0, 97.0)])
    assert excursions(record, candles) == (pytest.approx(4 / 5), pytest.approx(2 / 5))


def test_run_tracker_records_excursions_on_open_and_closed_signals(store):
    from service.tracker import run_tracker
    from shared.config import load_config
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    candle_ts = _recent_candle_ts(cfg)
    open_rec = _record(store, symbol="OPEN/USDT:USDT", candle_ts=candle_ts)
    win_rec = _record(store, symbol="WIN/USDT:USDT", candle_ts=candle_ts)
    created_floor_ms = (int(store.list_open()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if timeframe != tf:
                return []
            if symbol == "OPEN/USDT:USDT":   # still open: +0.6R / −0.4R so far
                return [[created_floor_ms, 100.0, 103.0, 98.0, 101.0, 1.0]]
            return [[created_floor_ms, 100.0, 111.0, 99.0, 110.5, 1.0]]

    assert run_tracker(cfg, store, Exchange()) == [win_rec.id]
    rows = {r.id: r for r in store.list_all()}
    assert rows[open_rec.id].status == "ACTIVE"
    assert (rows[open_rec.id].mfe_r, rows[open_rec.id].mae_r) == (pytest.approx(0.6), pytest.approx(0.4))
    assert (rows[win_rec.id].mfe_r, rows[win_rec.id].mae_r) == (pytest.approx(2.2), pytest.approx(0.2))
    # Current price = close of the latest (possibly still-forming) tracker candle.
    assert rows[open_rec.id].last_price == 101.0 and rows[open_rec.id].price_at is not None


def test_shadow_tracker_records_excursions(store):
    from service.tracker import run_shadow_tracker
    from shared.config import load_config
    from shared.schemas import ShadowSetupPayload, SkipReason
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    shadow = store.save_shadow(ShadowSetupPayload(
        symbol="S/USDT:USDT", direction=Direction.LONG, entry=100.0, stop_loss=95.0,
        take_profits=[110.0], confidence=None, reasons=["x"], method="trend-pullback",
        htf="4h", ltf="1h", candle_ts=_recent_candle_ts(cfg), skip_reason=SkipReason.RR_BELOW_MIN,
    ), rr=2.0)
    floor_ms = (int(store.list_open_shadows()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            return [[floor_ms, 100.0, 105.0, 99.0, 104.0, 1.0]] if timeframe == tf else []

    run_shadow_tracker(cfg, store, Exchange())
    [row] = store.list_all_shadows()
    assert row.id == shadow.id and (row.mfe_r, row.mae_r) == (pytest.approx(1.0), pytest.approx(0.2))
    assert row.last_price == 104.0 and row.price_at is not None


def test_run_tracker_notifies_each_closed_live_signal_with_its_reply_target(store):
    from service.tracker import run_tracker
    from shared.config import load_config
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    rec = _record(store, candle_ts=_recent_candle_ts(cfg))
    store.mark_notified(rec.id, True, message_id=4242)
    floor_ms = (int(store.list_open()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            return [[floor_ms, 100.0, 111.0, 99.0, 110.5, 1.0]] if timeframe == tf else []

    sent = []
    run_tracker(cfg, store, Exchange(), notify=lambda record: sent.append(record))
    [closed] = sent
    assert closed.id == rec.id and closed.status == "CLOSED_WIN"
    assert closed.telegram_message_id == 4242 and closed.mfe_r == pytest.approx(2.2)


def test_a_failing_notifier_does_not_block_closing(store):
    from service.tracker import run_tracker
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    _record(store, candle_ts=_recent_candle_ts(cfg))

    def boom(record):
        raise RuntimeError("telegram down")

    closed = run_tracker(cfg, store, _sl_hit_on_tracker_tf(cfg), notify=boom)
    assert len(closed) == 1 and store.list_all()[0].status == "CLOSED_LOSS"


def test_shadow_tracker_never_notifies(store):
    import inspect

    from service.tracker import run_shadow_tracker

    assert "notify" not in inspect.signature(run_shadow_tracker).parameters


# ---------------------------------------------------------------------------
# TP1 management: with >= 2 TPs, TP1 closes 50% and moves the SL to entry
# from the NEXT candle (inside the TP1 candle the order of prices is unknown,
# and that candle usually crossed entry on its way to TP1).
# LONG entry 100, SL 95 (1R = 5), TP1 105 (1R), TP2 110 (2R).
# ---------------------------------------------------------------------------

def _two_tp(store, **kw):
    return _record(store, take_profits=[105.0, 110.0], rr=2.0, **kw)


def test_tp1_then_final_tp_scores_half_of_each(store):
    record = _two_tp(store)
    candles = _candles([(1, 106.0, 99.0, 105.5), (2, 111.0, 104.0, 110.5)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN" and outcome.closed_at == 2
    assert outcome.outcome_rr == pytest.approx(0.5 * 1 + 0.5 * 2)
    assert outcome.tp1_hit_at == 1


def test_tp1_then_back_to_entry_is_a_breakeven_on_the_rest(store):
    record = _two_tp(store)
    candles = _candles([(1, 106.0, 99.0, 105.5), (2, 104.0, 99.5, 100.0), (3, 112.0, 101.0, 111.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN" and outcome.closed_at == 2
    assert outcome.outcome_rr == pytest.approx(0.5 * 1)


def test_the_tp1_candle_itself_does_not_trigger_the_moved_stop(store):
    # Bar 1 dipped to 99 (below entry) and reached TP1: SL moves only after it.
    record = _two_tp(store)
    candles = _candles([(1, 106.0, 99.0, 103.0)])
    assert check_signal(record, candles, expire_after_bars=5) is None


def test_sl_before_tp1_is_still_a_full_loss(store):
    record = _two_tp(store)
    candles = _candles([(1, 104.0, 94.0, 96.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_LOSS" and outcome.outcome_rr == -1.0 and outcome.tp1_hit_at is None


def test_tp1_and_final_in_one_candle(store):
    record = _two_tp(store)
    outcome = check_signal(record, _candles([(1, 111.0, 100.5, 110.5)]), expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN" and outcome.outcome_rr == pytest.approx(1.5)
    assert outcome.tp1_hit_at == 1


def test_expiry_after_tp1_marks_only_the_remaining_half(store):
    record = _two_tp(store)
    rows = [(1, 106.0, 100.5, 105.5)] + [(i, 108.0, 102.0, 107.5) for i in range(2, 6)]
    outcome = check_signal(record, _candles(rows), expire_after_bars=5)
    assert (outcome.status, outcome.close_reason) == ("CLOSED_WIN", "EXPIRED")
    assert outcome.outcome_rr == pytest.approx(0.5 * 1 + 0.5 * (7.5 / 5))


def test_short_tp1_management(store):
    record = _record(store, direction=Direction.SHORT, entry=100.0, stop_loss=105.0,
                     take_profits=[95.0, 85.0], rr=3.0)
    candles = _candles([(1, 101.0, 94.0, 95.5), (2, 100.5, 96.0, 99.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN" and outcome.outcome_rr == pytest.approx(0.5)


def test_misordered_tp1_is_not_used_for_partials(store):
    # A "TP1" beyond the final TP is not a partial target: plain final-TP scoring.
    record = _record(store, take_profits=[112.0, 110.0], rr=2.0)
    outcome = check_signal(record, _candles([(1, 110.5, 99.0, 110.0)]), expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN" and outcome.outcome_rr == pytest.approx(2.0)
    assert outcome.tp1_hit_at is None


def test_excursions_stop_at_the_breakeven_close(store):
    from service.tracker import excursions

    record = _two_tp(store)
    candles = _candles([(1, 106.0, 99.0, 105.5), (2, 107.0, 99.0, 100.0), (3, 130.0, 90.0, 120.0)])
    mfe, mae = excursions(record, candles)
    # Bar 2 closes the rest at entry: its 107 high is not counted, bar 3 ignored.
    assert mfe == pytest.approx(6 / 5) and mae == pytest.approx(1 / 5)


def test_run_tracker_records_tp1_and_notifies_it_once(store):
    from service.tracker import run_tracker
    from shared.config import load_config
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    rec = _two_tp(store, candle_ts=_recent_candle_ts(cfg))
    floor_ms = (int(store.list_open()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            return [[floor_ms, 100.0, 106.0, 100.5, 105.5, 1.0]] if timeframe == tf else []

    tp1_sent, closed_sent = [], []
    for _ in range(2):  # second run sees the same TP1: no second notification
        run_tracker(cfg, store, Exchange(), notify=closed_sent.append, notify_tp1=tp1_sent.append)
    [row] = store.list_all()
    assert row.status == "ACTIVE" and row.tp1_hit_at is not None
    assert [r.id for r in tp1_sent] == [rec.id] and closed_sent == []


# ---------------------------------------------------------------------------
# Single TP: 2R moves the SL to entry (TP > 2R), 3R takes 50% (TP > 3R).
# LONG entry 100, SL 95: 2R = 110, 3R = 115.
# ---------------------------------------------------------------------------

def _one_tp(store, tp=124.0, **kw):
    return _record(store, take_profits=[tp], rr=(tp - 100) / 5, **kw)


@pytest.mark.parametrize("tp", [112.0, 124.0])  # 2.4R and 4.8R
def test_single_tp_back_to_entry_after_2r_is_breakeven(store, tp):
    outcome = check_signal(_one_tp(store, tp), _candles([(1, 111.0, 99.0, 108.0), (2, 109.0, 94.0, 95.0)]), 5)
    assert (outcome.status, outcome.outcome_rr, outcome.closed_at) == ("CLOSED_BE", 0.0, 2)
    assert outcome.tp1_hit_at is None


def test_single_tp_below_2r_keeps_the_original_stop(store):
    candles = _candles([(1, 108.9, 99.0, 108.0), (2, 108.0, 99.0, 100.0)])
    assert check_signal(_one_tp(store, 109.0), candles, 5) is None


def test_the_2r_candle_itself_does_not_trigger_the_moved_stop(store):
    assert check_signal(_one_tp(store), _candles([(1, 111.0, 99.0, 108.0)]), 5) is None


def test_single_tp_takes_half_at_3r_then_breakeven_or_final(store):
    # TAO #12: single TP 4.78R, ran to 3.49R, then came all the way back.
    record = _one_tp(store)
    back = check_signal(record, _candles([(1, 117.0, 101.0, 114.0), (2, 114.0, 94.0, 95.0)]), 5)
    assert back.status == "CLOSED_WIN" and back.outcome_rr == pytest.approx(1.5) and back.tp1_hit_at == 1
    full = check_signal(record, _candles([(1, 117.0, 101.0, 114.0), (2, 125.0, 110.0, 124.0)]), 5)
    assert full.status == "CLOSED_WIN" and full.outcome_rr == pytest.approx(1.5 + 2.4)


def test_run_tracker_notifies_2r_once_and_3r_replaces_it(store):
    from service.tracker import run_tracker
    from shared.config import load_config
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    _one_tp(store, candle_ts=_recent_candle_ts(cfg))
    floor_ms = (int(store.list_open()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        high = 111.0

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            return [[floor_ms, 100.0, self.high, 100.5, 108.0, 1.0]] if timeframe == tf else []

    ex, be, tp1 = Exchange(), [], []
    for high in (111.0, 111.0, 116.0, 116.0):
        ex.high = high
        run_tracker(cfg, store, ex, notify_tp1=tp1.append, notify_be=be.append)
    [row] = store.list_all()
    assert row.status == "ACTIVE" and row.be_hit_at is not None and row.tp1_hit_at is not None
    assert len(be) == 1 and len(tp1) == 1


def test_two_tps_with_a_far_tp1_move_the_stop_at_2r_and_still_take_half_at_tp1(store):
    record = _record(store, take_profits=[120.0, 130.0], rr=6.0)  # TP1 4R, TP2 6R
    be = check_signal(record, _candles([(1, 118.0, 101.0, 114.0), (2, 114.0, 94.0, 95.0)]), 5)
    assert (be.status, be.outcome_rr, be.tp1_hit_at) == ("CLOSED_BE", 0.0, None)  # 3R takes nothing here
    half = check_signal(record, _candles([(1, 111.0, 101.0, 110.0), (2, 121.0, 105.0, 118.0), (3, 118.0, 99.0, 100.0)]), 5)
    assert half.status == "CLOSED_WIN" and half.outcome_rr == pytest.approx(2.0) and half.tp1_hit_at == 2


def test_expiry_after_2r_without_a_partial_marks_the_whole_position(store):
    rows = [(1, 111.0, 101.0, 108.0)] + [(i, 109.0, 102.0, 107.5) for i in range(2, 6)]
    outcome = check_signal(_one_tp(store), _candles(rows), expire_after_bars=5)
    assert (outcome.status, outcome.close_reason) == ("CLOSED_WIN", "EXPIRED") and outcome.outcome_rr == pytest.approx(1.5)
    assert outcome.tp1_hit_at is None


def test_short_single_tp_2r_and_3r(store):
    record = _record(store, direction=Direction.SHORT, stop_loss=105.0, take_profits=[76.0], rr=4.8)
    be = check_signal(record, _candles([(1, 99.0, 89.0, 92.0), (2, 100.5, 91.0, 100.0)]), 5)
    assert (be.status, be.outcome_rr) == ("CLOSED_BE", 0.0)
    half = check_signal(record, _candles([(1, 99.0, 84.0, 86.0), (2, 100.5, 91.0, 100.0)]), 5)
    assert half.status == "CLOSED_WIN" and half.outcome_rr == pytest.approx(1.5)


def test_shadow_tracker_applies_and_stores_the_2r_rule(store):
    from service.tracker import run_shadow_tracker
    from shared.config import load_config
    from shared.schemas import ShadowSetupPayload
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    store.save_shadow(ShadowSetupPayload(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=100.0, stop_loss=95.0,
        take_profits=[124.0], confidence=0.4, reasons=["x"], method="trend-pullback",
        htf="4h", ltf="1h", candle_ts=_recent_candle_ts(cfg), skip_reason="low_confidence",
    ), rr=4.8)
    t0 = (int(store.list_open_shadows()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms
    bars = [[t0, 100.0, 111.0, 100.5, 108.0, 1.0]]

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            return list(bars) if timeframe == tf else []

    run_shadow_tracker(cfg, store, Exchange())
    [row] = store.list_all_shadows()
    assert row.status == "ACTIVE" and row.be_hit_at is not None
    bars.append([t0 + tf_ms, 108.0, 109.0, 99.0, 99.5, 1.0])
    run_shadow_tracker(cfg, store, Exchange())
    [row] = store.list_all_shadows()
    assert (row.status, row.outcome_rr) == ("CLOSED_BE", 0.0)


@pytest.mark.parametrize("tps, high, status, rr", [
    ([124.0], 111.0, "CLOSED_BE", 0.0),          # 2R seen first
    ([124.0], 116.0, "CLOSED_WIN", 1.5),         # 3R seen first
    ([105.0, 110.0], 106.0, "CLOSED_BE", 0.5),  # TP1 seen first
])
def test_a_stage_already_seen_on_the_forming_candle_is_not_undone_by_a_later_sl_touch(store, tps, high, status, rr):
    # Run 1 sees the forming candle at the level (stop untouched) and says so;
    # the same candle then falls through the original SL. The order is known.
    from service.tracker import run_tracker
    from shared.config import load_config
    from toolkit.binance_client import _timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = _timeframe_to_ms(tf)
    _record(store, take_profits=tps, rr=(tps[-1] - 100) / 5, candle_ts=_recent_candle_ts(cfg))
    t0 = (int(store.list_open()[0].created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        low = 99.0

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            return [[t0, 100.0, high, self.low, 100.0, 1.0]] if timeframe == tf else []

    ex = Exchange()
    run_tracker(cfg, store, ex)
    assert store.list_all()[0].status == "ACTIVE"
    ex.low = 94.0
    run_tracker(cfg, store, ex)
    [row] = store.list_all()
    assert row.status == status and row.outcome_rr == pytest.approx(rr)
    assert row.mfe_r == pytest.approx((high - 100) / 5)


def test_tracker_uses_each_methods_own_ltf_and_expiry(store):
    # liquidity-sweep signals are on M15 with their own expire_after_bars:
    # the tracker must count the window in that method's bars, not the
    # global preset's H1 bars.
    from service.tracker import run_tracker
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    sweep = cfg.resolve_method("liquidity-sweep")
    record = _record(store, method="liquidity-sweep", htf="4h", ltf="15m")

    calls = []

    class RecordingExchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            calls.append((timeframe, since, limit))
            return []

    run_tracker(cfg, store, RecordingExchange())
    ltf_calls = [c for c in calls if c[1] == record.candle_ts * 1000]
    assert ltf_calls == [("15m", record.candle_ts * 1000, sweep.expire_after_bars + 5)]


def test_tracker_falls_back_to_the_preset_ltf_when_record_ltf_is_unknown(store):
    # ltf is written by the agent and POST /shadow-setups does not check it:
    # 'H1' must not raise on every run and wedge the record ACTIVE.
    from service.tracker import run_tracker
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    record = _record(store, method="liquidity-sweep", htf="4h", ltf="H1")
    calls = []

    class RecordingExchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            calls.append((timeframe, since))
            return []

    run_tracker(cfg, store, RecordingExchange())
    assert ("15m", record.candle_ts * 1000) in calls


def test_a_small_profit_closes_as_breakeven_and_keeps_its_r(store):
    # TP1 at 0.8R takes half, the rest is stopped at entry: +0.4R.
    rec = _record(store, take_profits=[104.0, 110.0], rr=2.0)
    bars = _candles([(1, 104.5, 99.0, 104.0), (2, 104.0, 99.0, 99.5)])
    small = check_signal(rec, bars, 5, min_win_r=0.5)
    assert (small.status, small.outcome_rr) == ("CLOSED_BE", pytest.approx(0.4))
    assert check_signal(rec, bars, 5).status == "CLOSED_WIN"


def test_closed_trades_are_relabelled_when_the_minimum_changes(store):
    from datetime import datetime, timezone

    at = datetime(2026, 12, 20, tzinfo=timezone.utc)
    ids = {}
    for i, (status, r) in enumerate([("CLOSED_WIN", 0.4), ("CLOSED_WIN", 0.51), ("CLOSED_BE", 0.0),
                                     ("CLOSED_LOSS", -0.2)]):
        rec = _record(store, candle_ts=1_700_000_000 + i * 3600)
        store.close_signal(rec.id, status, r, at)
        ids[rec.id] = r

    def labels():
        return [(r.status, r.outcome_rr) for r in sorted(store.list_all(), key=lambda r: r.id)]

    before = labels()
    assert store.relabel_closed(0.5) == 1 and store.relabel_closed(0.5) == 0
    assert labels() == [("CLOSED_BE", 0.4), *before[1:]]
    assert store.relabel_closed(0.0) == 1 and labels() == before


def test_trades_stored_as_expired_get_their_result_once(store):
    from datetime import datetime, timezone

    at = datetime(2026, 12, 20, tzinfo=timezone.utc)
    for i, r in enumerate([1.2, 0.3, -0.4]):
        rec = _record(store, candle_ts=1_700_000_000 + i * 3600)
        store.close_signal(rec.id, "EXPIRED", r, at)  # no close_reason, like the oldest rows
    assert store.relabel_closed(0.5) == 3 and store.relabel_closed(0.5) == 0
    rows = sorted(store.list_all(), key=lambda r: r.id)
    assert [(r.status, r.outcome_rr, r.close_reason) for r in rows] == [
        ("CLOSED_WIN", 1.2, "EXPIRED"), ("CLOSED_BE", 0.3, "EXPIRED"), ("CLOSED_LOSS", -0.4, "EXPIRED")]
    # a later change of the minimum still moves them, the reason stays
    assert store.relabel_closed(0.0) == 1
    assert sorted(store.list_all(), key=lambda r: r.id)[1].close_reason == "EXPIRED"


@pytest.mark.parametrize("close, status", [(105.0, "CLOSED_WIN"), (102.55, "CLOSED_WIN"), (102.5, "CLOSED_BE"), (102.0, "CLOSED_BE"),
                                           (100.0, "CLOSED_BE"), (99.0, "CLOSED_LOSS")])
def test_a_trade_closed_by_time_is_judged_by_its_r(store, close, status):
    candles = _candles([(i, 106.0, 98.0, close) for i in range(1, 6)])  # 1R = 5
    outcome = check_signal(_record(store), candles, 5, min_win_r=0.5)
    assert (outcome.status, outcome.close_reason) == (status, "EXPIRED")
    assert outcome.outcome_rr == pytest.approx((close - 100) / 5)


# --- one event, one message: the trader's own trade tells it ------------------

@pytest.mark.parametrize("status, closed_minute, told", [
    ("PENDING", None, True), ("OPEN", None, True),
    ("CLOSED", 7, True),       # by the same event: the real tracker runs every minute, so it got there first
    ("CLOSED", -30, False),    # the trader was out before: how the signal went on is news
    ("CANCELLED", -30, False), ("SKIPPED", None, False),
])
def test_scanner_message_is_dropped_only_while_a_real_trade_tells_it(status, closed_minute, told):
    from datetime import timedelta
    from types import SimpleNamespace

    from service.tracker import told_by_real_trade

    event = datetime(2026, 12, 26, 10, 15, tzinfo=timezone.utc)
    closed = event + timedelta(minutes=closed_minute) if closed_minute is not None else None
    trade = SimpleNamespace(signal_id=7, status=status, closed_at=closed)
    assert told_by_real_trade([trade], 7, event) is told
    assert told_by_real_trade([trade], 7, event.replace(tzinfo=None)) is told  # as SQLite gives it back
    assert not told_by_real_trade([trade], 8, event) and not told_by_real_trade([], 7, event)


# --- the candle the signal was sent in: only what came after it ---------------

_M = 60_000


def _sent_mid_candle(cfg, minutes, first, sent="16:04:44", now=None, direction="LONG", later=(), **plan):
    """Evaluate a record sent at `sent` in the 16:00 candle `first` (high, low,
    close); `minutes`: {minute: (high, low)} of its 1-minute candles."""
    from types import SimpleNamespace

    from service.management import resolve
    from service.tracker import _evaluate
    from shared.config import ManagementConfig

    t0 = int(pd.Timestamp("2026-12-27 16:00", tz="UTC").timestamp() * 1000)
    asked = []

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            asked.append((timeframe, since, limit))
            if timeframe == "1m":
                return [[t0 + m * _M, lo, hi, lo, hi, 1.0] for m, (hi, lo) in sorted(minutes.items()) if t0 + m * _M >= since][:limit]
            if timeframe == "15m":
                return [[t0 + i * 15 * _M, c, h, lo, c, 1.0] for i, (h, lo, c) in enumerate([first, *later])]
            return []

    stop, tp = (95.0, 110.0) if direction == "LONG" else (105.0, 90.0)
    record = SimpleNamespace(
        id=1, symbol="PUMP/USDT:USDT", direction=direction, entry=100.0, stop_loss=stop, take_profits=[tp], ltf="1h",
        method="breakout-volume", candle_ts=t0 // 1000 - 3600, tp1_hit_at=None, be_hit_at=None,
        created_at=pd.Timestamp(f"2026-12-27 {sent}").to_pydatetime(),  # naive, as SQLite returns it
        management=resolve(direction, 100.0, stop, [tp], ManagementConfig(**plan)).to_json())
    return _evaluate(record, cfg, Exchange()), asked, t0


@pytest.fixture
def cfg():
    from shared.config import load_config
    return load_config("config/config.yaml")


@pytest.mark.parametrize("direction, first, minutes", [
    ("LONG", (103.0, 94.0, 102.0), {0: (95.0, 94.0), 4: (100.0, 94.5), 5: (101.0, 99.0), 14: (103.0, 101.0)}),
    ("SHORT", (106.0, 97.0, 98.0), {0: (106.0, 105.0), 4: (105.5, 100.0), 5: (101.0, 99.0), 14: (99.0, 97.0)}),
])
def test_a_stop_touched_before_the_signal_does_not_close_it(cfg, direction, first, minutes):
    # PUMP shadow #282 (2026-12-27): "stopped" by the 16:00 low, sent at 16:04.
    ev, asked, t0 = _sent_mid_candle(cfg, minutes, first, direction=direction)
    assert ev.outcome is None
    assert (ev.mfe, ev.mae) == (pytest.approx(0.6), pytest.approx(0.2))
    assert ("1m", t0 + 5 * _M, 10) in asked


def test_a_stop_touched_after_the_signal_in_that_candle_still_closes_it(cfg):
    ev, _, _ = _sent_mid_candle(cfg, {5: (101.0, 99.0), 9: (99.0, 94.9)}, (103.0, 94.0, 99.0))
    assert (ev.outcome.close_reason, ev.outcome.outcome_rr) == ("STOP", pytest.approx(-1.0))


def test_a_target_or_lock_reached_before_the_signal_does_not_count(cfg):
    ev, _, _ = _sent_mid_candle(cfg, {0: (112.0, 100.0), 5: (101.0, 99.0)}, (112.0, 99.0, 100.0),
                                lock_at_r=1.0)
    assert ev.outcome is None and ev.be_hit_at is None and ev.mfe == pytest.approx(0.2)


def test_the_trailing_stop_follows_the_best_price_since_the_signal(cfg):
    trail = dict(one_tp_runner=True, trail="distance", trail_r=1.5)
    later = [(100.0, 99.0, 99.5), (100.0, 99.0, 99.5), (100.0, 99.0, 99.5), (100.0, 98.0, 98.5)]
    # 106 before the signal moves nothing; after it, the stop is 106 - 7.5 = 98.5.
    before, _, _ = _sent_mid_candle(cfg, {0: (106.0, 100.0), 5: (101.0, 99.0)}, (106.0, 99.0, 100.0), later=later, **trail)
    after, _, _ = _sent_mid_candle(cfg, {0: (100.0, 99.0), 5: (106.0, 99.0)}, (106.0, 99.0, 100.0), later=later, **trail)
    assert before.outcome is None
    assert after.outcome.outcome_rr == pytest.approx(-0.3)


@pytest.mark.parametrize("sent", ["16:14:30", "16:04:44"])
def test_a_signal_with_no_whole_minute_after_it_yet_is_only_its_close(cfg, sent):
    ev, asked, _ = _sent_mid_candle(cfg, {}, (112.0, 94.0, 101.0), sent=sent)
    assert ev.outcome is None and ev.last_price == 101.0
    assert (ev.mfe, ev.mae) == (pytest.approx(0.2), pytest.approx(0.0))
    assert ("1m" in {tf for tf, _, _ in asked}) == (sent == "16:04:44")


def test_a_signal_sent_as_the_candle_opens_needs_no_minutes(cfg):
    ev, asked, _ = _sent_mid_candle(cfg, {}, (101.0, 94.0, 99.0), sent="16:00:00")
    assert ev.outcome.close_reason == "STOP" and "1m" not in {tf for tf, _, _ in asked}


def test_scanner_follow_ups_can_be_switched_off():
    from service.tracker import follow_ups
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    assert follow_ups(cfg, lambda *a: a) == {}  # the trader wants real trades only (2026-12-28)
    loud = cfg.model_copy(update={"signals": cfg.signals.model_copy(update={"notify_updates": True})})
    assert set(follow_ups(loud, lambda *a: a)) == {"notify", "notify_tp1", "notify_be"}


def _wave_path(cfg, bars, management=None):
    """A wave-pullback LONG (entry 100, stop 95, mark 115) sent at 16:00, over M15 candles (high, low, close) from then."""
    from datetime import timedelta
    from types import SimpleNamespace

    from service.management import resolve
    from service.tracker import _evaluate

    start = datetime(2026, 12, 24, 16, tzinfo=timezone.utc)
    ms = lambda t: int(t.timestamp() * 1000)
    rows = [[ms(start) + i * 900_000, c, h, l, c, 1.0] for i, (h, l, c) in enumerate(bars)]

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if timeframe == "1h":
                k = [rows[i:i + 4] for i in range(0, len(rows), 4)]
                out = [[g[0][0], g[0][1], max(r[2] for r in g), min(r[3] for r in g), g[-1][4], 1.0] for g in k]
            else:
                out = rows
            return [r for r in out if r[0] >= since][:limit]

    rules = management or cfg.resolve_method("wave-pullback").management
    record = SimpleNamespace(
        symbol="BTC/USDT:USDT", direction="LONG", entry=100.0, stop_loss=95.0, take_profits=[115.0], method="wave-pullback", ltf="1h",
        created_at=start, candle_ts=int((start - timedelta(hours=1)).timestamp()), tp1_hit_at=None, be_hit_at=None, partials_hit=0,
        invalidation_level=None, management=resolve("LONG", 100.0, 95.0, [115.0], rules).to_json())
    return _evaluate(record, cfg, Exchange())


def _hours(*bars):
    return [b for b in bars for _ in range(4)]


@pytest.mark.parametrize("hours, r, status", [
    ([(107.4, 99, 104), (101, 94, 95)], -1.0, "CLOSED_LOSS"),
    ([(107.5, 103, 107), (106, 101, 102)], 0.5, "CLOSED_BE"),       # +1.5R, then back to +0.5R
    ([(116, 108, 115), (112, 102, 104)], 0.5, "CLOSED_BE"),         # +3.2R: 3R is only a mark, the lock is still higher
    ([(120, 108, 119), (112, 104, 105)], 1.0, "CLOSED_WIN"),        # +4R: 3R behind it
    ([(112, 104, 111), (150, 140, 149), (145, 134, 136)], 7.0, "CLOSED_WIN"),
])
def test_wave_pullback_runs_behind_its_stop(hours, r, status):
    from shared.config import load_config

    ev = _wave_path(load_config(), _hours(*hours))
    assert (ev.outcome.outcome_rr, ev.outcome.status, ev.outcome.close_reason) == (pytest.approx(r), status, "STOP")


def test_a_wave_trade_opened_before_the_new_exit_still_closes_at_3r():
    from shared.config import ManagementConfig, load_config

    ev = _wave_path(load_config(), _hours((116, 108, 115)), ManagementConfig(partials_one_tp=[], lock_at_r=None))
    assert (ev.outcome.outcome_rr, ev.outcome.close_reason) == (pytest.approx(3.0), "TP")
