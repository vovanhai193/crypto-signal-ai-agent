"""/tinhieu: the scanner's open signals the trader has not entered, and how far
the price has gone from each entry. Reads only; entering goes through the same
buttons as the signal's own message."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from service.deps import cfg, get_price_fetcher, get_store, require_api_token
from service.format import CLOSE_HEAD, coin_name, move_text, pct_text, price_text, signed_r, trade_name
from service.management import plan_for
from service.real_api import price_or_none, get_real_store
from service.real_messages import binance_button, button_names, rows_of, signal_keyboard
from service.real_models import ACTIVE_STATUSES
from service.real_store import RealTradeStore
from service.sizing import r_multiple
from service.store import SignalStore
from service.telegram import scanner_head
from shared.clock import VIETNAM
from shared.config import ConfigError, ManagementConfig
from toolkit.binance_client import timeframe_to_ms

router = APIRouter(dependencies=[Depends(require_api_token)])
_LISTED = 15  # a message holds 4,096 characters
_NOTES = {"SKIPPED": "bạn đã bỏ qua", "CANCELLED": "lệnh chờ của bạn đã huỷ"}


def _first_name(signal) -> str:
    """"mốc": the plan closes nothing there (service/management.py)."""
    if len(signal.take_profits) > 1:
        return "TP1"
    return "mốc" if plan_for(signal, ManagementConfig()).no_target else "TP"


def where(signal, price: float | None, near_r: float) -> tuple[int, str]:
    """(order in the list, in words) of the price against the signal's levels."""
    def r(level: float | None) -> float | None:
        return r_multiple(signal.direction, signal.entry, signal.stop_loss, level)

    first, name = r(signal.take_profits[0]), _first_name(signal)
    now = r(price)
    if signal.tp1_hit_at is not None or (signal.mfe_r or 0) >= first or (now is not None and now >= first):
        return 4, f"đã chạm {name}, lỡ nhịp rồi"
    if now is None:
        return 3, "chưa lấy được giá"
    if now <= -1:
        return 4, "giá đã qua SL, sắp đóng"
    if abs(now) <= near_r:
        return 0, f"giá còn gần entry ({signed_r(now)})"
    if now < 0:
        return 1, f"giá đang đi ngược {signed_r(now)}, rẻ hơn entry nhưng gần SL hơn" if signal.direction == "LONG" else \
            f"giá đang đi ngược {signed_r(now)}, cao hơn entry nhưng gần SL hơn"
    return 2, f"đã chạy {signed_r(now)}, vào giờ là đuổi giá"


def payoff(signal, price: float | None) -> str:
    """The risk-reward of entering at the price now."""
    if price is None:
        return ""
    sign = 1 if signal.direction == "LONG" else -1
    ahead, behind = sign * (signal.take_profits[0] - price), sign * (price - signal.stop_loss)
    if ahead <= 0 or behind <= 0:
        return ""
    name = _first_name(signal)
    return f"RR mới (tới {name}): 1:{ahead / behind:.1f}"


