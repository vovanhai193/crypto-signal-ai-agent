"""Telegram formatting + sender. Called only after validate_signal accepts."""

from __future__ import annotations

import httpx
from loguru import logger

from service.sizing import suggested_volume
from shared.schemas import SignalPayload


def format_signal_message(payload: SignalPayload, risk_per_trade_usd: float) -> str:
    take_profit_lines = "\n".join(
        f"  TP{i + 1}: {tp}" for i, tp in enumerate(payload.take_profits)
    )
    reasons_lines = "\n".join(f"  - {reason}" for reason in payload.reasons)
    volume = suggested_volume(payload.entry, payload.stop_loss, risk_per_trade_usd)
    return (
        f"{payload.symbol} {payload.direction.value}\n"
        f"Entry: {payload.entry}\n"
        f"SL: {payload.stop_loss}\n"
        f"{take_profit_lines}\n"
        f"RR: {payload.rr}\n"
        f"Volume gợi ý: {volume:.6g} "
        f"(rủi ro ${risk_per_trade_usd:g}/lệnh — chỉ tham khảo, không theo lot-size/step-size "
        f"sàn, không phải lệnh thật)\n"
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
    try:
        response = http_client.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
        )
    except httpx.HTTPError as exc:
        # A connection-level failure (DNS, network blip, timeout) never even
        # produces a response to check — must be caught separately from the
        # non-200-status branch below, or it propagates straight through
        # POST /signals as an unhandled 500, even though the signal itself
        # was already validated and saved before this call runs.
        logger.error("Telegram send failed: {}", exc)
        return False
    if response.status_code == 200:
        return True
    logger.error("Telegram send failed: status={} body={}", response.status_code, response.text)
    return False
