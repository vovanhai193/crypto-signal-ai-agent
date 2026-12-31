import json
import os

import httpx
import pytest
import respx

from bot import main as bot_main
from bot.api import ServiceApi, Telegram
from bot.handlers import handle_update

OWNER, CHAT = 42, "-100"
TRADE = {"trade": {"id": 3, "signal_id": 57}, "message": {"text": "ok", "reply_markup": None}}
PROMPT = {"message": {"text": "sửa", "reply_markup": None}}


class Api:
    def __init__(self, answers=None):
        self.answers, self.calls = answers or {}, []

    def call(self, method, path, json=None):
        self.calls.append((method, path, json))
        answer = self.answers.get((method, path), (200, TRADE))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def work(self):
        """Calls that do something (not the bookkeeping of sent messages)."""
        return [c for c in self.calls if "telegram-messages" not in c[1]]


class Tg:
    def __init__(self):
        self.sent, self.answered, self.cleared, self.replied = [], [], [], []

    def replied_to(self, message_id):
        self.replied.append(message_id)

    def send(self, message, reply_to=None):
        self.sent.append((message["text"], reply_to))
        return 900

    def answer(self, callback_id, text=""):
        self.answered.append(callback_id)

    def clear_buttons(self, message_id):
        self.cleared.append(message_id)


def tap(data, user=OWNER, chat=-100):
    return {"update_id": 1, "callback_query": {"id": "cb", "from": {"id": user}, "data": data,
                                               "message": {"message_id": 11, "chat": {"id": chat}}}}


def reply(text, to=11, user=OWNER, chat=-100):
    msg = {"message_id": 12, "from": {"id": user}, "chat": {"id": chat}, "text": text}
    if to:
        msg["reply_to_message"] = {"message_id": to}
    return {"update_id": 2, "message": msg}


def go(update, answers=None, api=None):
    api, tg = api or Api(answers), Tg()
    handle_update(update, api, tg, OWNER, CHAT)
    return api, tg


ON_SIGNAL = {("GET", "/telegram-messages/11"): (200, {"signal_id": 57, "real_trade_id": None})}
ON_TRADE = {("GET", "/telegram-messages/11"): (200, {"signal_id": None, "real_trade_id": 3})}


@pytest.mark.parametrize("data, call", [
    ("s:57:enter", ("POST", "/signals/57/real", {"action": "enter"})),
    ("s:57:skip", ("POST", "/signals/57/real", {"action": "skip"})),
    ("r:3:enter", ("POST", "/real-trades/3/enter", None)),
    ("r:3:skip", ("POST", "/real-trades/3/skip", None)),
    ("r:3:fill", ("POST", "/real-trades/3/fill", None)),
    ("r:3:unfill", ("POST", "/real-trades/3/unfill", None)),
    ("r:3:cancel", ("POST", "/real-trades/3/cancel", None)),
    ("r:3:close", ("POST", "/real-trades/3/close", None)),
])
def test_buttons_do_their_one_thing_and_show_the_answer(data, call):
    api, tg = go(tap(data))
    assert api.work() == [call] and tg.sent == [("ok", 11)] and tg.answered == ["cb"]
    assert api.calls[-1] == ("POST", "/telegram-messages", {"message_id": 900, "real_trade_id": 3})


@pytest.mark.parametrize("data, path, link", [
    ("s:57:edit", "/signals/57/edit-prompt", {"message_id": 900, "signal_id": 57}),
    ("r:3:edit", "/real-trades/3/edit-prompt", {"message_id": 900, "real_trade_id": 3}),
    ("r:3:fix", "/real-trades/3/edit-prompt", {"message_id": 900, "real_trade_id": 3}),
])
def test_edit_buttons_ask_for_the_numbers(data, path, link):
    api, tg = go(tap(data), {("GET", path): (200, PROMPT)})
    assert api.work() == [("GET", path, None)] and tg.sent == [("sửa", 11)]
    assert api.calls[-1] == ("POST", "/telegram-messages", link)


def test_keep_only_removes_the_buttons():
    api, tg = go(tap("r:3:keep"))
    assert api.calls == [] and tg.sent == [] and tg.cleared == [11]


