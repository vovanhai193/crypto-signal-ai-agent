"""Logging for every process of the project. Loguru writes the values of local
variables under a traceback unless told not to, and a failed Telegram request
holds the bot token in its URL."""

from __future__ import annotations

import sys

from loguru import logger


def keep_secrets_out() -> None:
    logger.remove()
    logger.add(sys.stderr, diagnose=False)
