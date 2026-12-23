"""Telegram messages about real trades (service/real_trades.py). A message is
`{"text": html, "reply_markup": dict | None}`; buttons carry `s:<signal>:<action>`
or `r:<trade>:<action>`, read back by bot/handlers.py. Built here, not in the
bot, so the tracker and the bot say the same things."""

from __future__ import annotations

import html
from datetime import timedelta, timezone
from typing import Literal

from service.management import Plan
from service.real_trades import open_targets
from service.sizing import plain_number, r_multiple
from service.telegram import _code, _pct, _signed_r

_VIETNAM = timezone(timedelta(hours=7))


def _num(value: float) -> str:
    return _code(plain_number(value))


def _keyboard(*buttons: tuple[str, str]) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in buttons]]}


def signal_keyboard(signal_id: int) -> dict:
    return _keyboard(("Vào lệnh", f"s:{signal_id}:enter"), ("✏️ Sửa rồi vào", f"s:{signal_id}:edit"),
                     ("Bỏ qua", f"s:{signal_id}:skip"))


def _coin(trade) -> str:
    return html.escape(trade.symbol.split("/")[0])


def _head(icon: str, trade) -> str:
    return f"{icon} <b>{_coin(trade)} {trade.direction}</b> · "


def _tps(trade, base: float) -> str:
    """The targets still ahead, as " · TP ..."; empty for a runner without one."""
    tps = ", ".join(f"{_num(tp)} ({_pct(base, tp)})" for tp in open_targets(trade))
    return f" · TP {tps}" if tps else ""


def _size(trade) -> str:
    return f"Volume {_code(_qty(trade.qty))} {_coin(trade)} · rủi ro ${trade.risk_usd:g}"


def _qty(value: float) -> str:
    return f"{value:.0f}" if value >= 100 else format(float(f"{value:.3g}"), "g")


def _usd(trade, r: float) -> float:
    return round(r * abs(trade.fill_price - trade.initial_stop) * trade.qty, 2)


def _waiting(trade) -> str:
    text = (_head("⏳", trade) + "chờ khớp\n"
            f"Entry {_num(trade.entry)} · SL {_num(trade.stop_loss)} ({_pct(trade.entry, trade.stop_loss)})"
            f"{_tps(trade, trade.entry)}\n{_size(trade)}")
    if trade.expires_at is not None:
        text += f"\nTự huỷ lúc {trade.expires_at.astimezone(_VIETNAM):%H:%M} nếu chưa khớp"
    return text


def _filled(trade) -> str:
    text = _head("✅", trade) + f"đã khớp {_num(trade.fill_price)}"
    if trade.fill_source == "candle" and not trade.edits:
        return text + '\nTính theo giá chạm. Nếu lệnh trên sàn chưa khớp, bấm "Chưa khớp".'
    # Typed by the trader, or filled at a price they have not seen: read it all back.
    text += (f"\nSL {_num(trade.stop_loss)} ({_pct(trade.fill_price, trade.stop_loss)})"
             f"{_tps(trade, trade.fill_price)}\n{_size(trade)}")
    if trade.fill_source == "market" and not trade.edits:
        text += "\nGiá đang bằng hoặc tốt hơn entry nên tính là khớp ngay."
    return text


def _cancelled(trade) -> str:
    entry = _num(trade.entry)
    why = ""
    if trade.cancel_reason == "TIMEOUT":
        hours = (trade.expires_at - trade.created_at).total_seconds() / 3600
        why = f": sau {hours:g} giờ giá chưa về {entry}"
    elif trade.cancel_reason == "TP_BEFORE_FILL":
        first = "TP1" if len(trade.take_profits) > 1 else "TP"
        why = f": giá đã chạm {first} {_num(trade.take_profits[0])} trước khi về {entry}"
    return _head("⌛", trade) + f"đã huỷ theo dõi{why}\nNhớ huỷ lệnh chờ trên Binance."


def _closed(trade) -> str:
    known = trade.net_r is not None
    usd = _usd(trade, trade.net_r if known else trade.gross_r)
    icon, result = (("🟢", f"lãi ${usd:,.2f}") if usd > 0 else ("🔴", f"lỗ ${-usd:,.2f}") if usd < 0
                    else ("⚪", "hoà vốn"))
    costs = (f"phí và funding {_signed_r(trade.net_r - trade.gross_r)} · còn lại {_signed_r(trade.net_r)}"
             if known else "phí đang tính")
    return (_head(icon, trade) + f"{result} {'sau' if known else 'trước'} phí\n"
            f"Trước phí {_signed_r(trade.gross_r)} · {costs}")


