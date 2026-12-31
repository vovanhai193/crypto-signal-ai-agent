"""/review: the Trade Reviewer looks again, at the price now: hold or leave a
real trade that is open, enter or not a signal the trader has not entered, or a
trade the trader typed and is thinking about (/vao, asked for by
service/manual_api.py). Advice only: it never changes any of them.

The answer takes minutes, so the request returns at once and the opinion is
sent as its own message. It uses the scanner's OpenRouter credit: one review at
a time, `reviewer.held_max_per_day` a day, and one made on the same M15 candle
is sent again instead of being paid for twice."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Callable, Literal

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.orm import Session

from service.chart_review import HOLD_VERSION, VERSION
from service.deps import cfg, get_price_fetcher, get_store, require_api_token
from service.format import coin_name, pct_text, price_text, side_icon, trade_name
from service.management import Plan, resolve
from service.open_signals import age_text, not_entered, payoff, where
from service.real_api import price_or_none, get_real_store
from service.real_messages import keyboard, r_now, draft_keyboard, held_review_message, review_choice, signal_keyboard, with_full_button
from service.real_models import EntryReviewRecord, HeldReviewRecord, SignalRecheckRecord
from service.real_store import RealTradeStore, same_levels, thread_of
from service.real_trades import RealTradeError, marketable, rules_of, still_ahead, final_target, open_targets
from service.store import SignalStore, with_utc
from service.telegram import format_review_brief, format_review_message, reason_lines, send_telegram
from shared.clock import VIETNAM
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
    name = ("mốc" if final is None and plan and plan.no_target else "TP") if not many else f"TP{trade.take_profits.index(ahead[0]) + 1}" if ahead else "TP cuối"
    return {"symbol": trade.symbol, "method": trade.method, "direction": trade.direction, "entry": trade.fill_price,
            "stop": trade.stop_loss, "risk": risk, "target": target, "target_name": name,
            "taken": sum(e["fraction"] for e in trade.exits), "trail": "distance" if plan and plan.trail_distance else bool(plan and plan.trail)}


def signal_facts(signal, price: float, now: datetime) -> dict:
    """The signal as service/chart_review.py::review_signal reads it, were it
    entered now at `price`: managed the way a real trade filled there would be."""
    level = signal.invalidation_level
    if level is not None and not min(price, signal.stop_loss) < level < max(price, signal.stop_loss):
        level = None
    plan = resolve(signal.direction, price, signal.stop_loss, list(signal.take_profits), rules_of(cfg, signal.method), level)
    return {"id": signal.id, "symbol": signal.symbol, "direction": signal.direction, "method": signal.method, "ltf": signal.ltf,
            "entry": price, "stop_loss": signal.stop_loss, "take_profits": list(signal.take_profits),
            "zone_type": signal.zone_type, "invalidation_level": signal.invalidation_level, "management": plan.to_json(),
            "created_at": now.isoformat(), "found": {"ago": age_text(signal, now).removeprefix("gửi "), "price": signal.entry}}


def entry_facts(trade, price: float, now: datetime) -> dict:
    """The typed trade as service/chart_review.py::review_signal reads it. The
    money stays out; the reason is asked about only once the verdict is given."""
    entry = price if trade.market_entry else trade.entry
    plan = resolve(trade.direction, entry, trade.stop_loss, list(trade.take_profits), rules_of(cfg, trade.method))
    return {"symbol": trade.symbol, "direction": trade.direction, "method": trade.method, "ltf": trade.ltf, "entry": entry,
            "stop_loss": trade.stop_loss, "take_profits": list(trade.take_profits), "management": plan.to_json(),
            "created_at": now.isoformat(), "waiting": not marketable(trade.direction, entry, price),
            "trader_reason": trade.reason}


def _ask_model(review: Callable, facts: dict) -> dict:
    from openai import OpenAI

    from toolkit.binance_client import make_exchange

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"],
                    timeout=min(150, cfg.agent.request_timeout_seconds), max_retries=1)
    return review(facts, cfg, client, make_exchange(), out=lambda line: logger.info("/review: {}", line))


def read_chart(held: dict) -> dict:
    from service.chart_review import review_held

    return _ask_model(review_held, held)


def read_signal(facts: dict) -> dict:
    from service.chart_review import review_signal

    return _ask_model(review_signal, facts)


def get_chart_reader() -> Callable[[dict], dict]:
    """Same indirection as deps.get_price_fetcher."""
    return read_chart


def get_signal_reader() -> Callable[[dict], dict]:
    return read_signal


def _refuse(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"errors": [code], "message": message})


def _day_start(now: datetime) -> datetime:
    return now.astimezone(VIETNAM).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


@router.post("/held-reviews")
def request_review(payload: HeldReviewPayload, tasks: BackgroundTasks, store: SignalStore = Depends(get_store),
                   real: RealTradeStore = Depends(get_real_store), read: Callable = Depends(get_chart_reader),
                   read_open: Callable = Depends(get_signal_reader),
                   fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    if payload.trade_id is not None:
        draft = real.get(payload.trade_id)
        if draft is not None and draft.status == "DRAFT":
            return _draft_review(draft, tasks, store, real, read_open, fetch)
    trades = real.list(("OPEN",))
    signals = [s for s, _ in not_entered(store.list_open(), real.list())]
    if payload.trade_id is not None:
        trades, signals = [t for t in trades if t.id == payload.trade_id], []
        if not trades:
            return _refuse(409, "wrong_state", "Lệnh này không còn mở nên không review được nữa.")
    elif payload.signal_id is not None:
        trades, signals = [], [s for s in signals if s.id == payload.signal_id]
        if not signals:
            return _refuse(409, "wrong_state", "Tín hiệu này đã đóng hoặc bạn đã vào lệnh. Gõ /tinhieu hoặc /lenh để xem lại.")
    elif payload.coin:
        from toolkit.scan import find_symbol

        symbol = find_symbol(payload.coin, {x.symbol for x in [*trades, *signals]})
        trades, signals = [t for t in trades if t.symbol == symbol], [s for s in signals if s.symbol == symbol]
        if not trades and not signals:
            return _refuse(404, "trade_not_found", "Coin này không có lệnh real hay tín hiệu nào đang mở. "
                                                   "Gõ /lenh hoặc /tinhieu để xem danh sách.")
    if len(trades) + len(signals) != 1 or (payload.trade_id is None and payload.signal_id is None and not payload.coin):
        return JSONResponse({"message": review_choice(trades, signals)})
    if signals:
        return _signal_review(signals[0], tasks, store, real, read_open, fetch)
    return _trade_review(trades[0], payload.reply_to, tasks, store, real, read, fetch)


def _begin(store: SignalStore, record, same: Callable) -> int | dict | JSONResponse:
    """The id of `record`, stored as RUNNING; or the result of an earlier one on
    this M15 candle for which `same` holds; or why not now."""
    now, column = datetime.now(timezone.utc), "signal_id" if isinstance(record, SignalRecheckRecord) else "real_trade_id"
    with _START, Session(store.engine) as session:
        made = [with_utc(r) for table in (HeldReviewRecord, SignalRecheckRecord, EntryReviewRecord) for r in session.query(table).filter(
            table.created_at >= _day_start(now) - timedelta(minutes=30)).order_by(table.id)]
        for r in reversed(made):
            if (type(r) is type(record) and getattr(r, column) == getattr(record, column) and r.status == "DONE"
                    and int(r.created_at.timestamp()) // 900 == int(now.timestamp()) // 900 and same(r.result)):
                return {**r.result, "review_id": r.id}
        if any(r.status == "RUNNING" and now - r.created_at < _GIVEN_UP for r in made):
            return _refuse(409, "busy", "Đang đọc chart cho một lệnh rồi, chờ xong rồi thử lại nhé.")
        if sum(r.created_at >= _day_start(now) for r in made) >= cfg.reviewer.held_max_per_day:
            return _refuse(429, "daily_limit", f"Hôm nay đã dùng hết {cfg.reviewer.held_max_per_day} lượt review. "
                                               "Giới hạn này để giữ tiền AI cho scanner.")
        session.add(record)
        session.commit()
        return record.id


def _reading(coin: str) -> dict:
    return {"text": f"🧐 Đang đọc lại chart {coin}, có kết quả sau khoảng 1 phút.", "reply_markup": None}


def _trade_review(trade, reply_to: int | None, tasks: BackgroundTasks, store: SignalStore, real: RealTradeStore,
                  read: Callable, fetch: Callable):
    held = held_facts(trade)
    if held["target"] is None:  # only after its last target was taken off by hand
        return _refuse(409, "no_target", "Lệnh này không còn mức TP nào, bạn đặt TP rồi thử lại.")
    # Under the signal's message, as every message about the trade; what the trader sent only when there is none.
    thread = thread_of(trade, store) or reply_to
    begun = _begin(store, HeldReviewRecord(real_trade_id=trade.id),
                   lambda r: (r["version"], r["stop"], r["target"]) == (HOLD_VERSION, held["stop"], held["target"]))
    if isinstance(begun, JSONResponse):
        return begun
    if isinstance(begun, dict):
        return {"trade": {"id": trade.id}, "reply_to": thread,
                "message": held_review_message(trade, begun, price_or_none(fetch, trade.symbol))}

    def finish(result: dict) -> tuple[dict, dict]:
        now = real.get(trade.id)  # it may have closed or moved its stop meanwhile
        price = price_or_none(fetch, trade.symbol)
        message = (held_review_message(now, {**result, "review_id": begun}, price) if now.status == "OPEN" else
                   {"text": f"🧐 {coin_name(now)} đã đóng trong lúc AI đọc chart nên bỏ qua review này.", "reply_markup": None})
        return dict(verdict=result["hold"]["verdict"], r_now=r_now(now, price or result["price"])), message

    tasks.add_task(_run, HeldReviewRecord, begun, lambda: read(held), finish, store, real, thread, None, trade.id)
    return {"trade": {"id": trade.id}, "message": _reading(coin_name(trade))}


def recheck_message(signal, result: dict, full: bool = False) -> dict:
    """The opinion on entering at the price of the review, with the signal's own buttons."""
    price, away = result["entry"], pct_text(signal.entry, result["entry"])
    at_price = SimpleNamespace(id=signal.id, symbol=signal.symbol, direction=signal.direction, entry=price, stop_loss=signal.stop_loss,
                               take_profits=signal.take_profits, management=signal.management)
    if full:
        lines = [f"Giá lúc đọc chart {price_text(price)} ({away} so với entry gốc {price_text(signal.entry)})", payoff(signal, price)]
        return {"text": format_review_message(at_price, SimpleNamespace(**result), now=[line for line in lines if line]), "reply_markup": None}
    can_enter = cfg.real.enabled and bool(os.environ.get("TELEGRAM_OWNER_ID"))
    return {"text": format_review_brief(at_price, SimpleNamespace(**result), now=[f"Giá {price_text(price)} ({away} so với entry)"]),
            "reply_markup": with_full_button(signal_keyboard(signal.id, signal.symbol, can_enter=can_enter), "k", result)}


