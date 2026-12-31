"""Alerts about the system, at most one a day (Vietnam time) of each kind: the
agent runs up to four times an hour, and an empty quota stays empty all day."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

from service import telegram

_VIETNAM = timezone(timedelta(hours=7))


def alert_once_a_day(kind: str, text: str, bot_token: str | None, chat_id: str | None, state: Path, send=None) -> bool:
    """Whether it was sent now. `state` remembers the kinds told today; one that
    cannot be read or written costs at worst a repeat, never an alert. An alert
    Telegram did not take is tried again the next time."""
    today = datetime.now(_VIETNAM).date().isoformat()
    try:
        told = {k: day for k, day in json.loads(state.read_text()).items() if day == today}
    except (OSError, ValueError, AttributeError):
        told = {}
    if kind in told:
        return False
    if (send or telegram.send_error_alert)(text, bot_token, chat_id) is False:
        return False
    try:
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps({**told, kind: today}))
        tmp.replace(state)
    except OSError as exc:
        logger.warning("alert {!r} not remembered: {!r}", kind, exc)
    return True
