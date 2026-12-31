import re
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from service import real_trades as rules
from service.real_messages import trade_message
from service.real_store import RealTradeStore
from service.real_tracker import PendingEvent, check_open, check_pending, invalidated, run_real_tracker
from service.real_trades import Edit
from service.store import SignalStore
from shared.config import load_config
from shared.schemas import Direction, SignalPayload

T0 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
PRESSED = T0 + timedelta(seconds=30)
def _three_steps(cfg):
    """trend-pullback with the plan it had until 2026-12-26 (40% at TP1, 40% at
    2.5R, a trailing runner): trades opened then still follow it."""
    cfg = cfg.model_copy(deep=True)
    m = cfg.method.methods["trend-pullback"]
    m.management = m.management.model_copy(update=dict(
        partials_two_tp=[("tp1", 0.4), (2.5, 0.4)], partials_one_tp=[("tp", 0.7)], one_tp_runner=True, tp1_bank_r=None))
    return cfg



CFG = _three_steps(load_config())


def m(minutes):
    return T0 + timedelta(minutes=minutes)


class Exchange:
    """Flat at 101 except the minutes given as {minute: (high, low, close)}; every
    timeframe is built from the same minutes. At most 1000 candles a call."""

    def __init__(self, bars=None, flat=101.0, funding=(), broken=()):
        self.bars, self.flat, self.funding, self.broken = bars or {}, flat, funding, broken
        self.calls, self.funding_fails, self.until = 0, False, None

    def minute(self, i):
        h, l, c = self.bars.get(i, (self.flat, self.flat, self.flat))
        return h, l, c

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        self.calls += 1
        if symbol in self.broken:
            raise RuntimeError("delisted")
        step = {"1m": 1, "15m": 15, "1h": 60}[timeframe]
        base = int(T0.timestamp())
        first = -(-(since // 1000 - base) // 60)
        first = -(-first // step) * step
        out = []
        for k in range(first, first + step * min(limit, 1000), step):
            if self.until is not None and k >= self.until:
                break
            group = [self.minute(i) for i in range(k, k + step)]
            out.append([(base + k * 60) * 1000, group[0][2], max(g[0] for g in group), min(g[1] for g in group),
                        group[-1][2], 1.0])
        return out

    def fetch_funding_rate_history(self, symbol, since=None, limit=None, params=None):
        self.calls += 1
        if self.funding_fails:
            raise RuntimeError("funding down")
        return [{"timestamp": int(t.timestamp() * 1000), "fundingRate": r, "info": {"markPrice": "100"}}
                for t, r in self.funding if t.timestamp() * 1000 >= since]


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/t.db")


@pytest.fixture
def real(store):
    return RealTradeStore(store.engine)


def add(store, real, symbol="SOL/USDT:USDT", method="trend-pullback", edit=Edit(), price=101.0, tps=(104.0, 108.0),
        ltf="1h", ts=1_700_000_000, **sig):
    s = store.save(SignalPayload(
        symbol=symbol, direction=Direction.LONG, entry=100, stop_loss=98, take_profits=list(tps), rr=2, confidence=0.6,
        reasons=["x"], method=method, htf="4h", ltf=ltf, candle_ts=ts, **sig))
    store.mark_notified(s.id, True, message_id=500 + s.id)
    return real.create(**rules.new_trade(s, edit, price, CFG, PRESSED))


class Chat:
    def __init__(self):
        self.sent, self.replies = [], []

    def __call__(self, message, reply_to):
        self.sent.append(re.sub(r"<[^>]+>", "", message["text"]))
        self.replies.append(reply_to)
        return 900 + len(self.sent)


def run(store, real, ex, now, chat=None):
    chat = chat or Chat()
    return run_real_tracker(CFG, store, real, ex, chat, now=now), chat


def frame(ex, start, n, tf="1m"):
    step = {"1m": 1, "15m": 15}[tf]
    rows = ex.fetch_ohlcv("X", tf, since=int(m(start).timestamp() * 1000), limit=n)
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    assert len(df) == n and step
    return df


# --- waiting for the entry ------------------------------------------------------

def test_bar_already_running_when_pressed_does_not_fill(store, real):
    t = add(store, real)
    assert check_pending(t, frame(Exchange({0: (101, 99, 101)}), 0, 5), m(5)) is None


def test_touch_fills_at_entry(store, real):
    t = add(store, real)
    ev = check_pending(t, frame(Exchange({3: (101, 100, 101)}), 0, 5), m(5))
    assert ev == PendingEvent("FILL", m(3))


def test_touch_after_the_deadline_does_not_fill_a_late_run(store, real):
    t = add(store, real)
    ev = check_pending(t, frame(Exchange({245: (101, 99, 101)}), 0, 360), m(360))
    assert ev.kind == "TIMEOUT" and ev.at == t.expires_at


def test_missing_candles_never_time_out(store, real):
    t = add(store, real)
    assert check_pending(t, frame(Exchange(), 0, 210), m(300)) is None
    assert check_pending(t, frame(Exchange(), 0, 241), m(241)).kind == "TIMEOUT"


def test_not_yet_due(store, real):
    assert check_pending(add(store, real), frame(Exchange(), 0, 100), m(100)) is None


def test_target_before_entry_cancels(store, real):
    t = add(store, real)
    bars = {5: (104, 101, 103), 9: (101, 99, 100)}
    assert check_pending(t, frame(Exchange(bars), 0, 20), m(20)) == PendingEvent("TP_BEFORE_FILL", m(5))


def test_entry_and_target_in_one_bar_is_a_fill(store, real):
    t = add(store, real)
    assert check_pending(t, frame(Exchange({5: (105, 99.5, 101)}), 0, 20), m(20)).kind == "FILL"


def test_waiting_again_after_the_deadline_times_out_at_once(store, real):
    t = add(store, real, edit=Edit(fill_price=100))
    t = real.update(t.id, t.version, **rules.unfill(t, m(300)))
    assert check_pending(t, frame(Exchange(), 0, 1).iloc[:0], m(301)).kind == "TIMEOUT"


# --- following an open trade ----------------------------------------------------

def test_fill_bar_can_stop_but_not_win(store, real):
    add(store, real)
    ex = Exchange({3: (104, 97.9, 101)})
    counts, chat = run(store, real, ex, m(10))
    [t] = real.list()
    assert (t.status, t.close_reason, t.gross_r, t.mfe_r) == ("CLOSED", "STOP", -1, 0)
    assert counts["closed"] == 1 and "giá khớp 100" in chat.sent[0] and "THUA" in chat.sent[1]


def test_the_favourable_side_of_the_fill_bar_is_not_counted(store, real):
    add(store, real)
    run(store, real, Exchange({3: (104, 99.9, 101)}), m(10))
    [t] = real.list()
    assert (t.status, t.partials_hit, t.exits) == ("OPEN", 0, [])


def test_partial_then_stop_at_entry(store, real):
    add(store, real, edit=Edit(fill_price=100))
    ex = Exchange({5: (104, 101, 103), 20: (101, 100, 100)})
    _, chat = run(store, real, ex, m(10))
    [t] = real.list()
    assert t.stop_loss == 100 and [(e["label"], e["price"], e["fraction"]) for e in t.exits] == [("TP1", 104, 0.4)]
    assert chat.sent == ["💼 LỆNH REAL · 🎯 CHẠM TP1\n🟢 SOL LONG · giá 104 (+2.00R)\nChốt 40% · dời SL về entry 100"]
    _, chat = run(store, real, ex, m(11))
    assert chat.sent == []  # said once
    run(store, real, ex, m(30), chat)
    [t] = real.list()
    assert (t.status, t.close_reason, t.exit_price) == ("CLOSED", "STOP", 100) and t.gross_r == pytest.approx(0.8)
    assert len(chat.sent) == 1 and t.closed_at == m(20)


def test_all_the_way_to_the_last_target(store, real):
    add(store, real, edit=Edit(fill_price=100))
    run(store, real, Exchange({5: (108, 101, 107)}), m(10))
    [t] = real.list()
    assert (t.status, t.close_reason) == ("CLOSED", "TP")
    # 40% at TP1 (2R), 40% at 2.5R, 20% at the last target (4R).
    assert t.gross_r == pytest.approx(0.4 * 2 + 0.4 * 2.5 + 0.2 * 4)
    # Limit in, market out; no funding in ten minutes.
    assert t.fee_r == pytest.approx((100 * 0.0002 + (0.4 * 104 + 0.4 * 105 + 0.2 * 108) * 0.0005) / 2)
    assert t.net_r == pytest.approx(t.gross_r - t.fee_r)


def test_edited_stop_applies_from_its_minute(store, real):
    t = add(store, real, edit=Edit(fill_price=100))
    signal = store.get(t.signal_id)
    bars = {5: (101, 99.2, 101), 15: (101, 99.4, 101)}  # both below the new stop, only the second after it
    t = real.update(t.id, t.version, **rules.edit_trade(t, Edit(stop_loss=99.5), 101, CFG, signal, m(10.5)))
    run(store, real, Exchange(bars), m(14))
    assert real.get(t.id).status == "OPEN"
    run(store, real, Exchange(bars), m(20))
    t = real.get(t.id)
    assert (t.status, t.exit_price, t.closed_at) == ("CLOSED", 99.5, m(15)) and t.gross_r == pytest.approx(-0.25)


def test_an_edit_whose_minute_has_not_come_yet_is_kept(store, real):
    t = add(store, real, edit=Edit(fill_price=100))
    t = real.update(t.id, t.version, **rules.edit_trade(t, Edit(stop_loss=99.5), 101, CFG, store.get(t.signal_id),
                                                        m(10.5)))
    _, chat = run(store, real, Exchange(), m(10.8))
    assert real.get(t.id).stop_loss == 99.5 and chat.sent == []


def test_new_targets_leave_what_was_taken_alone(store, real):
    t = add(store, real, edit=Edit(fill_price=100))
    ex = Exchange({5: (104, 101, 103), 30: (106, 101, 105)})
    run(store, real, ex, m(10))
    t = real.get(t.id)
    t = real.update(t.id, t.version, **rules.edit_trade(t, Edit(take_profits=[106.0]), 101, CFG, store.get(t.signal_id),
                                                        m(12)))
    run(store, real, ex, m(40))
    t = real.get(t.id)
    # The plan goes on with 106 as its last target: 40% at 2.5R, the rest there.
    assert [(e["price"], round(e["fraction"], 4)) for e in t.exits] == [(104, 0.4), (105, 0.4)]
    assert (t.status, t.close_reason, t.exit_price) == ("CLOSED", "TP", 106)
    assert t.gross_r == pytest.approx(0.4 * 2 + 0.4 * 2.5 + 0.2 * 3)


def test_check_open_measures_in_the_fill_price_and_first_stop(store, real):
    t = add(store, real, edit=Edit(fill_price=100.5))
    path = check_open(t, frame(Exchange({4: (103, 101, 101)}), 0, 10), None, CFG)
    assert path.mfe == pytest.approx(1.0) and path.event is None


# --- early exit of liquidity-sweep: a reminder, counted in M15 closes ------------

def sweep(store, real):
    return add(store, real, method="liquidity-sweep", ltf="15m", edit=Edit(fill_price=100), invalidation_level=99.0)


def closes_at(bar, price=98.5):
    return {i: (101, price, price) for i in range(bar * 15 + 14, bar * 15 + 15)}


def test_sweep_invalidation_counts_m15_closes_not_minutes(store, real):
    t = sweep(store, real)
    bars = CFG.resolve_method("liquidity-sweep").management.invalidation_bars
    assert bars == 4
    assert invalidated(t, frame(Exchange(closes_at(2)), 0, 6, "15m"), bars) is True
    assert invalidated(t, frame(Exchange(closes_at(4)), 0, 6, "15m"), bars) is False
    minute_only = {20: (101, 98.5, 98.5)}  # closes beyond on one minute, back before the M15 close
    assert invalidated(t, frame(Exchange(minute_only), 0, 6, "15m"), bars) is False


def test_reminders_go_out_once_and_do_not_close(store, real):
    sweep(store, real)
    ex = Exchange(closes_at(1))
    _, chat = run(store, real, ex, m(31))
    run(store, real, ex, m(32), chat)
    assert len(chat.sent) == 1 and "NÊN THOÁT SỚM" in chat.sent[0]
    assert real.list()[0].status == "OPEN"


def test_a_minute_beyond_the_pool_right_after_the_fill_closes_nothing(store, real):
    """The plan's "4 candles" are M15 ones; the walk is on minutes."""
    sweep(store, real)
    _, chat = run(store, real, Exchange({2: (101, 98.5, 98.5)}), m(10))
    assert real.list()[0].status == "OPEN" and chat.sent == []


def test_a_real_trade_is_followed_past_the_holding_time_until_its_target(store, real):
    add(store, real, edit=Edit(fill_price=100), tps=(104.0,))
    days = 5 * 24 * 60  # the method holds its signals two days
    assert days > 2 * CFG.resolve_method("trend-pullback").expire_after_bars * 60
    chat = None
    for minute in (49 * 60, days):
        _, chat = run(store, real, Exchange(), m(minute), *([chat] if chat else []))
        assert chat.sent == [] and real.list()[0].status == "OPEN" and real.list()[0].notified == {}
    hit = Exchange({days + 5: (104.5, 101, 104)})
    run(store, real, hit, m(days + 10), chat)
    assert real.list()[0].status == "CLOSED" and len(chat.sent) == 1 and "HẾT GIỜ" not in chat.sent[0]


def test_trail_note_only_after_a_quarter_r(store, real):
    """One target: 70% at TP, the rest trails swings of H1 lows."""
    add(store, real, edit=Edit(fill_price=100), tps=(104.0,))
    bars = {5: (104, 101, 103.5)}

    def hour(k, low):
        bars.update({i: (106, 105.5, 105.8) for i in range(k * 60, k * 60 + 60) if i != 5})
        bars[k * 60 + 30] = (106, low, 105.8)

    lows = [None, 103.0, 102.0, 101.6, 102.0, 103.0, 103.0, 102.5, 101.9, 102.4, 103.0, 103.0]
    for k, low in enumerate(lows):
        if low:
            hour(k, low)
    _, chat = run(store, real, Exchange(bars, flat=103.5), m(60 * 6 + 1))
    assert "CHẠM TP\n🟢 SOL LONG · giá 104 (+2.00R)" in chat.sent[0] and real.list()[0].stop_loss == 101.6
    _, later = run(store, real, Exchange(bars, flat=103.5), m(60 * 11 + 1))
    assert later.sent == [] and real.list()[0].stop_loss == 101.6  # swing 101.9 is only 0.15R higher


# --- running it every minute ----------------------------------------------------

def test_backlog_of_several_pages_fills_then_closes_in_one_run(store, real):
    add(store, real)
    ex = Exchange({120: (101, 100, 101), 1500: (101, 97, 97)})
    _, chat = run(store, real, ex, m(1800))
    [t] = real.list()
    assert (t.filled_at, t.closed_at, t.status) == (m(120), m(1500), "CLOSED")
    assert "ĐÃ KHỚP" in chat.sent[0] and "THUA" in chat.sent[1] and len(chat.sent) == 2


def test_messages_answer_the_signal_and_can_be_answered(store, real, monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    t = add(store, real)
    _, chat = run(store, real, Exchange({3: (101, 100, 101)}), m(5))
    assert chat.replies == [500 + t.signal_id]
    assert real.find_message("chat1", 901) == (None, t.id)


def test_one_broken_symbol_does_not_stop_the_others(store, real):
    add(store, real, symbol="BAD/USDT:USDT")
    ok = add(store, real)
    counts, _ = run(store, real, Exchange({3: (101, 100, 101)}, broken=("BAD/USDT:USDT",)), m(5))
    assert counts["errors"] == 1 and real.get(ok.id).status == "OPEN"


def test_edit_during_the_run_discards_that_evaluation(store, real, monkeypatch):
    t = add(store, real)
    monkeypatch.setattr(RealTradeStore, "update", lambda *a, **k: None)
    counts, chat = run(store, real, Exchange({3: (101, 100, 101)}), m(5))
    assert chat.sent == [] and counts["errors"] == 0 and real.get(t.id).status == "PENDING"


def test_timeout_is_told_with_the_reminder_to_cancel_on_the_exchange(store, real):
    add(store, real)
    _, chat = run(store, real, Exchange(), m(250))
    assert real.list()[0].status == "CANCELLED" and "Nhớ huỷ lệnh chờ trên Binance." in chat.sent[0]


def test_funding_failure_still_closes_and_a_later_run_fills_net(store, real):
    add(store, real, edit=Edit(fill_price=100))
    ex = Exchange({5: (101, 97, 97)}, funding=[(m(2), 0.001)])
    ex.funding_fails = True
    _, chat = run(store, real, ex, m(10))
    [t] = real.list()
    assert (t.status, t.net_r) == ("CLOSED", None) and "chưa trừ phí" in chat.sent[0]
    ex.funding_fails = False
    run(store, real, ex, m(11), chat)
    [t] = real.list()
    assert t.funding_r == pytest.approx(0.001 * 100 / 2) and t.net_r == pytest.approx(-1 - t.fee_r - t.funding_r)
    assert len(chat.sent) == 2 and "đã trừ phí" in chat.sent[1]
    run(store, real, ex, m(12), chat)
    assert len(chat.sent) == 2


def test_market_fills_pay_the_taker_fee(store, real):
    add(store, real, price=99.8)
    run(store, real, Exchange({5: (101, 97, 97)}), m(10))
    [t] = real.list()
    assert t.fee_r == pytest.approx((99.8 + 98) * 0.0005 / 1.8)


def test_no_active_trades_makes_no_exchange_call(store, real):
    ex = Exchange()
    counts, _ = run(store, real, ex, m(5))
    assert ex.calls == 0 and counts == {"pending": 0, "open": 0, "closed": 0, "errors": 0}


def test_the_signal_is_left_alone(store, real):
    t = add(store, real)
    before = {c.name: getattr(store.get(t.signal_id), c.name) for c in store.get(t.signal_id).__table__.columns}
    run(store, real, Exchange({3: (101, 97, 97)}), m(10))
    after = store.get(t.signal_id)
    assert {k: getattr(after, k) for k in before} == before


def test_a_short_from_fill_to_stop(store, real):
    s = store.save(SignalPayload(
        symbol="SOL/USDT:USDT", direction=Direction.SHORT, entry=100, stop_loss=102, take_profits=[96, 92], rr=2,
        confidence=0.6, reasons=["x"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000))
    real.create(**rules.new_trade(s, Edit(), 99.0, CFG, PRESSED))
    ex = Exchange({3: (100, 99, 99), 8: (97, 96, 97), 12: (99.5, 99, 99), 20: (100.1, 99, 100)}, flat=99.0,
                  funding=[(m(10), 0.001)])
    _, chat = run(store, real, ex, m(15))
    assert "giá khớp 100" in chat.sent[0] and "giá 96 (+2.00R)" in chat.sent[1] and "dời SL về entry 100" in chat.sent[1]
    run(store, real, ex, m(25), chat)
    [t] = real.list()
    assert (t.status, t.close_reason, t.exit_price, t.closed_at) == ("CLOSED", "STOP", 100, m(20))
    assert t.gross_r == pytest.approx(0.8) and t.funding_r == pytest.approx(-0.001 * 100 * 0.6 / 2)  # received


def test_a_stop_moved_beyond_price_by_hand_locks_the_win(store, real):
    t = add(store, real, edit=Edit(fill_price=100))
    t = real.update(t.id, t.version, **rules.edit_trade(t, Edit(stop_loss=100.8), 101, CFG, store.get(t.signal_id),
                                                        m(2)))
    run(store, real, Exchange({6: (101, 100.7, 101)}), m(10))
    t = real.get(t.id)
    assert (t.status, t.exit_price) == ("CLOSED", 100.8) and t.gross_r == pytest.approx(0.4)


def test_the_command_does_nothing_quickly_without_trades(tmp_path):
    import os
    import subprocess
    import sys

    code = "import sys, service.real_tracker as t; t.main(); print('ccxt' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path}/t.db"}).stdout.splitlines()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:]{8}Z real tracker: pending=0 open=0 closed=0 errors=0", out[0])
    assert out[1] == "False"


def test_a_nearer_target_is_not_judged_by_prices_from_before_the_edit(store, real):
    t = add(store, real)
    ex = Exchange({5: (103.5, 101, 101), 20: (101, 100, 101)})
    t = real.update(t.id, t.version, **rules.edit_trade(t, Edit(take_profits=[103, 108]), 101, CFG,
                                                        store.get(t.signal_id), m(10.5)))
    run(store, real, ex, m(12))
    assert real.get(t.id).status == "PENDING"
    run(store, real, ex, m(25))
    assert real.get(t.id).status == "OPEN"


def test_an_entry_touched_just_before_a_target_edit_still_fills(store, real):
    t = add(store, real)
    real.update(t.id, t.version, **rules.edit_trade(t, Edit(take_profits=[103, 108]), 101, CFG,
                                                    store.get(t.signal_id), m(10.5)))
    run(store, real, Exchange({9: (101, 100, 101)}), m(12))
    assert real.get(t.id).status == "OPEN" and real.get(t.id).filled_at == m(9)


def test_a_new_target_is_still_watched_after_the_edit(store, real):
    t = add(store, real)
    real.update(t.id, t.version, **rules.edit_trade(t, Edit(take_profits=[103, 108]), 101, CFG,
                                                    store.get(t.signal_id), m(10.5)))
    run(store, real, Exchange({15: (103.2, 101, 101)}), m(20))
    assert real.get(t.id).cancel_reason == "TP_BEFORE_FILL"


# --- messages survive a Telegram outage ------------------------------------------

class Flaky(Chat):
    """Telegram that is down until `up` is set; `refuses`: texts it never takes."""

    def __init__(self, refuses=()):
        super().__init__()
        self.up, self.refuses, self.tried = False, refuses, 0

    def __call__(self, message, reply_to):
        self.tried += 1
        if not self.up or any(word in message["text"] for word in self.refuses):
            return None
        return super().__call__(message, reply_to)


def test_a_stop_move_missed_by_telegram_is_sent_later_and_once(store, real, monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    t = add(store, real, edit=Edit(fill_price=100))
    ex, chat = Exchange({5: (104, 101, 103)}), Flaky()
    counts, _ = run(store, real, ex, m(10), chat)
    assert counts["errors"] == 1 and chat.sent == [] and real.get(t.id).stop_loss == 100
    chat.up = True
    counts, _ = run(store, real, ex, m(11), chat)
    assert counts["errors"] == 0 and len(chat.sent) == 1 and "dời SL về entry 100" in chat.sent[0]
    assert chat.replies == [500 + t.signal_id] and real.find_message("chat1", 901) == (None, t.id)
    run(store, real, ex, m(12), chat)
    assert len(chat.sent) == 1


def test_late_messages_keep_their_order_and_say_when_it_happened(store, real):
    add(store, real)
    ex, chat = Exchange({3: (101, 100, 101), 8: (104, 101, 103), 14: (101, 99, 100)}), Flaky()
    for minute in (5, 10, 16):
        run(store, real, ex, m(minute), chat)
    chat.up = True
    run(store, real, ex, m(30), chat)
    assert [any(w in s for s in [chat.sent[i]]) for i, w in enumerate(["ĐÃ KHỚP", "CHẠM TP1", "đã trừ phí"])] == [True] * 3
    # 10:05 UTC is 17:05 in Vietnam.
    assert chat.sent[0].endswith("Tin gửi trễ, sự việc lúc 17:05.") and len(chat.sent) == 3


def test_a_late_message_goes_out_even_when_no_trade_is_running(store, real):
    add(store, real)
    ex, chat = Exchange(), Flaky()
    run(store, real, ex, m(250), chat)
    assert real.list()[0].status == "CANCELLED" and real.outbox()
    chat.up = True
    run(store, real, ex, m(251), chat)
    assert "Nhớ huỷ lệnh chờ" in chat.sent[0] and real.outbox() == []


def test_a_message_telegram_never_takes_does_not_block_other_trades(store, real):
    add(store, real, symbol="BAD/USDT:USDT")
    add(store, real)
    chat = Flaky(refuses=("BAD",))
    chat.up = True
    run(store, real, Exchange({3: (101, 100, 101)}), m(5), chat)
    assert len(chat.sent) == 1 and "SOL" in chat.sent[0] and len(real.outbox()) == 1
    run(store, real, Exchange({3: (101, 100, 101)}), m(60 * 25), chat)
    assert not any(row.real_trade_id == 1 and "ĐÃ KHỚP" in row.text for row in real.outbox())  # given up after a day


def test_an_outage_is_not_waited_out_once_per_message(store, real):
    for i in range(5):
        add(store, real, symbol=f"C{i}/USDT:USDT")
    chat = Flaky()
    run(store, real, Exchange({3: (101, 100, 101)}), m(5), chat)
    assert chat.tried == 2 and len(real.outbox()) == 5


def test_a_write_that_lost_the_race_leaves_no_message(store, real):
    t = add(store, real)
    assert real.update(t.id, t.version + 1, messages=[{"text": "x", "reply_markup": None}], status="OPEN") is None
    assert real.outbox() == []


def test_a_small_profit_is_announced_as_a_breakeven(store, real, monkeypatch):
    """Stop locked at +0.15R, then hit: under signals.min_win_r."""
    for name, value in (("lock_at_r", 1.3), ("lock_stop_r", 0.15), ("lock_only_before_first_target", False)):
        monkeypatch.setattr(CFG.method.methods["liquidity-sweep"].management, name, value)
    add(store, real, method="liquidity-sweep", ltf="15m", edit=Edit(fill_price=100), tps=(103.4, 108.0))
    _, chat = run(store, real, Exchange({5: (102.7, 101, 102), 9: (101, 100.2, 100.3)}), m(12))
    [t] = real.list()
    assert (t.status, t.close_reason) == ("CLOSED", "STOP") and 0 < t.net_r < 0.5
    assert "HOÀ, lãi $" in chat.sent[-1] and "THẮNG $" not in chat.sent[-1]


def test_a_sweep_keeps_its_stop_until_tp1_and_says_nothing_before(store, real):
    """No lock at 1.3R since 2026-12-31: the first message, and the first stop move, come at TP1 (1.7R)."""
    trade = add(store, real, method="liquidity-sweep", ltf="15m", edit=Edit(fill_price=100), tps=(103.4, 108.0))
    ex, chat = Exchange({5: (103.2, 101, 102), 9: (101, 100.2, 100.3), 20: (103.5, 102, 103)}), Chat()
    run(store, real, ex, m(12), chat)
    assert chat.sent == [] and (real.get(trade.id).status, real.get(trade.id).stop_loss) == ("OPEN", 98)
    run(store, real, ex, m(22), chat)
    assert len(chat.sent) == 1 and "TP1" in chat.sent[0] and real.get(trade.id).stop_loss == 100


def test_the_stop_of_a_breakout_trade_follows_every_closed_hour(store, real):
    trade = add(store, real, method="breakout-volume", tps=(104.0,), price=99.9)  # entered at the market
    bars = {i: (103.0, 102.5, 102.8) for i in range(5, 60)} | {i: (106.0, 105.0, 105.5) for i in range(60, 120)}
    bars |= {i: (105.0, 104.0, 104.5) for i in range(120, 130)} | {130: (104.0, 102.0, 102.5)}
    ex = Exchange(bars, flat=100.5)
    chat = Chat()
    run(store, real, ex, m(59), chat)
    assert real.get(trade.id).stop_loss == 98  # the hour is still running
    run(store, real, ex, m(62), chat)
    moved = real.get(trade.id)
    risk = moved.fill_price - 98
    assert moved.status == "OPEN" and moved.stop_loss == pytest.approx(103 - 1.5 * risk)
    run(store, real, ex, m(125), chat)
    assert real.get(trade.id).status == "OPEN"  # 104 was passed: a reference, not an exit
    run(store, real, ex, m(135), chat)
    done = real.get(trade.id)
    assert (done.status, done.close_reason) == ("CLOSED", "STOP") and done.exit_price == pytest.approx(106 - 1.5 * risk)
    assert len(chat.sent) == 3  # two stop moves, one close
    assert "Mốc <code>104</code>" in trade_message(moved)["text"]
    assert "Không đặt TP, mốc chỉ để tham khảo: SL dời theo giá" in trade_message(moved)["text"] and "Không đặt TP" not in trade_message(done)["text"]


def test_a_wave_trade_locks_half_an_r_then_runs(store, real):
    """The same path and result as the scanner's own tracker (tests/test_tracker.py)."""
    trade = add(store, real, method="wave-pullback", tps=(106.0,), edit=Edit(fill_price=100))
    bars = {5: (103.0, 101, 102)} | {i: (103.0, 101.5, 102) for i in range(6, 60)}
    bars |= {i: (120.0, 116.0, 118) for i in range(60, 120)} | {i: (118.0, 115.0, 116) for i in range(120, 130)} | {130: (116.0, 113.0, 113.5)}
    ex, chat = Exchange(bars, flat=100.5), Chat()
    run(store, real, ex, m(10), chat)
    locked = real.get(trade.id)
    assert locked.stop_loss == pytest.approx(101.0) and "dời SL lên 101 (+0.50R)" in chat.sent[-1]
    text = trade_message(locked)["text"]
    assert "Không đặt TP, mốc chỉ để tham khảo. Đạt +1.5R thì SL lên +0.5R, rồi bám theo giá" in text and "\nMốc " in text and "\nTP <" not in text
    run(store, real, ex, m(122), chat)
    assert real.get(trade.id).stop_loss == pytest.approx(114.0)      # +10R - 3R; 106 was passed on the way
    run(store, real, ex, m(135), chat)
    done = real.get(trade.id)
    assert (done.status, done.close_reason, done.gross_r) == ("CLOSED", "STOP", pytest.approx(7.0))


def test_a_locked_wave_trade_that_comes_back_is_a_breakeven(store, real):
    add(store, real, method="wave-pullback", tps=(106.0,), edit=Edit(fill_price=100))
    _, chat = run(store, real, Exchange({5: (103.1, 101.5, 102), 9: (101.5, 100.8, 100.9)}, flat=101.5), m(12))
    [t] = real.list()
    assert (t.status, t.gross_r) == ("CLOSED", pytest.approx(0.5)) and "HOÀ, lãi $" in chat.sent[-1]
