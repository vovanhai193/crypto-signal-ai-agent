"""/vao (a trade the trader types in, reviewed before they enter) and /dong."""

import json
import multiprocessing
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from sqlalchemy.orm import Session

from bot.api import ServiceApi, Telegram
from bot.handlers import handle_update
from bot.parse import ParseError, parse_close, parse_edit, parse_new
from service import chart_review as C
from service import held_review as H
from service import manual_api
from service import real_trades as rules
from service.app import app
from service.deps import get_symbols_reader
from service.real_models import EntryReviewRecord, HeldReviewRecord
from service.real_store import RealTradeStore
from service.real_tracker import run_real_tracker
from service.real_trades import Edit, RealTradeError
from service.store import SignalStore
from service.telegram import send_telegram
from shared.config import load_config
from tests.test_chart_review import LLM, fetched, reply  # noqa: F401
from tests.test_real_api import enter as enter_signal
from tests.test_real_api import env  # noqa: F401
from tests.test_real_tracker import Exchange
from tests.test_review_rules import READ, REVIEW

CFG = load_config()
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
SOL = "SOL/USDT:USDT"
FIT = {"fit": "RIGHT", "text": "t", **{k: READ["observations"][0][k] for k in ("timeframe", "bars", "price")}}


# ------------------------------------------------------------------ what is typed

def test_what_can_be_typed():
    assert parse_new("SOL long entry 181.5 sl 178.5 tp 188,194 lý do hồi về đáy cũ") == dict(
        coin="SOL", direction="LONG", entry=181.5, stop_loss=178.5, take_profits=[188, 194], reason="hồi về đáy cũ")
    assert parse_new("short btc sl 100 tp 90") == dict(coin="btc", direction="SHORT", stop_loss=100, take_profits=[90])


@pytest.mark.parametrize("typed", ['reason "giá phá đỉnh hồi H1 rồi hồi về"', "reason “giá phá đỉnh hồi H1 rồi hồi về”",
                                   "Reason: giá phá đỉnh hồi H1 rồi hồi về", 'lý do "giá phá đỉnh hồi H1 rồi hồi về"',
                                   'reason "giá phá đỉnh hồi H1 rồi hồi về'])
def test_the_ways_to_write_a_reason(typed):
    assert parse_new(f"strk long entry 0.0635565 sl 0.0587665 tp 0.0731366 {typed}") == dict(
        coin="strk", direction="LONG", entry=0.0635565, stop_loss=0.0587665, take_profits=[0.0731366],
        reason="giá phá đỉnh hồi H1 rồi hồi về")


def test_numbers_after_the_quotes_still_count():
    assert parse_new('sol long reason "đáy 97, sl 50" sl 98 tp 104 entry 100') == dict(
        coin="sol", direction="LONG", entry=100, stop_loss=98, take_profits=[104], reason="đáy 97, sl 50")
    assert parse_edit('reason "đổi ý" sl 97') == {"stop_loss": 97, "reason": "đổi ý"}


@pytest.mark.parametrize("text", ["sol long sl 98 tp 104 đáy cũ", 'sol long sl 98 tp 104 reason ""', "sol long sl 98 tp 104 reason",
                                  'sol long sl 98 tp 104 reason "x" đáy'])
def test_words_outside_the_reason_are_not_guessed(text):
    with pytest.raises(ParseError):
        parse_new(text)


def test_an_edit_still_takes_no_loose_words():
    with pytest.raises(ParseError):
        parse_edit("sl 97 đáy cũ")


def test_the_reason_is_never_read_as_numbers():
    out = parse_new("sol long sl 98 tp 104 ly do SL 50 dưới đáy, tp 999 <b>x</b>")
    assert (out["stop_loss"], out["take_profits"], out["reason"]) == (98, [104], "SL 50 dưới đáy, tp 999 <b>x</b>")
    assert parse_edit("lý do: entry 5") == {"reason": "entry 5"}
    assert parse_edit("sl 97 lý do đổi ý") == {"stop_loss": 97, "reason": "đổi ý"}


@pytest.mark.parametrize("text, words", [
    ("sol long tp 104", "Thiếu sl"), ("sol long", "Thiếu sl và tp"), ("sol sl 98 tp 104", "long hoặc short"),
    ("long sl 98 tp 104", "long hoặc short"), ("sol long sl 98 tp 104 risk 40", "Không cần ghi risk"),
    ("sol long sl 98 tp 104 khớp 100", "Vào lệnh xong"), ("sol long sl 98 tp 104 lý do", "đang trống"),
    ("sol long sl 98 tp 104 lý do " + "x" * 301, "300 ký tự"), ("sol long 98 104", "chưa hiểu"),
    ("sol long sl 98,5 tp 104", "dấu chấm")])
def test_what_is_refused_says_why(text, words):
    with pytest.raises(ParseError) as exc:
        parse_new(text)
    assert words in exc.value.message


