"""/thongke: closed trades by day, week and strategy."""

import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from service import report as R
from service.alerts import alert_once_a_day
from tests.test_bot_handlers import go, reply, tap
from tests.test_real_api import enter, env  # noqa: F401

THURSDAY = date(2026, 12, 31)


def at(day, hour=5):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


def trade(day, net, method="trend-pullback", gross=None, hour=5, **change):
    return NS(**{**dict(status="CLOSED", closed_at=at(day, hour), method=method, net_r=net, gross_r=net if gross is None else gross,
                        fill_price=100.0, initial_stop=98.0, qty=10.0), **change})


def signal(day, r, status, method="liquidity-sweep", net=None):
    return NS(status=status, closed_at=at(day), method=method, outcome_rr=r, net_r=net)


def plain(message):
    return re.sub(r"<[^>]+>", "", message["text"])


REAL = R.real_rows([trade(28, -1.0), trade(28, 2.0, "manual"), trade(31, 0.3), trade(23, 1.0),
                    trade(31, None, status="OPEN"), trade(31, None, status="SKIPPED", closed_at=None)], 0.5)
SIGNALS = R.signal_rows([signal(29, 1.5, "CLOSED_WIN", net=1.4), signal(29, -1.0, "CLOSED_LOSS"), signal(29, 0, "ACTIVE")], 20)


def test_this_week_in_detail():
    m = R.period_message("week", "real", REAL, SIGNALS, THURSDAY, 20)
    assert plain(m) == (
        "📊 THỐNG KÊ · tuần 28/12 – 03/01\n\n"
        "💼 LỆNH REAL · 3 lệnh đã đóng\n🏆 1 thắng · ❌ 1 thua · 🤝 1 hoà · winrate 50%\n"
        "Lời +$46.00 · Lỗ −$20.00\nCòn lại: +$26.00 (+1.30R)\n\n"
        "Theo chiến lược\nmanual: 1 lệnh, 1 thắng, +$40.00\ntrend-pullback: 2 lệnh, 1 thua 1 hoà, −$14.00\n\n"
        "Theo ngày\nT2 28/12: 2 lệnh, +$20.00\nT5 31/12: 1 lệnh, +$6.00\n\n"
        "📡 SCANNER · 2 lệnh đã đóng (giả định 1R = $20)\n🏆 1 thắng · ❌ 1 thua · 🤝 0 hoà · winrate 50%\n"
        "Lời +$28.00 · Lỗ −$20.00\nCòn lại: +$8.00 (+0.40R)\n\n"
        "Đã trừ phí và funding, riêng 1 lệnh đang tính.")
    rows = m["reply_markup"]["inline_keyboard"]
    assert [b["callback_data"] for b in rows[0]] == ["t:day:real", "t:week:real", "t:last:real", "t:weeks:real"]
    assert rows[1][0]["callback_data"] == "t:week:signal"


def test_the_other_periods():
    def say(period, source="real"):
        return plain(R.period_message(period, source, REAL, SIGNALS, THURSDAY, 20))

    last = say("last")
    assert "tuần 21/12 – 27/12" in last and "1 lệnh đã đóng" in last and "SCANNER\nChưa có lệnh nào đóng." in last
    today = say("day")
    assert "hôm nay 31/12" in today and "7 ngày gần nhất\nT2 28/12: 2 lệnh" in today and "23/12" not in today
    weeks = say("weeks")
    assert "28/12 – 03/01: 3 lệnh, 1 thắng 1 thua 1 hoà, +$26.00\n21/12 – 27/12: 1 lệnh, 1 thắng, +$20.00" in weeks
    scanner = say("week", "signal")
    assert "LỆNH REAL" not in scanner and "liquidity-sweep: 2 lệnh" in scanner and "T3 29/12" in scanner
    assert plain(R.period_message("week", "real", [], [], THURSDAY, 20)).count("Chưa có lệnh nào đóng.") == 2


def test_the_day_is_the_one_in_vietnam():
    [row] = R.real_rows([trade(30, 1.0, hour=18)], 0.5)
    assert row.day == THURSDAY


