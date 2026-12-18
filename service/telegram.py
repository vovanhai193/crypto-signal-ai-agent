"""Telegram formatting + sender. Called only after validate_signal accepts."""

from __future__ import annotations

import html
import time

import httpx
from loguru import logger

from service.sizing import (
    BREAKEVEN_AT_R,
    PARTIAL_FRACTION,
    SINGLE_TP_PARTIAL_R,
    breakeven_trigger,
    partial_tp,
    r_multiple,
    suggested_notional_usdt,
    suggested_volume,
)
from shared.schemas import SignalPayload


def _code(value: object) -> str:
    """Wrap a value in Telegram HTML's <code> tag — monospace with tap-to-copy
    on mobile. Only ever used on numbers the service itself formatted, never
    on agent-written free text, so no escaping is needed here (see
    format_signal_message for where free text is escaped instead)."""
    return f"<code>{value}</code>"


def format_signal_message(payload: SignalPayload, risk_per_trade_usd: float) -> str:
    take_profit_lines = "\n".join(
        f"  TP{i + 1}: {_code(tp)} ({_rr_at(payload, tp):.2f}R)" for i, tp in enumerate(payload.take_profits)
    )
    # Reasons (and, in principle, method/symbol) are free text the agent
    # writes from SKILL.md — must be HTML-escaped now that parse_mode=HTML
    # is in use, or a stray "<"/"&" breaks Telegram's HTML parsing entirely.
    reasons_lines = "\n".join(f"  - {html.escape(reason)}" for reason in payload.reasons)
    volume = suggested_volume(payload.entry, payload.stop_loss, risk_per_trade_usd)
    notional_usdt = suggested_notional_usdt(payload.entry, payload.stop_loss, risk_per_trade_usd)
    # Strategy first: several run side by side and the trader decides per
    # strategy. Confidence is the agent's own grade (its SKILL.md explains it).
    return (
        f"<b>{html.escape(payload.method)}</b>\n"
        f"{html.escape(payload.symbol)} {payload.direction.value} · độ tin cậy {payload.confidence:.2f}\n"
        f"Entry: {_code(payload.entry)}\n"
        f"SL: {_code(_round_price(payload.stop_loss))}\n"
        f"{take_profit_lines}\n"
        f"Volume gợi ý: {_code(f'{volume:.6g}')} (~{_code(f'${notional_usdt:.6g}')} USDT) "
        f"(rủi ro ${risk_per_trade_usd:g}/lệnh)\n"
        f"{_management_lines(payload)}"
        f"Reasons:\n{reasons_lines}"
    )


# Retry only when the message was (almost certainly) not delivered: the
# connection never opened (ConnectError / ConnectTimeout), 429, or a 5xx
# (Telegram's error answer; a gateway 502/504 after processing is possible
# but rare — accepted).
# A failure after the request was sent (read timeout, reset while reading) is
# ambiguous — seen live: a "read operation timed out" whose message had in
# fact been delivered, so resending duplicated it. Those are logged, not
# retried. Reads get 20 s (Telegram sometimes answers slowly; the old 5 s
# default cut off a delivered send). Worst case ~ 2×(5 s connect + wait) + 20 s,
# inside emit_signal's 60 s timeout for POST /signals (sent outside the
# write lock, so other agent threads are not blocked meanwhile). A 4xx is a bad
# message: not retried.
_RETRY_DELAYS = (1, 3)
TELEGRAM_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
_MAX_RETRY_AFTER = 5
_sleep = time.sleep


