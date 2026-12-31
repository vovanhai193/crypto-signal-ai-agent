"""The "View Shadow" button of a THEO DÕI note: the trade the system tracks on
paper for that setup. Reads only: there is nothing to enter from here."""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from service.deps import get_price_fetcher, get_store, require_api_token
from service.format import CLOSE_HEAD, held_text, move_text, price_text, signed_r, trade_name
from service.management import open_r, plan_for, to_r
from service.open_signals import hold_hours
from service.real_api import price_or_none
from service.real_messages import binance_button
from service.sizing import r_multiple
from service.store import SignalStore
from shared.clock import VIETNAM
from shared.config import ManagementConfig
from shared.schemas import SkipReason

router = APIRouter(dependencies=[Depends(require_api_token)])
_WHY = {SkipReason.D1_ADX_HIGH.value: "chỉ sai ADX D1", SkipReason.LOW_VOLUME.value: "volume còn thấp",
        SkipReason.BELOW_FAST_EMA.value: "giá chưa qua EMA34 H4",
        SkipReason.METHOD_SHADOW_MODE.value: "chiến lược này đang chạy thử"}
_ENDED = {"STOP": "chạm SL", "TP": "chạm TP", "INVALIDATED": "thoát sớm", "EXPIRED": "hết giờ giữ"}


def view_button(shadow_id: int) -> dict:
    return {"text": "👻 View Shadow", "callback_data": f"w:{shadow_id}:show"}


def _stop_now(shadow, plan) -> tuple[float, bool]:
    """(R of the stop in force, whether it is an estimate). The tracker keeps
    no stop: one that trails is read from the best price so far, while the real
    one only moves when an LTF candle closes."""
    rules = to_r(plan, shadow.direction, shadow.entry, shadow.stop_loss)
    at = -1.0
    if rules.lock and shadow.be_hit_at is not None:
        at = max(at, rules.lock[1])
    if rules.stop_to_entry and shadow.partials_hit:
        at = max(at, 0.0)
    trailed = shadow.mfe_r - rules.trail_width if rules.trail_width and shadow.mfe_r is not None else -1.0
    return max(at, trailed), trailed > at


def shadow_message(shadow, price: float | None, hours: float | None, now: datetime) -> dict:
    """`price`: now, None when it cannot be read. `hours`: how long it is tracked."""
    plan, risk = plan_for(shadow, ManagementConfig()), abs(shadow.entry - shadow.stop_loss)

    def level(label: str, at: float, after: str = "") -> str:
        return f"{label} {price_text(at)} {move_text(shadow.direction, shadow.entry, shadow.stop_loss, at)}{after}"

    is_open = shadow.status == "ACTIVE"
    stop, about = _stop_now(shadow, plan)
    moved = is_open and stop > -1
    levels = [f"Entry {price_text(shadow.entry)}", level("SL đầu" if moved else "SL", shadow.stop_loss)]
    if moved:
        sign = 1 if shadow.direction == "LONG" else -1
        levels.append(level("SL đang ở khoảng" if about else "SL đang ở", shadow.entry + sign * stop * risk))
    many = len(shadow.take_profits) > 1
    for i, tp in enumerate(shadow.take_profits, 1):
        levels.append(level("Mốc", tp, ", không chốt ở đây") if plan.no_target else level(f"TP{i}" if many else "TP", tp))

    now_r = r_multiple(shadow.direction, shadow.entry, shadow.stop_loss, price) if is_open and price is not None else None
    # The tracker is up to 5 minutes behind the price.
    furthest = max((r for r in (shadow.mfe_r, now_r) if r is not None), default=0.0)
    best = f"Đi xa nhất {signed_r(furthest)}" if furthest > 0 else ""
    if is_open:
        state = ["Chưa lấy được giá hiện tại"]
        if price is not None:
            state = [f"Giá hiện tại <b>{price_text(price)}</b> · đang {signed_r(open_r(shadow, price, ManagementConfig()))}"]
            if now_r <= stop:
                state.append("Giá đã qua SL, sắp đóng")
        until = f"Theo dõi tới {(shadow.created_at + timedelta(hours=hours)).astimezone(VIETNAM):%H:%M %d/%m}" if hours else ""
    else:
        icon, word = CLOSE_HEAD[shadow.status]
        state = [f"{icon} {word} {signed_r(shadow.outcome_rr)} (chưa trừ phí)"]
        until = " · ".join(x for x in (_ENDED.get(shadow.close_reason), held_text(shadow.created_at, shadow.closed_at)) if x)
        until = until[0].upper() + until[1:]
    why = _WHY.get(shadow.skip_reason, shadow.skip_reason)
    blocks = [f"👻 <b>LỆNH SHADOW</b> #{shadow.id} · {html.escape(shadow.method)}\n{trade_name(shadow)}\n"
              f"Lệnh giả để chấm điểm, không phải tín hiệu: {html.escape(why)}",
              "\n".join(levels), "\n".join(x for x in (*state, best, until) if x),
              f"Vào lúc {shadow.created_at.astimezone(VIETNAM):%H:%M %d/%m}"]
    return {"text": "\n\n".join(blocks), "reply_markup": {"inline_keyboard": [[binance_button(shadow.symbol)]]}}


@router.get("/shadow-setups/{shadow_id}/message")
def show_shadow(shadow_id: int, store: SignalStore = Depends(get_store),
                fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    shadow = store.get_shadow(shadow_id)
    if shadow is None:
        return JSONResponse(status_code=404, content={"errors": ["shadow_not_found"], "message": "Không tìm thấy lệnh shadow này."})
    price = price_or_none(fetch, shadow.symbol) if shadow.status == "ACTIVE" else None
    return {"message": shadow_message(shadow, price, hold_hours(shadow), datetime.now(timezone.utc))}
