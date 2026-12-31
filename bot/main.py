"""The Telegram side of real trades: long-polls for button presses and
replies, hands each to bot/handlers.py. Runs as its own container, so a bug or
an outage here never touches signals, validation or tracking.

Only one process may poll a token: never run this at home with the token the
server uses.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Callable

import httpx
from loguru import logger

from bot.api import ServiceApi, Telegram
from bot.handlers import COMMANDS, handle_update
from shared.logs import keep_secrets_out

_POLL_SECONDS = 50
_MAX_WAIT = 30
ALIVE = "/tmp/bot.alive"  # touched after each good poll; the container's healthcheck reads its age


def poll_forever(client: httpx.Client, token: str, handle: Callable[[dict], None], alive: str = ALIVE,
                 sleep: Callable[[float], None] = time.sleep, after_poll: Callable[[], None] = lambda: None) -> None:
    offset, wait = None, 1
    while True:
        body: dict = {"timeout": _POLL_SECONDS, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            body["offset"] = offset
        problem = None
        try:
            response = client.post(f"https://api.telegram.org/bot{token}/getUpdates", json=body)
            if response.status_code == 200:
                found = response.json()["result"]
            elif response.status_code == 409:
                problem = "409: có tiến trình khác đang dùng token này (hoặc webhook đang bật)"
            else:
                problem = f"status {response.status_code}"
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            problem = type(exc).__name__  # never the exception text: the URL in it holds the token
        if problem:
            logger.warning("getUpdates: {} — thử lại sau {}s", problem, wait)
            sleep(wait)
            wait = min(wait * 2, _MAX_WAIT)
            continue
        wait = 1
        Path(alive).touch()
        for update in found:
            # Moves on even when handling fails: repeating a poisonous update
            # forever would silence every later tap.
            offset = update["update_id"] + 1
            try:
                handle(update)
            except Exception:
                logger.exception("update {} failed", update["update_id"])
            Path(alive).touch()
        after_poll()


def main() -> int:
    # httpx logs every URL at INFO, and loguru prints variables in tracebacks:
    # both would put the bot token in the container's log.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    owner = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    if not owner.isdecimal():
        print("TELEGRAM_OWNER_ID thiếu hoặc không phải số trong .env: bot không chạy.", file=sys.stderr)
        return 1
    keep_secrets_out()
    token, chat_id = os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    timeout = httpx.Timeout(_POLL_SECONDS + 15, connect=10)
    with httpx.Client(timeout=timeout) as telegram, httpx.Client(timeout=30) as service:
        api = ServiceApi(os.environ.get("SERVICE_URL", "http://app:8000"), os.environ["SIGNAL_API_TOKEN"], service)
        tg = Telegram(token, chat_id, telegram)
        tg.set_commands(COMMANDS)
        logger.info("bot started")
        poll_forever(telegram, token, lambda update: handle_update(update, api, tg, int(owner), chat_id),
                     after_poll=tg.drop_unanswered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
