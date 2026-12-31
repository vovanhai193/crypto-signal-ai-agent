"""Telegram messages about real trades (service/real_trades.py). A message is
`{"text": html, "reply_markup": dict | None}`; buttons carry `s:<signal>:<action>`
or `r:<trade>:<action>`, read back by bot/handlers.py. Built here, not in the
bot, so the tracker and the bot say the same things."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Literal

from service.format import code_tag, coin_name, held_text, move_text, num_text, pct_text, price_text, signed_r, signed_usd, trade_name
from service.management import Plan, status_of
from service.real_models import MANUAL
from service.real_trades import final_target, open_targets, plan_of
from service.sizing import plain_number, qty_text, r_multiple
from service.telegram import factor_lines, main_factors, odds_text, own_read, said_text
from shared.clock import VIETNAM



def keyboard(*buttons: tuple[str, str], open_symbol: str | None = None) -> dict:
    rows = [[{"text": label, "callback_data": data} for label, data in buttons]] if buttons else []
    if open_symbol:
        rows.append([binance_button(open_symbol)])
    return {"inline_keyboard": rows}


def binance_button(symbol: str) -> dict:
    """Opens the coin's futures page, nothing filled in. The web address on
    purpose: app.binance.com opens the app on whatever screen it was left on
    (tried on the trader's phone, 2026-12-26)."""
    base, quote = symbol.split(":")[0].split("/")
    return {"text": f"🔗 Mở {base} trên Binance", "url": f"https://www.binance.com/en/futures/{base}{quote}"}


def signal_keyboard(signal_id: int, symbol: str, can_enter: bool = True) -> dict:
    """`can_enter`: whether anyone can press the buttons of a real trade."""
    own = (("Vào lệnh", f"s:{signal_id}:enter"), ("✏️ Sửa rồi vào", f"s:{signal_id}:edit"),
           ("Bỏ qua", f"s:{signal_id}:skip")) if can_enter else ()
    return keyboard(*own, open_symbol=symbol)


def button_names(items, side: bool = True) -> list[str]:
    """The coin (and `side`) of each trade or signal, for a row of buttons.
    Two that would read the same get their entry too (and their number when even
    that is the same), or a tap could close the wrong one."""
    def name(item, full: bool) -> str:
        return item.symbol.split("/")[0] + (f" {item.direction}" if full else "")

    plain = [name(i, side) for i in items]
    out = []
    for item, label in zip(items, plain):
        if plain.count(label) > 1:
            filled = getattr(item, "fill_price", None)
            label = f"{name(item, True)} · {'chờ' if filled is None else 'vào'} {plain_number(filled or item.entry)}"
        out.append(label)
    return [f"{label} · #{item.id}" if out.count(label) > 1 else label for item, label in zip(items, out)]


def _head(title: str, trade, detail: str = "") -> str:
    """Every message about a real trade opens with this label, so that it is
    never taken for a scanner signal (service/telegram.py::_scanner_head)."""
    return (f"💼 <b>LỆNH REAL</b> · {title}\n{trade_name(trade)}"
            f"{f' · {detail}' if detail else ''}")


def _r_text(trade, level: float) -> str:
    """The level's R on a filled trade: 1R is fixed at the fill, whatever the stop does later."""
    return f"({signed_r(r_multiple(trade.direction, trade.fill_price, trade.initial_stop, level))})"


def _levels(trade) -> str:
    """The stop and the targets still ahead, one per line, in % and R."""
    filled = trade.fill_price is not None
    base, stop = (trade.fill_price, trade.initial_stop) if filled else (trade.entry, trade.stop_loss)
    ahead, many = open_targets(trade), len(trade.take_profits) > 1
    lines = [("SL", trade.stop_loss)] + [(f"TP{i}" if many else _tp_name(trade), tp)
                                         for i, tp in enumerate(trade.take_profits, 1) if tp in ahead]
    return "\n".join(f"{label} {num_text(level)} {move_text(trade.direction, base, stop, level)}" for label, level in lines)


def _tp_name(trade) -> str:
    """A single target: "TP", or "Mốc" when the plan does not close there."""
    return "Mốc" if _no_target(trade) else "TP"


def _no_target(trade) -> bool:
    return final_target(trade) is None and not trade.exits and bool((trade.management or {}).get("trail_distance"))


def _size(trade) -> str:
    return f"Volume {code_tag(qty_text(trade.qty))} {coin_name(trade)} · rủi ro ${trade.risk_usd:g}"


def _usd(trade, r: float) -> float:
    return round(r * abs(trade.fill_price - trade.initial_stop) * trade.qty, 2)


def _waiting(trade, now) -> str:
    text = f"{_head('⏳ CHỜ KHỚP', trade)}\nEntry {num_text(trade.entry)}\n{_levels(trade)}\n{_size(trade)}"
    text += _ends_early(trade) if _no_target(trade) else ""
    return text + _deadline(trade, now)


def _deadline(trade, now) -> str:
    """The time left first: a clock time of tomorrow reads as one already past."""
    if trade.expires_at is None:
        return ""
    minutes = round((trade.expires_at - now).total_seconds() / 60)
    if minutes <= 0:
        return "\nĐã hết hạn chờ, bot sắp huỷ theo dõi lệnh này"
    end, today = trade.expires_at.astimezone(VIETNAM), now.astimezone(VIETNAM).date()
    day = {0: "hôm nay", 1: f"ngày mai {end:%d/%m}"}.get((end.date() - today).days, f"ngày {end:%d/%m}")
    return f"\nTự huỷ sau {minutes // 60}h{minutes % 60:02d}' nữa nếu chưa khớp ({end:%H:%M} {day})"


def _typed(trade) -> bool:
    return getattr(trade, "method", None) == MANUAL


def _reason(trade) -> str:
    reason = getattr(trade, "reason", None)
    return f"\nLý do: {html.escape(reason)}" if reason else ""


def _draft(trade, price: float | None) -> str:
    if trade.market_entry:
        entry = f"Entry: giá lúc bấm nút (đang {num_text(price if price is not None else trade.entry)})"
    else:
        entry = f"Entry {num_text(trade.entry)}" + (
            f" · giá hiện tại {num_text(price)}" if price is not None else "")
        if price is not None and (price < trade.entry if trade.direction == "LONG" else price > trade.entry):
            entry += ("\n⚠️ Giá đang tốt hơn entry: bấm Vào lệnh là khớp ngay ở giá hiện tại. "
                      f"Bot chưa chờ được kiểu giá phá qua {num_text(trade.entry)} mới vào.")
    return f"{_head('✍️ ĐANG CÂN NHẮC', trade)}\n{entry}\n{_levels(trade)}\n{_size(trade)}{_reason(trade)}{_ends_at_first(trade)}"


def _ends_at_first(trade) -> str:
    """Two TPs, the first too near to bank 1R with a part of it."""
    risk = abs(trade.entry - trade.stop_loss)
    first = abs(trade.take_profits[0] - trade.entry) / risk
    return "\nTP1 chưa tới 1R nên chạm TP1 là đóng hết, không chờ TP2" if len(trade.take_profits) > 1 and first <= 1 + 1e-9 else ""


def draft_keyboard(trade, enter: str = "Vào lệnh", again: bool = True) -> dict:
    """`again`: offer another review."""
    keys = keyboard((enter, f"r:{trade.id}:enter"), ("✏️ Sửa", f"r:{trade.id}:edit"), ("Bỏ qua", f"r:{trade.id}:skip"),
                     open_symbol=trade.symbol)
    if again:
        keys["inline_keyboard"][-1].insert(0, {"text": "🧐 Review lại", "callback_data": f"r:{trade.id}:review"})
    return keys


def _filled(trade, edited: bool = False) -> str:
    title = "✏️ ĐÃ SỬA" if edited else "▶️ ĐÃ KHỚP"
    text = f"{_head(title, trade, f'giá khớp {num_text(trade.fill_price)}')}\n{_taken(trade)}{_levels(trade)}\n{_size(trade)}"
    text += _ends_early(trade)
    if trade.fill_source == "candle" and not trade.edits:
        text += '\nTính theo giá chạm. Nếu lệnh trên sàn chưa khớp, bấm "Chưa khớp".'
    if trade.fill_source == "market" and not trade.edits:
        text += "\nGiá đang bằng hoặc tốt hơn entry nên tính là khớp ngay."
    return text


def _taken(trade) -> str:
    """The parts already banked, on their own line."""
    if not trade.exits:
        return ""
    return f"Đã chốt {sum(e['fraction'] for e in trade.exits):.0%} ở {', '.join(e['label'] for e in trade.exits)}\n"


def _ends_early(trade) -> str:
    ahead, final = open_targets(trade), final_target(trade)
    if _no_target(trade):
        plan, filled = plan_of(trade), trade.fill_price is not None
        base, stop = (trade.fill_price, trade.initial_stop) if filled else (trade.entry, trade.stop_loss)
        lock = ""
        if plan.lock_trigger is not None:
            at, to = (r_multiple(trade.direction, base, stop, p) for p in (plan.lock_trigger, plan.lock_stop))
            lock = f". Đạt +{at:.2g}R thì SL lên {f'+{to:.2g}R' if to > 0.005 else 'entry'}, rồi bám theo giá"
        return f"\nKhông đặt TP, mốc chỉ để tham khảo{lock or ': SL dời theo giá'}"
    if final not in ahead[:-1]:
        return ""
    i = trade.take_profits.index(final) + 1  # tp1_bank_r: too near to bank 1R with a part of it
    return f"\nChạm TP{i}: đóng hết, không chờ TP{i + 1}"


def _cancelled(trade) -> str:
    entry = num_text(trade.entry)
    why = ""
    if trade.cancel_reason == "TIMEOUT":
        since = getattr(trade, "entered_at", None) or trade.created_at
        hours = (trade.expires_at - since).total_seconds() / 3600
        why = f"sau {hours:g} giờ giá chưa về {entry}"
    elif trade.cancel_reason == "TP_BEFORE_FILL":
        first = "TP1" if len(trade.take_profits) > 1 else "mốc" if _no_target(trade) else "TP"
        why = f"giá đã chạm {first} {num_text(trade.take_profits[0])} trước khi về {entry}"
    return _head("🚫 ĐÃ HUỶ THEO DÕI", trade, why) + "\nNhớ huỷ lệnh chờ trên Binance."


def _closed(trade, min_win_r: float) -> str:
    known = trade.net_r is not None
    r = trade.net_r if known else trade.gross_r
    usd = _usd(trade, r)
    if usd > 0:
        small = status_of(r, min_win_r=min_win_r) == "CLOSED_BE"
        result = f"🤝 <b>HOÀ, lãi ${usd:,.2f}</b>" if small else f"🏆 <b>THẮNG +${usd:,.2f}</b>"
    else:
        result = f"❌ <b>THUA −${-usd:,.2f}</b>" if usd < 0 else "🤝 <b>HOÀ VỐN</b>"
    cost = trade.gross_r - trade.net_r if known else 0.0
    costs = ("chưa trừ phí (đang tính)" if not known else f"đã trừ phí và funding {cost:.2f}R" if cost >= 0
             else f"phí và funding {signed_r(-cost)}")  # funding received paid for more than the fees
    if trade.filled_at and trade.closed_at:
        held = held_text(trade.filled_at, trade.closed_at)
        costs = f"{held[0].upper()}{held[1:]} · {costs}"
    else:
        costs = costs[0].upper() + costs[1:]
    legs = [f"🎯 {e['fraction']:.0%} ở {e['label']} {num_text(e['price'])} {_r_text(trade, e['price'])}" for e in trade.exits]
    rest = 1.0 - sum(e["fraction"] for e in trade.exits)
    icon, where = _last_exit(trade)
    if rest > 1e-9:
        part = f"{rest:.0%} {where}" if trade.exits else f"Đ{where[1:]}" if where.startswith("đ") else f"Đóng {where}"
        legs.append(f"{icon} {part} {num_text(trade.exit_price)} {_r_text(trade, trade.exit_price)}")
    return "\n".join([_head(f"{result} ({signed_r(r)})", trade, _why_closed(trade)), "", f"Vào {num_text(trade.fill_price)}",
                      *legs, "", costs])


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-7 * abs(b)


def _last_target(trade) -> str:
    tps = trade.take_profits
    hit = next((i for i, tp in enumerate(tps, 1) if _same(trade.exit_price, tp)), None)
    return "TP" if len(tps) == 1 else f"TP{hit}" if hit else "TP cuối"


def _last_exit(trade) -> tuple[str, str]:
    """Icon and words for where what was still open went out."""
    if trade.close_reason == "STOP":
        return "🛑", "ở SL" if _same(trade.exit_price, trade.initial_stop) else "ở SL đã dời"
    return ("🎯", f"ở {_last_target(trade)}") if trade.close_reason == "TP" else ("✋", "đóng tay ở")


def _why_closed(trade) -> str:
    if trade.close_reason == "STOP":
        return "chạm SL" if _same(trade.exit_price, trade.initial_stop) else "chạm SL đã dời"
    if trade.close_reason == "TP":
        return f"chạm {_last_target(trade)}"
    # Closed by hand, or its price corrected later.
    sign = 1 if trade.direction == "LONG" else -1
    ahead = open_targets(trade)
    if sign * (trade.exit_price - trade.fill_price) > 0:
        if ahead and not _no_target(trade) and sign * (ahead[0] - trade.exit_price) > 0:
            name = f"TP{trade.take_profits.index(ahead[0]) + 1}" if len(trade.take_profits) > 1 else "TP"
            return f"bạn chốt sớm, trước {name}"
    elif not trade.exits and trade.exit_price != trade.fill_price and sign * (trade.exit_price - trade.stop_loss) > 0:
        return "bạn cắt lỗ sớm, trước SL"
    return "bạn đóng phần còn lại" if trade.exits else "bạn đóng tay"


def trade_message(trade, warnings: list[str] = (), min_win_r: float = 0.0, price: float | None = None,
                  review: str | None = None, reading: bool = False, now: datetime | None = None,
                  edited: bool = False) -> dict:
    """Where the trade stands now, with what can be done about it. `min_win_r`:
    config signals.min_win_r, a smaller profit reads as a breakeven. For a
    draft: `price` now, a line about its `review`, `reading`: one is on its way.
    `edited`: the answer to a change of an open trade's numbers."""
    def button(label: str, action: str) -> tuple[str, str]:
        return label, f"r:{trade.id}:{action}"

    if trade.status == "DRAFT":
        text = _draft(trade, price)
        keys = draft_keyboard(trade, "Vào luôn" if reading else "Vào lệnh", again=not reading)
    elif trade.status == "PENDING":
        text = _waiting(trade, now or datetime.now(timezone.utc))
        keys = keyboard(button("Đã khớp", "fill"), button("✏️ Sửa", "edit"), button("Huỷ", "cancel"), open_symbol=trade.symbol)
    elif trade.status == "OPEN":
        text = _filled(trade, edited)
        keys = keyboard(button("Chưa khớp", "unfill"), button("✏️ Sửa SL/TP", "edit"), button("Đóng lệnh", "close"),
                         open_symbol=trade.symbol)
    elif trade.status == "CANCELLED":
        text, keys = _cancelled(trade), keyboard(button("Thực ra đã khớp", "fill"))
    elif trade.status == "CLOSED":
        text, keys = _closed(trade, min_win_r), keyboard(button("✏️ Sửa kết quả", "fix"))
    else:  # SKIPPED
        typed = _typed(trade)
        text = _head("⏭ ĐÃ BỎ QUA", trade) + (
            f"\nĐổi ý thì bấm Vào lệnh, trước {trade.expires_at.astimezone(VIETNAM):%H:%M}." if typed
            else "\nĐổi ý thì bấm Vào lệnh, khi tín hiệu còn mở.")
        keys = keyboard(("Vào lệnh", f"r:{trade.id}:enter" if typed else f"s:{trade.signal_id}:enter"))
    text += "".join(f"\n⚠️ {html.escape(w)}" for w in warnings)
    return {"text": text + (f"\n🧐 {html.escape(review)}" if review else ""), "reply_markup": keys}


_LISTED = 15  # a message holds 4,096 characters


def list_message(trades, prices: dict[str, float | None], now) -> dict:
    """Every trade being followed, for the /lenh command: the best result
    first, then the ones waiting for their fill. `prices`: the price now of each
    symbol, None where it could not be read. Each button shows that trade."""
    running, unpriced = [], []
    for t in (t for t in trades if t.status == "OPEN"):
        price = prices.get(t.symbol)
        (running if price is not None else unpriced).append((t, price))
    running.sort(key=lambda x: -r_now(*x))
    waiting = [t for t in trades if t.status == "PENDING"]
    opened = running + unpriced
    if not opened and not waiting:
        return {"text": "💼 <b>LỆNH REAL</b>\nKhông có lệnh real nào đang mở.", "reply_markup": None}
    count = [f"{len(opened)} đang mở"] if opened else []
    count += [f"{len(waiting)} chờ khớp"] if waiting else []
    head = f"💼 <b>LỆNH REAL</b> · {', '.join(count)}"
    if running:
        total = sum(_usd(t, r_now(t, price)) for t, price in running)
        head += (f"\nTạm tính: <b>{signed_usd(total, 1)}</b> (chưa trừ phí"
                 + (f", thiếu {len(unpriced)} lệnh chưa có giá)" if unpriced else ")"))
    if opened:
        worst = sum(_usd(t, r_now(t, t.stop_loss)) for t, _ in opened)
        sides = {t.direction for t, _ in opened}
        head += (f"\nNếu {'mọi lệnh cùng' if len(opened) > 1 else 'lệnh này'} chạm SL: {signed_usd(worst, 1)}"
                 + (f" · cả {len(opened)} đều {sides.pop()}" if len(opened) > 1 and len(sides) == 1 else ""))
    blocks = [(t, _running(t, price, now)) for t, price in opened] + [
        (t, _waiting_short(t, prices.get(t.symbol), now)) for t in waiting]
    shown = blocks[:_LISTED]
    text = "\n\n".join([head, *(block for _, block in shown)])
    if len(blocks) > _LISTED:
        text += f"\n\nCòn {len(blocks) - _LISTED} lệnh nữa, xem ở tab Real trên Google Sheet."
    names = button_names([t for t, _ in shown], side=False)
    keys = [{"text": name, "callback_data": f"r:{t.id}:show"} for name, (t, _) in zip(names, shown)]
    return {"text": text, "reply_markup": {"inline_keyboard": rows_of(keys, 4)}}


def rows_of(keys: list[dict], width: int) -> list[list[dict]]:
    """Fewer in a row when a name is long: Telegram cuts what does not fit."""
    width = min(width, 2) if any(len(k["text"]) > 14 for k in keys) else width
    return [keys[i:i + width] for i in range(0, len(keys), width)]


def r_now(trade, price: float) -> float:
    """What the trade would make if the rest closed at `price`, parts already banked included."""
    def r(level: float) -> float:
        return r_multiple(trade.direction, trade.fill_price, trade.initial_stop, level)

    rest = 1.0 - sum(e["fraction"] for e in trade.exits)
    return sum(e["fraction"] * r(e["price"]) for e in trade.exits) + rest * r(price)


def detail_message(trade, price: float | None, now) -> dict:
    """One trade being followed as it stands now, for a coin's button under
    /lenh, with the buttons its own message has. `price`: None = not read."""
    keys = trade_message(trade)["reply_markup"]
    if trade.status == "PENDING":
        text = f"💼 <b>LỆNH REAL</b>\n{_waiting_short(trade, price, now)}\n\n{_levels(trade)}\n{_size(trade)}{_reason(trade)}"
        return {"text": text, "reply_markup": keys}

    def level(label: str, at: float, side: int) -> str:
        line = f"{label} {num_text(at)} {_r_text(trade, at)}"
        if price is None:
            return line
        left = (at - price) * side  # `side`: +1 = it lies above the price, until the price gets there
        return line + (f" · còn cách {abs(at - price) / price:.1%}" if left > 0 else " · giá đã tới")

    up, many = 1 if trade.direction == "LONG" else -1, len(trade.take_profits) > 1
    ahead, taken = open_targets(trade), ""
    if trade.exits:
        done = sum(e["fraction"] for e in trade.exits)
        taken = f"Đã chốt {done:.0%} ở {', '.join(e['label'] for e in trade.exits)}, còn chạy {1 - done:.0%}\n"
    lines = [level("SL", trade.stop_loss, -up)]
    lines += [level(f"TP{i}" if many else _tp_name(trade), tp, up) for i, tp in enumerate(trade.take_profits, 1) if tp in ahead]
    text = (f"💼 <b>LỆNH REAL</b> · 📊 ĐANG MỞ\n{_result_now(trade, price)}\n"
            f"Vào {num_text(trade.fill_price)} · {held_text(trade.filled_at, now)}\n\n"
            f"{taken}{chr(10).join(lines)}{_ends_early(trade)}\n{_size(trade)}{_reason(trade)}")
    # Beside the Binance link, which is always the last row.
    keys["inline_keyboard"][-1].insert(0, {"text": "🧐 Review", "callback_data": f"r:{trade.id}:review"})
    return {"text": text, "reply_markup": keys}


def _example(trade) -> str:
    return plain_number(trade.take_profits[-1])


def edit_choice(trades) -> dict:
    """/sua without a coin, or with one that has several trades."""
    if not trades:
        return {"text": "✏️ <b>SỬA LỆNH</b>\nKhông có lệnh real nào đang mở hoặc chờ khớp.", "reply_markup": None}
    keys = [{"text": name, "callback_data": f"r:{t.id}:edit"} for name, t in zip(button_names(trades), trades)]
    return {"text": f"✏️ <b>SỬA LỆNH</b>\nGhi kèm tên coin và số muốn đổi, ví dụ:\n{code_tag(f'/sua {coin_name(trades[0]).lower()} tp {_example(trades[0])}')}\n"
                    "Hoặc chọn lệnh muốn sửa:",
            "reply_markup": {"inline_keyboard": rows_of(keys, 3)}}


def close_choice(trades, prices: dict[str, float | None]) -> dict:
    """/dong without a coin, or with one that has several open trades. Every
    button names what it closes: one tap does it."""
    head = "✋ <b>ĐÓNG LỆNH REAL</b>\n"
    if not trades:
        return {"text": head + "Không có lệnh real nào đang mở.", "reply_markup": None}
    lines = [f"{_result_now(t, prices.get(t.symbol))}\nVào {num_text(t.fill_price)}" for t in trades]
    keys = [[{"text": f"Đóng {name}", "callback_data": f"r:{t.id}:close"}] for name, t in zip(button_names(trades), trades)]
    return {"text": f"{head}Bấm để ghi nhận đã đóng ở giá hiện tại. Bạn tự đóng lệnh trên Binance.\n\n" + "\n\n".join(lines),
            "reply_markup": {"inline_keyboard": keys}}


def review_choice(trades, signals=()) -> dict:
    """/review: which open trade, or signal not entered yet, to look at."""
    if not trades and not signals:
        return {"text": "🧐 <b>REVIEW</b>\nKhông có lệnh real hay tín hiệu nào đang mở để xem lại.", "reply_markup": None}
    keys = [{"text": f"💼 {name}", "callback_data": f"r:{t.id}:review"} for name, t in zip(button_names(trades), trades)]
    keys += [{"text": f"📡 {name}", "callback_data": f"s:{s.id}:review"} for name, s in zip(button_names(signals), signals)]
    return {"text": "🧐 <b>REVIEW</b>\nChọn lệnh muốn AI đọc lại chart:\n💼 lệnh real · 📡 tín hiệu chưa vào",
            "reply_markup": {"inline_keyboard": rows_of(keys, 3)}}


_EXIT_OPENING = r"(?:nên )?(?:thoát|đóng)(?: lệnh)?(?: long| short)? (?:nếu|khi)|nếu|khi"  # our label says it already
_HOLD_HEAD = {"HOLD": "✅ GIỮ", "CAREFUL": "⚠️ CẨN THẬN, vẫn giữ được", "EXIT": "🚪 NÊN THOÁT"}


def held_review_message(trade, result: dict, price: float | None, full: bool = False) -> dict:
    """The reviewer's opinion on a trade being held. `price`: now, not the
    candle close the reviewer read. `full`: all of it, for the button of the
    short one. Everything but the labels and numbers was written by an LLM:
    trimmed and escaped by said_text."""
    read, hold = result["read"], result["hold"]
    aim = f"chạm {result['target_name']}"
    if result["target_name"] == "mốc":  # nothing closes there: how far it is, in R
        aim = f"tới +{r_multiple(trade.direction, trade.fill_price, trade.initial_stop, result['target']):.2g}R"
    head = f"🧐 <b>REVIEW</b> · 💼 {trade_name(trade)}"
    verdict = f"<b>{_HOLD_HEAD[hold['verdict']]}</b> · {odds_text(aim, hold['target_chance'], hold['sl_chance'])}"
    leave = f"🚪 <b>Nên thoát nếu:</b> {said_text(hold['exit_if'], _EXIT_OPENING)}"
    if full:
        blocks = [f"{head}\n{verdict}\nGiá lúc đọc chart {price_text(result['price'])}", "\n".join(factor_lines(hold["factors"])), leave,
                  "\n".join(own_read(read, result["price"])),
                  "<i>Ý kiến tham khảo của AI, chưa đo được đúng bao nhiêu. Bạn quyết định.</i>"]
        return {"text": "\n\n".join(b for b in blocks if b), "reply_markup": None}
    blocks = [f"{head}\n{verdict}\n{_profit_now(trade, price)}", "\n".join(main_factors(hold["factors"], hold["verdict"] == "HOLD")),
              leave if hold["verdict"] != "EXIT" else ""]
    keys = keyboard(("✏️ Sửa SL/TP", f"r:{trade.id}:edit"), ("Đóng lệnh", f"r:{trade.id}:close"), open_symbol=trade.symbol)
    return {"text": "\n\n".join(b for b in blocks if b), "reply_markup": with_full_button(keys, "h", result)}


def with_full_button(keys: dict, kind: str, result: dict) -> dict:
    """`kind`: h = a held trade, k = a signal looked at again, v = a typed trade (bot/handlers.py)."""
    if result.get("review_id") is None:
        return keys
    return {"inline_keyboard": [[{"text": "Xem đầy đủ", "callback_data": f"{kind}:{result['review_id']}:full"}], *keys["inline_keyboard"]]}


def _profit_now(trade, price: float | None) -> str:
    if price is None:
        return "Giá hiện tại: chưa lấy được"
    r = r_now(trade, price)
    usd = _usd(trade, r)
    icon = "💰 " if usd > 0 else "🩸 " if usd < 0 else ""
    return f"{icon}<b>{signed_r(r)}</b> ({signed_usd(usd, 1)}) · giá {price_text(price)}"


def _result_now(trade, price: float | None) -> str:
    name = trade_name(trade)
    if price is None:
        return f"{name}\nGiá hiện tại: chưa lấy được"
    r = r_now(trade, price)
    usd = _usd(trade, r)
    icon = "💰 " if usd > 0 else "🩸 " if usd < 0 else ""
    return (f"{name} · {icon}<b>{signed_r(r)}</b> ({signed_usd(usd, 1)})\n"
            f"Giá hiện tại <b>{num_text(price)}</b> ({pct_text(trade.fill_price, price)})")


def _running(trade, price: float | None, now) -> str:
    taken = ""
    if trade.exits:
        taken = f" · đã chốt {sum(e['fraction'] for e in trade.exits):.0%} ở {', '.join(e['label'] for e in trade.exits)}"
    levels = f"SL {num_text(trade.stop_loss)} {_r_text(trade, trade.stop_loss)}"
    ahead = open_targets(trade)
    if ahead:
        label = f"TP{trade.take_profits.index(ahead[0]) + 1}" if len(trade.take_profits) > 1 else _tp_name(trade)
        levels += f" · {label} {num_text(ahead[0])} {_r_text(trade, ahead[0])}"
    held = held_text(trade.filled_at, now)
    return f"{_result_now(trade, price)}\nVào {num_text(trade.fill_price)}{taken}\n{levels}\n{held[0].upper()}{held[1:]}"


def _waiting_short(trade, price: float | None, now) -> str:
    text = f"{trade_name(trade)} · ⏳ chờ khớp\n"
    text += "Giá hiện tại: chưa lấy được" if price is None else f"Giá hiện tại <b>{num_text(price)}</b>"
    text += f"\nEntry chờ {num_text(trade.entry)}" + (f" ({pct_text(price, trade.entry)} so với giá hiện tại)" if price else "")
    return text + _deadline(trade, now)


def edit_prompt(target, risk_usd: float) -> dict:
    """Asks for new numbers, giving the current ones ready to copy. `target`:
    a real trade, or a signal not entered yet (`risk_usd` is for that one).
    force_reply opens the reply box; the bot deletes a prompt left unanswered
    (bot/api.py::drop_unanswered), or its hint would stay there."""
    is_trade = hasattr(target, "signal_id")
    status = target.status if is_trade else None
    tps = open_targets(target) if is_trade else target.take_profits
    levels = f"sl {plain_number(target.stop_loss)}" + (f" tp {','.join(map(plain_number, tps))}" if tps else "")
    note = "Chỉ cần ghi số muốn đổi. Số thập phân dùng dấu chấm."
    if status == "OPEN":
        sample = levels
        note += f"\nSửa giá khớp thì ghi: {code_tag('khớp ' + plain_number(target.fill_price))}"
    elif status == "CLOSED":
        sample, note = f"đóng {plain_number(target.exit_price)}", "Ghi giá thoát thật của phần đóng cuối cùng."
    elif status == "CANCELLED":
        sample, note = f"khớp {plain_number(target.entry)}", "Ghi giá khớp thật trên sàn."
    else:
        risk = target.risk_usd if is_trade and target.risk_usd else risk_usd
        sample = f"{levels} risk {risk:g}"
        if _typed(target):  # the size of those is not typed
            sample = levels
        if status != "DRAFT" or not target.market_entry:
            sample = f"entry {plain_number(target.entry)} {sample}"
        if status == "DRAFT":
            note += f"\nGhi lý do vào lệnh: {code_tag('reason "..."')}"
    return {"text": _head("✏️ SỬA LỆNH", target) + f"\nGõ số mới rồi gửi, chạm dòng dưới để chép:\n{code_tag(sample)}\n{note}",
            "reply_markup": {"force_reply": True, "input_field_placeholder": sample[:64]}}


def progress_message(trade, stop: float | None, new_exits: list[dict]) -> dict:
    """Partial exits touched and/or the stop's new place, on an open trade."""
    move = None
    if stop is not None:
        if abs(stop - trade.fill_price) <= 1e-9 * trade.fill_price:
            move = f"dời SL về entry {num_text(trade.fill_price)}"
        else:
            move = f"dời SL {'lên' if trade.direction == 'LONG' else 'xuống'} {num_text(stop)} {_r_text(trade, stop)}"
    if not new_exits:
        return {"text": _head("🛡 DỜI SL", trade, move), "reply_markup": None}
    labels = ", ".join(e["label"] for e in new_exits)
    prices = ", ".join(f"{num_text(e['price'])} {_r_text(trade, e['price'])}" for e in new_exits)
    done = f"Chốt {sum(e['fraction'] for e in new_exits):.0%}" + (f" · {move}" if move else "")
    return {"text": f"{_head(f'🎯 CHẠM {labels}', trade, f'giá {prices}')}\n{done}", "reply_markup": None}


def reminder_message(trade, kind: Literal["invalidation"]) -> dict:
    level = Plan.from_json(trade.management).invalidation_level if trade.management else None
    text = (_head("⚠️ NÊN THOÁT SỚM", trade) +
            f"\nNến 15' đã đóng lại {'dưới' if trade.direction == 'LONG' else 'trên'} vùng quét{f' {num_text(level)}' if level is not None else ''}, "
            "lý do vào lệnh không còn.")
    return {"text": text + "\nBot vẫn theo dõi tới khi lệnh đóng.",
            "reply_markup": keyboard(("Đóng lệnh", f"r:{trade.id}:close"), ("Giữ tiếp", f"r:{trade.id}:keep"))}


def late(message: dict, happened_at) -> dict:
    """A message that could not be sent when it was news."""
    return {**message, "text": f"{message['text']}\nTin gửi trễ, sự việc lúc {happened_at.astimezone(VIETNAM):%H:%M}."}
