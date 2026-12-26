"""/tinhieu: the open signals the trader has not entered."""

import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from service import open_signals as O
from tests.test_bot_handlers import go, reply, tap
from tests.test_real_api import enter, env  # noqa: F401

NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


def sig(**change):
    return NS(**{**dict(id=7, symbol="SOL/USDT:USDT", direction="LONG", entry=100.0, stop_loss=98.0, take_profits=[104.0, 108.0],
                        method="trend-pullback", ltf="1h", status="ACTIVE", tp1_hit_at=None, mfe_r=0.3, outcome_rr=None,
                        created_at=NOW - timedelta(hours=5)), **change})


def plain(message):
    return re.sub(r"<[^>]+>", "", message["text"])


@pytest.mark.parametrize("price, change, order, words", [
    (100.4, {}, 0, "còn gần entry (+0.20R)"), (99.0, {}, 1, "rẻ hơn entry"), (102.0, {}, 2, "đuổi giá"),
    (101.0, {"direction": "SHORT", "stop_loss": 102.0, "take_profits": [96.0]}, 1, "cao hơn entry"),
    (100.0, {"mfe_r": 2.0}, 4, "đã chạm TP1"), (104.0, {}, 4, "đã chạm TP1"), (None, {"tp1_hit_at": NOW}, 4, "đã chạm TP1"),
    (97.9, {}, 4, "qua SL"), (None, {}, 3, "chưa lấy được giá")])
def test_where_the_price_is(price, change, order, words):
    got = O.where(sig(**change), price, 0.25)
    assert got[0] == order and words in got[1]


def test_what_entering_now_would_pay():
    assert O.payoff(sig(), 100.0).endswith("lời tới TP1 gấp 2.0 lần lỗ") and O.payoff(sig(), 102.0).endswith("gấp 0.5 lần lỗ")
    assert O.payoff(sig(direction="SHORT", stop_loss=102.0, take_profits=[96.0]), 101.0).endswith("lời tới TP gấp 5.0 lần lỗ")
    assert O.payoff(sig(), None) == O.payoff(sig(), 105.0) == O.payoff(sig(), 97.0) == ""


def test_the_list_puts_what_can_still_be_entered_first():
    rows = [(sig(id=1, symbol="AAA/USDT:USDT"), "SKIPPED"), (sig(id=2, symbol="BBB/USDT:USDT"), None),
            (sig(id=3, symbol="CCC/USDT:USDT"), None)]
    m = O.list_message(rows, {"AAA/USDT:USDT": 100.0, "BBB/USDT:USDT": 102.0, "CCC/USDT:USDT": 100.0}, 0.25, NOW)
    t = plain(m)
    assert t.startswith("📡 SCANNER · 3 TÍN HIỆU CHƯA VÀO") and t.index("CCC") < t.index("BBB") < t.index("AAA")
    assert "gửi 5h trước" in t and "(bạn đã bỏ qua)" in t
    assert [b["callback_data"] for b in m["reply_markup"]["inline_keyboard"][0]] == ["s:3:show", "s:2:show", "s:1:show"]
    assert "Không có tín hiệu nào" in plain(O.list_message([], {}, 0.25, NOW))


def test_a_long_list_stays_within_one_message():
    rows = [(sig(id=i), "SKIPPED") for i in range(20)]
    m = O.list_message(rows, {"SOL/USDT:USDT": 99.0}, 0.25, NOW)
    assert "Còn 5 tín hiệu nữa" in m["text"] and len(plain(m)) < 4096


def test_the_trade_that_ran_wins_over_earlier_choices():
    def t(status):
        return NS(signal_id=1, status=status)

    assert O._own_status([t("SKIPPED"), t("OPEN")]) == {1: "OPEN"}
    assert O._own_status([t("CLOSED"), t("SKIPPED")]) == {1: "CLOSED"}
    assert O._own_status([t("SKIPPED"), t("CANCELLED")]) == {1: "CANCELLED"}


def test_detail_buttons_follow_what_can_be_done():
    def show(own=None, can=True, **change):
        m = O.detail_message(sig(**change), own, 100.0, 0.25, 48, can, NOW)
        return plain(m), [b.get("callback_data") for row in m["reply_markup"]["inline_keyboard"] for b in row]

    t, keys = show()
    assert "TÍN HIỆU #7" in t and "TP2 108" in t and "tới 14:00 28/12" in t and keys[0] == "s:7:enter" and keys[-2:] == ["s:7:review", None]
    assert "s:7:review" not in show(mfe_r=2.5)[1]     # TP1 was reached: nothing left to judge
    assert show(can=False)[1] == [None]
    t, keys = show("OPEN")
    assert "đang có lệnh real" in t and keys == [None]
    t, keys = show(status="CLOSED_LOSS", outcome_rr=-1.0)
    assert "đã đóng: ❌ THUA (−1.00R)" in t and keys == [None]


# --- service and bot --------------------------------------------------------------------

def test_the_list_leaves_out_what_the_trader_entered(env, monkeypatch):  # noqa: F811
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "1")
    env.store.mark_notified(env.sid, True, 321)
    assert "1 TÍN HIỆU" in env.get("/open-signals/message").json()["message"]["text"]
    one = env.get(f"/signals/{env.sid}/message").json()
    assert one["reply_to"] == 321 and one["message"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"s:{env.sid}:enter"
    env.price["now"] = None
    assert "chưa lấy được giá" in env.get("/open-signals/message").json()["message"]["text"].lower()
    env.price["now"] = 101.0
    enter(env)
    t = env.get("/open-signals/message").json()["message"]["text"]
    assert "Không có tín hiệu nào" in t
    assert env.get("/signals/999/message").status_code == 404


def test_the_bot_threads_a_signal_under_its_own_message():
    answer = {("GET", "/signals/7/message"): (200, {"message": {"text": "TIN", "reply_markup": None}, "reply_to": 321})}
    api, tg = go(tap("s:7:show"), answer)
    assert tg.sent == [("TIN", 321)] and ("POST", "/telegram-messages", {"message_id": 900, "signal_id": 7}) in api.calls
    api, tg = go(reply("/tinhieu", to=None), {("GET", "/open-signals/message"): (200, {"message": {"text": "DS", "reply_markup": None}})})
    assert api.calls == [("GET", "/open-signals/message", None)] and tg.sent == [("DS", 12)]
    api, tg = go(reply("/tinhieu", to=None, user=7))
    assert api.calls == [] and tg.sent == []