def test_closing_words():
    assert (parse_close(""), parse_close("sol"), parse_close("sol 190.5")) == ({}, {"coin": "sol"}, {"coin": "sol", "price": 190.5})
    for bad in ("sol 1 2", "sol abc", "sol 190,5"):
        with pytest.raises(ParseError):
            parse_close(bad)


# ------------------------------------------------------------------------- rules

def typed(price=101.0, direction="LONG", now=NOW, **edit):
    edit = {"stop_loss": 98.0, "take_profits": [104.0, 108.0], **edit}
    v = rules.draft(SOL, direction, Edit(**edit), price, CFG, now, 7)
    return rules.with_values({"id": 1, "fill_price": None, "initial_stop": None, "edits": [], "exits": [], **v}, {})


def test_a_draft_takes_its_size_from_the_config_only():
    t = typed(entry=100.0)
    assert (t.status, t.signal_id, t.method, t.risk_usd) == ("DRAFT", None, "manual", CFG.risk.risk_per_trade_usd)
    assert t.qty == pytest.approx(CFG.risk.risk_per_trade_usd / 2)


@pytest.mark.parametrize("edit, price, code", [
    (dict(risk_usd=40), 101, "risk_fixed"), (dict(take_profits=[104, 106, 108]), 101, "too_many_targets"),
    (dict(stop_loss=102.0), 101, "invalid_sl_side"), (dict(take_profits=[99.0]), 101, "invalid_take_profit_side"),
    (dict(entry=100.0), 97.5, "setup_over"), (dict(entry=100.0), 104.5, "setup_over"),
    (dict(entry=10.0), 101, "too_far_from_price"), (dict(fill_price=100.0), 101, "wrong_state")])
def test_a_draft_that_cannot_be(edit, price, code):
    with pytest.raises(RealTradeError) as exc:
        typed(price, **edit)
    assert exc.value.code == code


def test_entering_uses_the_price_of_that_moment():
    now = NOW + timedelta(hours=1)
    v = rules.enter(typed(), 101.5, CFG, now, 9)          # no entry typed
    assert (v["status"], v["fill_price"], v["entry"], v["initial_stop"], v["review_id"]) == ("OPEN", 101.5, 101.5, 98, 9)
    assert v["qty"] == pytest.approx(CFG.risk.risk_per_trade_usd / 3.5)  # still 1R, at the new distance
    v = rules.enter(typed(entry=100.0), 101.5, CFG, now)
    assert (v["status"], v["expires_at"], v["fill_scan_from"]) == ("PENDING", now + timedelta(hours=12), now)
    v = rules.enter(typed(entry=100.0), 99.5, CFG, now)   # already better than asked
    assert (v["status"], v["fill_price"], v["fill_source"]) == ("OPEN", 99.5, "market")


@pytest.mark.parametrize("direction, sl, tp, over", [("LONG", 98.0, 104.0, (97.9, 98.0, 104.0)),
                                                     ("SHORT", 104.0, 98.0, (104.1, 104.0, 98.0))])
def test_entering_too_late(direction, sl, tp, over):
    t = typed(direction=direction, stop_loss=sl, take_profits=[tp])
    for price in over:
        with pytest.raises(RealTradeError, match="setup_over"):
            rules.enter(t, price, CFG, NOW)
    with pytest.raises(RealTradeError, match="draft_expired"):
        rules.enter(t, 101, CFG, NOW + timedelta(hours=4))


def test_the_plan_banks_one_r_then_moves_the_stop_to_the_entry():
    from service.management import Plan

    plan = Plan.from_json(rules.enter(typed(entry=100.0), 100.0, CFG, NOW)["management"])
    assert [(e.price, e.fraction) for e in plan.exits] == [(104.0, 0.5)] and plan.final == 108.0
    assert plan.stop_to_entry_after_exit and not plan.trail and plan.lock_trigger is None and plan.invalidation_level is None
    one = Plan.from_json(rules.enter(typed(entry=100.0, take_profits=[104.0]), 100.0, CFG, NOW)["management"])
    assert not one.exits and one.final == 104.0


def test_risk_and_reason_are_closed_after_entering():
    t = typed(entry=100.0)
    waiting = rules.with_values(t, rules.enter(t, 101, CFG, NOW))
    opened = rules.with_values(t, rules.enter(t, 100, CFG, NOW))
    for trade in (t, waiting, opened):
        with pytest.raises(RealTradeError, match="risk_fixed"):
            rules.edit_trade(trade, Edit(risk_usd=40), 101, CFG, None, NOW)
    for trade in (waiting, opened):
        with pytest.raises(RealTradeError, match="no_reason_here"):
            rules.edit_trade(trade, Edit(reason="x"), 101, CFG, None, NOW)
    assert rules.edit_trade(t, Edit(reason="x"), 101, CFG, None, NOW)["reason"] == "x"


# ----------------------------------------------------------------------- service

