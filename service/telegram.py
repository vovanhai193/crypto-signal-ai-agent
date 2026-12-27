"""Telegram formatting + sender. Called only after validate_signal accepts."""

from __future__ import annotations

import html
import json
import re
import time

import httpx
from loguru import logger

from service.management import Exit, Plan, open_r, plan_for
from service.repeat import Repeat
from service.sizing import plain_number, r_multiple, suggested_notional_usdt, suggested_volume
from shared.config import ManagementConfig
from shared.schemas import SignalPayload


def _code(value: object) -> str:
    """Wrap a value in Telegram HTML's <code> tag — monospace with tap-to-copy
    on mobile. Only ever used on numbers the service itself formatted, never
    on agent-written free text, so no escaping is needed here (see
    format_signal_message for where free text is escaped instead)."""
    return f"<code>{value}</code>"


_MAX_REASONS = 2


def _pct(entry: float, level: float) -> str:
    """Move from entry to a level, in % of price."""
    x = (level - entry) / entry * 100 if entry else 0.0
    return f"{'+' if x >= 0 else '−'}{abs(x):.1f}%"


def _move(direction: str, entry: float, stop_loss: float, level: float) -> str:
    """How far a level is from entry, in % of price and in R."""
    r = r_multiple(direction, entry, stop_loss, level)
    return f"({_pct(entry, level)}" + (f" · {_signed_r(r)})" if r is not None else ")")


def _scanner_head(title: str, signal_id: int | None = None) -> str:
    """First line of every message about a scanner signal, so that it is never
    taken for a real trade (service/real_messages.py has its own label)."""
    return f"📡 <b>SCANNER</b> · {title}{f' #{signal_id}' if signal_id is not None else ''}\n"


def side_icon(direction: str) -> str:
    """🟢/🔴 mean LONG/SHORT and nothing else: results have 🏆 ❌ 🤝."""
    return "🟢" if direction == "LONG" else "🔴"


def _name(record) -> str:
    return f"{side_icon(record.direction)} <b>{html.escape(record.symbol.split('/')[0])} {record.direction}</b>"


def format_signal_message(payload: SignalPayload, risk_per_trade_usd: float, plan: Plan | None = None,
                          expire_hours: float | None = None, signal_id: int | None = None,
                          repeat: Repeat | None = None, show_confidence: bool = True) -> str:
    """`plan`: the management plan stored with the signal (service/app.py
    resolves it from the method's config); None = the legacy rules.
    `expire_hours`: when the tracker closes it at market if still open
    (shown on the runner's line only). `repeat`: the open signals of the same
    coin + direction it was found better than (service/repeat.py).
    `show_confidence`: only where the grade says something about the outcome."""
    many = len(payload.take_profits) > 1
    entry = payload.entry
    tp_lines = "\n".join(
        f"TP{i + 1 if many else ''} {_price(tp)} {_move(payload.direction.value, entry, payload.stop_loss, tp)}"
        for i, tp in enumerate(payload.take_profits)
    )
    # Reasons (and, in principle, method/symbol) are free text the agent
    # writes from SKILL.md — must be HTML-escaped now that parse_mode=HTML
    # is in use, or a stray "<"/"&" breaks Telegram's HTML parsing entirely.
    # A risk is never the one that gets cut.
    said = sorted(payload.reasons, key=lambda reason: not reason.lstrip().startswith("⚠️"))[:_MAX_REASONS]
    reasons_lines = "\n".join(f"• {html.escape(r)}" for r in payload.reasons if r in said)
    management = "".join(f"• {line}\n" for line in
                         _management_lines(payload, plan, payload.ltf, expire_hours).splitlines())
    # The snapshot's code-built score block (toolkit/scorecard.py), stamped by local_run.
    scores = f"\n{html.escape(payload.scorecard[:800])}\n" if payload.scorecard else ""
    volume = suggested_volume(entry, payload.stop_loss, risk_per_trade_usd)
    notional_usdt = suggested_notional_usdt(entry, payload.stop_loss, risk_per_trade_usd)
    coin = html.escape(payload.symbol.split("/")[0])
    direction = payload.direction.value
    # Coin and direction first, then the strategy: several run side by side
    # and the trader decides per strategy.
    return (
        _scanner_head("TÍN HIỆU MỚI", signal_id) +
        f"{side_icon(direction)} <b>{coin} {direction}</b> · {html.escape(payload.method)}"
        f"{' · ⭐ High-Q' if payload.quality_tier == 'high_q' else ''}"
        f"{f' · tin cậy {payload.confidence:.0%}' if show_confidence else ''}\n"
        f"{_repeat_lines(coin, direction, repeat) if repeat else ''}"
        "\n"
        f"Entry {_price(entry)}\n"
        f"SL {_price(payload.stop_loss)} {_move(direction, entry, payload.stop_loss, payload.stop_loss)}\n"
        f"{tp_lines}\n"
        f"Volume {_code(f'{volume:.6g}')} {coin} (~{_code(f'${notional_usdt:.0f}')}) · rủi ro ${risk_per_trade_usd:g}\n"
        f"{scores}"
        f"{'\n<b>Quản lý lệnh</b>\n' + management if management else ''}"
        f"\n<b>Nhận định của AI</b>\n{reasons_lines}"
    )