def age_text(signal, now: datetime) -> str:
    minutes = max(0, int((now - signal.created_at).total_seconds() // 60))
    return f"gửi {minutes // 60}h trước" if minutes >= 60 else f"gửi {minutes} phút trước"


def list_message(rows: list[tuple], prices: dict[str, float | None], near_r: float, now: datetime) -> dict:
    """`rows`: (signal, status of the trader's own copy or None). The ones still
    near their entry first, the ones the trader passed on last."""
    if not rows:
        return {"text": scanner_head("TÍN HIỆU CHƯA VÀO") + "Không có tín hiệu nào đang mở mà bạn chưa vào.",
                "reply_markup": None}
    placed = sorted(((own is not None, *where(s, prices.get(s.symbol), near_r), -s.id, s, own) for s, own in rows),
                    key=lambda row: (row[0], row[1], row[3]))
    blocks = []
    for _, order, words, _, s, own in placed[:_LISTED]:
        price = prices.get(s.symbol)
        lines = [f"{trade_name(s)} · {s.method} · {age_text(s, now)}", words[0].upper() + words[1:]]
        if order < 3:
            lines += [f"Entry {price_text(s.entry)} · giá hiện tại <b>{price_text(price)}</b>", payoff(s, price)]
        if own is not None:
            lines.append(f"({_NOTES[own]})")
        blocks.append("\n".join(lines))
    shown = [row[4] for row in placed[:_LISTED]]
    keys = [{"text": name, "callback_data": f"s:{s.id}:show"} for name, s in zip(button_names(shown, side=False), shown)]
    more = f"\n\nCòn {len(rows) - _LISTED} tín hiệu nữa, xem ở tab Signals trên Google Sheet." if len(rows) > _LISTED else ""
    return {"text": "\n\n".join([scanner_head(f"{len(rows)} TÍN HIỆU CHƯA VÀO").rstrip(), *blocks]) + more,
            "reply_markup": {"inline_keyboard": rows_of(keys, 4)}}


def detail_message(signal, own: str | None, price: float | None, near_r: float, hours: float | None, can_enter: bool,
                   now: datetime) -> dict:
    """One signal as it stands now, with the buttons its own message has."""
    keys = {"inline_keyboard": [[binance_button(signal.symbol)]]}
    head = scanner_head("TÍN HIỆU", signal.id)
    if signal.status != "ACTIVE":
        icon, word = CLOSE_HEAD[signal.status]
        result = f" ({signed_r(signal.outcome_rr)})" if signal.outcome_rr is not None else ""
        return {"text": f"{head}{trade_name(signal)}\nTín hiệu này đã đóng: {icon} {word}{result}", "reply_markup": keys}
    many = len(signal.take_profits) > 1
    levels = [("SL", signal.stop_loss), *((f"TP{i}" if many else "TP" if _first_name(signal) == "TP" else "Mốc", tp) for i, tp in enumerate(signal.take_profits, 1))]
    order, words = where(signal, price, near_r)
    top = [f"{trade_name(signal)} · {signal.method}"]
    if price is not None:
        top.append(f"Giá hiện tại <b>{price_text(price)}</b> ({pct_text(signal.entry, price)} so với entry)")
    top.append(words[0].upper() + words[1:])
    if order < 3:
        top.append(payoff(signal, price))
    until = ""
    if hours is not None:
        until = f" · scanner theo dõi tới {(signal.created_at + timedelta(hours=hours)).astimezone(VIETNAM):%H:%M %d/%m}"
    age = age_text(signal, now)
    blocks = ["\n".join(top),
              "\n".join([f"Entry {price_text(signal.entry)}", *(
                  f"{label} {price_text(at)} {move_text(signal.direction, signal.entry, signal.stop_loss, at)}" for label, at in levels)]),
              age[0].upper() + age[1:] + until]
    if own in ACTIVE_STATUSES:
        blocks.append(f"Bạn đang có lệnh real {coin_name(signal)} theo tín hiệu này, xem ở /lenh.")
    else:
        if own in _NOTES:
            blocks[-1] += f"\n({_NOTES[own]})"
        keys = signal_keyboard(signal.id, signal.symbol, can_enter=can_enter)
        if can_enter and order < 3:  # still a trade to judge: between the stop and the first target
            keys["inline_keyboard"][-1].insert(0, {"text": "🧐 Review", "callback_data": f"s:{signal.id}:review"})
    return {"text": head + "\n\n".join(blocks), "reply_markup": keys}


def not_entered(signals, trades) -> list[tuple]:
    """(signal, status of the trader's own copy or None) of the ones the trader
    has no real trade on, and had none."""
    own = _own_status(trades)
    return [(s, own.get(s.id)) for s in signals if own.get(s.id) not in (*ACTIVE_STATUSES, "CLOSED")]


def _own_status(trades) -> dict[int, str]:
    """{signal id: status of the trader's copy}: the one that ran wins over
    earlier skips and cancels, else the latest."""
    out: dict[int, str] = {}
    for t in trades:  # oldest first
        if out.get(t.signal_id) not in (*ACTIVE_STATUSES, "CLOSED") or t.status in ACTIVE_STATUSES:
            out[t.signal_id] = t.status
    return out


def hold_hours(signal) -> float | None:
    try:
        return cfg.resolve_method(signal.method).expire_after_bars * timeframe_to_ms(signal.ltf) / 3_600_000
    except (ConfigError, ValueError):
        return None


@router.get("/open-signals/message")
def list_open(store: SignalStore = Depends(get_store), real: RealTradeStore = Depends(get_real_store),
              fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    """The answer to /tinhieu. A price that cannot be read costs only its own line."""
    rows = not_entered(store.list_open(), real.list())
    symbols = sorted({s.symbol for s, _ in rows})
    with ThreadPoolExecutor(max_workers=4) as pool:
        prices = dict(zip(symbols, pool.map(lambda x: price_or_none(fetch, x), symbols)))
    return {"message": list_message(rows, prices, cfg.real.near_entry_r, datetime.now(timezone.utc))}


@router.get("/signals/{signal_id}/message")
def show_signal(signal_id: int, store: SignalStore = Depends(get_store), real: RealTradeStore = Depends(get_real_store),
                fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    """`reply_to`: the signal's own message, so that one tap leads back to its chart."""
    signal = store.get(signal_id)
    if signal is None:
        return JSONResponse(status_code=404, content={"errors": ["signal_not_found"], "message": "Không tìm thấy tín hiệu này."})
    price = price_or_none(fetch, signal.symbol) if signal.status == "ACTIVE" else None
    can_enter = cfg.real.enabled and bool(os.environ.get("TELEGRAM_OWNER_ID"))
    return {"message": detail_message(signal, _own_status(real.list()).get(signal_id), price, cfg.real.near_entry_r,
                                      hold_hours(signal), can_enter, datetime.now(timezone.utc)),
            "reply_to": signal.telegram_message_id}