def _signal_review(signal, tasks: BackgroundTasks, store: SignalStore, real: RealTradeStore, read: Callable, fetch: Callable):
    price = price_or_none(fetch, signal.symbol)
    if price is None:
        return _refuse(503, "live_price_unavailable", "Chưa lấy được giá hiện tại, bạn thử lại sau ít phút.")
    order, words = where(signal, price, cfg.real.near_entry_r)
    if order > 2:
        return _refuse(409, "setup_over", f"{coin_name(signal)}: {words}. Setup này không còn để review.")
    begun = _begin(store, SignalRecheckRecord(signal_id=signal.id, price=price), lambda r: r["version"] == VERSION)
    if isinstance(begun, JSONResponse):
        return begun
    if isinstance(begun, dict):
        return {"message": recheck_message(signal, begun), "reply_to": signal.telegram_message_id}
    facts = signal_facts(signal, price, datetime.now(timezone.utc))

    def finish(result: dict) -> tuple[dict, dict]:
        result["entry"] = price
        now = store.get(signal.id)
        message = (recheck_message(now, {**result, "review_id": begun}) if now.status == "ACTIVE" else
                   {"text": f"🧐 Tín hiệu {coin_name(now)} đã đóng trong lúc AI đọc chart nên bỏ qua review này.", "reply_markup": None})
        return dict(verdict=result["verdict"]), message

    tasks.add_task(_run, SignalRecheckRecord, begun, lambda: read(facts), finish, store, real,
                   signal.telegram_message_id, signal.id, None)
    return {"message": _reading(coin_name(signal))}