def send_telegram(
    text: str,
    bot_token: str,
    chat_id: str,
    client: httpx.Client | None = None,
    reply_to: int | None = None,
) -> int | None:
    """Send an HTML message; return its Telegram message_id, None on any
    failure (never raises). `reply_to` threads it under an earlier message
    — still delivered if that one was deleted."""
    if client is None:
        with httpx.Client(timeout=TELEGRAM_TIMEOUT) as own:
            return send_telegram(text, bot_token, chat_id, client=own, reply_to=reply_to)
    http_client = client
    body: dict = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if reply_to is not None:
        body["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    for attempt in range(len(_RETRY_DELAYS) + 1):
        wait = _RETRY_DELAYS[attempt] if attempt < len(_RETRY_DELAYS) else None
        try:
            response = http_client.post(url, json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            # Never reached Telegram: safe to retry.
            logger.warning("Telegram send failed (attempt {}): {}", attempt + 1, exc)
        except httpx.HTTPError as exc:
            # Sent, outcome unknown (may well be delivered) — do not resend.
            # Caught here so it can never propagate through POST /signals as
            # a 500 after the signal was saved.
            logger.error("Telegram send outcome unknown, not retried to avoid a duplicate: {!r}", exc)
            return None
        else:
            if response.status_code == 200:
                try:
                    result = response.json()["result"]
                    message_id = int(result["message_id"])
                except Exception:  # noqa: BLE001 — sent fine, id just unreadable
                    return 0
                if reply_to is not None and "reply_to_message" not in result:
                    logger.warning("Telegram delivered message {} but the reply to {} was not attached "
                                   "(original not found?)", message_id, reply_to)
                return message_id
            retryable = response.status_code >= 500 or response.status_code == 429
            logger.warning(
                "Telegram send failed (attempt {}): status={} body={}",
                attempt + 1, response.status_code, response.text,
            )
            if not retryable:
                break
            if response.status_code == 429 and wait is not None:
                try:
                    wait = min(int(response.json()["parameters"]["retry_after"]), _MAX_RETRY_AFTER)
                except Exception:  # noqa: BLE001 — keep the default delay
                    pass
        if wait is None:
            break
        _sleep(wait)
    logger.error("Telegram send failed, giving up")
    return None


def send_telegram_message(
    text: str,
    bot_token: str,
    chat_id: str,
    client: httpx.Client | None = None,
) -> bool:
    return send_telegram(text, bot_token, chat_id, client=client) is not None


_CLOSE_HEAD = {
    "CLOSED_WIN": ("🟢💰", "WIN"), "CLOSED_LOSS": ("🔴💸", "LOSS"),
    "CLOSED_BE": ("⚪", "HÒA"), "EXPIRED": ("⌛", "HẾT HẠN"),
}


def _signed_r(value: float) -> str:
    return f"{'+' if value >= 0 else '−'}{abs(value):.2f}R"


def _signed_usd(r: float, risk_per_trade_usd: float) -> str:
    """Profit/loss in USD at the configured risk (1R = risk_per_trade_usd),
    before fees and funding, like every R the service reports."""
    usd = round(r * risk_per_trade_usd, 2)
    if r == 0:
        return "$0.00"
    return f"{'+' if usd >= 0 else '−'}${abs(usd):,.2f}"


def _round_price(value: float) -> float:
    """7 significant digits (as on the Sheet): drops the float tail of a
    computed stop. Display only — scoring uses the stored value."""
    return float(f"{value:.7g}")


def _price(value: float) -> str:
    """A computed price level (2R/3R), without float noise."""
    return _code(f"{value:.7g}")


def _levels(signal) -> tuple[str, float, float, list[float]]:
    return str(getattr(signal.direction, "value", signal.direction)), signal.entry, signal.stop_loss, signal.take_profits


def _partial_label(take_profits: list[float]) -> str:
    return "TP1" if len(take_profits) > 1 else f"{SINGLE_TP_PARTIAL_R:g}R"


def _management_lines(payload: SignalPayload) -> str:
    """What to do on the way to the TP (service/sizing.py), for the signal message."""
    partial, trigger = partial_tp(*_levels(payload)), breakeven_trigger(*_levels(payload))
    two_tps = len(payload.take_profits) > 1
    if two_tps and trigger is None:
        return f"TP1 chạm: chốt {PARTIAL_FRACTION:.0%}, dời SL về entry\n" if partial is not None else ""
    lines = ""
    if trigger is not None:
        lines += f"Chạm {BREAKEVEN_AT_R:g}R {_price(trigger)}: dời SL về entry\n"
    if partial is not None:
        level = "TP1" if two_tps else f"{SINGLE_TP_PARTIAL_R:g}R {_price(partial)}"
        lines += f"Chạm {level}: chốt {PARTIAL_FRACTION:.0%}\n"
    return lines


def _rr_at(record, level: float) -> float:
    direction, entry, stop_loss, _ = _levels(record)
    return r_multiple(direction, entry, stop_loss, level)


def format_be_message(record) -> str:
    """A live signal reached 2R before its first target: stop moved to entry. Sent once by
    the tracker as a reply to the original signal message."""
    partial = partial_tp(*_levels(record))
    lines = [
        f"🛡 <b>Đạt {BREAKEVEN_AT_R:g}R</b> · {html.escape(record.symbol)} {record.direction} (#{record.id})",
        f"Chạm {_price(breakeven_trigger(*_levels(record)))}: dời SL về entry {_price(record.entry)}",
    ]
    if partial is not None:
        lines.append(f"Chạm {_partial_label(record.take_profits)} {_price(partial)}: chốt {PARTIAL_FRACTION:.0%}")
    lines.append(f"TP cuối {_code(record.take_profits[-1])}")
    return "\n".join(lines)


def format_tp1_message(record, risk_per_trade_usd: float) -> str:
    """Partial level (TP1, or 3R with a single TP) touched on an open live
    signal: half taken, stop at entry. Sent once by the tracker as a reply to
    the original signal message."""
    tp1, label = partial_tp(*_levels(record)), _partial_label(record.take_profits)
    banked = PARTIAL_FRACTION * _rr_at(record, tp1)
    # With a 2R stage the stop should already be at entry, but its message is
    # skipped when both levels are crossed between two tracker runs.
    move_stop = (f"SL dời về entry {_code(record.entry)}" if breakeven_trigger(*_levels(record)) is None
                 else f"Dời SL về entry {_code(record.entry)} nếu chưa dời")
    return "\n".join([
        f"🎯 {label} · {html.escape(record.symbol)} {record.direction} (#{record.id})",
        f"Chạm {label} {_price(tp1)} · chốt {PARTIAL_FRACTION:.0%}: "
        f"<b>{_signed_usd(banked, risk_per_trade_usd)}</b> ({_signed_r(banked)})",
        f"{move_stop} — {1 - PARTIAL_FRACTION:.0%} còn lại chạy tới TP "
        f"{_code(record.take_profits[-1])}",
    ])


def format_close_message(record, risk_per_trade_usd: float) -> str:
    """Outcome of a closed live signal, sent by the tracker as a reply to the
    original signal message. Only service-computed numbers and the symbol
    (escaped) go in — no agent free text."""
    icon, outcome = _CLOSE_HEAD[record.status]
    head = (f"{icon} <b>{outcome} {_signed_usd(record.outcome_rr, risk_per_trade_usd)}</b> · "
            f"{html.escape(record.symbol)} {record.direction} (#{record.id})")
    tp1, label = partial_tp(*_levels(record)), _partial_label(record.take_profits)
    after_tp1 = getattr(record, "tp1_hit_at", None) is not None and tp1 is not None
    full_win = PARTIAL_FRACTION * _rr_at(record, tp1) + (1 - PARTIAL_FRACTION) * _rr_at(
        record, record.take_profits[-1]) if after_tp1 else None
    if after_tp1 and record.status == "CLOSED_WIN" and abs(record.outcome_rr - full_win) < 1e-3:
        how = f"{label} {_price(tp1)} + TP cuối {_code(record.take_profits[-1])}"
    elif after_tp1 and record.status == "CLOSED_WIN":
        how = f"chốt 50% ở {label} {_price(tp1)}, 50% còn lại về entry"
    elif after_tp1:
        how = f"chốt 50% ở {label} {_price(tp1)}, 50% còn lại đóng theo giá cuối cửa sổ"
    elif record.status == "CLOSED_WIN":
        how = f"chạm TP {_code(record.take_profits[-1])}"
    elif record.status == "CLOSED_BE":
        how = f"đạt {BREAKEVEN_AT_R:g}R rồi về entry"
    elif record.status == "CLOSED_LOSS":
        how = f"chạm SL {_code(_round_price(record.stop_loss))}"
    else:
        how = "không chạm SL/TP, đóng theo giá cuối cửa sổ"
    lines = [head, f"Kết quả: {_signed_r(record.outcome_rr)} ({how})",
             f"Entry {_code(record.entry)} · SL {_code(_round_price(record.stop_loss))}"]
    extra = []
    if record.mfe_r is not None and record.mae_r is not None:
        extra.append(f"MFE {_signed_r(record.mfe_r)} / MAE −{record.mae_r:.2f}R")
    if record.created_at and record.closed_at:
        minutes = max(0, int((record.closed_at - record.created_at).total_seconds() // 60))
        extra.append(f"giữ {minutes // 60}h{minutes % 60:02d}'")
    if extra:
        lines.append(" · ".join(extra))
    return "\n".join(lines)


def send_error_alert(
    text: str,
    bot_token: str | None,
    chat_id: str | None,
    client: httpx.Client | None = None,
) -> None:
    """Best-effort operational alert, used from the global exception handler
    and from the main signal send's own failure path. Must never raise: an
    alert about a crash (or about Telegram itself being broken) becoming a
    second unhandled exception would defeat its own purpose. Plain text, no
    parse_mode — the message is a short string we control, and skipping HTML
    parsing avoids this alert failing the same way format_signal_message's
    HTML output sometimes can."""
    if not bot_token or not chat_id:
        logger.error("Không gửi được alert Telegram (thiếu bot_token/chat_id): {}", text)
        return
    http_client = client or httpx.Client()
    try:
        response = http_client.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": f"⚠️ {text}"},
        )
        if response.status_code != 200:
            logger.error("Gửi alert Telegram thất bại: status={} body={}", response.status_code, response.text)
    except Exception:
        logger.exception("Gửi alert Telegram thất bại: {}", text)
