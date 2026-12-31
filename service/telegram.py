"""Telegram formatting + sender. Called only after validate_signal accepts."""

from __future__ import annotations

import html
import json
import re
import time

import httpx
from loguru import logger

from service.format import CLOSE_HEAD, code_tag, held_text, move_text, pct_text, price_text, round_price, side_icon, signed_r, signed_usd, trade_name
from service.management import Exit, Plan, open_r, plan_for, to_r
from service.repeat import Repeat
from service.sizing import plain_number, qty_text, r_multiple, suggested_notional_usdt, suggested_volume
from shared.config import ManagementConfig
from shared.schemas import ShadowSetupPayload, SignalPayload, SkipReason


_MAX_REASONS = 2


def scanner_head(title: str, signal_id: int | None = None) -> str:
    """First line of every message about a scanner signal, so that it is never
    taken for a real trade (service/real_messages.py has its own label)."""
    return f"📡 <b>SCANNER</b> · {title}{f' #{signal_id}' if signal_id is not None else ''}\n"


def format_signal_message(payload: SignalPayload, risk_per_trade_usd: float, signal_id: int | None = None,
                          repeat: Repeat | None = None, show_confidence: bool = True, plan: Plan | None = None) -> str:
    """The levels, then the analysis. How to manage the trade is not here (the
    trader's choice, 2026-12-29): the real trade's own messages say it.
    `repeat`: the open signals of the same coin + direction it was found better
    than (service/repeat.py). `show_confidence`: only where the grade says
    something about the outcome. `plan`: without a target in it, the message
    says how the stop follows, the only way such a trade ends (2027-01-01)."""
    many = len(payload.take_profits) > 1
    entry = payload.entry
    tp_lines = "\n".join(
        f"TP{i + 1 if many else ''} {price_text(tp)} {move_text(payload.direction.value, entry, payload.stop_loss, tp)}"
        for i, tp in enumerate(payload.take_profits)
    )
    if plan is not None and plan.no_target:
        tp_lines = "TP: không đặt, SL dời theo giá"
    # Reasons (and, in principle, method/symbol) are free text the agent
    # writes from SKILL.md — must be HTML-escaped now that parse_mode=HTML
    # is in use, or a stray "<"/"&" breaks Telegram's HTML parsing entirely.
    # Risks first: a risk is never the one that gets cut.
    said = sorted((r.strip() for r in payload.reasons), key=lambda reason: not reason.startswith("⚠️"))[:_MAX_REASONS]
    reasons_lines = "\n".join(html.escape(r) if r.startswith("⚠️") else f"• {html.escape(r)}" for r in said)
    # The snapshot's code-built block (toolkit/scorecard.py), stamped by local_run.
    analysis = f"\n<b>Phân tích</b>\n{html.escape(payload.scorecard[:800])}\n" if payload.scorecard else ""
    around = f"\n<b>Bối cảnh</b>\n{html.escape(payload.context_lines[:800])}\n" if payload.context_lines else ""
    volume = suggested_volume(entry, payload.stop_loss, risk_per_trade_usd)
    notional_usdt = suggested_notional_usdt(entry, payload.stop_loss, risk_per_trade_usd)
    coin = html.escape(payload.symbol.split("/")[0])
    direction = payload.direction.value
    return (
        f"📡 <b>SCANNER</b>{f' #{signal_id}' if signal_id is not None else ''} · {html.escape(payload.method)}\n"
        f"{side_icon(direction)} <b>{coin} {direction}</b>"
        f"{' · ⭐ High-Q' if payload.quality_tier == 'high_q' else ''}"
        f"{f' · tin cậy {payload.confidence:.0%}' if show_confidence else ''}\n"
        f"{_repeat_lines(coin, direction, repeat) if repeat else ''}"
        "\n"
        f"Entry {price_text(entry)}\n"
        f"SL {price_text(payload.stop_loss)} ({pct_text(entry, payload.stop_loss)})\n"
        f"{tp_lines}\n"
        f"Volume {code_tag(qty_text(volume))} {coin} (~{code_tag(f'${notional_usdt:.0f}')}) · rủi ro ${risk_per_trade_usd:g}\n"
        f"{_stop_moves(plan, direction, entry, payload.stop_loss) if plan is not None and plan.no_target else ''}"
        f"{analysis}"
        f"{around}"
        f"\n<b>AI</b>\n{reasons_lines}"
    )