def _entry_review_message(trade, result: dict, full: bool = False) -> dict:
    """The opinion on a trade the trader typed, with what can still be done."""
    coin, entry, price = coin_name(trade), result["entry"], result["price"]
    judged = SimpleNamespace(stop_loss=result["stop_loss"], take_profits=result["take_profits"], entry=entry)
    if entry == price:
        lines = [f"Vào theo giá lúc đọc chart {price_text(price)}"]
    else:
        lines = [f"Entry {price_text(entry)} · giá {price_text(price)}"]
    keys = keyboard(open_symbol=trade.symbol)
    if trade.status in ("DRAFT", "SKIPPED"):
        old = not same_levels(trade, judged)
        if old:
            lines.append("⚠️ Bạn đã sửa số sau khi AI bắt đầu đọc: review này theo số cũ")
        keys = (draft_keyboard(trade, again=old) if trade.status == "DRAFT" else
                keyboard(("Vào lệnh", f"r:{trade.id}:enter"), open_symbol=trade.symbol))
    record = SimpleNamespace(id=trade.id, symbol=trade.symbol, direction=trade.direction, entry=entry,
                             take_profits=result["take_profits"])
    title = f"🧐 <b>REVIEW</b> · {side_icon(trade.direction)} {coin} {trade.direction} · lệnh tự nhập"
    text = (format_review_message if full else format_review_brief)(record, SimpleNamespace(**result), now=lines, title=title,
                                                                    more=reason_lines(result, short=not full))
    return {"text": text, "reply_markup": None if full else with_full_button(keys, "v", result)}


