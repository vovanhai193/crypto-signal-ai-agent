"""Routes of the trader's real trades, called by the bot container. No rules
here: service/real_trades.py decides, service/real_messages.py words it.

Telegram delivers an update again when the bot restarts at the wrong moment,
so repeating a request must be harmless: one that asks for the state the
trade is already in just returns it."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from loguru import logger

from service import real_trades as rules
from service.costs import real_costs
from service.deps import cfg, get_funding_fetcher, get_price_fetcher, get_store, require_api_token
from service.real_messages import detail_message, edit_choice, edit_prompt, list_message, trade_message
from service.real_store import ActiveTradeExists, RealTradeStore
from service.real_trades import Edit, RealTradeError
from service.store import SignalStore
from shared.schemas import PricePayload, RealEditPayload, RealEntryPayload, TelegramMessagePayload

router = APIRouter(dependencies=[Depends(require_api_token)])
_TRIES = 3  # the tracker may write the same trade between our read and our write


def get_real_store(store: SignalStore = Depends(get_store)) -> RealTradeStore:
    return RealTradeStore(store.engine)


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.response = JSONResponse(status_code=status, content={"errors": [code], "message": message})


_CONFLICTS = {"signal_closed", "wrong_state"}


def _json(record) -> dict:
    out = {c.name: getattr(record, c.name) for c in record.__table__.columns}
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in out.items()}


def answer_with(trade, status: int = 200, notes: list[str] = (), **about) -> JSONResponse:
    """`notes`: warnings of the caller's own; `about`: trade_message's words on a draft."""
    own = rules.warnings(trade, cfg) if trade.status in ("DRAFT", "PENDING", "OPEN") else []
    return JSONResponse(status_code=status, content={
        "trade": _json(trade), "message": trade_message(trade, [*own, *notes], cfg.signals.min_win_r, **about)})


def handled(work: Callable[[], JSONResponse]) -> JSONResponse:
    try:
        return work()
    except Refused as exc:
        return exc.response
    except RealTradeError as exc:
        return Refused(409 if exc.code in _CONFLICTS else 422, exc.code, exc.message).response
    except ActiveTradeExists:
        return Refused(409, "active_trade_exists", "Tín hiệu này đang có một lệnh khác đang chạy.").response


def live_price(fetch: Callable[[str], float], symbol: str) -> float:
    try:
        price = float(fetch(symbol))
    except Exception:
        price = float("nan")
    if not 0 < price < float("inf"):
        raise Refused(503, "live_price_unavailable", "Chưa lấy được giá hiện tại, bạn thử lại sau ít phút.")
    return price


def price_or_none(fetch: Callable[[str], float], symbol: str) -> float | None:
    try:
        return live_price(fetch, symbol)
    except Refused:
        return None


def _signal(store: SignalStore, signal_id: int):
    signal = store.get(signal_id)
    if signal is None:
        raise Refused(404, "signal_not_found", "Không tìm thấy tín hiệu này.")
    return signal


def _signal_of(store: SignalStore, trade):
    """None for a trade the trader typed."""
    return None if trade.signal_id is None else _signal(store, trade.signal_id)


def get_trade(real: RealTradeStore, trade_id: int):
    trade = real.get(trade_id)
    if trade is None:
        raise Refused(404, "trade_not_found", "Không tìm thấy lệnh này.")
    return trade


def change_with(real: RealTradeStore, trade_id: int, compute: Callable, answer: Callable = answer_with) -> JSONResponse:
    """Apply `compute(trade) -> values` (None = already so) to the trade as it
    is now, again from a fresh read when someone else wrote in between."""
    for _ in range(_TRIES):
        trade = get_trade(real, trade_id)
        values = compute(trade)
        if values is None:
            return answer(trade)
        updated = real.update(trade_id, trade.version, **values)
        if updated is not None:
            return answer(updated)
    raise Refused(409, "busy", "Lệnh đang được cập nhật, bạn thử lại nhé.")


def _edit(payload: RealEditPayload) -> Edit:
    return Edit(**payload.model_dump(exclude={"action"}))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/signals/{signal_id}/real")
def take_signal(signal_id: int, payload: RealEntryPayload, store: SignalStore = Depends(get_store),
                real: RealTradeStore = Depends(get_real_store),
                fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    def work():
        signal, edit = _signal(store, signal_id), _edit(payload)
        active = real.active_for(signal_id)
        if payload.action == "skip":
            if active is not None:
                raise Refused(409, "wrong_state", "Bạn đang có lệnh theo tín hiệu này. Muốn bỏ thì huỷ hoặc đóng lệnh đó.")
            earlier = [t for t in real.list(("SKIPPED",)) if t.signal_id == signal_id]
            return answer_with(earlier[0]) if earlier else answer_with(real.create(**rules.skipped(signal, utc_now())), 201)
        if not cfg.real.enabled:
            raise Refused(409, "real_disabled", "Tính năng theo dõi lệnh thật đang tắt.")
        if active is None:
            values = rules.new_trade(signal, edit, live_price(fetch, signal.symbol), cfg, utc_now())
            try:
                return answer_with(real.create(**values), 201)
            except ActiveTradeExists:  # a double tap: the other one was first
                active = real.active_for(signal_id)
                if active is None:
                    raise
        if edit.is_empty():
            return answer_with(active)
        return _edit_trade(active.id, edit, store, real, fetch)

    return handled(work)


def _edit_trade(trade_id: int, edit: Edit, store: SignalStore, real: RealTradeStore, fetch) -> JSONResponse:
    before = get_trade(real, trade_id)
    price = live_price(fetch, before.symbol)
    moved = any(v is not None for v in (edit.entry, edit.stop_loss, edit.take_profits))

    def answer(t):
        if t.status != "DRAFT":
            return answer_with(t, edited=before.status == "OPEN")  # one that waited may have been filled by the edit
        return answer_with(t, price=price, review=(
            "Số đã đổi nên review trước đó không còn đúng. Bấm Review lại nếu muốn AI đọc lại." if moved
            else "Bấm Review lại nếu muốn AI đánh giá lý do này."))

    return change_with(real, trade_id, lambda t: rules.edit_trade(t, edit, price, cfg, _signal_of(store, t), utc_now()), answer)


@router.patch("/real-trades/{trade_id}")
def change_trade(trade_id: int, payload: RealEditPayload, store: SignalStore = Depends(get_store),
                 real: RealTradeStore = Depends(get_real_store),
                 fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    return handled(lambda: _edit_trade(trade_id, _edit(payload), store, real, fetch))


@router.post("/real-trades/{trade_id}/fill")
def fill_trade(trade_id: int, payload: PricePayload | None = None, store: SignalStore = Depends(get_store),
               real: RealTradeStore = Depends(get_real_store)):
    price = payload.price if payload else None


    def work():
        corrected = get_trade(real, trade_id).status == "OPEN" and price is not None

        def compute(t):
            if t.status == "OPEN" and price is None:
                return None
            return rules.confirm_fill(t, price or t.entry, utc_now(), "user", cfg, _signal_of(store, t))

        return change_with(real, trade_id, compute, lambda t: answer_with(t, edited=corrected))

    return handled(work)


@router.post("/real-trades/{trade_id}/unfill")
def unfill_trade(trade_id: int, real: RealTradeStore = Depends(get_real_store)):
    return handled(lambda: change_with(real, trade_id,
                                    lambda t: None if t.status == "PENDING" else rules.unfill(t, utc_now())))


@router.post("/real-trades/{trade_id}/cancel")
def cancel_trade(trade_id: int, real: RealTradeStore = Depends(get_real_store)):
    return handled(lambda: change_with(real, trade_id,
                                    lambda t: None if t.status == "CANCELLED" else rules.cancel(t, "USER", utc_now())))


def _priced(trade, values: dict, funding: Callable) -> dict:
    """`values` of a close with its fees and funding, so that the answer is
    the final one. When funding cannot be read the tracker adds them later and
    sends the result again."""
    closed = rules.with_values(trade, values)
    try:
        points = funding(closed.symbol, closed.filled_at, closed.closed_at)
        return {**values, **real_costs(closed, points, cfg.costs)}
    except Exception as exc:
        logger.warning("funding for real trade id={} failed, net_r comes later: {!r}", trade.id, exc)
        return values


@router.post("/real-trades/{trade_id}/close")
def close_trade(trade_id: int, payload: PricePayload | None = None, real: RealTradeStore = Depends(get_real_store),
                fetch: Callable[[str], float] = Depends(get_price_fetcher),
                funding: Callable = Depends(get_funding_fetcher)):
    typed = payload.price if payload else None

    def compute(t):
        if typed is not None:
            return _priced(t, rules.close(t, typed, "USER", utc_now(), cfg), funding)
        if t.status == "CLOSED":
            return None
        if t.status != "OPEN":
            return rules.close(t, t.entry, "USER", utc_now())  # refuses, with its message
        return _priced(t, rules.close(t, live_price(fetch, t.symbol), "USER", utc_now()), funding)

    return handled(lambda: change_with(real, trade_id, compute))


@router.get("/real-trades")
def list_trades(status: str | None = None, real: RealTradeStore = Depends(get_real_store)):
    return [_json(t) for t in real.list((status,) if status else None)]


@router.get("/real-trades/overview")
def trades_overview(real: RealTradeStore = Depends(get_real_store),
                    fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    """The answer to /lenh. A price that cannot be read costs only its own line."""
    trades = real.list(("PENDING", "OPEN"))
    symbols = sorted({t.symbol for t in trades})
    with ThreadPoolExecutor(max_workers=4) as pool:
        prices = dict(zip(symbols, pool.map(lambda s: price_or_none(fetch, s), symbols)))
    return {"message": list_message(trades, prices, utc_now())}


@router.get("/real-trades/find")
def find_trade(coin: str | None = None, real: RealTradeStore = Depends(get_real_store)):
    """The trade /sua is about: `trade` only when `coin` leaves exactly one."""
    from toolkit.scan import find_symbol

    trades = real.list(("PENDING", "OPEN"))
    if coin:
        symbol = find_symbol(coin, {t.symbol for t in trades})
        trades = [t for t in trades if t.symbol == symbol]
        if not trades:
            return Refused(404, "trade_not_found", "Coin này không có lệnh real nào đang mở hoặc chờ khớp. "
                                                    "Gõ /lenh để xem danh sách.").response
        if len(trades) == 1:
            return JSONResponse({"trade": _json(trades[0]), "message": edit_prompt(trades[0], cfg.risk.risk_per_trade_usd)})
    return {"message": edit_choice(trades)}


@router.get("/real-trades/{trade_id}/message")
def show_trade(trade_id: int, real: RealTradeStore = Depends(get_real_store),
               fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    """A trade that ended since the list was sent answers with its result."""
    def work():
        trade = get_trade(real, trade_id)
        if trade.status not in ("PENDING", "OPEN"):
            return answer_with(trade)
        message = detail_message(trade, price_or_none(fetch, trade.symbol), utc_now())
        return JSONResponse({"trade": _json(trade), "message": message})

    return handled(work)


@router.get("/signals/{signal_id}/edit-prompt")
def signal_edit_prompt(signal_id: int, store: SignalStore = Depends(get_store)):
    return handled(lambda: JSONResponse(
        {"message": edit_prompt(_signal(store, signal_id), cfg.risk.risk_per_trade_usd)}))


@router.get("/real-trades/{trade_id}/edit-prompt")
def trade_edit_prompt(trade_id: int, real: RealTradeStore = Depends(get_real_store)):
    return handled(lambda: JSONResponse(
        {"message": edit_prompt(get_trade(real, trade_id), cfg.risk.risk_per_trade_usd)}))


@router.post("/telegram-messages", status_code=201)
def link_message(payload: TelegramMessagePayload, real: RealTradeStore = Depends(get_real_store)):
    real.link_message(os.environ["TELEGRAM_CHAT_ID"], payload.message_id, payload.signal_id, payload.real_trade_id)
    return {"linked": True}


@router.get("/telegram-messages/{message_id}")
def find_message(message_id: int, real: RealTradeStore = Depends(get_real_store)):
    signal_id, trade_id = real.find_message(os.environ["TELEGRAM_CHAT_ID"], message_id)
    if signal_id is None and trade_id is None:
        return Refused(404, "unknown_message", "Tin này không thuộc lệnh nào.").response
    return {"signal_id": signal_id, "real_trade_id": trade_id}