@pytest.mark.parametrize("text, answers, call", [
    ("sl 178.5", ON_SIGNAL, ("POST", "/signals/57/real", {"action": "enter", "stop_loss": 178.5})),
    ("khớp 181.6", ON_SIGNAL, ("POST", "/signals/57/real", {"action": "enter", "fill_price": 181.6})),
    ("sl 178.5", ON_TRADE, ("PATCH", "/real-trades/3", {"stop_loss": 178.5})),
    ("khớp 181.6", ON_TRADE, ("POST", "/real-trades/3/fill", {"price": 181.6})),
    ("khớp 181.6 sl 179", ON_TRADE, ("PATCH", "/real-trades/3", {"fill_price": 181.6, "stop_loss": 179})),
    ("đóng 190", ON_TRADE, ("POST", "/real-trades/3/close", {"price": 190})),
])
def test_replies_with_numbers(text, answers, call):
    api, tg = go(reply(text), answers)
    assert api.work() == [call] and tg.sent == [("ok", 12)]


def test_closing_belongs_to_a_trade_not_a_signal():
    api, tg = go(reply("đóng 190"), ON_SIGNAL)
    assert api.work() == [] and "tin của lệnh" in tg.sent[0][0]


def test_plain_talk_gets_the_example_and_changes_nothing():
    api, tg = go(reply("ok vào đi"), ON_TRADE)
    assert api.work() == [] and "entry 181.5 sl 178.5 tp 188,194" in tg.sent[0][0]


@pytest.mark.parametrize("update", [
    tap("s:57:enter", user=7), tap("s:57:enter", chat=5), reply("sl 1", user=7), reply("sl 1", chat=5),
    reply("sl 178.5", to=None), {"update_id": 3}, {"update_id": 4, "channel_post": {"text": "sl 1"}},
    {"update_id": 5, "message": {"message_id": 1, "chat": {"id": -100}, "text": "sl 1"}},  # no sender
])
def test_strangers_and_chatter_are_ignored(update):
    api, tg = go(update)
    assert api.calls == [] and tg.sent == [] and tg.answered == []


def test_a_reply_to_some_other_message_is_ignored():
    api, tg = go(reply("sl 178.5"), {("GET", "/telegram-messages/11"): (404, {"errors": ["unknown_message"]})})
    assert api.work() == [] and tg.sent == []


def test_a_photo_as_reply_is_ignored():
    update = reply("x")
    del update["message"]["text"]
    assert go(update, ON_TRADE)[1].sent == []


@pytest.mark.parametrize("data", ["", "x", "s:57", "s:abc:enter", "r:3:nuke", "r:3:buy", "s:1/../2:enter", None])
def test_unknown_buttons_do_nothing(data):
    api, tg = go(tap(data))
    assert api.calls == [] and tg.sent == []


@pytest.mark.parametrize("status", [404, 409, 422, 503])
def test_refusals_show_the_services_words(status):
    _, tg = go(tap("s:57:enter"), {("POST", "/signals/57/real"): (status, {"errors": ["x"], "message": "Đã đóng."})})
    assert tg.sent == [("Đã đóng.", 11)]


def test_a_refusal_is_plain_text_even_with_html_in_it():
    _, tg = go(tap("s:57:enter"), {("POST", "/signals/57/real"): (422, {"errors": ["x"], "message": "a < b"})})
    assert tg.sent == [("a &lt; b", 11)]


@pytest.mark.parametrize("answer", [httpx.ConnectError("x"), (500, {"error": "internal_error"})])
def test_service_down(answer):
    _, tg = go(tap("s:57:enter"), {("POST", "/signals/57/real"): answer})
    assert tg.sent == [("Hệ thống chưa phản hồi, thử lại sau ít phút.", 11)]


def test_a_shape_error_without_words_still_answers():
    _, tg = go(reply("sl 1"), {**ON_TRADE, ("PATCH", "/real-trades/3"): (422, {"detail": [{"msg": "x"}]})})
    assert "entry 181.5 sl 178.5" in tg.sent[0][0]


def test_failing_to_link_a_message_does_not_matter():
    _, tg = go(tap("r:3:fill"), {("POST", "/telegram-messages"): httpx.ConnectError("x")})
    assert tg.sent == [("ok", 11)]


# --- the real clients ------------------------------------------------------------

URL = "https://api.telegram.org/bottok"


@respx.mock
def test_an_expired_tap_still_works():
    """Telegram refuses answerCallbackQuery on an old button press."""
    respx.post(f"{URL}/answerCallbackQuery").mock(return_value=httpx.Response(400, json={"ok": False}))
    respx.post(f"{URL}/sendMessage").mock(return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 5}}))
    api = Api()
    with httpx.Client() as client:
        handle_update(tap("s:57:enter"), api, Telegram("tok", CHAT, client), OWNER, CHAT)
    assert api.work() == [("POST", "/signals/57/real", {"action": "enter"})]