@router.get("/held-reviews/{kind}/{review_id}/message")
def show_full(kind: Literal["trade", "signal", "entry"], review_id: int, store: SignalStore = Depends(get_store),
              real: RealTradeStore = Depends(get_real_store)):
    """The whole of a review already made, for the button under the short one."""
    table = {"trade": HeldReviewRecord, "signal": SignalRecheckRecord, "entry": EntryReviewRecord}[kind]
    with Session(store.engine) as session:
        record = session.get(table, review_id)
        result, about = (record.result, record.signal_id if kind == "signal" else record.real_trade_id) if record else (None, None)
    if result is None:
        return _refuse(404, "review_not_found", "Không tìm thấy review này.")
    try:
        if kind == "signal":
            return {"signal": {"id": about}, "message": recheck_message(store.get(about), result, full=True)}
        trade = real.get(about)
        return {"trade": {"id": about}, "message": held_review_message(trade, result, None, full=True) if kind == "trade"
                else _entry_review_message(trade, result, full=True)}
    except Exception:  # one of an older reviewer
        return _refuse(404, "review_not_found", "Không tìm thấy review này.")


def start_entry_review(trade, price: float, tasks: BackgroundTasks, store: SignalStore, real: RealTradeStore,
                       read: Callable) -> dict | str | None:
    """Ask for the opinion on a draft at `price`. None: on its way, it comes as
    its own message. A dict: made on this candle already. A text: why not now."""
    facts = entry_facts(trade, price, datetime.now(timezone.utc))
    levels = {k: facts[k] for k in ("entry", "stop_loss", "take_profits")}
    begun = _begin(store, EntryReviewRecord(real_trade_id=trade.id, **levels),
                   lambda r: (r["version"] == VERSION and same_levels(trade, SimpleNamespace(**r))
                              and r.get("reason") == trade.reason and (trade.reason is None or r.get("reason_check") is not None)))
    if isinstance(begun, JSONResponse):
        return json.loads(begun.body)["message"]
    if isinstance(begun, dict):
        return begun

    def finish(result: dict) -> tuple[dict, dict]:
        result.update(levels, price=price, reason=trade.reason)
        return dict(verdict=result["verdict"]), _entry_review_message(real.get(trade.id), {**result, "review_id": begun})

    tasks.add_task(_run, EntryReviewRecord, begun, lambda: read(facts), finish, store, real, trade.source_message_id,
                   None, trade.id, lambda: _entry_failed(real.get(trade.id)))
    return None


