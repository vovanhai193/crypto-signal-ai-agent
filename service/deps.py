"""FastAPI dependencies shared by the routes (service/app.py, service/real_api.py).
Tests override these functions, wherever they import them from."""

from __future__ import annotations

import hmac
import os
from datetime import datetime
from functools import lru_cache
from typing import Callable

from fastapi import Header, HTTPException

from service.store import SignalStore
from shared.config import load_config

cfg = load_config()


@lru_cache(maxsize=8)
def _store_at(database_url: str) -> SignalStore:
    return SignalStore(database_url)


def get_store() -> SignalStore:
    """One store, and so one connection pool, for the life of the process."""
    return _store_at(os.environ["DATABASE_URL"])


def get_live_price(symbol: str) -> float:
    """Real implementation: current ticker price for `symbol`, Binance public API."""
    from toolkit.binance_client import make_exchange

    ticker = make_exchange().fetch_ticker(symbol)
    return float(ticker["last"])


def get_price_fetcher() -> Callable[[str], float]:
    """FastAPI dependency producing the live-price function.

    A level of indirection around get_live_price (rather than Depends(get_live_price)
    directly) because the callable needs a dynamic argument (the symbol, known only
    once the body is parsed) that Depends() cannot supply on its own. Tests override
    this factory, not get_live_price itself, so app.dependency_overrides is the only
    place behavior is ever swapped — production code never reads it.
    """
    return get_live_price


def get_live_symbols() -> set[str]:
    """Every market of Binance USDT-M futures, to recognise a typed coin."""
    from toolkit.binance_client import make_exchange

    exchange = make_exchange()
    exchange.timeout = 8000  # ms: someone is waiting for the answer
    return set(exchange.load_markets())


def get_symbols_reader() -> Callable[[], set[str]]:
    return get_live_symbols


def get_live_funding(symbol: str, start: datetime, end: datetime) -> list:
    """Real implementation: the funding history of a trade, Binance public API."""
    from service.costs import fetch_funding
    from toolkit.binance_client import make_exchange

    exchange = make_exchange()
    exchange.timeout = 5000  # ms: a button press is waiting, and the tracker tries again anyway
    return fetch_funding(exchange, symbol, start, end)


def get_funding_fetcher() -> Callable[[str, datetime, datetime], list]:
    """Same indirection as get_price_fetcher."""
    return get_live_funding


def require_api_token(authorization: str = Header(None)) -> None:
    expected_token = os.environ.get("SIGNAL_API_TOKEN", "")
    if not expected_token:
        # An empty/unset token must never be treated as "no auth required" —
        # `Authorization: Bearer ` (empty) would otherwise satisfy a naive
        # `f"Bearer {expected_token}"` comparison. Fail loudly instead.
        raise RuntimeError(
            "SIGNAL_API_TOKEN is unset or empty — refusing to authenticate any request."
        )
    expected = f"Bearer {expected_token}"
    if not hmac.compare_digest((authorization or "").encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="invalid or missing token")
