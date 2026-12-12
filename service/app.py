"""The signal service — the only place a signal is validated, stored, and
pushed to Telegram.

Agent proposes, this decides. Telegram fires only after validate_signal
accepts; there is no path from an incoming payload to Telegram that skips
validation.
"""

from __future__ import annotations

import os

import httpx
from fastapi import FastAPI, Header, HTTPException

from service.store import SignalStore
from service.telegram import format_signal_message, send_telegram_message
from service.validate import validate_signal
from shared.config import load_config
from shared.schemas import SignalPayload

cfg = load_config()
app = FastAPI()


def get_store() -> SignalStore:
    return SignalStore(os.environ["DATABASE_URL"])


def get_live_price(symbol: str) -> float:
    from toolkit.binance_client import make_exchange

    ticker = make_exchange().fetch_ticker(symbol)
    return float(ticker["last"])


def get_telegram_client() -> httpx.Client:
    return httpx.Client()


def require_api_token(authorization: str = Header(None)) -> None:
    expected = f"Bearer {os.environ['SIGNAL_API_TOKEN']}"
    if authorization != expected:
        raise HTTPException(status_code=401, detail="invalid or missing token")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/signals", status_code=201)
def create_signal(
    payload: SignalPayload,
    _auth: None = Header(default=None, include_in_schema=False),
    authorization: str = Header(None),
):
    require_api_token(authorization)

    # Resolved through app.dependency_overrides rather than FastAPI's Depends()
    # machinery, because get_live_price takes a dynamic argument (the symbol
    # from the parsed body) that isn't available as a path/query param.
    store_factory = app.dependency_overrides.get(get_store, get_store)
    live_price_fn = app.dependency_overrides.get(get_live_price, get_live_price)
    store = store_factory()

    existing = store.find_by_candle(payload.symbol, payload.direction, payload.candle_ts)
    if existing is not None:
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=200, content={"duplicate": True, "id": existing.id})

    live_price = live_price_fn(payload.symbol)
    result = validate_signal(payload, cfg.risk, cfg.signals, live_price, store.list_open_info())

    if not result.accepted:
        from fastapi.responses import JSONResponse

        return JSONResponse(
            status_code=422, content={"accepted": False, "errors": result.errors}
        )

    record = store.save(payload)
    telegram_client = get_telegram_client()
    send_telegram_message(
        format_signal_message(payload),
        os.environ["TELEGRAM_BOT_TOKEN"],
        os.environ["TELEGRAM_CHAT_ID"],
        client=telegram_client,
    )
    return {"accepted": True, "id": record.id}


@app.get("/signals")
def list_signals():
    store_factory = app.dependency_overrides.get(get_store, get_store)
    store = store_factory()
    return [
        {
            "id": r.id,
            "symbol": r.symbol,
            "direction": r.direction,
            "entry": r.entry,
            "stop_loss": r.stop_loss,
            "take_profits": r.take_profits,
            "rr": r.rr,
            "confidence": r.confidence,
            "reasons": r.reasons,
            "method": r.method,
            "htf": r.htf,
            "ltf": r.ltf,
            "candle_ts": r.candle_ts,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in store.list_open()
    ]
