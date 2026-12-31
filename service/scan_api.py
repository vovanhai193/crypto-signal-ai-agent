"""Routes of /scan: the agent stores what each scan saw, the bot reads it back
in words (service/scan_messages.py). Reads the market, decides nothing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from loguru import logger

from service.deps import cfg, get_price_fetcher, get_store, require_api_token
from service.scan_messages import coin_message, fate, next_run, scan_message, stage, wave_stage
from service.store import SignalStore
from shared.schemas import ScanPayload

router = APIRouter(dependencies=[Depends(require_api_token)])
_TREND, _SWEEP, _WAVE = "trend-pullback", "liquidity-sweep", "wave-pullback"


def scan_now(coin: str) -> dict | None:
    from toolkit.scan import scan_coin

    return scan_coin(coin)


def get_coin_scanner() -> Callable[[str], dict | None]:
    """Same indirection as deps.get_price_fetcher."""
    return scan_now


@router.post("/scans", status_code=201)
def store_scan(payload: ScanPayload, store: SignalStore = Depends(get_store)):
    return {"id": store.record_scan(payload.method, payload.found, payload.coins)}


def _fates(store: SignalStore, views: list[tuple[str, dict]]) -> dict[tuple[str, str], str]:
    """What became of each coin that met every condition, by its candle."""
    return {(method, v["symbol"]): fate(*store.outcome_of(method, v["symbol"], v["direction"], v["candle_ts"]))
            for method, v in views if v.get("direction") and all(v["checks"].values())}


@router.get("/scan")
def scan(coin: str | None = None, store: SignalStore = Depends(get_store),
         fetch: Callable[[str], float] = Depends(get_price_fetcher), read: Callable = Depends(get_coin_scanner)):
    trend = store.latest_scan(_TREND)
    return _one(coin, trend, store, read) if coin else _all(trend, store, fetch)


def _all(trend, store: SignalStore, fetch):
    sweep, wave = store.latest_scan(_SWEEP), store.latest_scan(_WAVE)
    views = [(run.method, v) for run in (trend, sweep, wave) if run for v in run.coins if v.get("direction")]
    priced = sorted({v["symbol"] for method, v in views if method == _SWEEP
                     or (wave_stage if method == _WAVE else stage)(v) != "FAR"})

    def price(symbol: str) -> float | None:
        try:
            return float(fetch(symbol))
        except Exception as exc:
            logger.warning("price of {} for /scan failed: {!r}", symbol, exc)
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        prices = dict(zip(priced, pool.map(price, priced)))
    now = datetime.now(timezone.utc)
    runs = {m: next_run(cfg.method.methods[m].cron, now) for m in (_TREND, _SWEEP, _WAVE) if m in cfg.method.methods}
    return {"message": scan_message(trend, sweep, prices, _fates(store, views), now, cfg.liquidity.weekdays_only, runs, wave)}


def _one(coin: str, trend, store: SignalStore, read):
    try:
        found = read(coin)
    except Exception as exc:
        logger.warning("/scan of one coin failed: {!r}", exc)
        found = {"symbol": None, "views": {}}
    if found is None:
        return JSONResponse(status_code=404, content={
            "errors": ["unknown_coin"], "message": "Không thấy coin này trên Binance Futures. Ví dụ: /scan SOL"})
    if not found["views"]:
        return JSONResponse(status_code=503, content={
            "errors": ["market_data_unavailable"], "message": "Chưa lấy được dữ liệu của coin này, bạn thử lại sau ít phút."})
    symbol, views = found["symbol"], found["views"]
    active = [s for s in store.list_all("ACTIVE") if s.symbol == symbol]
    scanned = trend is None or any(v["symbol"] == symbol for v in trend.coins)
    return {"message": coin_message(symbol, views, _fates(store, list(views.items())), scanned, active,
                                    datetime.now(timezone.utc))}