@respx.mock
def test_service_calls_carry_the_token():
    route = respx.post("http://app:8000/real-trades/3/fill").mock(return_value=httpx.Response(200, json=TRADE))
    with httpx.Client() as client:
        assert ServiceApi("http://app:8000/", "secret", client).call("POST", "/real-trades/3/fill") == (200, TRADE)
    assert route.calls[0].request.headers["Authorization"] == "Bearer secret"


@respx.mock
def test_an_answer_that_is_not_json():
    respx.get("http://app:8000/x").mock(return_value=httpx.Response(502, text="<html>"))
    with httpx.Client() as client:
        assert ServiceApi("http://app:8000", "secret", client).call("GET", "/x") == (502, {})


# --- the loop --------------------------------------------------------------------

class Stop(Exception):
    pass


def poll(client_answers, handle, tmp_path, **options):
    """Run the loop over a script of getUpdates answers; returns the request bodies and the waits."""
    bodies, waits = [], []

    def respond(request):
        bodies.append(json.loads(request.content))
        if len(bodies) > len(client_answers):
            raise Stop
        answer = client_answers[len(bodies) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    with httpx.Client(transport=httpx.MockTransport(respond)) as client, pytest.raises(Stop):
        bot_main.poll_forever(client, "tok", handle, alive=str(tmp_path / "alive"), sleep=waits.append, **options)
    return bodies, waits


def updates(*ids):
    return httpx.Response(200, json={"ok": True, "result": [{"update_id": i} for i in ids]})


def test_a_failing_update_is_skipped_not_repeated(tmp_path):
    seen = []

    def handle(update):
        seen.append(update["update_id"])
        raise RuntimeError("bug")

    bodies, _ = poll([updates(7, 8), updates(9)], handle, tmp_path)
    assert seen == [7, 8, 9] and [b.get("offset") for b in bodies] == [None, 9, 10]
    assert bodies[0]["allowed_updates"] == ["message", "callback_query"] and bodies[0]["timeout"] == 50
    assert os.path.exists(tmp_path / "alive")


def test_network_trouble_waits_longer_each_time_then_recovers(tmp_path):
    down = [httpx.ConnectError("x")] * 6
    _, waits = poll([*down, updates(), httpx.ConnectError("x")], lambda u: None, tmp_path)
    assert waits == [1, 2, 4, 8, 16, 30, 1]


def test_another_process_on_the_same_token_is_named_in_the_log(tmp_path):
    from loguru import logger

    lines = []
    sink = logger.add(lines.append, format="{message}")
    try:
        poll([httpx.Response(409, json={"ok": False, "description": "Conflict"})], lambda u: None, tmp_path)
    finally:
        logger.remove(sink)
    assert any("tiến trình khác" in line for line in lines) and not any("bottok" in line for line in lines)
    assert not os.path.exists(tmp_path / "alive")


@pytest.mark.parametrize("owner", [None, "", "abc"])
def test_no_owner_no_bot(monkeypatch, capsys, owner):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SIGNAL_API_TOKEN"):
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("TELEGRAM_OWNER_ID", raising=False)
    if owner is not None:
        monkeypatch.setenv("TELEGRAM_OWNER_ID", owner)
    assert bot_main.main() == 1 and "TELEGRAM_OWNER_ID" in capsys.readouterr().err


@pytest.mark.parametrize("start, answers, about", [
    (reply("ok vào đi"), ON_TRADE, {"real_trade_id": 3}),
    (reply("ok vào đi"), ON_SIGNAL, {"signal_id": 57}),
    (reply("đóng 190"), ON_SIGNAL, {"signal_id": 57}),
    (reply("sl 200"), {**ON_TRADE, ("PATCH", "/real-trades/3"): (422, {"message": "SL sai"})}, {"real_trade_id": 3}),
    (tap("s:57:enter"), {("POST", "/signals/57/real"): (503, {"message": "x"})}, {"signal_id": 57}),
])
def test_every_answer_can_itself_be_answered(start, answers, about):
    """The trader corrects a typo by replying to the message that refused it."""
    api, tg = go(start, answers)
    assert len(tg.sent) == 1 and api.calls[-1] == ("POST", "/telegram-messages", {"message_id": 900, **about})


# --- /lenh ---------------------------------------------------------------------------

@pytest.mark.parametrize("typed", ["/lenh", "/lenh@some_bot", " /LENH "])
@pytest.mark.parametrize("to", [None, 11])
def test_the_list_command(typed, to):
    listing = {("GET", "/real-trades/overview"): (200, {"message": {"text": "2 đang mở", "reply_markup": None}})}
    api, tg = go(reply(typed, to=to), listing)
    assert api.calls == [("GET", "/real-trades/overview", None)] and tg.sent == [("2 đang mở", 12)]


@pytest.mark.parametrize("update", [reply("/lenh", to=None, user=7), reply("/lenh", to=None, chat=-5),
                                    reply("/khac", to=None, user=7), reply("/khac@other_bot", to=None), reply("xem /lenh", to=None)])
def test_nobody_else_and_nothing_else_gets_the_list(update):
    api, tg = go(update)
    assert api.calls == [] and tg.sent == []


def test_a_coin_button_shows_its_trade_and_links_it():
    api, tg = go(tap("r:3:show"))
    assert api.work() == [("GET", "/real-trades/3/message", None)] and tg.sent == [("ok", 11)]
    assert ("POST", "/telegram-messages", {"message_id": 900, "real_trade_id": 3}) in api.calls


@respx.mock
def test_the_command_menu_is_best_effort():
    from bot.handlers import COMMANDS

    route = respx.post("https://api.telegram.org/bott/setMyCommands").mock(return_value=httpx.Response(400))
    Telegram("t", CHAT, httpx.Client()).set_commands(COMMANDS)
    body = json.loads(route.calls[0].request.content)
    assert body["commands"][0]["command"] == "lenh" and body["scope"] == {"type": "chat", "chat_id": CHAT}


@pytest.mark.parametrize("update, path", [
    (reply("/scan", to=None), "/scan"), (reply("/scan@some_bot SOL", to=None), "/scan?coin=sol"),
    (reply("/scan sol/usdt", to=11), "/scan?coin=sol%2Fusdt"), (tap("c:1000PEPE:scan"), "/scan?coin=1000PEPE"),
    (tap("h:4:full"), "/held-reviews/trade/4/message"), (tap("k:5:full"), "/held-reviews/signal/5/message"),
    (tap("v:6:full"), "/held-reviews/entry/6/message"), (tap("scan:full"), "/scan?full=true"), (tap("scan:short"), "/scan")])
def test_scan_commands_and_buttons(update, path):
    answer = {("GET", path): (200, {"message": {"text": "SCAN", "reply_markup": None}})}
    api, tg = go(update, answer)
    assert api.calls == [("GET", path, None)] and [t for t, _ in tg.sent] == ["SCAN"]


def test_scan_is_for_the_owner_only():
    for update in (reply("/scan", to=None, user=7), tap("c:SOL:scan", user=7)):
        api, tg = go(update)
        assert api.calls == [] and tg.sent == []


@pytest.mark.parametrize("update, body", [
    (reply("/review", to=None), {"coin": None, "reply_to": 12}), (reply("/review SOL", to=None), {"coin": "sol", "reply_to": 12}),
    (tap("r:3:review"), {"trade_id": 3, "reply_to": 11})])
def test_review_commands_and_buttons(update, body):
    api, tg = go(update, {("POST", "/held-reviews"): (200, {"message": {"text": "ĐANG ĐỌC", "reply_markup": None}})})
    assert api.calls == [("POST", "/held-reviews", body)] and [t for t, _ in tg.sent] == ["ĐANG ĐỌC"]


def test_review_is_for_the_owner_only():
    for update in (reply("/review", to=None, user=7), tap("r:3:review", user=7)):
        api, tg = go(update)
        assert api.calls == [] and tg.sent == []


def test_reviewing_a_signal_links_the_answer_to_it():
    api, tg = go(tap("s:7:review"), {("POST", "/held-reviews"): (200, {"message": {"text": "ĐANG ĐỌC", "reply_markup": None}})})
    assert api.calls[0] == ("POST", "/held-reviews", {"signal_id": 7, "reply_to": 11})
    assert ("POST", "/telegram-messages", {"message_id": 900, "signal_id": 7}) in api.calls


# --- /sua ----------------------------------------------------------------------------

FOUND = {("GET", "/real-trades/find?coin=xrp"): (200, {"trade": {"id": 9}, "message": {"text": "SỬA XRP", "reply_markup": None}})}


@pytest.mark.parametrize("typed, call", [
    ("/sua xrp tp 0.818", ("PATCH", "/real-trades/9", {"take_profits": [0.818]})),
    ("/sua@some_bot xrp sl 0.79 tp 0.818,0.83", ("PATCH", "/real-trades/9", {"stop_loss": 0.79, "take_profits": [0.818, 0.83]})),
    ("/SUA xrp\nTP 0.818", ("PATCH", "/real-trades/9", {"take_profits": [0.818]})),
    ("/sua xrp khớp 0.8051", ("POST", "/real-trades/9/fill", {"price": 0.8051}))])
def test_edit_by_command(typed, call):
    api, tg = go(reply(typed, to=None), FOUND)
    assert call in api.calls and len(tg.sent) == 1


@pytest.mark.parametrize("typed, path", [("/sua", "/real-trades/find"), ("/sua tp 0.818", "/real-trades/find"),
                                         ("/sua xrp", "/real-trades/find?coin=xrp")])
def test_the_edit_command_changes_nothing_without_coin_and_numbers(typed, path):
    api, tg = go(reply(typed, to=None), {("GET", path): (200, {"message": {"text": "CHỌN", "reply_markup": None}})})
    assert api.calls == [("GET", path, None)] and tg.sent == [("CHỌN", 12)]


def test_the_edit_command_refuses_what_it_cannot_place():
    several = {("GET", "/real-trades/find?coin=xrp"): (200, {"message": {"text": "CHỌN", "reply_markup": None}})}
    gone = {("GET", "/real-trades/find?coin=xrp"): (404, {"message": "Không có"})}
    for answers, said in ((several, "CHỌN"), (gone, "Không có")):
        api, tg = go(reply("/sua xrp tp 0.818", to=None), answers)
        assert [c[0] for c in api.calls] == ["GET"] and tg.sent == [(said, 12)]
    api, tg = go(reply("/sua xrp tp 0,818,x", to=None), FOUND)
    assert "chưa hiểu" in tg.sent[0][0] and not any(c[0] == "PATCH" for c in api.calls)
    api, tg = go(reply("/sua xrp tp 0.818", to=None, user=7), FOUND)
    assert api.calls == [] and tg.sent == []


# --- a prompt nobody answers -----------------------------------------------------------

@respx.mock
def test_an_unanswered_prompt_is_deleted_and_an_answered_one_stays(monkeypatch):
    from bot import api as A

    clock = {"now": 1000.0}
    monkeypatch.setattr(A.time, "monotonic", lambda: clock["now"])
    ids = iter((901, 902, 903))
    respx.post("https://api.telegram.org/bott/sendMessage").mock(
        side_effect=lambda r: httpx.Response(200, json={"ok": True, "result": {"message_id": next(ids)}}))
    gone = respx.post("https://api.telegram.org/bott/deleteMessage").mock(
        side_effect=[httpx.ConnectError("x"), httpx.Response(400, json={"ok": False})])
    tg = Telegram("t", CHAT, httpx.Client())
    ask = {"text": "sửa", "reply_markup": {"force_reply": True}}
    tg.send(ask), tg.send(ask), tg.send({"text": "tin thường", "reply_markup": None})
    handle_update(reply("tp 109", to=901), Api({("GET", "/telegram-messages/901"): (404, {})}), tg, OWNER, CHAT)
    clock["now"] += A.PROMPT_SECONDS
    tg.drop_unanswered()
    assert not gone.called
    clock["now"] += 1
    for _ in range(3):  # the network fails once, then Telegram refuses: not asked a third time
        tg.drop_unanswered()
    assert [json.loads(c.request.content)["message_id"] for c in gone.calls] == [902, 902]


def test_the_loop_looks_for_unanswered_prompts_after_each_good_poll(tmp_path):
    done = []
    poll([updates(7), httpx.ConnectError("x"), updates()], lambda u: done.append("update"), tmp_path,
         after_poll=lambda: done.append("tidy"))
    assert done == ["update", "tidy", "tidy"]


def test_the_view_shadow_button_asks_for_that_shadow():
    api, tg = go(tap("w:57:show"), {("GET", "/shadow-setups/57/message"): (200, {"message": {"text": "shadow"}})})
    assert api.calls == [("GET", "/shadow-setups/57/message", None)] and tg.sent == [("shadow", 11)] and tg.answered == ["cb"]
    for data in ("w:57:enter", "w:57:edit", "w:57:review"):   # a shadow is only looked at
        assert go(tap(data))[0].calls == []