def _entry_failed(trade) -> tuple[str, dict | None]:
    """What to add when no opinion came: the trader is not held up by it."""
    if trade.status != "DRAFT":
        return "", None
    return f" {trade_name(trade)} vẫn vào được mà không cần review.", draft_keyboard(trade)


def _draft_review(trade, tasks: BackgroundTasks, store: SignalStore, real: RealTradeStore, read: Callable, fetch: Callable):
    """The "Review lại" button."""
    if datetime.now(timezone.utc) >= trade.expires_at:
        return _refuse(409, "draft_expired", "Lệnh gõ đã lâu nên số có thể cũ rồi. Bạn gõ lại /vao nhé.")
    price = price_or_none(fetch, trade.symbol)
    if price is None:
        return _refuse(503, "live_price_unavailable", "Chưa lấy được giá hiện tại, bạn thử lại sau ít phút.")
    try:
        still_ahead(trade, price)
    except RealTradeError as exc:
        return _refuse(409, exc.code, exc.message)
    begun = start_entry_review(trade, price, tasks, store, real, read)
    if isinstance(begun, str):
        return _refuse(409, "no_review_now", begun)
    message = _reading(coin_name(trade)) if begun is None else _entry_review_message(trade, begun)
    return {"trade": {"id": trade.id}, "message": message}


def _run(table, review_id: int, read: Callable, finish: Callable, store: SignalStore, real: RealTradeStore,
         reply_to: int | None, signal_id: int | None, trade_id: int | None, failed: Callable | None = None) -> None:
    """Runs after the answer went out. Never raises: always ends in a message.
    `failed() -> (text, buttons)`: what to say after the reason of a failure."""
    try:
        result = read()
        values, message = finish(result)
        values |= dict(status="DONE", result=result)
    except Exception as exc:
        logger.exception("{} {} failed", table.__tablename__, review_id)
        values = dict(status="FAILED", error=f"{type(exc).__name__}: {exc}"[:500])
        why = ("OpenRouter đang từ chối (hết tiền hoặc hết lượt)" if type(exc).__name__ == "StopRun"
               else "AI không trả lời được")
        rest, keys = failed() if failed else (
            " Lệnh vẫn được theo dõi bình thường." if trade_id is not None else "", None)
        message = {"text": f"🧐 Chưa review được: {why}.{rest}", "reply_markup": keys}
    try:
        with Session(store.engine) as session:
            session.query(table).filter_by(id=review_id).update(values)
            session.commit()
    except Exception:
        logger.exception("{} {} not stored", table.__tablename__, review_id)
    message_id = send_telegram(message["text"], os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"],
                               reply_to=reply_to, reply_markup=message["reply_markup"])
    if message_id is not None:  # so that a reply to it edits the trade, or enters the signal
        real.link_message(os.environ["TELEGRAM_CHAT_ID"], message_id, signal_id, trade_id)