def test_a_long_history_fits_one_message():
    rows = R.signal_rows([NS(status="CLOSED_WIN", closed_at=at(31) - timedelta(days=i), method="m", outcome_rr=1.0, net_r=1.0)
                          for i in range(700)], 20)
    m = R.period_message("weeks", "signal", [], rows, THURSDAY, 20)
    assert "tuần trước đó)" in m["text"] and len(m["text"]) < 4096


METHODS = ["trend-pullback", "liquidity-sweep", "breakout-volume", "daily-breakout", "wave-pullback", "sweep-shift", "manual"]


@pytest.mark.parametrize("typed, found", [
    ("sweep", "liquidity-sweep"), ("shift", "sweep-shift"), ("sweep shift", "sweep-shift"), ("sweep-s", "sweep-shift"), ("pullback", "trend-pullback"), ("liq", "liquidity-sweep"), ("Trend", "trend-pullback"), ("breakout", "breakout-volume"), ("daily", "daily-breakout"),
    ("wave pullback", "wave-pullback"), ("tự nhập", "manual"), ("vao", "manual"), ("xyz", None), ("e", None), ("", None)])
def test_find_method(typed, found):
    assert R.find_method(typed, METHODS) == found


def test_the_route(env):  # noqa: F811
    def ask(query=""):
        return env.get("/report/message" + query)

    assert "THỐNG KÊ</b> · tuần" in ask().json()["message"]["text"]
    assert "hôm nay" in ask("?about=Ng%C3%A0y").json()["message"]["text"]
    assert "từng tuần" in ask("?about=tu%E1%BA%A7n").json()["message"]["text"]
    assert "từng tuần" in ask("?about=weeks&source=signal").json()["message"]["text"]
    assert "liquidity-sweep · từ trước tới nay" in ask("?about=sweep").json()["message"]["text"]
    assert ask("?about=abc").status_code == 404 and "/thongke ngay" in ask("?about=abc").json()["message"]


@pytest.mark.parametrize("update, path", [
    (reply("/thongke", to=None), "/report/message"), (reply("/thongke@some_bot", to=None), "/report/message"),
    (reply("/ThongKe tuần trước", to=None), "/report/message?about=tu%E1%BA%A7n%20tr%C6%B0%E1%BB%9Bc"),
    (tap("t:last:signal"), "/report/message?about=last&source=signal")])
def test_the_command_and_its_buttons(update, path):
    api, tg = go(update, {("GET", path): (200, {"message": {"text": "ok", "reply_markup": None}})})
    assert api.calls == [("GET", path, None)] and tg.sent[0][0] == "ok"


@pytest.mark.parametrize("typed, first", [("/help", "<b>Các lệnh"), ("/khac", "Bot không hiểu"), ("/scan sol long", "Bot không hiểu")])
def test_help_and_what_the_bot_does_not_know(typed, first):
    api, tg = go(reply(typed, to=None))
    assert api.calls == [] and tg.sent[0][0].startswith(first) and "/thongke: " in tg.sent[0][0]


def test_an_alert_is_told_once_a_day(tmp_path):
    sent, state = [], tmp_path / "a.json"

    def tell(kind, ok=True):
        return alert_once_a_day(kind, "x", "t", "c", state, send=lambda *a: sent.append(a) or ok)

    assert not tell("busy", ok=False)  # Telegram did not take it: tried again
    assert tell("busy") and not tell("busy") and tell("empty") and len(sent) == 3
    state.write_text('{"busy": "2020-01-01"}')
    assert tell("busy")
    state.write_text("not json")
    assert tell("busy")


def test_an_edit_of_an_open_trade_says_so(env):  # noqa: F811
    trade_id = enter(env).json()["trade"]["id"]
    got = env.post(f"/real-trades/{trade_id}/fill").json()
    assert "ĐÃ KHỚP" in got["message"]["text"]
    stop = got["trade"]["stop_loss"]
    moved = env.patch(f"/real-trades/{trade_id}", json={"stop_loss": stop * 1.001}).json()
    assert "✏️ ĐÃ SỬA" in moved["message"]["text"] and "ĐÃ KHỚP" not in moved["message"]["text"]
    fixed = env.post(f"/real-trades/{trade_id}/fill", json={"price": got["trade"]["fill_price"] * 1.0001}).json()
    assert "✏️ ĐÃ SỬA" in fixed["message"]["text"]
