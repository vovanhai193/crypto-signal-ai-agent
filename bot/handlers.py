"""One Telegram update -> at most one request to the service -> its answer
back to the chat. No trading rules and no numbers of its own here."""

from __future__ import annotations

import html
import re
from urllib.parse import quote

import httpx
from loguru import logger

from bot.api import ServiceApi, Telegram
from bot.parse import HELP, NEW_HELP, ParseError, is_keyword, parse_close, parse_edit, parse_new

_DOWN = "Hệ thống chưa phản hồi, thử lại sau ít phút."
COMMANDS = {"lenh": "Các lệnh real đang mở", "tinhieu": "Tín hiệu còn mở mà bạn chưa vào",
            "vao": "Nhập lệnh của bạn, AI review rồi mới vào",
            "sua": "Sửa lệnh real, ví dụ /sua xrp tp 0.818",
            "dong": "Ghi nhận đã đóng lệnh real, ví dụ /dong xrp",
            "scan": "Coin đang chờ gì, hoặc /scan SOL",
            "review": "AI đọc lại lệnh hoặc tín hiệu đang mở, hoặc /review SOL",
            "thongke": "Số lệnh, lời lỗ theo ngày, tuần, chiến lược, hoặc /thongke sweep",
            "help": "Danh sách lệnh của bot"}  # shown in Telegram's "/" menu
_COMMAND = re.compile(r"/([a-z]+)(?:@[a-z0-9_]+)?(?:\s+(\S{1,40}))?")  # a group's menu adds @<bot name>
_TYPED = re.compile(r"/(sua|vao|dong|thongke)(?:@\w+)?(?:\s+(.*))?", re.IGNORECASE | re.DOTALL)  # commands followed by numbers
_UNKNOWN = re.compile(r"/[a-z]\w*(?:\s.*)?", re.IGNORECASE | re.DOTALL)  # one with @<bot name> is for that bot
_REPORT = re.compile(r"t:(day|week|last|weeks):(real|signal)")
_COIN = re.compile(r"c:(\w{1,30}):scan")  # some coins have non-Latin names
_SCAN = re.compile(r"scan:(short|full)")
_BUTTON = re.compile(r"([srwhkv]):(\d+):([a-z]+)", re.ASCII)

_REVIEWS = {"h": "trade", "k": "signal", "v": "entry"}  # the three kinds of /review, for "Xem đầy đủ"


def _allowed(sender: dict, chat: dict, owner_id: int, chat_id: str) -> bool:
    ok = sender.get("id") == owner_id and chat_id in (str(chat.get("id")), f"@{chat.get('username')}")
    if not ok:
        logger.info("ignored: user {} in chat {}", sender.get("id"), chat.get("id"))
    return ok


def handle_update(update: dict, api: ServiceApi, tg: Telegram, owner_id: int, chat_id: str) -> None:
    if "callback_query" in update:
        query = update["callback_query"]
        message = query.get("message") or {}
        if _allowed(query.get("from") or {}, message.get("chat") or {}, owner_id, chat_id):
            tg.answer(query["id"])
            _button(query.get("data") or "", message.get("message_id"), api, tg)
    elif "message" in update:
        message = update["message"]
        replied = message.get("reply_to_message")
        command = _COMMAND.fullmatch((message.get("text") or "").strip().lower())
        typed = _TYPED.fullmatch((message.get("text") or "").strip())
        if typed:
            if _allowed(message.get("from") or {}, message.get("chat") or {}, owner_id, chat_id):
                run = {"sua": _edit_command, "vao": _new_command, "dong": _close_command,
                       "thongke": _report_command}[typed[1].lower()]
                run(typed[2] or "", message["message_id"], api, tg)
        elif command and command[1] in COMMANDS:
            if _allowed(message.get("from") or {}, message.get("chat") or {}, owner_id, chat_id):
                if command[1] == "help":
                    _help(message["message_id"], api, tg)
                    return
                if command[1] == "review":
                    _request(api, tg, message["message_id"], "POST", "/held-reviews",
                             {"coin": command[2], "reply_to": message["message_id"]})
                    return
                path = {"lenh": "/real-trades/overview", "tinhieu": "/open-signals/message"}.get(
                    command[1]) or _scan_path(command[2])
                _request(api, tg, message["message_id"], "GET", path)
        elif _UNKNOWN.fullmatch((message.get("text") or "").strip()):
            if _allowed(message.get("from") or {}, message.get("chat") or {}, owner_id, chat_id):
                _help(message["message_id"], api, tg, "Bot không hiểu lệnh này.")
        elif replied and message.get("text") and _allowed(message.get("from") or {}, message.get("chat") or {},
                                                        owner_id, chat_id):
            tg.replied_to(replied["message_id"])
            _reply(message["text"], message["message_id"], replied["message_id"], api, tg)