def trade_message(trade, warnings: list[str] = ()) -> dict:
    """Where the trade stands now, with what can be done about it."""
    def button(label: str, action: str) -> tuple[str, str]:
        return label, f"r:{trade.id}:{action}"

    if trade.status == "PENDING":
        text = _waiting(trade)
        keys = _keyboard(button("Đã khớp", "fill"), button("✏️ Sửa", "edit"), button("Huỷ", "cancel"))
    elif trade.status == "OPEN":
        text = _filled(trade)
        keys = _keyboard(button("Chưa khớp", "unfill"), button("✏️ Sửa SL/TP", "edit"), button("Đóng lệnh", "close"))
    elif trade.status == "CANCELLED":
        text, keys = _cancelled(trade), _keyboard(button("Thực ra đã khớp", "fill"))
    elif trade.status == "CLOSED":
        text, keys = _closed(trade), _keyboard(button("✏️ Sửa kết quả", "fix"))
    else:  # SKIPPED
        text = _head("⏭", trade) + "đã bỏ qua\nĐổi ý thì bấm Vào lệnh, khi tín hiệu còn mở."
        keys = _keyboard(("Vào lệnh", f"s:{trade.signal_id}:enter"))
    return {"text": text + "".join(f"\n⚠️ {html.escape(w)}" for w in warnings), "reply_markup": keys}


def edit_prompt(target, risk_usd: float) -> dict:
    """Asks for new numbers, giving the current ones ready to copy. `target`:
    a real trade, or a signal not entered yet (`risk_usd` is for that one)."""
    is_trade = hasattr(target, "signal_id")
    status = target.status if is_trade else None
    tps = open_targets(target) if is_trade else target.take_profits
    levels = f"sl {plain_number(target.stop_loss)}" + (f" tp {','.join(map(plain_number, tps))}" if tps else "")
    note = "Chỉ cần ghi số muốn đổi. Số thập phân dùng dấu chấm."
    if status == "OPEN":
        sample = levels
        note += f"\nSửa giá khớp thì ghi: {_code('khớp ' + plain_number(target.fill_price))}"
    elif status == "CLOSED":
        sample, note = f"đóng {plain_number(target.exit_price)}", "Ghi giá thoát thật của phần đóng cuối cùng."
    elif status == "CANCELLED":
        sample, note = f"khớp {plain_number(target.entry)}", "Ghi giá khớp thật trên sàn."
    else:
        risk = target.risk_usd if is_trade and target.risk_usd else risk_usd
        sample = f"entry {plain_number(target.entry)} {levels} risk {risk:g}"
    return {"text": _head("✏️", target) + f"trả lời tin này, ví dụ:\n{_code(sample)}\n{note}",
            "reply_markup": {"force_reply": True, "input_field_placeholder": sample[:64]}}


def progress_message(trade, stop: float | None, new_exits: list[dict]) -> dict:
    """Partial exits touched and/or the stop's new place, on an open trade."""
    move = None
    if stop is not None:
        if abs(stop - trade.fill_price) <= 1e-9 * trade.fill_price:
            move = f"dời SL về entry {_num(trade.fill_price)}"
        else:
            r = r_multiple(trade.direction, trade.fill_price, trade.initial_stop, stop)
            move = f"dời SL {'lên' if trade.direction == 'LONG' else 'xuống'} {_num(stop)} ({_signed_r(r)})"
    if not new_exits:
        return {"text": _head("🛡", trade) + move, "reply_markup": None}
    where = ", ".join(f"{e['label']} {_num(e['price'])}" for e in new_exits)
    done = f"Chốt {sum(e['fraction'] for e in new_exits):.0%}" + (f" · {move}" if move else "")
    return {"text": _head("🎯", trade) + f"chạm {where}\n{done}", "reply_markup": None}


def reminder_message(trade, kind: Literal["invalidation", "expiry"]) -> dict:
    if kind == "invalidation":
        level = Plan.from_json(trade.management).invalidation_level if trade.management else None
        text = (_head("⚠️", trade) + "nên thoát sớm\n"
                f"Nến 15' đã đóng lại vượt vùng quét{f' {_num(level)}' if level is not None else ''}, "
                "lý do vào lệnh không còn.")
    else:
        text = _head("⏰", trade) + "đã hết thời gian giữ của chiến lược\nGiá chưa chạm SL hay TP cuối."
    return {"text": text + "\nBot vẫn theo dõi tới khi lệnh đóng.",
            "reply_markup": _keyboard(("Đóng lệnh", f"r:{trade.id}:close"), ("Giữ tiếp", f"r:{trade.id}:keep"))}


def late(message: dict, happened_at) -> dict:
    """A message that could not be sent when it was news."""
    return {**message, "text": f"{message['text']}\nTin gửi trễ, sự việc lúc {happened_at.astimezone(_VIETNAM):%H:%M}."}
