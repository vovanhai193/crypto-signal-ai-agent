"""The two things the bot talks to: the signal service and Telegram."""

from __future__ import annotations

import time

import httpx
from loguru import logger

from service.telegram import send_telegram


class ServiceApi:
    def __init__(self, base_url: str, token: str, client: httpx.Client):
        self._base, self._client = base_url.rstrip("/"), client
        self._headers = {"Authorization": f"Bearer {token}"}

    def call(self, method: str, path: str, json: dict | None = None) -> tuple[int, dict]:
        """(status, body); raises httpx.HTTPError when the service cannot be reached."""
        response = self._client.request(method, self._base + path, json=json, headers=self._headers)
        try:
            body = response.json()
        except ValueError:
            body = {}
        return response.status_code, body if isinstance(body, dict) else {}


PROMPT_SECONDS = 600  # an unanswered question is deleted after this long


class Telegram:
    def __init__(self, bot_token: str, chat_id: str, client: httpx.Client):
        self._token, self._chat_id, self._client = bot_token, chat_id, client
        self._prompts: dict[int, float] = {}  # sent asking for a reply: message id -> when

    def send(self, message: dict, reply_to: int | None = None) -> int | None:
        markup = message.get("reply_markup")
        message_id = send_telegram(message["text"], self._token, self._chat_id, client=self._client, reply_to=reply_to,
                                   reply_markup=markup)
        if message_id and markup and markup.get("force_reply"):
            self._prompts[message_id] = time.monotonic()
        return message_id

    def replied_to(self, message_id: int) -> None:
        self._prompts.pop(message_id, None)

    def drop_unanswered(self) -> None:
        """Delete the questions nobody answered: until then Telegram keeps the
        reply box open with their hint in it, every time the chat is opened."""
        for message_id, asked in list(self._prompts.items()):
            if time.monotonic() - asked > PROMPT_SECONDS and self._best_effort(
                    "deleteMessage", {"chat_id": self._chat_id, "message_id": message_id}):
                del self._prompts[message_id]

    def answer(self, callback_id: str, text: str = "") -> None:
        """Stops the spinner on the button. Refused for an old tap, which must
        not stop what the tap asked for."""
        self._best_effort("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})

    def set_commands(self, commands: dict[str, str]) -> None:
        """The "/" menu of the chat."""
        self._best_effort("setMyCommands", {
            "commands": [{"command": name, "description": text} for name, text in commands.items()],
            "scope": {"type": "chat", "chat_id": self._chat_id}})

    def clear_buttons(self, message_id: int) -> None:
        self._best_effort("editMessageReplyMarkup", {"chat_id": self._chat_id, "message_id": message_id})

    def _best_effort(self, method: str, body: dict) -> bool:
        """Whether Telegram answered, be it a refusal: asking again would not help then."""
        try:
            response = self._client.post(f"https://api.telegram.org/bot{self._token}/{method}", json=body)
            if response.status_code != 200:
                logger.info("Telegram {} answered {}", method, response.status_code)
        except httpx.HTTPError as exc:
            logger.warning("Telegram {} failed: {}", method, type(exc).__name__)
            return False
        return True