def _stop_moves(plan: Plan, direction: str, entry: float, stop_loss: float) -> str:
    """When the stop moves and where to, for a trade without a target."""
    rule, risk = to_r(plan, direction, entry, stop_loss), abs(entry - stop_loss)
    sign = 1 if direction == "LONG" else -1

    def at(r: float) -> str:
        return f"{price_text(entry + sign * r * risk)} ({'+' if r >= 0 else '−'}{abs(r):.3g}R)"

    lines, held = [], -1.0  # where the stop is, in R
    if rule.lock is not None:
        trigger, held = rule.lock
        lines.append(f"• Giá chạm {at(trigger)} → SL về {at(held)}")
    if rule.trail_width is not None:
        lines.append(f"• Giá qua {at(held + rule.trail_width)} → SL bám sau giá {'cao' if sign > 0 else 'thấp'} nhất "
                     f"{rule.trail_width:.4g}R ({price_text(rule.trail_width * risk)})")
    return "\n<b>Dời SL</b>\n" + "\n".join(lines) + "\n" if lines else ""


def _repeat_lines(coin: str, direction: str, repeat: Repeat) -> str:
    opens = []
    for trade in repeat.opens:
        r = open_r(trade, trade.last_price, ManagementConfig())
        opens.append(f"#{trade.id} {direction} đang mở{f' ({signed_r(r)})' if r is not None else ''}")
    if repeat.by == "confidence":
        why = f"tin cậy {repeat.score:.0%}, lệnh trước {repeat.best:.0%}"
    else:
        why = f"{repeat.score:g} vùng trùng nhau, lệnh trước {repeat.best:g}"
    return (f"\n🔁 Lệnh thứ {len(opens) + 1} trên {coin}: {', '.join(opens)}\n"
            f"Tốt hơn lệnh trước: {why}\n")