def _help(message_id: int, api: ServiceApi, tg: Telegram, first: str = "") -> None:
    lines = [f"/{name}: {html.escape(what)}" for name, what in COMMANDS.items()]
    _say(api, tg, {"text": "\n".join([*([first, ""] if first else []), "<b>Các lệnh của bot</b>", *lines])}, message_id, None)


def _report_command(text: str, message_id: int, api: ServiceApi, tg: Telegram) -> None:
    about = quote(text.strip()[:40], safe="")
    _request(api, tg, message_id, "GET", "/report/message" + (f"?about={about}" if about else ""))


def _scan_path(coin: str | None) -> str:
    return f"/scan?coin={quote(coin, safe='')}" if coin else "/scan"


def _button(data: str, message_id: int | None, api: ServiceApi, tg: Telegram) -> None:
    if coin := _COIN.fullmatch(data):
        _request(api, tg, message_id, "GET", _scan_path(coin[1]))
        return
    if scan := _SCAN.fullmatch(data):
        _request(api, tg, message_id, "GET", "/scan?full=true" if scan[1] == "full" else "/scan")
        return
    if asked := _REPORT.fullmatch(data):
        _request(api, tg, message_id, "GET", f"/report/message?about={asked[1]}&source={asked[2]}")
        return
    match = _BUTTON.fullmatch(data)
    if match is None:
        logger.warning("unknown button {!r}", data)
        return
    kind, target, action = match.groups()
    if kind == "s" and action in ("enter", "skip"):
        _request(api, tg, message_id, "POST", f"/signals/{target}/real", {"action": action},
                 {"signal_id": int(target)})
    elif kind == "s" and action == "show":
        _request(api, tg, message_id, "GET", f"/signals/{target}/message", link={"signal_id": int(target)})
    elif kind == "s" and action == "review":
        _request(api, tg, message_id, "POST", "/held-reviews", {"signal_id": int(target), "reply_to": message_id},
                 {"signal_id": int(target)})
    elif kind == "s" and action == "full":
        _request(api, tg, message_id, "GET", f"/signals/{target}/review/message", link={"signal_id": int(target)})
    elif kind == "s" and action == "edit":
        _request(api, tg, message_id, "GET", f"/signals/{target}/edit-prompt", link={"signal_id": int(target)})
    elif kind == "r" and action in ("enter", "skip", "fill", "unfill", "cancel", "close"):
        _request(api, tg, message_id, "POST", f"/real-trades/{target}/{action}", link={"real_trade_id": int(target)})
    elif kind == "r" and action in ("edit", "fix"):
        _request(api, tg, message_id, "GET", f"/real-trades/{target}/edit-prompt", link={"real_trade_id": int(target)})
    elif kind == "r" and action == "show":
        _request(api, tg, message_id, "GET", f"/real-trades/{target}/message", link={"real_trade_id": int(target)})
    elif kind == "r" and action == "review":
        _request(api, tg, message_id, "POST", "/held-reviews", {"trade_id": int(target), "reply_to": message_id})
    elif kind == "w" and action == "show":
        _request(api, tg, message_id, "GET", f"/shadow-setups/{target}/message")
    elif kind in _REVIEWS and action == "full":
        _request(api, tg, message_id, "GET", f"/held-reviews/{_REVIEWS[kind]}/{target}/message")
    elif kind == "r" and action == "keep":
        tg.clear_buttons(message_id)
    else:
        logger.warning("unknown button {!r}", data)


def _edit_command(text: str, message_id: int, api: ServiceApi, tg: Telegram) -> None:
    """`/sua xrp tp 0.818` is `tp 0.818` in reply to the XRP trade. Without a
    coin nothing is changed, whatever numbers came with it."""
    coin, numbers = [*text.split(None, 1), "", ""][:2]
    path = "/real-trades/find" + (f"?coin={quote(coin, safe='')}" if coin and not is_keyword(coin) else "")
    if not numbers or is_keyword(coin):
        _request(api, tg, message_id, "GET", path)
        return
    try:
        status, found = api.call("GET", path)
    except httpx.HTTPError:
        status, found = 0, {}
    if status != 200:
        _say(api, tg, {"text": html.escape(found.get("message") or _DOWN)}, message_id, None)
    elif "trade" not in found:  # several trades on this coin
        _say(api, tg, found["message"], message_id, None)
    else:
        _apply(numbers, message_id, {"signal_id": None, "real_trade_id": found["trade"]["id"]}, api, tg)


