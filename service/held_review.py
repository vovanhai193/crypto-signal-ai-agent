"""/review: the Trade Reviewer looks again at a real trade that is open and says
hold or leave. Advice only: it never changes the trade.

The answer takes minutes, so the request returns at once and the opinion is
sent as its own message. It uses the scanner's OpenRouter credit: one review at
a time, `reviewer.held_max_per_day` a day, and one made on the same M15 candle
is sent again instead of being paid for twice."""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.orm import Session

from service.deps import cfg, get_price_fetcher, get_store, require_api_token
from service.management import Plan
from service.real_api import _price_or_none, get_real_store
from service.real_messages import _VIETNAM, _coin, _r_now, held_review_message, review_choice
from service.real_models import HeldReviewRecord
from service.real_store import RealTradeStore
from service.real_trades import final_target, open_targets
from service.store import SignalStore, with_utc
from service.telegram import send_telegram
from shared.schemas import HeldReviewPayload

router = APIRouter(dependencies=[Depends(require_api_token)])
_GIVEN_UP = timedelta(minutes=20)  # a RUNNING row older than this died with its process
_START = threading.Lock()


def held_facts(trade) -> dict:
    """The trade as shared/review.py::held_text reads it. `target` is the next
    TP not taken yet; None when there is none."""
    risk = abs(trade.fill_price - trade.initial_stop)
    ahead, final = open_targets(trade), final_target(trade)
    plan = Plan.from_json(trade.management) if trade.management else None
    target = ahead[0] if ahead else final
    many = len(trade.take_profits) > 1
    name = "TP" if not many else f"TP{trade.take_profits.index(ahead[0]) + 1}" if ahead else "TP cuối"
    return {"symbol": trade.symbol, "method": trade.method, "direction": trade.direction, "entry": trade.fill_price,
            "stop": trade.stop_loss, "risk": risk, "target": target, "target_name": name,
            "taken": sum(e["fraction"] for e in trade.exits), "trail": bool(plan and plan.trail)}


def read_chart(held: dict) -> dict:
    from openai import OpenAI

    from scripts.chart_review import review_held
    from toolkit.binance_client import make_exchange

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"],
                    timeout=min(150, cfg.agent.request_timeout_seconds), max_retries=1)
    return review_held(held, cfg, client, make_exchange(), out=lambda line: logger.info("held review: {}", line))


def get_chart_reader() -> Callable[[dict], dict]:
    """Same indirection as deps.get_price_fetcher."""
    return read_chart


def _refuse(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"errors": [code], "message": message})


def _day_start(now: datetime) -> datetime:
    return now.astimezone(_VIETNAM).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


@router.post("/held-reviews")
def request_review(payload: HeldReviewPayload, tasks: BackgroundTasks, store: SignalStore = Depends(get_store),
                   real: RealTradeStore = Depends(get_real_store), read: Callable = Depends(get_chart_reader),
                   fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    trades = real.list(("OPEN",))
    if payload.trade_id is not None:
        trades = [t for t in trades if t.id == payload.trade_id]
        if not trades:
            return _refuse(409, "wrong_state", "Lệnh này không còn mở nên không review được nữa.")
    elif payload.coin:
        from toolkit.scan import find_symbol

        symbol = find_symbol(payload.coin, {t.symbol for t in trades})
        trades = [t for t in trades if t.symbol == symbol]
        if not trades:
            return _refuse(404, "trade_not_found", "Không có lệnh real nào đang mở ở coin này. Gõ /lenh để xem danh sách.")
    if payload.trade_id is None and (not payload.coin or len(trades) > 1):
        return JSONResponse({"message": review_choice(trades)})

    trade, now = trades[0], datetime.now(timezone.utc)
    held = held_facts(trade)
    if held["target"] is None:  # only after its last target was taken off by hand
        return _refuse(409, "no_target", "Lệnh này không còn mức TP nào, bạn đặt TP rồi thử lại.")
    with _START, Session(store.engine) as session:
        made = [with_utc(r) for r in session.query(HeldReviewRecord).filter(
            HeldReviewRecord.created_at >= _day_start(now) - timedelta(minutes=30)).order_by(HeldReviewRecord.id)]
        same_candle = next((r for r in reversed(made) if r.real_trade_id == trade.id and r.status == "DONE"
                            and int(r.created_at.timestamp()) // 900 == int(now.timestamp()) // 900
                            and (r.result["stop"], r.result["target"]) == (held["stop"], held["target"])), None)
        if same_candle is not None:
            return JSONResponse({"trade": {"id": trade.id}, "message": held_review_message(trade, same_candle.result, _price_or_none(fetch, trade.symbol))})
        if any(r.status == "RUNNING" and now - r.created_at < _GIVEN_UP for r in made):
            return _refuse(409, "busy", "Đang đọc chart cho một lệnh rồi, chờ xong rồi thử lại nhé.")
        if sum(r.created_at >= _day_start(now) for r in made) >= cfg.reviewer.held_max_per_day:
            return _refuse(429, "daily_limit", f"Hôm nay đã dùng hết {cfg.reviewer.held_max_per_day} lượt /review. "
                                               "Giới hạn này để giữ tiền AI cho scanner.")
        record = HeldReviewRecord(real_trade_id=trade.id)
        session.add(record)
        session.commit()
        review_id = record.id
    tasks.add_task(_review, review_id, trade.id, held, payload.reply_to, store, real, read, fetch)
    return {"trade": {"id": trade.id},
            "message": {"text": f"🧐 Đang đọc lại chart {_coin(trade)}, có kết quả sau vài phút.", "reply_markup": None}}


def _review(review_id: int, trade_id: int, held: dict, reply_to: int | None, store: SignalStore, real: RealTradeStore,
            read: Callable, fetch: Callable[[str], float]) -> None:
    """Runs after the answer went out. Never raises: always ends in a message."""
    values, message = {}, None
    try:
        result = read(held)
        trade = real.get(trade_id)  # it may have closed or moved its stop meanwhile
        price = _price_or_none(fetch, trade.symbol)
        values = dict(status="DONE", verdict=result["hold"]["verdict"], result=result,
                      r_now=_r_now(trade, price or result["price"]))
        message = (held_review_message(trade, result, price) if trade.status == "OPEN" else
                   {"text": f"🧐 {_coin(trade)} đã đóng trong lúc AI đọc chart nên bỏ qua review này.", "reply_markup": None})
    except Exception as exc:
        logger.exception("held review {} of real trade {} failed", review_id, trade_id)
        values = dict(status="FAILED", error=f"{type(exc).__name__}: {exc}"[:500])
        why = ("OpenRouter đang từ chối (hết tiền hoặc hết lượt)" if type(exc).__name__ == "StopRun"
               else "AI không trả lời được")
        message = {"text": f"🧐 Chưa review được lệnh này: {why}. Lệnh vẫn được theo dõi bình thường.", "reply_markup": None}
    try:
        with Session(store.engine) as session:
            session.query(HeldReviewRecord).filter_by(id=review_id).update(values)
            session.commit()
    except Exception:
        logger.exception("held review {} not stored", review_id)
    message_id = send_telegram(message["text"], os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"],
                               reply_to=reply_to, reply_markup=message["reply_markup"])
    if message_id is not None:  # so that "sl 0.55" in reply to it edits the trade
        real.link_message(os.environ["TELEGRAM_CHAT_ID"], message_id, None, trade_id)
