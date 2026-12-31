"""/review of an open real trade: the question's checks, the endpoint, the message."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from sqlalchemy.orm import Session

from service import chart_review as C
from service import held_review as H
from service.app import app
from service.real_messages import held_review_message
from service.real_models import HeldReviewRecord
from shared import review as R
from shared.config import load_config
from tests.test_chart_review import LLM, fetched, reply  # noqa: F401
from tests.test_real_api import enter, env  # noqa: F401
from tests.test_review_rules import FRAMES, NONE, READ, factors, obs

HELD = {"symbol": "ETH/USDT:USDT", "method": "trend-pullback", "direction": "LONG", "entry": 99.0, "stop": 98.0,
        "risk": 2.0, "target": 104.0, "target_name": "TP1", "taken": 0.0, "trail": False}
HOLD = {"verdict": "HOLD", "comparison": "cùng hướng", "factors": factors(trend="bad", btc="bad"), "target_chance": 50, "sl_chance": 45,
        "exit_if": "nến H1 đóng dưới 98", "exit_price": 99.5}
SHORT_READ = {**READ, "decision": "SHORT", "lean": "SHORT"}


def test_what_holding_needs_to_beat_closing_now():
    assert R.hold_needs_pct(HELD, 100.0) == pytest.approx(100 * 2 / 6)
    assert R.hold_needs_pct({**HELD, "direction": "SHORT", "stop": 104.0, "target": 98.0}, 100.0) == pytest.approx(100 * 4 / 6)
    assert R.hold_needs_pct(HELD, 97.0) is None and R.hold_needs_pct(HELD, 105.0) is None


@pytest.mark.parametrize("change, read, hard, soft", [
    ({}, READ, 0, 0),
    ({"target_chance": 0}, READ, 1, 0),
    ({"exit_if": " "}, READ, 1, 0),
    ({"target_chance": 20}, READ, 0, 1),                       # HOLD, yet worse than closing now
    ({"verdict": "EXIT", "target_chance": 60, "sl_chance": 30}, READ, 0, 1),    # EXIT, yet better than closing now
    ({"verdict": "CAREFUL", "target_chance": 20}, READ, 0, 0),
    ({}, SHORT_READ, 0, 1),                                    # HOLD a LONG after choosing SHORT
    ({"exit_price": 98.2}, READ, 0, 1), ({"exit_price": 97}, READ, 0, 1),  # says no more than the stop
    ({"factors": [{**f, "price": 150.0} if f["factor"] == "path" else f for f in factors()]}, READ, 0, 1)])
def test_checks_of_the_answer(change, read, hard, soft):
    p = R.check_hold({**HOLD, **change}, read, HELD, FRAMES)
    assert (len(p.hard), len(p.soft)) == (hard, soft), (p.hard, p.soft)


def test_repair_drops_what_is_not_on_the_chart_and_a_contradicting_hold():
    for verdict, chance in (("EXIT", 60), ("HOLD", 20)):  # against its own odds (33% needed)
        assert R.repair_hold({**HOLD, "verdict": verdict, "target_chance": chance, "sl_chance": 30}, READ, HELD, FRAMES)["verdict"] == "CAREFUL"
    out = R.repair_hold({**HOLD, "factors": [{**factors()[0], "price": 150.0}, *factors()[1:]]}, SHORT_READ, HELD, FRAMES)
    assert (out["verdict"], [f["factor"] for f in out["factors"]]) == ("CAREFUL", ["trend", "reaction", "stop", "btc"])


def test_the_numbers_shown():
    t = R.held_text({**HELD, "taken": 0.4, "trail": True}, NONE, 100.0)
    for part in ("Vào 99, giá lúc này 100 (+0.50R)", "SL hiện tại 98 (-0.50R)", "TP1 104 (+2.50R)", "Đã chốt 40%, còn giữ 60%",
                 "SL được kéo theo swing", "nằm trước đích: 100.8", "ngược hướng với phía bạn nghiêng về"):
        assert part in t, part


def test_the_trade_stays_hidden_until_the_chart_is_read(fetched):  # noqa: F811
    llm = LLM(reply("submit_read", READ), reply("submit_hold", HOLD))
    out = C.review_held(HELD, load_config(), llm, None, out=lambda *_: None)
    assert (out["hold"]["verdict"], out["needs_pct"], out["price"]) == ("HOLD", 33.3, 100.0)
    first = json.dumps(llm.requests[0], ensure_ascii=False)
    assert "ETH" not in first and "đang giữ" not in first and "submit_hold" not in first
    second = llm.requests[1]["messages"][-1]["content"]
    assert "Coin: ETH" in second and "SL hiện tại 98" in second and "được đề xuất" not in second


def test_a_proposed_trade_never_gets_the_held_question():
    first, proposed, held, _ = C.prompts()
    assert "submit_hold" not in first + proposed and "submit_review" not in held and "đang giữ" not in first


# --- the endpoint ---------------------------------------------------------------------

RESULT = {"read": NONE, "hold": HOLD, "price": 100.2, "needs_pct": 40.0, "target": 104.0, "target_name": "TP1",
          "stop": 98.0, "version": 2, "model": "m", "cost_usd": 0.005, "resubmits": 0}


@pytest.fixture
def desk(env):  # noqa: F811
    tid = enter(env, fill_price=100).json()["trade"]["id"]
    trade = env.real.get(tid)
    if trade.status != "OPEN":
        env.real.update(tid, trade.version, status="OPEN", fill_price=100.0, initial_stop=98.0,
                        filled_at=datetime.now(timezone.utc))
    env.tid, env.asked, env.answer = tid, [], RESULT

    def read(held):
        env.asked.append(held)
        if isinstance(env.answer, Exception):
            raise env.answer
        return env.answer

    app.dependency_overrides[H.get_chart_reader] = lambda: read
    with respx.mock(assert_all_called=False) as mock:
        env.sent = mock.post("https://api.telegram.org/bottg-token/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 900}}))
        mock.route(host="testserver").pass_through()
        yield env


def rows(c):
    with Session(c.store.engine) as s:
        return [(r.status, r.verdict, r.r_now) for r in s.query(HeldReviewRecord)]


def ask(c, **body):
    return c.post("/held-reviews", json=body)


def told(c, i=-1):
    return json.loads(c.sent.calls[i].request.content)


def test_a_review_answers_at_once_then_sends_the_opinion(desk):
    before = desk.real.get(desk.tid).version
    r = ask(desk, trade_id=desk.tid, reply_to=55)
    assert r.status_code == 200 and "Đang đọc lại chart SOL" in r.json()["message"]["text"]
    assert rows(desk) == [("DONE", "HOLD", 0.5)]
    m = told(desk)
    assert "REVIEW</b> · 💼 🟢" in m["text"] and "✅ GIỮ" in m["text"] and m["reply_parameters"]["message_id"] == 55
    assert desk.real.find_message("chat1", 900)[1] == desk.tid      # a reply to it edits the trade
    assert desk.real.get(desk.tid).version == before                # advice only
    assert desk.asked[0]["target"] == 104 and desk.asked[0]["target_name"] == "TP1"


def test_the_opinion_goes_under_the_signal_the_trade_came_from(desk):
    """As the other messages about a real trade; not under what the trader typed."""
    desk.store.mark_notified(desk.real.get(desk.tid).signal_id, True, message_id=321)
    first = ask(desk, coin="sol", reply_to=55).json()
    assert "Đang đọc lại chart" in first["message"]["text"] and "reply_to" not in first  # this one answers the trader
    assert told(desk)["reply_parameters"]["message_id"] == 321
    again = ask(desk, coin="sol", reply_to=56).json()
    if len(desk.asked) == 1:  # the stored opinion, sent again by the bot
        assert "✅ GIỮ" in again["message"]["text"] and again["reply_to"] == 321


def test_the_same_candle_is_not_paid_for_twice(desk):
    ask(desk, trade_id=desk.tid)
    again = ask(desk, trade_id=desk.tid).json()["message"]["text"]
    if len(desk.asked) == 1:  # both calls fell in one M15 candle
        assert "✅ GIỮ" in again


def test_choose_when_no_trade_is_named(desk):
    keys = ask(desk).json()["message"]["reply_markup"]["inline_keyboard"]
    assert keys[0][0]["callback_data"] == f"r:{desk.tid}:review" and not desk.asked
    assert ask(desk, coin="sol").status_code == 200 and len(desk.asked) == 1
    assert ask(desk, coin="btc").status_code == 404 and ask(desk, trade_id=999).status_code == 409


def test_limits(desk, monkeypatch):
    now = datetime.now(timezone.utc)
    with Session(desk.store.engine) as s:
        s.add(HeldReviewRecord(real_trade_id=5, status="RUNNING", created_at=now))
        s.commit()
    assert ask(desk, trade_id=desk.tid).json()["errors"] == ["busy"]
    with Session(desk.store.engine) as s:   # its process died: does not block for ever
        s.query(HeldReviewRecord).update({"created_at": now - timedelta(minutes=21)})
        s.commit()
    monkeypatch.setattr(H.cfg.reviewer, "held_max_per_day", 0)
    r = ask(desk, trade_id=desk.tid)
    assert r.status_code == 429 and not desk.asked
    monkeypatch.setattr(H.cfg.reviewer, "held_max_per_day", 5)
    assert ask(desk, trade_id=desk.tid).status_code == 200


@pytest.mark.parametrize("error, words", [(C.StopRun("402"), "hết tiền"), (C.ReviewFailed("x"), "không trả lời được")])
def test_a_failure_is_told_and_stored(desk, error, words):
    desk.answer = error
    assert ask(desk, trade_id=desk.tid).status_code == 200
    assert words in told(desk)["text"] and rows(desk) == [("FAILED", None, None)]


def test_a_trade_closed_meanwhile_gets_no_advice(desk):
    def close(held):
        t = desk.real.get(desk.tid)
        desk.real.update(desk.tid, t.version, status="CLOSED")
        return RESULT

    app.dependency_overrides[H.get_chart_reader] = lambda: close
    ask(desk, trade_id=desk.tid)
    assert "đã đóng trong lúc" in told(desk)["text"] and "GIỮ" not in told(desk)["text"]


def test_text_from_the_model_is_escaped(desk):
    desk.answer = {**RESULT, "hold": {**HOLD, "exit_if": "<b>x</b> & y"}}
    ask(desk, trade_id=desk.tid)
    assert "&lt;b&gt;x&lt;/b&gt; &amp; y" in told(desk)["text"]


def test_the_message_says_why_the_reviewer_took_its_side(desk):
    desk.answer = {**RESULT, "read": {**NONE, "decision": "SHORT", "take_profits": [97.0], "observations": [
        {**obs("for_long"), "text": "lý do LONG"}, {**obs("for_short"), "text": "lý do SHORT"}]},
        "hold": {**HOLD, "exit_if": "Thoát LONG nếu nến H1 đóng dưới 98."}}
    ask(desk, trade_id=desk.tid)
    t = told(desk)["text"]
    assert "chọn SHORT" not in t and "lý do" not in t and "<b>Nên thoát nếu:</b> nến H1 đóng dưới 98" in t
    full = desk.get("/held-reviews/trade/1/message").json()["message"]
    assert "AI chọn SHORT" in full["text"] and "lý do" not in full["text"] and "Ý kiến tham khảo" in full["text"] and full["reply_markup"] is None
    assert desk.get("/held-reviews/trade/99/message").status_code == desk.get("/held-reviews/entry/1/message").status_code == 404
    first = json.loads(desk.sent.calls[-1].request.content)["reply_markup"]["inline_keyboard"][0]
    assert first == [{"text": "Xem đầy đủ", "callback_data": "h:1:full"}]
    assert "Nên thoát nếu" not in held_review_message(desk.real.get(desk.tid), {**desk.answer, "hold": {**HOLD, "verdict": "EXIT"}}, None)["text"]
    runner = held_review_message(desk.real.get(desk.tid), {**desk.answer, "target_name": "mốc"}, None)["text"]
    assert " · tới +" in runner and "mốc" not in runner


@pytest.mark.parametrize("written", ["Thoát nếu nến H1 đóng dưới 98", "nếu nến H1 đóng dưới 98", "Đóng lệnh khi nến H1 đóng dưới 98",
                                     "nến H1 đóng dưới 98"])
def test_the_exit_condition_does_not_repeat_the_label(written):
    from service.real_messages import _EXIT_OPENING
    from service.telegram import said_text

    assert said_text(written, _EXIT_OPENING) == "nến H1 đóng dưới 98"


# --- a signal the trader has not entered -------------------------------------------------

@pytest.fixture
def waiting(env):  # noqa: F811
    from tests.test_review_rules import REVIEW

    env.asked = []
    env.answer = {"version": 4, "verdict": "CONFIRM", "read": NONE, "review": REVIEW, "breakeven_pct": 43.0, "barrier_r": 0.4}
    env.store.mark_notified(env.sid, True, 321)

    def read(facts):
        env.asked.append(facts)
        if isinstance(env.answer, Exception):
            raise env.answer
        return dict(env.answer)

    app.dependency_overrides[H.get_signal_reader] = lambda: read
    app.dependency_overrides[H.get_chart_reader] = lambda: pytest.fail
    with respx.mock(assert_all_called=False) as mock:
        env.sent = mock.post("https://api.telegram.org/bottg-token/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 901}}))
        mock.route(host="testserver").pass_through()
        yield env


def rechecks(c):
    from service.real_models import SignalRecheckRecord

    with Session(c.store.engine) as s:
        return [(r.status, r.verdict, r.price) for r in s.query(SignalRecheckRecord)]


@pytest.mark.parametrize("how", ["id", "coin"])
def test_a_signal_is_judged_at_the_price_now(waiting, how):
    r = ask(waiting, **({"signal_id": waiting.sid} if how == "id" else {"coin": "sol"}))
    assert r.status_code == 200 and "Đang đọc lại chart SOL" in r.json()["message"]["text"]
    facts = waiting.asked[0]
    shown = C.trade_text(facts, NONE, 101.0, load_config())
    assert "Setup được tìm thấy 0 phút trước, khi giá ở 100." in shown and "Entry 101 " in shown
    assert (facts["entry"], facts["stop_loss"], facts["take_profits"]) == (101.0, 98, [104, 108])
    m = told(waiting)
    for part in ("✅ ỦNG HỘ", "101</code> (+1.0% so với entry)", "chạm TP1 <b>45%</b>", "chạm SL <b>40%</b>", "AI đang nghiêng về SHORT"):
        assert part in m["text"], part
    assert m["reply_parameters"]["message_id"] == 321 and rechecks(waiting) == [("DONE", "CONFIRM", 101.0)]
    assert waiting.store.get(waiting.sid).review is None            # the first review is another matter
    full = waiting.get("/held-reviews/signal/1/message").json()
    assert full["signal"] == {"id": waiting.sid} and "entry gốc" in full["message"]["text"] and "RR mới (tới TP1): 1:1.0" in full["message"]["text"]
    assert waiting.real.find_message("chat1", 901)[0] == waiting.sid


def test_the_plan_is_the_one_a_trade_filled_now_would_get(waiting):
    ask(waiting, signal_id=waiting.sid)
    trade = enter(waiting, fill_price=101).json()["trade"]
    assert json.loads(json.dumps(waiting.asked[0]["management"])) == trade["management"]


def test_nothing_is_paid_for_a_setup_that_is_over(waiting):
    for price, status, code in ((104.5, 409, "setup_over"), (97.0, 409, "setup_over"), (None, 503, "live_price_unavailable")):
        waiting.price["now"] = price
        r = ask(waiting, signal_id=waiting.sid)
        assert (r.status_code, r.json()["errors"]) == (status, [code])
    waiting.price["now"] = 101.0
    enter(waiting)
    assert ask(waiting, signal_id=waiting.sid).json()["errors"] == ["wrong_state"]
    assert not waiting.asked and not rechecks(waiting)


def test_trades_and_signals_share_the_daily_limit_and_the_queue(waiting, monkeypatch):
    now = datetime.now(timezone.utc)
    with Session(waiting.store.engine) as s:
        s.add(HeldReviewRecord(real_trade_id=5, status="RUNNING", created_at=now))
        s.commit()
    assert ask(waiting, signal_id=waiting.sid).json()["errors"] == ["busy"]
    with Session(waiting.store.engine) as s:
        s.query(HeldReviewRecord).update({"status": "FAILED"})
        s.commit()
    monkeypatch.setattr(H.cfg.reviewer, "held_max_per_day", 1)
    assert ask(waiting, signal_id=waiting.sid).status_code == 429 and not waiting.asked


def test_a_failed_recheck_is_told(waiting):
    waiting.answer = C.ReviewFailed("x")
    ask(waiting, signal_id=waiting.sid)
    assert "Chưa review được" in told(waiting)["text"] and rechecks(waiting) == [("FAILED", None, 101.0)]


def test_the_choice_names_both_kinds(waiting):
    keys = ask(waiting).json()["message"]["reply_markup"]["inline_keyboard"][0]
    assert [(k["text"], k["callback_data"]) for k in keys] == [("📡 SOL LONG", f"s:{waiting.sid}:review")]


def test_a_warning_at_the_stop_is_sent_back_for_an_earlier_one():
    from tests.test_review_rules import REVIEW, TRADE

    late = R.check_review({**REVIEW, "wrong_price": 99.2}, READ, TRADE, FRAMES)
    assert not late.hard and "chạm SL thì ai cũng biết" in late.soft[0]
    assert not any("chạm SL" in p for p in R.check_review({**REVIEW, "wrong_price": 102.0}, READ, TRADE, FRAMES).soft)
    short = {"direction": "SHORT", "entry": 100.0, "stop_loss": 102.0, "take_profits": [96.0]}
    assert R._late_warning(101.8, short["entry"], short["stop_loss"]) and not R._late_warning(101.0, 100.0, 102.0)