def _repeat_lines(coin: str, direction: str, repeat: Repeat) -> str:
    opens = []
    for trade in repeat.opens:
        r = open_r(trade, trade.last_price, ManagementConfig())
        opens.append(f"#{trade.id} {direction} đang mở{f' ({_signed_r(r)})' if r is not None else ''}")
    if repeat.by == "confidence":
        why = f"tin cậy {repeat.score:.0%}, lệnh trước {repeat.best:.0%}"
    else:
        why = f"{repeat.score:g} vùng trùng nhau, lệnh trước {repeat.best:g}"
    return (f"\n🔁 Lệnh thứ {len(opens) + 1} trên {coin}: {', '.join(opens)}\n"
            f"Tốt hơn lệnh trước: {why}\n")


def format_watch_note(payload: SignalPayload) -> str:
    """A shadow-mode method's setup as a "open the chart" note, same head as
    scripts/watch.py: not a signal, so no entry, stop, target or agent text."""
    coin = html.escape(payload.symbol.split("/")[0])
    return (
        f"👀 <b>THEO DÕI · {coin} {payload.direction.value}</b> · {html.escape(payload.method)}\n"
        "Đang chạy thử, chưa phải tín hiệu vào lệnh\n"
        "\n"
        f"Giá {_code(plain_number(_round_price(payload.entry)))}\n"
        f"{html.escape((payload.watch_note or '')[:800])}"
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


def send_signal(text: str, photo: bytes | None, bot_token: str, chat_id: str, client: httpx.Client,
                reply_markup: dict | None = None) -> int | None:
    """The signal as one message, its picture above the text. Without a
    picture, or when Telegram will not take it: the text alone. Too long for a
    caption: the text, then the picture under it. The id returned is that of the
    message with the text and the buttons."""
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


_CLOSE_HEAD = {
    "CLOSED_WIN": ("🏆", "THẮNG"), "CLOSED_LOSS": ("❌", "THUA"),
    "CLOSED_BE": ("🤝", "HOÀ"), "EXPIRED": ("⌛", "HẾT HẠN"),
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
    """A price as shown: 7 significant digits, never written as a power."""
    return _code(plain_number(_round_price(value)))


def _held(start, end) -> str:
    minutes = max(0, int((end - start).total_seconds() // 60))
    return f"giữ {minutes // 60}h{minutes % 60:02d}'"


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
    return f"{_price(price)} ({_signed_r(_rr_at(record, price))})"


def _exit_at(record, e: Exit) -> str:
    """A partial exit: "TP1 <price> (+1.20R)"; "2.5R <price>" already says its R."""
    return f"{e.label} {_at(record, e.price) if e.label.startswith('TP') else _price(e.price)}"


def _stop_text(record, plan: Plan, price: float) -> str:
    if abs(price - record.entry) < 1e-12:
        return "entry"
    return f"{_price(price)} (entry {_signed_r(_rr_at(record, price))})"


def _exit_text(e: Exit) -> str:
    return e.label if e.label in ("TP", "TP1") else f"{e.label} {_price(e.price)}"


def _management_lines(payload, plan: Plan | None = None, ltf: str | None = None,
                      expire_hours: float | None = None) -> str:
    """What to do on the way to the TP (service/management.py), for the signal
    message: partial exits and the stop moves in price order, the runner, the
    early exit."""
    plan = plan or _plan(payload)
    steps = [(_rr_at(payload, e.price), "exit", e) for e in plan.exits]
    if plan.lock_trigger is not None:
        steps.append((_rr_at(payload, plan.lock_trigger), "lock", None))
    steps.sort(key=lambda x: x[0])
    lines, moved = "", False
    long = str(getattr(payload.direction, "value", payload.direction)) == "LONG"
    for _, kind, e in steps:
        if kind == "lock":
            lines += (f"Chạm {plan.lock_label} {_price(plan.lock_trigger)}: dời SL về "
                      f"{_stop_text(payload, plan, plan.lock_stop)}\n")
            moved = True
            continue
        move = ", dời SL về entry" if plan.stop_to_entry_after_exit and not moved else ""
        moved = moved or bool(move)
        lines += f"Chạm {_exit_text(e)}: chốt {e.fraction:.0%}{move}\n"
    if not plan.exits and len(payload.take_profits) > 1 and plan.final == payload.take_profits[0]:
        lines += "Chạm TP1: đóng hết\n"
    if not plan.exits and len(payload.take_profits) == 1 and plan.final is not None:
        lines += "Chạm TP: đóng hết." + (f" Sau {expire_hours:g}h chưa chạm thì scanner đóng theo giá lúc đó"
                                         if expire_hours else "") + "\n"
    if plan.trail_distance and plan.final is None:
        width = plan.trail_distance / abs(payload.entry - payload.stop_loss)
        lines += (f"Không chốt ở TP, đó chỉ là mốc tham khảo. Mỗi giờ dời SL theo giá {'cao' if long else 'thấp'} nhất, "
                  f"cách {_price(plan.trail_distance)} ({width:g}R)"
                  + (f", giữ tối đa {expire_hours:g}h" if expire_hours else "") + "\n")
    rest = 1 - sum(e.fraction for e in plan.exits)
    if plan.exits and rest > 1e-9:
        runs = [_trailing(long, ltf)] if plan.trail else []
        runs += [f"chạy tới {_final_name(payload, plan)}"] if plan.final is not None else []
        runs += [f"giữ tối đa {expire_hours:g}h"] if expire_hours else []
        lines += f"{rest:.0%} còn lại: {', '.join(runs or ['chạy tới khi hết hạn'])}\n"
    if plan.invalidation_level is not None:
        lines += (f"Thoát sớm nếu nến 15' đóng lại {'dưới' if long else 'trên'} {_price(plan.invalidation_level)} "
                  f"trong {plan.invalidation_bars} nến đầu\n")
    return lines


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
        _scanner_head("🛡 DỜI SL", record.id) + f"{_name(record)} · chạm {plan.lock_label} {_price(plan.lock_trigger)}",
        "Dời SL về "
        + (f"entry {_price(record.entry)}" if abs(plan.lock_stop - record.entry) < 1e-12
           else f"{_price(plan.lock_stop)} (entry {_signed_r(_rr_at(record, plan.lock_stop))})"),
    ]
    for e in plan.exits:
        lines.append(f"Chạm {_exit_at(record, e)}: chốt {e.fraction:.0%}")
    lines.append(f"Chạm {_final_name(record, plan)} {_at(record, _final(record, plan))}: đóng {'phần còn lại' if plan.exits else 'hết'}")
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
    where = f"entry {_price(record.entry)}" if at_entry else _stop_text(record, plan, plan.lock_stop)
    move_stop = (f"Dời SL về {where} nếu chưa dời" if lock_first
                 else f"SL dời về entry {_price(record.entry)}" if plan.stop_to_entry_after_exit else "")
    rest = 1 - first.fraction
    if plan.final is not None:
        trail = f"{_trailing(str(_levels(record)[0]) == 'LONG', getattr(record, 'ltf', None))}, " if plan.trail else ""
        tail = f"{rest:.0%} còn lại: {trail}chạy tới {_final_name(record, plan)} {_at(record, _final(record, plan))}"
    else:
        tail = f"{rest:.0%} còn lại chạy tiếp, SL kéo theo swing"
    if len(plan.exits) > 1:
        tail += " (chốt tiếp ở " + ", ".join(_exit_at(record, e) for e in plan.exits[1:]) + ")"
    return "\n".join([
        _scanner_head(f"🎯 CHẠM {first.label}", record.id) + f"{_name(record)} · giá {_at(record, first.price)}",
        f"Chốt {first.fraction:.0%}: <b>{_signed_r(banked)}</b> (giả định {_signed_usd(banked, risk_per_trade_usd)})",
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
    icon, outcome = _CLOSE_HEAD[record.status]
    # The money is what the configured risk would have made: nobody may have taken this signal.
    late = " · hết giờ giữ" if getattr(record, "close_reason", None) == "EXPIRED" and record.status != "EXPIRED" else ""
    head = (_scanner_head(f"{icon} <b>{outcome}</b>{late}", record.id) + f"{_name(record)} · <b>{_signed_r(record.outcome_rr)}</b> "
            f"(giả định {_signed_usd(record.outcome_rr, risk_per_trade_usd)})")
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
        early = f"nến 15' đóng lại {'dưới' if _levels(record)[0] == 'LONG' else 'trên'} {_price(level)}: thoát sớm" if level is not None else "thoát sớm"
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
            how = f"{part}, {rest:.0%} còn lại dừng ở SL đã dời ({_signed_r(left_at)})"
    elif reason == "STOP" and record.outcome_rr > -1 + 1e-3 and (plan.trail_distance or record.outcome_rr < -1e-9):
        how = f"dừng ở SL đã dời ({_signed_r(record.outcome_rr)})"
    elif plan.trail_distance and plan.final is None and reason == "EXPIRED":
        how = "không chạm SL, đóng theo giá lúc hết giờ"
    elif record.status == "EXPIRED" or reason == "EXPIRED":
        how = "không chạm SL/TP, đóng theo giá lúc hết giờ"
    elif record.status == "CLOSED_WIN" and (reason == "TP" or hit_final):
        how = f"chạm TP {_at(record, final)}"
    elif record.status == "CLOSED_WIN" or (record.status == "CLOSED_BE" and record.outcome_rr > 1e-9):
        how = f"đạt {plan.lock_label} rồi dừng ở SL đã dời ({_signed_r(record.outcome_rr)})"
    elif record.status == "CLOSED_BE":
        how = f"đạt {plan.lock_label or '2R'} rồi về entry"
    else:
        how = f"chạm SL {_at(record, record.stop_loss)}"
    entry = f"Entry {_price(record.entry)}"
    if not how.startswith("chạm SL"):  # else the line above already has the stop
        entry += f" · SL {_at(record, record.stop_loss)}"
    lines = [head, how[0].upper() + how[1:], entry]
    extra = []
    if record.mfe_r is not None:
        extra.append(f"Có lúc lãi tới {_signed_r(record.mfe_r)}" if record.mfe_r >= 0.005 else "Chưa lúc nào có lãi")
    if record.created_at and record.closed_at:
        extra.append(_held(record.created_at, record.closed_at))
    if extra:
        lines.append(" · ".join(extra))
    return "\n".join(lines)


_VERDICT_HEAD = {"CONFIRM": ("✅ ỦNG HỘ", "có thể vào"), "CAUTION": ("⚠️ THẬN TRỌNG", "chờ thêm rồi hãy vào"),
                 "REJECT": ("⛔ PHẢN ĐỐI", "nên bỏ qua lệnh này")}
_NOTE_MAX = 160


def _clause(value, limit: int) -> str:
    """LLM text shortened to `limit` characters at the last clause (";", ",")
    or word boundary, then HTML-escaped."""
    s = " ".join(str(value or "").split())
    if len(s) > limit:
        cut = s[:limit - 1]
        at = max(cut.rfind("; "), cut.rfind(", "))
        s = (cut[:at] if at > limit // 2 else cut[:cut.rfind(" ")] if " " in cut else cut).rstrip(" ,;") + "…"
    return html.escape(s)


def _said(value, opening: str = "") -> str:
    """One thing the reviewer wrote, as the rest of a line: without the closing
    full stop, nor the word (`opening`) our own label already says."""
    s = str(value or "").strip().rstrip(".")
    return _clause(re.sub(rf"^({opening})\s+", "", s, flags=re.IGNORECASE) if opening else s, _NOTE_MAX)


_REGIME = {"trend_up": "đang tăng", "trend_down": "đang giảm", "range": "đi ngang", "turning": "đang chuyển hướng"}


def _side_reasons(read: dict) -> list[str]:
    """Why the reviewer took the side it leans to: its own observations for
    that side, never the ones against it."""
    return [f"• {_said(o['text'])}" for o in read["observations"] if o["side"] == f"for_{read['lean'].lower()}"][:2]


def _compared(value) -> str:
    """The reviewer's comparison; it sometimes writes the field's name in it."""
    return re.sub(r"\blean\b", "hướng", _said(value), flags=re.IGNORECASE)


def _own_read(read: dict, price_now: float) -> list[str]:
    """What the reviewer would do, decided before it saw the signal."""
    def price(value) -> str:
        return plain_number(_round_price(value))

    side, low, high = read["lean"], read["entry_low"], read["entry_high"]
    zone = price(low) if low == high else f"{price(low)}–{price(high)}"
    verb = "mua" if side == "LONG" else "bán"
    trade = (f"{'' if low <= price_now <= high else 'chờ '}{verb} {zone}, SL {price(read['stop_loss'])}, "
             f"TP {', '.join(price(tp) for tp in read['take_profits'])}")
    market = f"Tự đọc chart: thị trường {_REGIME[read['regime']]}"
    if read["decision"] != "NONE":
        return [f"{market}, chọn {side}", *_side_reasons(read), f"Lệnh của AI: {trade}"]
    condition = _said(read.get("would_act_if"))
    return [f"{market}, chưa vào lệnh, nghiêng {side}", *_side_reasons(read), f"Nếu vào {side}: {trade}",
            *([f"Điều kiện để vào: {condition}"] if condition else [])]


_FACTOR_NAMES = {"path": "Đường tới TP", "trend": "Xu hướng", "reaction": "Phản ứng", "stop": "SL", "btc": "BTC"}
_FACTOR_ICONS = {"good": "✅", "bad": "⚠️", "neutral": "➖"}


def _factor_lines(factors: list[dict]) -> list[str]:
    """One line per factor behind the chance, helping, hurting or neither."""
    return [f"{_FACTOR_ICONS[f['effect']]} {_FACTOR_NAMES[f['factor']]}: {_said(f['text'])}" for f in factors]


def _odds(record, payload) -> list[str]:
    """The chances of TP1 and of the stop, and the room before the first level."""
    chance = payload.review["tp1_chance"]
    lines = [f"<b>Khả năng chạm TP{'1' if len(record.take_profits) > 1 else ''}: {chance:.0f}%</b> · chạm SL: <b>{payload.review['sl_chance']:.0f}%</b>"]
    long = str(getattr(record.direction, "value", record.direction)) == "LONG"
    level = payload.read.get("resistance" if long else "support")
    if payload.barrier_r is not None and level is not None:
        lines.append(f"{'Cản' if long else 'Hỗ trợ'} gần nhất: {plain_number(_round_price(level))}, "
                     + ("ngay tại entry" if payload.barrier_r < 0.05 else f"cách entry {payload.barrier_r:.1f}R"))
    return lines


_REASON_FITS = {"RIGHT": "✅ Đúng với chart", "PARTLY": "➖ Đúng một phần", "WRONG": "⚠️ Không khớp với chart",
                "UNCLEAR": "➖ Không kiểm được trên chart"}


def reason_lines(result: dict) -> list[str]:
    """What the reviewer found of the reason the trader wrote (`result`: an
    entry review), judged apart from the trade."""
    if not result.get("reason"):
        return []
    check = result.get("reason_check")
    said = f"{_REASON_FITS[check['fit']]}: {_said(check['text'])}" if check else "AI chưa đánh giá được lý do này"
    return [f"Lý do của bạn: {html.escape(result['reason'])}", said]


def format_review_message(record, payload, now: list[str] | None = None, title: str | None = None,
                          more: list[str] = ()) -> str:
    """The Trade Reviewer's opinion, sent as a reply to the signal message.
    `now`: lines about the price, when it judged entering later than the signal
    (`record.entry` is then that price). `title`: the first line's own words for
    a trade that is no scanner signal; `more`: a block of lines before the last.
    Everything but the labels was written by an LLM: trimmed and escaped."""
    review = payload.review
    head, action = _VERDICT_HEAD[payload.verdict]
    direction = str(getattr(record.direction, "value", record.direction))
    comparison = _compared(review.get("comparison"))
    wait, wrong = _said(review.get("wait_for"), "chờ|đợi"), _said(review.get("wrong_if"), "nếu")
    blocks = [
        [title or f"🧐 <b>REVIEW #{record.id}</b> · {html.escape(record.symbol.split('/')[0])} {direction}{' · theo giá hiện tại' if now else ''}",
         f"<b>{head}</b>: {action}"],
        now or [],
        _own_read(payload.read, getattr(payload, "price", None) or record.entry) + ([f"So với lệnh: {comparison}"] if comparison else []),
        _odds(record, payload),
        _factor_lines(review["factors"]),
        ([f"Chờ: {wait}"] if wait and payload.verdict == "CAUTION" else []) + ([f"Dấu hiệu xấu: {wrong}"] if wrong else []),
        more,
        ["<i>Ý kiến tham khảo của AI, bạn quyết định.</i>"],
    ]
    return "\n\n".join("\n".join(block) for block in blocks if block)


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