def format_watch_note(payload: SignalPayload | ShadowSetupPayload) -> str:
    """A setup as a "open the chart" note, same head as scripts/watch.py: not a
    signal, so no entry, stop, target or agent text. It comes from a method in
    shadow mode, or misses a condition of its method (then it has a skip_reason)."""
    coin = html.escape(payload.symbol.split("/")[0])
    missing = isinstance(payload, ShadowSetupPayload)
    only_adx = missing and payload.skip_reason == SkipReason.D1_ADX_HIGH
    return (
        f"👀 <b>THEO DÕI · {coin} {payload.direction.value}</b> · {html.escape(payload.method)}\n"
        f"{('Chưa đủ điều kiện vào lệnh' + (': chỉ sai ADX D1' if only_adx else '')) if missing else 'Đang chạy thử, chưa phải tín hiệu vào lệnh'}\n"
        "\n"
        f"Giá {code_tag(plain_number(round_price(payload.entry)))}\n"
        f"{html.escape((payload.watch_note or '')[:1600])}"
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
    reply_markup: dict | None = None,
) -> int | None:
    """Send an HTML message; return its Telegram message_id, None on any
    failure (never raises). `reply_to` threads it under an earlier message
    — still delivered if that one was deleted. `reply_markup`: buttons; if
    Telegram refuses the message with them, it goes out once more without."""
    if client is None:
        with httpx.Client(timeout=TELEGRAM_TIMEOUT) as own:
            return send_telegram(text, bot_token, chat_id, client=own, reply_to=reply_to,
                                 reply_markup=reply_markup)
    http_client = client
    body: dict = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if reply_to is not None:
        body["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    if reply_markup is not None:
        body["reply_markup"] = reply_markup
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
            if response.status_code == 400 and reply_markup is not None:
                return send_telegram(text, bot_token, chat_id, client=http_client, reply_to=reply_to)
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


CAPTION_MAX = 1024  # Telegram's limit on the text under a photo


def visible_length(text: str) -> int:
    """Characters as Telegram counts them: without tags, in UTF-16 units."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode("utf-16-le")) // 2


def _send_photo(photo: bytes, caption: str | None, bot_token: str, chat_id: str, client: httpx.Client,
                reply_to: int | None = None, reply_markup: dict | None = None) -> tuple[bool, int | None]:
    """(settled, message_id). Not settled = Telegram surely has not taken it,
    so the text may be sent instead. An unknown outcome is settled: the photo
    may well be in the chat, and a second message would double the signal."""
    data = {"chat_id": chat_id}
    if caption is not None:
        data |= {"caption": caption, "parse_mode": "HTML"}
    if reply_to is not None:
        data["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup)
    try:
        response = client.post(f"https://api.telegram.org/bot{bot_token}/sendPhoto", data=data,
                               files={"photo": ("chart.png", photo, "image/png")})
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        logger.warning("Telegram photo not sent: {}", exc)
        return False, None
    except httpx.HTTPError as exc:
        logger.error("Telegram photo outcome unknown, not retried to avoid a duplicate: {!r}", exc)
        return True, None
    if response.status_code != 200:
        logger.warning("Telegram refused the photo: status={} body={}", response.status_code, response.text)
        return False, None
    try:
        return True, int(response.json()["result"]["message_id"])
    except Exception:  # noqa: BLE001 — sent fine, id just unreadable
        return True, 0


def send_signal(text: str, photo: bytes | None, bot_token: str, chat_id: str, client: httpx.Client | None = None,
                reply_markup: dict | None = None) -> int | None:
    """The signal as one message, its picture above the text. Without a
    picture, or when Telegram will not take it: the text alone. Too long for a
    caption: the text, then the picture under it. The id returned is that of the
    message with the text and the buttons."""
    if client is None:
        with httpx.Client(timeout=TELEGRAM_TIMEOUT) as own:
            return send_signal(text, photo, bot_token, chat_id, own, reply_markup)
    if photo is not None and visible_length(text) <= CAPTION_MAX:
        settled, message_id = _send_photo(photo, text, bot_token, chat_id, client, reply_markup=reply_markup)
        if settled:
            return message_id
        photo = None
    message_id = send_telegram(text, bot_token, chat_id, client=client, reply_markup=reply_markup)
    if photo is not None and message_id:
        _send_photo(photo, None, bot_token, chat_id, client, reply_to=message_id)
    return message_id


def send_telegram_message(
    text: str,
    bot_token: str,
    chat_id: str,
    client: httpx.Client | None = None,
) -> bool:
    return send_telegram(text, bot_token, chat_id, client=client) is not None


def _levels(signal) -> tuple[str, float, float, list[float]]:
    return str(getattr(signal.direction, "value", signal.direction)), signal.entry, signal.stop_loss, signal.take_profits


def _plan(signal) -> Plan:
    """The record's stored plan (service/management.py), else the legacy one."""
    return plan_for(signal, ManagementConfig())


def _rr_at(record, level: float) -> float:
    direction, entry, stop_loss, _ = _levels(record)
    return r_multiple(direction, entry, stop_loss, level)


def _at(record, price: float) -> str:
    """A level of the signal with its R."""
    return f"{price_text(price)} ({signed_r(_rr_at(record, price))})"


def _exit_at(record, e: Exit) -> str:
    """A partial exit: "TP1 <price> (+1.20R)"; "2.5R <price>" already says its R."""
    return f"{e.label} {_at(record, e.price) if e.label.startswith('TP') else price_text(e.price)}"


def _stop_text(record, plan: Plan, price: float) -> str:
    if abs(price - record.entry) < 1e-12:
        return "entry"
    return f"{price_text(price)} (entry {signed_r(_rr_at(record, price))})"


def _trailing(long: bool, ltf: str | None) -> str:
    return f"kéo SL theo {'đáy' if long else 'đỉnh'} swing {ltf or 'LTF'}"


def _final_name(record, plan: Plan) -> str:
    """The TP the plan ends at, as the signal message lists it."""
    tps = record.take_profits
    return "TP" if len(tps) == 1 else f"TP{tps.index(plan.final) + 1}" if plan.final in tps else "TP cuối"


def format_be_message(record) -> str:
    """A live signal reached the lock level: stop moved to entry (or beyond).
    Sent once by the tracker as a reply to the original signal message."""
    plan = _plan(record)
    lines = [
        scanner_head("🛡 DỜI SL", record.id) + f"{trade_name(record)} · chạm {plan.lock_label} {price_text(plan.lock_trigger)}",
        "Dời SL về "
        + (f"entry {price_text(record.entry)}" if abs(plan.lock_stop - record.entry) < 1e-12
           else f"{price_text(plan.lock_stop)} (entry {signed_r(_rr_at(record, plan.lock_stop))})"),
    ]
    for e in plan.exits:
        lines.append(f"Chạm {_exit_at(record, e)}: chốt {e.fraction:.0%}")
    lines.append("Không có TP, SL tiếp tục bám theo giá" if plan.no_target else
                 f"Chạm {_final_name(record, plan)} {_at(record, _final(record, plan))}: đóng {'phần còn lại' if plan.exits else 'hết'}")
    return "\n".join(lines)


def format_tp1_message(record, risk_per_trade_usd: float) -> str:
    """The first partial exit (TP1, or an R level) touched on an open live
    signal. Sent once by the tracker as a reply to the original signal message."""
    plan = _plan(record)
    first = plan.exits[0]
    banked = first.fraction * _rr_at(record, first.price)
    lock_first = plan.lock_trigger is not None and _rr_at(record, plan.lock_trigger) < _rr_at(record, first.price)
    # With a lock stage before it the stop should already be there, but its
    # message is skipped when both levels are crossed between two tracker runs.
    # The stop never goes back from the lock to the entry (walk_r).
    at_entry = plan.lock_stop is None or abs(plan.lock_stop - record.entry) < 1e-12
    where = f"entry {price_text(record.entry)}" if at_entry else _stop_text(record, plan, plan.lock_stop)
    move_stop = (f"Dời SL về {where} nếu chưa dời" if lock_first
                 else f"SL dời về entry {price_text(record.entry)}" if plan.stop_to_entry_after_exit else "")
    rest = 1 - first.fraction
    if plan.final is not None:
        trail = f"{_trailing(str(_levels(record)[0]) == 'LONG', getattr(record, 'ltf', None))}, " if plan.trail else ""
        tail = f"{rest:.0%} còn lại: {trail}chạy tới {_final_name(record, plan)} {_at(record, _final(record, plan))}"
    else:
        tail = f"{rest:.0%} còn lại chạy tiếp, SL kéo theo swing"
    if len(plan.exits) > 1:
        tail += " (chốt tiếp ở " + ", ".join(_exit_at(record, e) for e in plan.exits[1:]) + ")"
    return "\n".join([
        scanner_head(f"🎯 CHẠM {first.label}", record.id) + f"{trade_name(record)} · giá {_at(record, first.price)}",
        f"Chốt {first.fraction:.0%}: <b>{signed_r(banked)}</b> (giả định {signed_usd(banked, risk_per_trade_usd)})",
        f"{move_stop} — {tail}" if move_stop else tail,
    ])


def _final(record, plan: Plan) -> float:
    """The target the plan ends at: not always the last TP (tp1_bank_r)."""
    return record.take_profits[-1] if plan.final is None else plan.final


def _taken(record, plan: Plan) -> tuple[Exit, ...]:
    k = getattr(record, "partials_hit", None)
    if k is None:
        k = 1 if getattr(record, "tp1_hit_at", None) is not None and plan.exits else 0
    return plan.exits[:k]


def format_close_message(record, risk_per_trade_usd: float) -> str:
    """Outcome of a closed live signal, sent by the tracker as a reply to the
    original signal message. Only service-computed numbers and the symbol
    (escaped) go in — no agent free text."""
    icon, outcome = CLOSE_HEAD[record.status]
    # The money is what the configured risk would have made: nobody may have taken this signal.
    late = " · hết giờ giữ" if getattr(record, "close_reason", None) == "EXPIRED" and record.status != "EXPIRED" else ""
    head = (scanner_head(f"{icon} <b>{outcome}</b>{late}", record.id) + f"{trade_name(record)} · <b>{signed_r(record.outcome_rr)}</b> "
            f"(giả định {signed_usd(record.outcome_rr, risk_per_trade_usd)})")
    plan = _plan(record)
    taken = _taken(record, plan)
    banked = sum(e.fraction * _rr_at(record, e.price) for e in taken)
    rest = 1 - sum(e.fraction for e in taken)
    reason = getattr(record, "close_reason", None)
    final = _final(record, plan)
    full = banked + rest * _rr_at(record, final)
    hit_final = plan.final is not None and abs(record.outcome_rr - full) < 1e-3
    left_at = (record.outcome_rr - banked) / rest if rest > 1e-9 else 0.0
    level = getattr(record, "invalidation_level", None)
    if reason == "INVALIDATED":
        early = f"nến 15' đóng lại {'dưới' if _levels(record)[0] == 'LONG' else 'trên'} {price_text(level)}: thoát sớm" if level is not None else "thoát sớm"
        how = (", ".join(f"chốt {e.fraction:.0%} ở {_exit_at(record, e)}" for e in taken) + f", {rest:.0%} còn lại: "
               + early) if taken else early
    elif taken:
        part = ", ".join(f"chốt {e.fraction:.0%} ở {_exit_at(record, e)}" for e in taken)
        if record.status == "EXPIRED" or reason == "EXPIRED":
            how = f"{part}, {rest:.0%} còn lại đóng theo giá lúc hết giờ"
        elif rest <= 1e-9 or (reason in (None, "TP") and hit_final):
            how = "chạm " + " + ".join(_exit_at(record, e) for e in taken) + (
                f" + {_final_name(record, plan)} {_at(record, final)}" if rest > 1e-9 else "")
        elif abs(left_at) < 0.01:
            how = f"{part}, {rest:.0%} còn lại về entry"
        else:
            how = f"{part}, {rest:.0%} còn lại dừng ở SL đã dời ({signed_r(left_at)})"
    elif reason == "STOP" and record.outcome_rr > -1 + 1e-3 and (plan.trail_distance or record.outcome_rr < -1e-9):
        how = f"dừng ở SL đã dời ({signed_r(record.outcome_rr)})"
    elif plan.trail_distance and plan.final is None and reason == "EXPIRED":
        how = "không chạm SL, đóng theo giá lúc hết giờ"
    elif record.status == "EXPIRED" or reason == "EXPIRED":
        how = "không chạm SL/TP, đóng theo giá lúc hết giờ"
    elif record.status == "CLOSED_WIN" and (reason == "TP" or hit_final):
        how = f"chạm TP {_at(record, final)}"
    elif record.status == "CLOSED_WIN" or (record.status == "CLOSED_BE" and record.outcome_rr > 1e-9):
        how = f"đạt {plan.lock_label} rồi dừng ở SL đã dời ({signed_r(record.outcome_rr)})"
    elif record.status == "CLOSED_BE":
        how = f"đạt {plan.lock_label or '2R'} rồi về entry"
    else:
        how = f"chạm SL {_at(record, record.stop_loss)}"
    entry = f"Entry {price_text(record.entry)}"
    if not how.startswith("chạm SL"):  # else the line above already has the stop
        entry += f" · SL {_at(record, record.stop_loss)}"
    lines = [head, how[0].upper() + how[1:], entry]
    extra = []
    if record.mfe_r is not None:
        extra.append(f"Có lúc lãi tới {signed_r(record.mfe_r)}" if record.mfe_r >= 0.005 else "Chưa lúc nào có lãi")
    if record.created_at and record.closed_at:
        extra.append(held_text(record.created_at, record.closed_at))
    if extra:
        lines.append(" · ".join(extra))
    return "\n".join(lines)


_VERDICT_HEAD = {"CONFIRM": ("✅ ỦNG HỘ", "có thể vào"), "CAUTION": ("⚠️ THẬN TRỌNG", "chờ thêm rồi hãy vào"),
                 "REJECT": ("⛔ PHẢN ĐỐI", "nên bỏ qua lệnh này")}
_NOTE_MAX = 160


def _clause(value, limit: int) -> str:
    """LLM text shortened to `limit` characters at the last clause (";", ",")
    or word boundary, then HTML-escaped."""
    s = re.sub(r"\bKL\b", "volume", " ".join(str(value or "").split()))  # the candle table's own shorthand
    if len(s) > limit:
        cut = s[:limit - 1]
        at = max(cut.rfind("; "), cut.rfind(", "))
        s = (cut[:at] if at > limit // 2 else cut[:cut.rfind(" ")] if " " in cut else cut).rstrip(" ,;") + "…"
    return html.escape(s)


def said_text(value, opening: str = "") -> str:
    """One thing the reviewer wrote, as the rest of a line: without the closing
    full stop, nor the word (`opening`) our own label already says."""
    s = str(value or "").strip().rstrip(".")
    return _clause(re.sub(rf"^({opening})\s+", "", s, flags=re.IGNORECASE) if opening else s, _NOTE_MAX)


REGIME = {"trend_up": "đang tăng", "trend_down": "đang giảm", "range": "đi ngang", "turning": "đang chuyển hướng"}


def own_read(read: dict, price_now: float) -> list[str]:
    """What the reviewer would do, decided before it saw the trade."""
    def price(value) -> str:
        return plain_number(round_price(value))

    side, low, high = read["lean"], read["entry_low"], read["entry_high"]
    zone = price(low) if low == high else f"{price(low)}–{price(high)}"
    trade = (f"{'' if low <= price_now <= high else 'chờ '}{'mua' if side == 'LONG' else 'bán'} {zone}, SL {price(read['stop_loss'])}, "
             f"TP {', '.join(price(tp) for tp in read['take_profits'])}")
    chosen = read["decision"] != "NONE"
    condition = "" if chosen else said_text(read.get("would_act_if"))
    return ["<b>AI tự đọc chart, trước khi biết lệnh này</b>",
            f"Thị trường {REGIME[read['regime']]}, {'AI chọn' if chosen else 'AI chưa muốn vào, nghiêng về'} {side}",
            f"{'Lệnh AI tự chọn' if chosen else f'Nếu vào {side}'}: {trade}",
            *([f"AI chỉ vào khi: {condition}"] if condition else [])]


_FACTOR_NAMES = {"path": "Đường tới TP", "trend": "Xu hướng", "reaction": "Phản ứng", "stop": "SL", "btc": "BTC"}
_FACTOR_ICONS = {"good": "✅", "bad": "⚠️", "neutral": "➖"}


def _factor_line(f: dict, limit: int) -> str:
    name = _FACTOR_NAMES[f["factor"]]
    text = re.sub(rf"^{name}\s+", "", str(f["text"]).strip().rstrip("."))  # "BTC: BTC vượt ..."
    return f"{_FACTOR_ICONS[f['effect']]} {name}: {_clause(text, limit)}"


def factor_lines(factors: list[dict]) -> list[str]:
    """One line per factor behind the chance, helping, hurting or neither."""
    return [_factor_line(f, _NOTE_MAX) for f in factors]


def odds_text(aim: str, chance: float, sl_chance: float) -> str:
    return f"{aim} <b>{chance:.0f}%</b> · chạm SL <b>{sl_chance:.0f}%</b>"


def _odds(record, review: dict) -> str:
    """The chances of the first target and of the stop. A trade without a TP
    has none to touch: how far the mark is, in R."""
    aim = "chạm TP1" if len(record.take_profits) > 1 else "chạm TP"
    if getattr(record, "management", None) and _plan(record).no_target:
        aim = f"tới +{_rr_at(record, record.take_profits[0]):.2g}R"
    return odds_text(aim, review["tp1_chance"], review["sl_chance"])


_SHORT_NOTE = 80


def main_factors(factors: list[dict], agrees: bool) -> list[str]:
    """The (up to) three that matter: what speaks against the trade, or first
    what speaks for it when the reviewer agrees."""
    bad, good = ([f for f in factors if f["effect"] == effect] for effect in ("bad", "good"))
    return [_factor_line(f, _SHORT_NOTE) for f in ((good[:2] + bad)[:3] if agrees else bad[:3])]


_REASON_FITS = {"RIGHT": "✅ Đúng với chart", "PARTLY": "➖ Đúng một phần", "WRONG": "⚠️ Không khớp với chart",
                "UNCLEAR": "➖ Không kiểm được trên chart"}


def reason_lines(result: dict, short: bool = False) -> list[str]:
    """What the reviewer found of the reason the trader wrote (`result`: an
    entry review), judged apart from the trade."""
    if not result.get("reason"):
        return []
    check = result.get("reason_check")
    said = f"{_REASON_FITS[check['fit']]}: {said_text(check['text'])}" if check else "AI chưa đánh giá được lý do này"
    return [f"<b>Lý do của bạn:</b> {said}"] if short else [f"Lý do của bạn: {html.escape(result['reason'])}", said]


def _review_title(record) -> str:
    direction = str(getattr(record.direction, "value", record.direction))
    return f"🧐 <b>REVIEW #{record.id}</b> · {side_icon(direction)} {html.escape(record.symbol.split('/')[0])} {direction}"


def _wait_line(review: dict, verdict: str) -> list[str]:
    wait = said_text(review.get("wait_for"), "chờ|đợi")
    return [f"Chờ: {wait}"] if wait and verdict == "CAUTION" else []


def format_review_message(record, payload, now: list[str] | None = None, title: str | None = None,
                          more: list[str] = ()) -> str:
    """The Trade Reviewer's whole opinion, behind the button of the short one.
    `now`: lines about the price, when it judged entering later than the signal
    (`record.entry` is then that price). `title`: the first line's own words for
    a trade that is no scanner signal; `more`: a block of lines at the end.
    Everything but the labels was written by an LLM: trimmed and escaped."""
    review = payload.review
    head, action = _VERDICT_HEAD[payload.verdict]
    blocks = [
        [title or _review_title(record), f"<b>{head}</b>: {action}", _odds(record, review)[0].upper() + _odds(record, review)[1:]],
        now or [],
        factor_lines(review["factors"]) + _wait_line(review, payload.verdict),
        own_read(payload.read, getattr(payload, "price", None) or record.entry),
        more,
    ]
    return "\n\n".join("\n".join(block) for block in blocks if block)


def format_review_brief(record, payload, now: list[str] | None = None, title: str | None = None, more: list[str] = ()) -> str:
    """The review as it is sent: the verdict, the odds, at most three reasons
    (trader's design, 2026-12-31 and 2027-01-01). `now`, `title`, `more`: as in
    format_review_message; `now` also says when the reviewer leans the other way."""
    review = payload.review
    direction = str(getattr(record.direction, "value", record.direction))
    lean = payload.read["lean"]
    blocks = [
        [title or _review_title(record), f"<b>{_VERDICT_HEAD[payload.verdict][0]}</b> · {_odds(record, review)}", *(now or [])],
        main_factors(review["factors"], payload.verdict == "CONFIRM") + _wait_line(review, payload.verdict),
        [f"AI đang nghiêng về {lean}"] if now and lean != direction else [],
        more,
    ]
    return "\n\n".join("\n".join(block) for block in blocks if block)


def review_button(signal_id: int) -> dict:
    return {"inline_keyboard": [[{"text": "Xem đầy đủ", "callback_data": f"s:{signal_id}:full"}]]}


def send_error_alert(
    text: str,
    bot_token: str | None,
    chat_id: str | None,
    client: httpx.Client | None = None,
) -> bool:
    """Best-effort operational alert, used from the global exception handler
    and from the main signal send's own failure path; whether Telegram took it. Must never raise: an
    alert about a crash (or about Telegram itself being broken) becoming a
    second unhandled exception would defeat its own purpose. Plain text, no
    parse_mode — the message is a short string we control, and skipping HTML
    parsing avoids this alert failing the same way format_signal_message's
    HTML output sometimes can."""
    if not bot_token or not chat_id:
        logger.error("Không gửi được alert Telegram (thiếu bot_token/chat_id): {}", text)
        return False
    if client is None:
        with httpx.Client(timeout=TELEGRAM_TIMEOUT) as own:
            return send_error_alert(text, bot_token, chat_id, client=own)
    try:
        response = client.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": f"⚠️ {text}"},
        )
        if response.status_code == 200:
            return True
        logger.error("Gửi alert Telegram thất bại: status={} body={}", response.status_code, response.text)
    except Exception:
        logger.exception("Gửi alert Telegram thất bại: {}", text)
    return False
