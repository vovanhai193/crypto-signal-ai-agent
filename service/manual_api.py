"""Routes of the trades the trader types in (/vao) and of closing by coin
(/dong), called by the bot container. As in service/real_api.py: rules in
service/real_trades.py, words in service/real_messages.py."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse

from service import real_trades as rules
from service.deps import (cfg, get_funding_fetcher, get_price_fetcher, get_store, get_symbols_reader,
                          require_api_token)
from service.held_review import get_signal_reader, start_entry_review
from service.real_api import (answer_with, change_with, handled, utc_now, live_price, price_or_none, Refused, get_trade,
                              close_trade, get_real_store)
from service.real_messages import close_choice, detail_message
from service.real_store import ActiveTradeExists, RealTradeStore
from service.real_trades import Edit
from service.sizing import plain_number
from service.store import SignalStore
from shared.schemas import CloseCoinPayload, ManualTradePayload, PricePayload
from toolkit.scan import find_symbol

router = APIRouter(dependencies=[Depends(require_api_token)])


def _same_coin(real: RealTradeStore, trade) -> list[str]:
    others = [t for t in real.list(("PENDING", "OPEN")) if t.symbol == trade.symbol and t.id != trade.id]
    if not others:
        return []
    what = ", ".join(f"{t.direction} {'đang mở' if t.status == 'OPEN' else 'chờ khớp'}" for t in others)
    return [f"Coin này đã có lệnh real {what}. Trên Binance chúng có thể gộp thành một vị thế"]


@router.post("/real-trades")
def type_trade(payload: ManualTradePayload, tasks: BackgroundTasks, store: SignalStore = Depends(get_store),
               real: RealTradeStore = Depends(get_real_store), fetch: Callable[[str], float] = Depends(get_price_fetcher),
               symbols: Callable[[], set[str]] = Depends(get_symbols_reader),
               read: Callable = Depends(get_signal_reader)):
    def work():
        if not cfg.real.enabled:
            raise Refused(409, "real_disabled", "Tính năng theo dõi lệnh thật đang tắt.")
        known = real.by_source(payload.message_id)
        if known is not None:  # Telegram delivered the message again
            return answer_with(known)
        try:
            symbol = find_symbol(payload.coin, symbols())
        except Exception as exc:
            raise Refused(503, "markets_unavailable", "Chưa hỏi được Binance, bạn thử lại sau ít phút.") from exc
        if symbol is None:
            raise Refused(404, "unknown_coin", f"Binance Futures không có coin {payload.coin.upper()}.")
        price = live_price(fetch, symbol)
        edit = Edit(**payload.model_dump(exclude={"coin", "direction", "message_id"}))
        try:
            trade = real.create(**rules.draft(symbol, payload.direction.value, edit, price, cfg, utc_now(), payload.message_id))
        except ActiveTradeExists:  # both deliveries at once: the other one was first
            return answer_with(get_trade(real, real.by_source(payload.message_id).id))
        refused = start_entry_review(trade, price, tasks, store, real, read)
        if refused is None:
            about = dict(review="AI đang đọc chart, có kết quả sau khoảng 1 phút.", reading=True)
        else:
            about = dict(review=f"Chưa review được: {refused}")
        return answer_with(trade, 201, _same_coin(real, trade), price=price, **about)

    return handled(work)


@router.post("/real-trades/{trade_id}/enter")
def enter_trade(trade_id: int, real: RealTradeStore = Depends(get_real_store),
                fetch: Callable[[str], float] = Depends(get_price_fetcher)):
    def work():
        if not cfg.real.enabled:
            raise Refused(409, "real_disabled", "Tính năng theo dõi lệnh thật đang tắt.")
        trade = get_trade(real, trade_id)
        if trade.status in ("PENDING", "OPEN"):  # a double tap
            return answer_with(trade)
        price, notes = live_price(fetch, trade.symbol), []

        def compute(t):
            if t.status in ("PENDING", "OPEN"):
                return None
            review = real.entry_review_for(t)
            values = rules.enter(t, price, cfg, utc_now(), review.id if review else None)
            notes[:] = _same_coin(real, t)
            reviewed = review.entry if review else t.entry
            if t.market_entry and (r := rules.drift_r(t, reviewed, price)) >= cfg.real.manual.drift_warn_r:
                notes.append(f"Giá đã lệch {r:.2f}R so với {'lúc review' if review else 'lúc gõ lệnh'} "
                             f"({plain_number(reviewed)} → {plain_number(price)})")
            return values

        return change_with(real, trade_id, compute, lambda t: answer_with(t, notes=notes))

    return handled(work)


@router.post("/real-trades/{trade_id}/skip")
def skip_trade(trade_id: int, real: RealTradeStore = Depends(get_real_store)):
    def compute(t):
        if t.status == "SKIPPED":
            return None
        review = real.entry_review_for(t)
        return rules.skip_draft(t, review.id if review else None)

    return handled(lambda: change_with(real, trade_id, compute))


@router.post("/real-trades/close")
def close_coin(payload: CloseCoinPayload, real: RealTradeStore = Depends(get_real_store),
               fetch: Callable[[str], float] = Depends(get_price_fetcher),
               funding: Callable = Depends(get_funding_fetcher)):
    """/dong. Only ever closes when `coin` leaves exactly one open trade."""
    trades = real.list(("OPEN",))
    if payload.coin:
        waiting = real.list(("PENDING",))
        symbol = find_symbol(payload.coin, {t.symbol for t in [*trades, *waiting]})
        trades, waiting = [t for t in trades if t.symbol == symbol], [t for t in waiting if t.symbol == symbol]
        if len(trades) == 1:
            return close_trade(trades[0].id, PricePayload(price=payload.price), real, fetch, funding)
        if not trades and waiting:
            message = detail_message(waiting[0], price_or_none(fetch, symbol), utc_now())
            message["text"] += "\n\nLệnh này chưa khớp nên chưa có gì để đóng. Không muốn vào nữa thì bấm Huỷ."
            return JSONResponse({"trade": {"id": waiting[0].id}, "message": message})
        if not trades:
            return Refused(404, "trade_not_found", "Coin này không có lệnh real nào đang mở. Gõ /lenh để xem danh sách.").response
        if payload.price is not None:
            return Refused(409, "several_trades", f"Coin này có {len(trades)} lệnh đang mở. Gõ /lenh, bấm coin, rồi trả lời vào "
                                                   f"tin của lệnh muốn đóng: đóng {plain_number(payload.price)}").response
    symbols = sorted({t.symbol for t in trades})
    with ThreadPoolExecutor(max_workers=4) as pool:
        prices = dict(zip(symbols, pool.map(lambda s: price_or_none(fetch, s), symbols)))
    return {"message": close_choice(trades, prices)}
