"""One Telegram update -> at most one request to the service -> its answer
back to the chat. No trading rules and no numbers of its own here."""

from __future__ import annotations

import html
import re

import httpx
from loguru import logger

from bot.api import ServiceApi, Telegram
from bot.parse import HELP, ParseError, parse_edit

_DOWN = "Hệ thống chưa phản hồi, thử lại sau ít phút."
_BUTTON = re.compile(r"([sr]):(\d+):([a-z]+)", re.ASCII)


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
        if replied and message.get("text") and _allowed(message.get("from") or {}, message.get("chat") or {},
                                                        owner_id, chat_id):
            _reply(message["text"], message["message_id"], replied["message_id"], api, tg)


def _button(data: str, message_id: int | None, api: ServiceApi, tg: Telegram) -> None:
    match = _BUTTON.fullmatch(data)
    if match is None:
        logger.warning("unknown button {!r}", data)
        return
    kind, target, action = match.groups()
    if kind == "s" and action in ("enter", "skip"):
        _request(api, tg, message_id, "POST", f"/signals/{target}/real", {"action": action})
    elif kind == "s" and action == "edit":
        _request(api, tg, message_id, "GET", f"/signals/{target}/edit-prompt", link={"signal_id": int(target)})
    elif kind == "r" and action in ("fill", "unfill", "cancel", "close"):
        _request(api, tg, message_id, "POST", f"/real-trades/{target}/{action}")
    elif kind == "r" and action in ("edit", "fix"):
        _request(api, tg, message_id, "GET", f"/real-trades/{target}/edit-prompt", link={"real_trade_id": int(target)})
    elif kind == "r" and action == "keep":
        tg.clear_buttons(message_id)
    else:
        logger.warning("unknown button {!r}", data)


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
    try:
        numbers = parse_edit(text)
    except ParseError as exc:
        tg.send({"text": html.escape(exc.message)}, message_id)
        return
    trade = about["real_trade_id"]
    if trade is None:
        if "exit_price" in numbers:
            tg.send({"text": "Muốn đóng lệnh thì trả lời vào tin của lệnh, không phải tin tín hiệu."}, message_id)
            return
        _request(api, tg, message_id, "POST", f"/signals/{about['signal_id']}/real", {"action": "enter", **numbers})
    elif "exit_price" in numbers:
        _request(api, tg, message_id, "POST", f"/real-trades/{trade}/close", {"price": numbers["exit_price"]})
    elif list(numbers) == ["fill_price"]:
        _request(api, tg, message_id, "POST", f"/real-trades/{trade}/fill", {"price": numbers["fill_price"]})
    else:
        _request(api, tg, message_id, "PATCH", f"/real-trades/{trade}", numbers)


def _request(api: ServiceApi, tg: Telegram, reply_to: int | None, method: str, path: str, body: dict | None = None,
             link: dict | None = None) -> None:
    """Send the service's message (or why it refused) and remember which
    trade or signal that message is about."""
    try:
        status, answer = api.call(method, path, body)
    except httpx.HTTPError as exc:
        logger.warning("service unreachable: {}", type(exc).__name__)
        status, answer = 0, {}
    if status not in (200, 201):
        words = answer.get("message") or (HELP if status == 422 else _DOWN)
        tg.send({"text": html.escape(words)}, reply_to)
        return
    message_id = tg.send(answer["message"], reply_to)
    if not message_id:
        return
    try:
        api.call("POST", "/telegram-messages",
                 {"message_id": message_id, **(link or {"real_trade_id": answer["trade"]["id"]})})
    except httpx.HTTPError as exc:
        logger.warning("message {} not linked: {}", message_id, type(exc).__name__)