def _new_command(text: str, message_id: int, api: ServiceApi, tg: Telegram) -> None:
    """`/vao sol long sl 178.5 tp 188`: a trade of the trader's own, reviewed before they enter."""
    if not text.strip():
        _say(api, tg, {"text": html.escape(NEW_HELP)}, message_id, None)
        return
    try:
        body = parse_new(text)
    except ParseError as exc:
        _say(api, tg, {"text": html.escape(exc.message)}, message_id, None)
        return
    _request(api, tg, message_id, "POST", "/real-trades", {**body, "message_id": message_id})


def _close_command(text: str, message_id: int, api: ServiceApi, tg: Telegram) -> None:
    try:
        body = parse_close(text)
    except ParseError as exc:
        _say(api, tg, {"text": html.escape(exc.message)}, message_id, None)
        return
    _request(api, tg, message_id, "POST", "/real-trades/close", body)


def _reply(text: str, message_id: int, replied_to: int, api: ServiceApi, tg: Telegram) -> None:
    try:
        status, about = api.call("GET", f"/telegram-messages/{replied_to}")
    except httpx.HTTPError:
        status, about = 0, {}
    if status == 404:
        return  # just chatting under some other message
    if status != 200:
        tg.send({"text": _DOWN}, message_id)
        return
    _apply(text, message_id, about, api, tg)


def _apply(text: str, message_id: int, about: dict, api: ServiceApi, tg: Telegram) -> None:
    """The numbers typed about one trade, or one signal not entered yet."""
    link = {key: value for key, value in about.items() if value is not None}
    try:
        numbers = parse_edit(text)
    except ParseError as exc:
        _say(api, tg, {"text": html.escape(exc.message)}, message_id, link)
        return
    trade = about["real_trade_id"]
    if trade is None:
        if "exit_price" in numbers:
            _say(api, tg, {"text": "Muốn đóng lệnh thì trả lời vào tin của lệnh, không phải tin tín hiệu."},
                 message_id, link)
            return
        method, path, body = "POST", f"/signals/{about['signal_id']}/real", {"action": "enter", **numbers}
    elif "exit_price" in numbers:
        method, path, body = "POST", f"/real-trades/{trade}/close", {"price": numbers["exit_price"]}
    elif list(numbers) == ["fill_price"]:
        method, path, body = "POST", f"/real-trades/{trade}/fill", {"price": numbers["fill_price"]}
    else:
        method, path, body = "PATCH", f"/real-trades/{trade}", numbers
    _request(api, tg, message_id, method, path, body, link)


def _request(api: ServiceApi, tg: Telegram, reply_to: int | None, method: str, path: str, body: dict | None = None,
             link: dict | None = None) -> None:
    """Send the service's message, or why it refused. `link`: what the request
    was about; the trade in the answer when there is one."""
    try:
        status, answer = api.call(method, path, body)
    except httpx.HTTPError as exc:
        logger.warning("service unreachable: {}", type(exc).__name__)
        status, answer = 0, {}
    if status in (200, 201):
        message = answer["message"]
        reply_to = answer.get("reply_to") or reply_to  # the service knows a better message to thread it under
        link = ({"real_trade_id": answer["trade"]["id"]} if "trade" in answer else
                {"signal_id": answer["signal"]["id"]} if "signal" in answer else link)
    else:
        message = {"text": html.escape(answer.get("message") or (HELP if status == 422 else _DOWN))}
    _say(api, tg, message, reply_to, link)


def _say(api: ServiceApi, tg: Telegram, message: dict, reply_to: int | None, link: dict | None) -> None:
    """Send, and remember what the message is about, refusals too: a trader
    corrects a typo by replying to the message that pointed it out."""
    message_id = tg.send(message, reply_to)
    if not message_id or not link:
        return
    try:
        api.call("POST", "/telegram-messages", {"message_id": message_id, **link})
    except httpx.HTTPError as exc:
        logger.warning("message {} not linked: {}", message_id, type(exc).__name__)
