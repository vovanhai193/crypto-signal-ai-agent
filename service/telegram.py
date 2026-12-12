"""Telegram formatting + sender. Called only after validate_signal accepts."""

from __future__ import annotations

import httpx
from loguru import logger

from shared.schemas import SignalPayload


def format_signal_message(payload: SignalPayload) -> str:
    take_profit_lines = "\n".join(
        f"  TP{i + 1}: {tp}" for i, tp in enumerate(payload.take_profits)
    )
    reasons_lines = "\n".join(f"  - {reason}" for reason in payload.reasons)
    return (
        f"{payload.symbol} {payload.direction.value}\n"
        f"Entry: {payload.entry}\n"
        f"SL: {payload.stop_loss}\n"
        f"{take_profit_lines}\n"
        f"RR: {payload.rr}\n"
        f"Method: {payload.method}\n"
        f"Reasons:\n{reasons_lines}"
    )


def send_telegram_message(
    text: str,
    bot_token: str,
    chat_id: str,
    client: httpx.Client | None = None,
) -> bool:
    http_client = client or httpx.Client()
    response = http_client.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": chat_id, "text": text},
    )
    if response.status_code == 200:
        return True
    logger.error("Telegram send failed: status={} body={}", response.status_code, response.text)
    return False
