"""Telegram formatting + sender. Called only after validate_signal accepts."""

from __future__ import annotations

import html
import time

import httpx
from loguru import logger

from service.management import Exit, Plan, plan_for
from service.sizing import r_multiple, suggested_notional_usdt, suggested_volume
from shared.config import ManagementConfig
from shared.schemas import SignalPayload


def _code(value: object) -> str:
    """Wrap a value in Telegram HTML's <code> tag — monospace with tap-to-copy
    on mobile. Only ever used on numbers the service itself formatted, never
    on agent-written free text, so no escaping is needed here (see
    format_signal_message for where free text is escaped instead)."""
    return f"<code>{value}</code>"


def format_signal_message(payload: SignalPayload, risk_per_trade_usd: float, plan: Plan | None = None,
                          expire_hours: float | None = None) -> str:
    """`plan`: the management plan stored with the signal (service/app.py
    resolves it from the method's config); None = the legacy rules.
    `expire_hours`: when the tracker closes it at market if still open."""
    many = len(payload.take_profits) > 1
    take_profits = " · ".join(
        f"TP{i + 1 if many else ''} {_code(tp)} ({_rr_at(payload, tp):.2f}R)" for i, tp in enumerate(payload.take_profits)
    )
    # Reasons (and, in principle, method/symbol) are free text the agent
    # writes from SKILL.md — must be HTML-escaped now that parse_mode=HTML
    # is in use, or a stray "<"/"&" breaks Telegram's HTML parsing entirely.
    reasons_lines = "\n".join(f"• {html.escape(reason)}" for reason in payload.reasons)
    # The snapshot's code-built score line (toolkit/scorecard.py), copied by the agent.
    management = _management_lines(payload, plan, payload.ltf)
    if expire_hours:
        management += f"Chưa chạm SL/TP sau {expire_hours:g}h: đóng ở giá lúc đó\n"
    scores = f"📊 {html.escape(payload.scorecard[:200])}\n" if payload.scorecard else ""
    volume = suggested_volume(payload.entry, payload.stop_loss, risk_per_trade_usd)
    notional_usdt = suggested_notional_usdt(payload.entry, payload.stop_loss, risk_per_trade_usd)
    # Strategy first: several run side by side and the trader decides per
    # strategy. Confidence is the agent's own grade (its SKILL.md explains it).
    return (
        f"<b>{html.escape(payload.method)}</b>{' · ⭐ High-Q' if payload.quality_tier == 'high_q' else ''}\n"
        f"{html.escape(payload.symbol)} {payload.direction.value} · độ tin cậy {payload.confidence:.2f}\n"
        f"Entry {_code(payload.entry)} · SL {_code(_round_price(payload.stop_loss))}\n"
        f"{take_profits}\n"
        f"Khối lượng {_code(f'{volume:.6g}')} (~{_code(f'${notional_usdt:.0f}')}) · rủi ro ${risk_per_trade_usd:g}\n"
        f"{scores}"
        # blocks: levels / management / reasons, a blank line between
        f"{'\n' + management if management else ''}"
        f"\n{reasons_lines}"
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


def _plan(signal) -> Plan:
    """The record's stored plan (service/management.py), else the legacy one."""
    return plan_for(signal, ManagementConfig())


def _rr_at(record, level: float) -> float:
    direction, entry, stop_loss, _ = _levels(record)
    return r_multiple(direction, entry, stop_loss, level)


def _stop_text(record, plan: Plan, price: float) -> str:
    if abs(price - record.entry) < 1e-12:
        return "entry"
    return f"{_price(price)} (entry {_signed_r(_rr_at(record, price))})"


def _exit_text(e: Exit) -> str:
    return e.label if e.label in ("TP", "TP1") else f"{e.label} {_price(e.price)}"


def _management_lines(payload, plan: Plan | None = None, ltf: str | None = None) -> str:
    """What to do on the way to the TP (service/management.py), for the signal
    message: partial exits and the stop moves in price order, the runner, the
    early exit."""
    plan = plan or _plan(payload)
    steps = [(_rr_at(payload, e.price), "exit", e) for e in plan.exits]
    if plan.lock_trigger is not None:
        steps.append((_rr_at(payload, plan.lock_trigger), "lock", None))
    steps.sort(key=lambda x: x[0])
    lines, moved = "", False
    for _, kind, e in steps:
        if kind == "lock":
            lines += (f"Chạm {plan.lock_label} {_price(plan.lock_trigger)}: dời SL về "
                      f"{_stop_text(payload, plan, plan.lock_stop)}\n")
            moved = True
            continue
        move = ", dời SL về entry" if plan.stop_to_entry_after_exit and not moved else ""
        moved = moved or bool(move)
        lines += f"Chạm {_exit_text(e)}: chốt {e.fraction:.0%}{move}\n"
    rest = 1 - sum(e.fraction for e in plan.exits)
    if plan.exits and rest > 1e-9 and plan.trail:
        where = "tới TP cuối" if plan.final is not None else "tới khi hết hạn"
        lines += f"{rest:.0%} còn lại: SL kéo theo đáy/đỉnh swing {ltf or 'LTF'} gần nhất, {where}\n"
    if plan.invalidation_level is not None:
        lines += (f"Thoát sớm nếu nến 15' đóng lại vượt {_price(plan.invalidation_level)} "
                  f"trong {plan.invalidation_bars} nến đầu\n")
    return lines


def format_be_message(record) -> str:
    """A live signal reached the lock level: stop moved to entry (or beyond).
    Sent once by the tracker as a reply to the original signal message."""
    plan = _plan(record)
    lines = [
        f"🛡 <b>Đạt {plan.lock_label}</b> · {html.escape(record.symbol)} {record.direction} (#{record.id})",
        f"Chạm {_price(plan.lock_trigger)}: dời SL về "
        + (f"entry {_price(record.entry)}" if abs(plan.lock_stop - record.entry) < 1e-12
           else f"{_price(plan.lock_stop)} (entry {_signed_r(_rr_at(record, plan.lock_stop))})"),
    ]
    for e in plan.exits:
        lines.append(f"Chạm {e.label} {_price(e.price)}: chốt {e.fraction:.0%}")
    lines.append(f"TP cuối {_code(record.take_profits[-1])}")
    return "\n".join(lines)


def format_tp1_message(record, risk_per_trade_usd: float) -> str:
    """The first partial exit (TP1, or an R level) touched on an open live
    signal. Sent once by the tracker as a reply to the original signal message."""
    plan = _plan(record)
    first = plan.exits[0]
    banked = first.fraction * _rr_at(record, first.price)
    lock_first = plan.lock_trigger is not None and _rr_at(record, plan.lock_trigger) < _rr_at(record, first.price)
    # With a lock stage before it the stop should already be moved, but its
    # message is skipped when both levels are crossed between two tracker runs.
    move_stop = ("" if not plan.stop_to_entry_after_exit
                 else f"SL dời về entry {_code(record.entry)}" if not lock_first
                 else f"Dời SL về entry {_code(record.entry)} nếu chưa dời")
    rest = 1 - first.fraction
    if plan.final is not None:
        tail = f"{rest:.0%} còn lại chạy tới TP {_code(record.take_profits[-1])}"
    else:
        tail = f"{rest:.0%} còn lại chạy tiếp, SL kéo theo swing"
    if len(plan.exits) > 1:
        tail += " (chốt tiếp ở " + ", ".join(f"{e.label} {_price(e.price)}" for e in plan.exits[1:]) + ")"
    return "\n".join([
        f"🎯 {first.label} · {html.escape(record.symbol)} {record.direction} (#{record.id})",
        f"Chạm {first.label} {_price(first.price)} · chốt {first.fraction:.0%}: "
        f"<b>{_signed_usd(banked, risk_per_trade_usd)}</b> ({_signed_r(banked)})",
        f"{move_stop} — {tail}" if move_stop else tail,
    ])


def _taken(record, plan: Plan) -> tuple[Exit, ...]:
    k = getattr(record, "partials_hit", None)
    if k is None:
        k = 1 if getattr(record, "tp1_hit_at", None) is not None and plan.exits else 0
    return plan.exits[:k]


def format_close_message(record, risk_per_trade_usd: float) -> str:
    """Outcome of a closed live signal, sent by the tracker as a reply to the
    original signal message. Only service-computed numbers and the symbol
    (escaped) go in — no agent free text."""
    icon, outcome = _CLOSE_HEAD[record.status]
    head = (f"{icon} <b>{outcome} {_signed_usd(record.outcome_rr, risk_per_trade_usd)}</b> · "
            f"{html.escape(record.symbol)} {record.direction} (#{record.id})")
    plan = _plan(record)
    taken = _taken(record, plan)
    banked = sum(e.fraction * _rr_at(record, e.price) for e in taken)
    rest = 1 - sum(e.fraction for e in taken)
    reason = getattr(record, "close_reason", None)
    final = record.take_profits[-1]
    full = banked + rest * _rr_at(record, final)
    hit_final = plan.final is not None and abs(record.outcome_rr - full) < 1e-3
    left_at = (record.outcome_rr - banked) / rest if rest > 1e-9 else 0.0
    level = getattr(record, "invalidation_level", None)
    if reason == "INVALIDATED":
        early = f"nến 15' đóng lại vượt {_price(level)}: thoát sớm" if level is not None else "thoát sớm"
        how = (", ".join(f"chốt {e.fraction:.0%} ở {e.label} {_price(e.price)}" for e in taken) + f", {rest:.0%} còn lại: "
               + early) if taken else early
    elif taken:
        part = ", ".join(f"chốt {e.fraction:.0%} ở {e.label} {_price(e.price)}" for e in taken)
        if record.status == "EXPIRED" or reason == "EXPIRED":
            how = f"{part}, {rest:.0%} còn lại đóng theo giá cuối cửa sổ"
        elif rest <= 1e-9 or (reason in (None, "TP") and hit_final):
            how = " + ".join(f"{e.label} {_price(e.price)}" for e in taken) + (
                f" + TP cuối {_code(final)}" if rest > 1e-9 else "")
        elif abs(left_at) < 0.01:
            how = f"{part}, {rest:.0%} còn lại về entry"
        else:
            how = f"{part}, {rest:.0%} còn lại dừng ở SL đã dời ({_signed_r(left_at)})"
    elif record.status == "CLOSED_WIN" and (reason == "TP" or hit_final):
        how = f"chạm TP {_code(final)}"
    elif record.status == "CLOSED_WIN":
        how = f"đạt {plan.lock_label} rồi dừng ở SL đã dời ({_signed_r(record.outcome_rr)})"
    elif record.status == "CLOSED_BE":
        how = f"đạt {plan.lock_label or '2R'} rồi về entry"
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


_VERDICT_HEAD = {"CONFIRM": "✅ CONFIRM — củng cố", "CAUTION": "⚠️ CAUTION — thận trọng",
                 "REJECT": "⛔ REJECT — phản đối"}
_STANCE = {"SUPPORT": "ủng hộ", "NEUTRAL": "trung lập", "OPPOSE": "phản đối"}
_BIAS_ARROW = {"bullish": "↑", "bearish": "↓", "neutral": "↔"}
_REVIEW_TEXT_MAX = 400


def _text(value, limit: int = _REVIEW_TEXT_MAX) -> str:
    """Reviewer free text (LLM-written): trimmed and HTML-escaped."""
    s = " ".join(str(value or "").split())
    if len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return html.escape(s)


def _num(value) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def format_review_message(record, review) -> str:
    """The Trade Reviewer's verdict, sent as a reply to the signal message
    (scripts/trade_review.py). Every free-text field came from an LLM:
    escaped and trimmed. Advisory — the trader decides."""
    critic, analyst = review.critic or {}, review.analyst or {}
    direction = str(getattr(record.direction, "value", record.direction))
    coin = record.symbol.split("/")[0]
    lines = [f"🧐 <b>Review</b> · {html.escape(coin)} {direction} · #{record.id}",
             f"<b>{_VERDICT_HEAD.get(review.verdict, html.escape(review.verdict))}</b>"
             + (f" · tin cậy {conf:.2f}" if (conf := _num(critic.get("confidence"))) is not None else "")]
    frames = [f for f in analyst.get("timeframes") or [] if isinstance(f, dict)]
    if frames:
        tf_text = " · ".join(f"{html.escape(str(f.get('tf', '')).upper())} {_BIAS_ARROW.get(f.get('bias'), '?')}"
                             for f in frames)
        stance = _STANCE.get(analyst.get("stance"), "?")
        a_conf = _num(analyst.get("confidence"))
        lines.append(f"Analyst (mù): {tf_text} — {stance}" + (f" ({a_conf:.2f})" if a_conf is not None else ""))
    if critic.get("summary"):
        lines += ["", _text(critic["summary"])]
    if critic.get("main_risk"):
        lines.append(f"⚠️ Rủi ro chính: {_text(critic['main_risk'], 200)}")
    inv = _num(critic.get("invalidation_price"))
    if inv is not None:
        side = "dưới" if direction == "LONG" else "trên"
        lines.append(f"🚫 Mất hiệu lực: nến đóng {side} {_price(inv)}")
    if critic.get("watch_for"):
        lines.append(f"👀 Theo dõi: {_text(critic['watch_for'], 200)}")
    lines += ["", "<i>Ý kiến tham khảo của reviewer AI — bạn quyết định.</i>"]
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