def verdict(name="REJECT"):
    return {"version": C.VERSION, "verdict": name, "relation": "aside", "lean_relation": "same", "read": READ,
            "review": {**REVIEW, "verdict": name}, "breakeven_pct": 33.0, "barrier_r": 1.0, "model": "m", "cost_usd": 0.0,
            "resubmits": 0}


@pytest.fixture
def desk(env):  # noqa: F811
    env.asked, env.answer, env.during = [], verdict(), None

    def read(facts):
        env.asked.append(facts)
        if env.during:
            env.during()
        if isinstance(env.answer, Exception):
            raise env.answer
        return json.loads(json.dumps(env.answer))

    app.dependency_overrides[H.get_signal_reader] = lambda: read
    app.dependency_overrides[get_symbols_reader] = lambda: (lambda: {SOL, "1000PEPE/USDT:USDT"})
    with respx.mock(assert_all_called=False) as mock:
        env.sent = mock.post("https://api.telegram.org/bottg-token/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 900}}))
        mock.route(host="testserver").pass_through()
        yield env


def vao(c, message_id=70, **over):
    body = {"coin": "sol", "direction": "LONG", "stop_loss": 98, "take_profits": [104, 108], "message_id": message_id, **over}
    return c.post("/real-trades", json={k: v for k, v in body.items() if v is not None})


def told(c, i=-1):
    return json.loads(c.sent.calls[i].request.content)


def labels(message):
    return [b["text"] for row in message["reply_markup"]["inline_keyboard"] for b in row]


def reviews(c):
    with Session(c.store.engine) as s:
        return [(r.id, r.status, r.verdict, r.entry) for r in s.query(EntryReviewRecord)]


def test_typed_reviewed_then_entered(desk):
    r = vao(desk, entry=100, reason="đáy <cũ>")
    body = r.json()
    text, tid = body["message"]["text"], body["trade"]["id"]
    assert r.status_code == 201 and body["trade"]["status"] == "DRAFT"
    assert "ĐANG CÂN NHẮC" in text and "Lý do: đáy &lt;cũ&gt;" in text and "đang đọc chart" in text
    assert labels(body["message"])[:3] == ["Vào luôn", "✏️ Sửa", "Bỏ qua"]
    m = told(desk)
    assert "REVIEW</b> · 🟢 SOL LONG · lệnh tự nhập" in m["text"] and "PHẢN ĐỐI" in m["text"]
    assert m["reply_parameters"]["message_id"] == 70 and labels(m)[:2] == ["Xem đầy đủ", "Vào lệnh"]   # advice only: still enterable
    assert desk.real.find_message("chat1", 900) == (None, tid)
    assert "CHỜ KHỚP" not in desk.get("/real-trades/overview").json()["message"]["text"]
    entered = desk.post(f"/real-trades/{tid}/enter").json()
    assert entered["trade"]["status"] == "PENDING" and "Tự huỷ sau 12h00' nữa" in entered["message"]["text"]
    assert entered["trade"]["review_id"] == reviews(desk)[0][0]
    assert desk.post(f"/real-trades/{tid}/enter").json()["trade"]["version"] == entered["trade"]["version"]  # double tap


def test_the_model_never_learns_whose_trade_it_is(desk, fetched):  # noqa: F811
    vao(desk, entry=99, reason="BÍ MẬT")
    facts = desk.asked[0]
    llm = LLM(reply("submit_read", READ), reply("submit_review", REVIEW), reply("submit_reason", FIT))
    out = C.review_signal(facts, load_config(), llm, None, out=lambda *_: None)
    sent = json.dumps(llm.requests[:2], ensure_ascii=False)
    assert len(llm.requests) == 3 and "BÍ MẬT" in llm.requests[2]["messages"][-1]["content"]
    assert (out["verdict"], out["reason_check"]) == ("CONFIRM", FIT)
    assert "Lệnh chờ: chỉ vào khi giá về entry" in sent and "Coin: SOL" in sent
    for secret in ("BÍ MẬT", "tự nhập", "manual", "$", "risk_usd"):
        assert secret not in sent.replace(json.dumps(C.prompts()[0], ensure_ascii=False), ""), secret
    assert "Coin: SOL" not in json.dumps(llm.requests[0], ensure_ascii=False)


def ask_with(third, reason="đáy cũ", tries=1):
    signal = dict(symbol=SOL, direction="LONG", entry=100, stop_loss=98, take_profits=[104], method="manual", ltf="1h",
                  created_at=NOW.isoformat(), trader_reason=reason)
    llm = LLM(reply("submit_read", READ), reply("submit_review", REVIEW), *[third] * tries)
    return C.review_signal(signal, load_config(), llm, None, out=lambda *_: None), llm


@pytest.mark.parametrize("third, tries", [
    (RuntimeError("down"), 1), (reply(content="không biết"), 2), (reply("submit_reason", {**FIT, "price": 999.0}), 2),
    (reply("submit_reason", {"fit": "RIGHT", "text": "t"}), 2), (reply("submit_reason", {**FIT, "fit": "MAYBE"}), 2)])
def test_a_failed_third_question_costs_only_itself(fetched, third, tries):  # noqa: F811
    out, llm = ask_with(third, tries=tries)
    assert out["verdict"] == "CONFIRM" and out["reason_check"] is None and len(llm.requests) == 2 + tries


def test_a_reason_no_candle_can_show(fetched):  # noqa: F811
    out, _ = ask_with(reply("submit_reason", {"fit": "UNCLEAR", "text": "tin tức"}))
    assert out["reason_check"]["fit"] == "UNCLEAR"


def test_no_reason_no_third_question(fetched):  # noqa: F811
    out, llm = ask_with(None, reason=None, tries=0)
    assert len(llm.requests) == 2 and "reason_check" not in out


def test_only_the_last_part_of_the_skill_speaks_of_a_reason():
    parts = C.prompts()
    assert len(parts) == 4 and "submit_reason" in parts[3]
    assert not any("submit_reason" in p or "PHẦN" in p for p in parts[:3])


def test_the_reason_is_judged_in_the_message(desk):
    desk.answer = {**verdict(), "reason_check": {**FIT, "fit": "PARTLY", "text": "có đỡ nhưng <chưa> nén."}}
    tid = vao(desk, entry=100, reason="giá <nén>").json()["trade"]["id"]
    m = told(desk)["text"]
    assert "PHẢN ĐỐI" in m and "<b>Lý do của bạn:</b> ➖ Đúng một phần: có đỡ nhưng &lt;chưa&gt; nén" in m
    full = desk.get("/held-reviews/entry/1/message").json()
    assert "Lý do của bạn: giá &lt;nén&gt;\n➖ Đúng một phần: có đỡ" in full["message"]["text"] and full["trade"] == {"id": tid}
    desk.post("/held-reviews", json={"trade_id": tid})
    assert len(desk.asked) == 1                              # the same reason: the answer it has
    r = desk.patch(f"/real-trades/{tid}", json={"reason": "đáy cũ"}).json()
    assert "Bấm Review lại nếu muốn AI đánh giá lý do này" in r["message"]["text"]
    desk.answer = verdict()                                  # and this time the third question fails
    desk.post("/held-reviews", json={"trade_id": tid})
    assert desk.asked[-1]["trader_reason"] == "đáy cũ" and len(desk.asked) == 2
    assert "<b>Lý do của bạn:</b> AI chưa đánh giá được lý do này" in told(desk)["text"]
    desk.post("/held-reviews", json={"trade_id": tid})
    assert len(desk.asked) == 3                              # asked again, as there was no answer


def test_the_reviewers_zone_is_told_against_the_price_not_the_entry(desk):
    """READ buys 99.5-100: with the price in it there is nothing to wait for."""
    def full(c):
        button = told(c)["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        return c.get(f"/held-reviews/entry/{button.split(':')[1]}/message").json()["message"]["text"]

    desk.price["now"] = 99.8
    vao(desk, entry=99)
    assert "Lệnh AI tự chọn: mua 99.5–100" in re.sub("<[^>]+>", "", full(desk))
    desk.price["now"] = 101.0
    vao(desk, message_id=71, entry=99.8)
    assert "Lệnh AI tự chọn: chờ mua 99.5–100" in re.sub("<[^>]+>", "", full(desk))


def test_no_reason_no_line_about_it(desk):
    vao(desk)
    assert "Lý do" not in told(desk)["text"]


def test_the_question_about_a_signal_is_unchanged():
    signal = dict(symbol=SOL, direction="LONG", entry=100, stop_loss=98, take_profits=[104], method="trend-pullback", ltf="1h")
    assert "Lệnh chờ" not in C.trade_text(signal, READ, 100.0, CFG)
    now = C.trade_text({**signal, "method": "manual", "waiting": False}, READ, 100.0, CFG)
    assert "Lệnh chờ" not in now and "Kiểu lệnh" not in now


def test_the_same_message_twice_is_one_trade_and_one_review(desk):
    first, second = vao(desk), vao(desk)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["trade"]["id"] == second.json()["trade"]["id"]
    assert len(desk.real.list()) == 1 and len(desk.asked) == 1


def test_both_deliveries_at_once(desk, monkeypatch):
    vao(desk)
    known, calls = RealTradeStore.by_source, []

    def late(self, message_id):
        calls.append(1)
        return None if len(calls) == 1 else known(self, message_id)  # not written yet when first asked

    monkeypatch.setattr(RealTradeStore, "by_source", late)
    assert vao(desk).status_code == 200 and len(desk.real.list()) == 1 and len(desk.asked) == 1


def test_an_unknown_coin_and_a_dead_exchange(desk):
    assert vao(desk, coin="abcxyz").json()["errors"] == ["unknown_coin"]
    assert vao(desk, coin="pepe").json()["trade"]["symbol"] == "1000PEPE/USDT:USDT"
    desk.price["now"] = None
    assert vao(desk, message_id=71).status_code == 503
    app.dependency_overrides[get_symbols_reader] = lambda: (lambda: 1 / 0)
    assert vao(desk, message_id=72).json()["errors"] == ["markets_unavailable"]
    assert len(desk.real.list()) == 1


@pytest.mark.parametrize("bad", [dict(stop_loss=None), dict(take_profits=[]), dict(message_id=None), dict(reason="x" * 301),
                                 dict(risk_usd=40), dict(take_profits=[104, 105, 106]), dict(stop_loss=102)])
def test_nothing_is_stored_when_refused(desk, bad):
    assert vao(desk, **bad).status_code == 422
    assert desk.real.list() == [] and not desk.asked


def test_a_moved_price_is_told_and_a_dead_setup_refused(desk):
    tid = vao(desk).json()["trade"]["id"]                 # judged at 101, 1R = 3
    desk.price["now"] = 104.5
    r = desk.post(f"/real-trades/{tid}/enter")
    assert r.status_code == 422 and "đã qua TP1" in r.json()["message"]
    assert desk.real.get(tid).status == "DRAFT"
    desk.price["now"] = 102.5
    r = desk.post(f"/real-trades/{tid}/enter").json()
    assert r["trade"]["fill_price"] == 102.5 and "lệch 0.50R so với lúc review" in r["message"]["text"]


def test_a_failed_review_does_not_hold_the_trader_up(desk):
    desk.answer = C.ReviewFailed("x")
    tid = vao(desk).json()["trade"]["id"]
    m = told(desk)
    assert "Chưa review được" in m["text"] and {"Vào lệnh", "🧐 Review lại"} <= set(labels(m))
    desk.answer = verdict("CONFIRM")
    assert desk.post("/held-reviews", json={"trade_id": tid}).status_code == 200
    assert "ỦNG HỘ" in told(desk)["text"] and [r[1] for r in reviews(desk)] == ["FAILED", "DONE"]
    r = desk.post(f"/real-trades/{tid}/enter").json()["trade"]
    assert (r["status"], r["review_id"]) == ("OPEN", 2)


def test_busy_or_out_of_reviews_still_makes_the_draft(desk, monkeypatch):
    with Session(desk.store.engine) as s:
        s.add(HeldReviewRecord(real_trade_id=5, status="RUNNING", created_at=datetime.now(timezone.utc)))
        s.commit()
    r = vao(desk).json()
    assert "Đang đọc chart cho một lệnh rồi" in r["message"]["text"] and "🧐 Review lại" in labels(r["message"])
    with Session(desk.store.engine) as s:
        s.query(HeldReviewRecord).update({"status": "DONE", "result": {}})
        s.commit()
    monkeypatch.setattr(H.cfg.reviewer, "held_max_per_day", 1)
    r = vao(desk, message_id=71).json()
    assert "đã dùng hết 1 lượt" in r["message"]["text"] and not desk.asked
    assert desk.post(f"/real-trades/{r['trade']['id']}/enter").json()["trade"]["status"] == "OPEN"


def test_typed_reviews_count_in_the_daily_limit(desk, monkeypatch):
    monkeypatch.setattr(H.cfg.reviewer, "held_max_per_day", 1)
    vao(desk)
    assert "đã dùng hết" in vao(desk, message_id=71).json()["message"]["text"] and len(desk.asked) == 1


def test_an_edit_leaves_the_old_review_behind(desk):
    tid = vao(desk, entry=100).json()["trade"]["id"]
    r = desk.patch(f"/real-trades/{tid}", json={"reason": "thêm"}).json()
    assert "không còn đúng" not in r["message"]["text"] and desk.real.entry_review_for(desk.real.get(tid)) is not None
    r = desk.patch(f"/real-trades/{tid}", json={"stop_loss": 97}).json()
    assert "review trước đó không còn đúng" in r["message"]["text"] and "🧐 Review lại" in labels(r["message"])
    assert len(desk.asked) == 1                              # never paid for without being asked
    assert desk.post(f"/real-trades/{tid}/enter").json()["trade"]["review_id"] is None


def test_an_edit_while_the_chart_is_read(desk):
    desk.during = lambda: desk.patch("/real-trades/1", json={"stop_loss": 97})
    vao(desk, entry=100)
    m = told(desk)
    assert "theo số cũ" in m["text"] and "🧐 Review lại" in labels(m)
    assert desk.real.entry_review_for(desk.real.get(1)) is None


def test_entered_while_the_chart_is_read(desk):
    desk.during = lambda: desk.post("/real-trades/1/enter")
    vao(desk)
    m = told(desk)
    assert "REVIEW" in m["text"] and "Vào lệnh" not in labels(m)
    t = desk.real.get(1)
    assert (t.status, t.review_id) == ("OPEN", 1) and reviews(desk)[0][1] == "DONE"


def test_skip_then_change_of_mind(desk):
    tid = vao(desk).json()["trade"]["id"]
    r = desk.post(f"/real-trades/{tid}/skip").json()
    assert r["trade"]["status"] == "SKIPPED" and r["trade"]["review_id"] == 1
    assert r["message"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"r:{tid}:enter"
    assert desk.post(f"/real-trades/{tid}/skip").status_code == 200
    assert desk.post(f"/real-trades/{tid}/enter").json()["trade"]["status"] == "OPEN"
    assert desk.post(f"/real-trades/{tid}/skip").status_code == 409


def test_an_old_draft_must_be_typed_again(desk, monkeypatch):
    tid = vao(desk).json()["trade"]["id"]
    monkeypatch.setattr(manual_api, "utc_now", lambda: datetime.now(timezone.utc) + timedelta(hours=5))
    assert "gõ lại /vao" in desk.post(f"/real-trades/{tid}/enter").json()["message"]
    t = desk.real.get(tid)
    desk.real.update(tid, t.version, expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    assert desk.post("/held-reviews", json={"trade_id": tid}).json()["errors"] == ["draft_expired"] and len(desk.asked) == 1


def test_an_open_typed_trade_is_reviewed_as_any_real_trade(desk):
    from tests.test_held_review import RESULT

    vao(desk)
    desk.post("/real-trades/1/enter")
    held = []
    app.dependency_overrides[H.get_chart_reader] = lambda: lambda facts: held.append(facts) or RESULT
    assert desk.post("/held-reviews", json={"coin": "sol", "reply_to": 80}).status_code in (200, 409)
    if not held:  # the signal on SOL is open too: a choice was offered
        desk.post("/held-reviews", json={"trade_id": 1, "reply_to": 80})
    assert held[0]["target"] == 104 and "REVIEW</b> · 💼" in told(desk)["text"]
    assert told(desk)["reply_parameters"]["message_id"] == 70


def test_another_trade_on_the_coin_is_told(desk):
    enter_signal(desk)
    assert "đã có lệnh real LONG chờ khớp" in vao(desk).json()["message"]["text"]


def test_a_signal_trade_takes_no_reason(desk):
    r = enter_signal(desk, reason="x")
    assert r.status_code == 422 and desk.real.list() == []


def test_the_scanner_side_never_sees_it(desk):
    before = desk.get("/stats").json()
    vao(desk)
    desk.post("/real-trades/1/enter")
    assert desk.get("/stats").json() == before
    s = desk.get("/stats?source=real").json()
    assert s["trades"]["by_method"]["manual"]["filled"] == 1 and s["choice"]["entered"]["count"] == 0
    assert s["typed_by_review"]["REJECT"]["entered"] == 1
    assert "SOL" in desk.get("/open-signals/message").json()["message"]["text"]  # the signal on SOL is still not entered


def test_the_real_tab_with_typed_trades(desk):
    from service.sheets_sync import sync_real_to_sheet
    from tests.test_sheets_sync import _FakeClient

    vao(desk, reason="đáy cũ")
    desk.post("/real-trades/1/enter")
    vao(desk, message_id=71)                                 # a draft: not a trade yet
    client = _FakeClient()
    sync_real_to_sheet("s", desk.store.list_all(), desk.real.list(), client=client, verdicts=desk.real.entry_verdicts())
    row, = client.tab("Real").records
    assert (row["Review"], row["Lý do vào lệnh"], row["Tín hiệu #"]) == ("Phản đối", "đáy cũ", None)
    assert any(r[0] == "Phản đối" and r[1] == 1 for r in client.tab("Real Summary").rows)


# ------------------------------------------------------------------------- /dong

def dong(c, **body):
    return c.post("/real-trades/close", json=body)


def test_dong_closes_the_only_open_trade(desk):
    enter_signal(desk, fill_price=100)
    r = dong(desk, coin="sol", price=103).json()
    assert (r["trade"]["status"], r["trade"]["exit_price"], r["trade"]["close_reason"]) == ("CLOSED", 103, "USER")
    assert dong(desk, coin="sol").status_code == 404         # delivered again: nothing more to close
    vao(desk)
    desk.post("/real-trades/2/enter")
    desk.price["now"] = 102.0
    assert dong(desk, coin="SOLUSDT").json()["trade"]["exit_price"] == 102.0


def test_dong_never_guesses(desk):
    assert "Không có lệnh real nào đang mở" in dong(desk).json()["message"]["text"]
    enter_signal(desk)                                       # waiting
    r = dong(desk, coin="sol").json()
    assert "chưa khớp nên chưa có gì để đóng" in r["message"]["text"] and "Huỷ" in labels(r["message"])
    desk.post("/real-trades/1/fill")
    vao(desk)
    assert dong(desk, coin="sol", price=40).status_code == 422  # a typo, as with "đóng 40"
    desk.post("/real-trades/2/enter")
    r = dong(desk, coin="sol").json()
    assert len(labels(r["message"])) == 2 and "Bạn tự đóng lệnh trên Binance" in r["message"]["text"]
    assert dong(desk, coin="sol", price=103).json()["errors"] == ["several_trades"]
    assert {t.status for t in desk.real.list()} == {"OPEN"}
    desk.price["now"] = None
    assert "chưa lấy được" in dong(desk).json()["message"]["text"]


# ---------------------------------------------------------------- old databases

OLD = """CREATE TABLE real_trades (id INTEGER NOT NULL, signal_id INTEGER NOT NULL, status VARCHAR NOT NULL, symbol VARCHAR NOT NULL,
 direction VARCHAR NOT NULL, method VARCHAR NOT NULL, ltf VARCHAR NOT NULL, entry FLOAT NOT NULL, stop_loss FLOAT NOT NULL,
 take_profits JSON NOT NULL, risk_usd FLOAT NOT NULL, qty FLOAT NOT NULL, created_at DATETIME NOT NULL, expires_at DATETIME,
 fill_scan_from DATETIME, target_scan_from DATETIME, filled_at DATETIME, fill_price FLOAT, fill_source VARCHAR, initial_stop FLOAT,
 management JSON, edits JSON NOT NULL, exits JSON NOT NULL, partials_hit INTEGER NOT NULL, mfe_r FLOAT, mae_r FLOAT, closed_at DATETIME,
 exit_price FLOAT, close_reason VARCHAR, cancel_reason VARCHAR, gross_r FLOAT, fee_r FLOAT, funding_r FLOAT, net_r FLOAT,
 notified JSON NOT NULL, version INTEGER NOT NULL, PRIMARY KEY (id))"""


def old_database(path):
    db = sqlite3.connect(path)
    db.execute(OLD)
    db.execute("CREATE UNIQUE INDEX uq_real_active_signal ON real_trades (signal_id) WHERE status IN ('PENDING', 'OPEN')")
    for i, status in ((3, "CLOSED"), (8, "OPEN")):
        db.execute("INSERT INTO real_trades (id, signal_id, status, symbol, direction, method, ltf, entry, stop_loss, take_profits, risk_usd,"
                   " qty, created_at, edits, exits, partials_hit, net_r, notified, version) VALUES (?, ?, ?, 'SOL/USDT:USDT', 'LONG',"
                   " 'trend-pullback', '1h', 100, 98, '[104.0, 108.0]', 20, 10, '2026-12-25 10:00:00.000000', '[{\"at\": \"x\"}]', '[]', 0, 1.5,"
                   " '{}', 4)", (i, i * 10, status))
    db.commit()
    db.close()


def test_an_old_database_keeps_every_trade(tmp_path):
    old_database(tmp_path / "t.db")
    before = sqlite3.connect(tmp_path / "t.db").execute("SELECT * FROM real_trades ORDER BY id").fetchall()
    for _ in range(2):                                       # the second time there is nothing left to do
        real = RealTradeStore(SignalStore(f"sqlite:///{tmp_path}/t.db").engine)
    after = sqlite3.connect(tmp_path / "t.db").execute("SELECT * FROM real_trades ORDER BY id").fetchall()
    assert [row[:len(before[0])] for row in after] == before
    assert [(t.id, t.signal_id, t.version, t.edits, t.net_r) for t in real.list()] == [(3, 30, 4, [{"at": "x"}], 1.5), (8, 80, 4, [{"at": "x"}], 1.5)]
    names = {r[0] for r in sqlite3.connect(tmp_path / "t.db").execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"uq_real_active_signal", "uq_real_source_message"} <= names
    new = real.create(**rules.draft(SOL, "LONG", Edit(stop_loss=98, take_profits=[104]), 101, CFG, NOW, 7))
    assert (new.id, new.signal_id) == (9, None)


def _open(url, start):
    start.wait()
    SignalStore(url)


def test_an_old_database_opened_by_several_processes_at_once(tmp_path):
    old_database(tmp_path / "t.db")
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Event()
    jobs = [ctx.Process(target=_open, args=(f"sqlite:///{tmp_path}/t.db", start)) for _ in range(4)]
    for job in jobs:
        job.start()
    start.set()
    for job in jobs:
        job.join(60)
    assert [job.exitcode for job in jobs] == [0] * 4
    assert [t.id for t in RealTradeStore(SignalStore(f"sqlite:///{tmp_path}/t.db").engine).list()] == [3, 8]


# ------------------------------------------------------------------ the whole way

def test_from_vao_to_the_result(desk, monkeypatch):
    chat = []

    def deliver(request):
        chat.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1000 + len(chat), "reply_to_message": {}}})

    desk.sent.mock(side_effect=deliver)
    respx_text = lambda i=-1: re.sub(r"<[^>]+>", "", chat[i]["text"])  # noqa: E731
    who = {"from": {"id": 42}, "chat": {"id": "chat1"}}
    with httpx.Client() as net:
        api, tg = ServiceApi("http://testserver", "test-token", desk), Telegram("tg-token", "chat1", net)

        def say(words, message_id=70):
            handle_update({"message": {**who, "message_id": message_id, "text": words}}, api, tg, 42, "chat1")

        def tap(label):
            for i in range(len(chat), 0, -1):
                for row in (chat[i - 1].get("reply_markup") or {}).get("inline_keyboard", []):
                    for b in row:
                        if b["text"] == label:
                            monkeypatch.setattr(tg, "answer", lambda *_: None)
                            return handle_update({"callback_query": {"id": "x", **who, "data": b["callback_data"],
                                                                     "message": {"message_id": 1000 + i, **who}}}, api, tg, 42, "chat1")
            raise AssertionError(label)

        def track(minutes):
            start = desk.real.list()[0].entered_at.replace(second=0, microsecond=0)
            monkeypatch.setattr("tests.test_real_tracker.T0", start)
            run_real_tracker(CFG, desk.store, desk.real, ex, lambda m, to: send_telegram(
                m["text"], "tg-token", "chat1", net, to, m["reply_markup"]), now=start + timedelta(minutes=minutes))

        say("/vao")
        assert "/vao sol long entry" in respx_text()
        say("/vao sol long entry 100 sl 98 tp 104,108 risk 40")
        assert "Không cần ghi risk" in respx_text() and desk.real.list() == []
        say("/VAO@my_bot SOL long entry 100 sl 98 tp 104,108 lý do Đáy cũ", 70)
        assert {"ĐANG CÂN NHẮC", "REVIEW"} <= {w for m in chat for w in ("ĐANG CÂN NHẮC", "REVIEW") if w in m["text"]}
        tap("Vào lệnh")
        assert "CHỜ KHỚP" in respx_text()
        ex = Exchange({5: (101, 100, 101), 9: (104.5, 101, 104), 20: (104, 99.9, 100)})
        track(8)
        assert "ĐÃ KHỚP" in respx_text() and chat[-1]["reply_parameters"]["message_id"] == 70
        track(12)
        assert "CHẠM TP1" in respx_text() and "dời SL về entry" in respx_text()
        track(30)
        t = desk.real.list()[0]
        assert (t.status, t.close_reason, t.reason) == ("CLOSED", "STOP", "Đáy cũ")
        assert t.gross_r == pytest.approx(1.0) and t.net_r is not None and "THẮNG" in respx_text()
        say("/dong sol", 71)
        assert "không có lệnh real nào đang mở" in respx_text()


# ----------------------------------------------------- two trades on one coin

def two_open(desk):
    enter_signal(desk, fill_price=100)
    vao(desk)
    desk.post("/real-trades/2/enter")                        # at 101


def test_two_trades_on_a_coin_never_share_a_button_name(desk):
    two_open(desk)
    r = dong(desk, coin="sol").json()["message"]
    names = labels(r)
    assert len(set(names)) == 2 and any("vào 100" in n for n in names) and any("vào 101" in n for n in names)
    assert "Vào 100" in re.sub("<[^>]+>", "", r["text"])
    rows = [b for row in r["reply_markup"]["inline_keyboard"] for b in row]
    tid = int(next(b for b in rows if "101" in b["text"])["callback_data"].split(":")[1])
    assert desk.real.get(tid).fill_price == 101              # the name is of the trade it closes
    for message in (desk.get("/real-trades/overview").json()["message"],
                    desk.get("/real-trades/find?coin=sol").json()["message"],
                    desk.post("/held-reviews", json={"coin": "sol"}).json()["message"]):
        assert len(set(labels(message))) == len(labels(message)) >= 2


def test_the_same_coin_at_the_same_price(desk):
    enter_signal(desk, fill_price=101)
    vao(desk)
    desk.post("/real-trades/2/enter")
    assert labels(dong(desk).json()["message"]) == ["Đóng SOL LONG · vào 101 · #1", "Đóng SOL LONG · vào 101 · #2"]


def test_one_trade_a_coin_keeps_the_short_name(desk):
    enter_signal(desk, fill_price=100)
    assert labels(dong(desk).json()["message"]) == ["Đóng SOL LONG"]


def test_an_old_close_button_changes_nothing(desk):
    two_open(desk)
    first = desk.post("/real-trades/2/close").json()["trade"]
    desk.price["now"] = 103.0
    again = desk.post("/real-trades/2/close").json()["trade"]
    assert again["exit_price"] == first["exit_price"] and desk.real.get(1).status == "OPEN"


def test_unfilled_waits_its_own_12_hours(desk):
    vao(desk)
    desk.post("/real-trades/1/enter")
    t = desk.post("/real-trades/1/unfill").json()["trade"]
    left = datetime.fromisoformat(t["expires_at"]) - datetime.now(timezone.utc)
    assert t["status"] == "PENDING" and timedelta(hours=11) < left <= timedelta(hours=12)


def test_an_entry_the_price_must_break_through_is_told(desk):
    text = vao(desk, entry=102.5).json()["message"]["text"]  # the price is 101: enters at once
    assert "Giá đang tốt hơn entry" in text
    assert "Giá đang tốt hơn entry" not in vao(desk, message_id=71, entry=100).json()["message"]["text"]
