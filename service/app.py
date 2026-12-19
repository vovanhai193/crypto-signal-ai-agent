"""The signal service — the only place a signal is validated, stored, and
pushed to Telegram.

Agent proposes, this decides. Telegram fires only after validate_signal
accepts; there is no path from an incoming payload to Telegram that skips
validation. Auth is a route-level FastAPI dependency so it is resolved
before the request body is even parsed — an unauthenticated caller never
sees a validation error for the body shape, let alone the store.
"""

from __future__ import annotations

import os
import threading
from typing import Callable, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from loguru import logger

from service.management import Plan, open_r, resolve
from service.sizing import suggested_notional_usdt, suggested_volume
from service.stats import compute_shadow_stats, compute_stats
from service.store import SignalStore
from service.telegram import (
    TELEGRAM_TIMEOUT, format_review_message, format_signal_message, send_error_alert, send_telegram,
)
from service.validate import geometry_errors, geometry_rr, validate_signal
from toolkit.binance_client import _timeframe_to_ms
from shared.config import ConfigError, ManagementConfig, load_config
from shared.schemas import AgentRunPayload, ReviewPayload, ShadowSetupPayload, SignalPayload, SkipReason

cfg = load_config()
app = FastAPI()

# Count-then-save must be atomic: the agent emits from parallel threads, and
# uvicorn runs these sync endpoints in a threadpool — two requests that both
# read "one slot left" before either saves would break max_active_total /
# dedupe. One uvicorn process (service/Dockerfile), so a process lock is
# enough. Network calls (Binance, Telegram) stay outside it.
_SIGNAL_WRITE_LOCK = threading.Lock()


def _expire_hours(cfg, payload: SignalPayload) -> float | None:
    """How long the tracker keeps this signal open (the method's
    expire_after_bars LTF bars), for the Telegram message. None if unknown."""
    try:
        return cfg.resolve_method(payload.method).expire_after_bars * _timeframe_to_ms(payload.ltf) / 3_600_000
    except (ConfigError, ValueError):
        return None


@app.exception_handler(Exception)
def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Global catch-all: any exception a route doesn't handle itself (a bug,
    a DB hiccup) must not leak a raw traceback or drop the connection — and
    since this service's only operator-facing channel is Telegram, a crash
    that nobody is watching the logs for is a crash nobody hears about.
    send_error_alert never raises, so a Telegram outage can't turn this
    handler into a second unhandled exception."""
    logger.exception("Lỗi không xử lý được ở {} {}: {}", request.method, request.url.path, exc)
    send_error_alert(
        f"Service lỗi ở {request.method} {request.url.path}: {type(exc).__name__}: {exc}",
        os.environ.get("TELEGRAM_BOT_TOKEN"),
        os.environ.get("TELEGRAM_CHAT_ID"),
    )
    return JSONResponse(status_code=500, content={"error": "internal_error"})


def get_store() -> SignalStore:
    return SignalStore(os.environ["DATABASE_URL"])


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


def get_ltf_atr(symbol: str, timeframe: str | None = None) -> float:
    """Real implementation: ATR(risk.atr_period) of the signal's LTF (default:
    the active preset's), on closed candles, from Binance public data —
    computed here, never taken from the agent's payload. The timeframe itself
    is checked against the method's preset before this is called."""
    from toolkit.binance_client import fetch_ohlcv, make_exchange
    from toolkit.indicators import atr

    timeframe = timeframe or cfg.timeframes.presets[cfg.timeframes.active].ltf
    candles = fetch_ohlcv(make_exchange(), symbol, timeframe, cfg.risk.atr_period * 10)
    return float(atr(candles, cfg.risk.atr_period).iloc[-1])


def get_atr_fetcher() -> Callable[[str], float]:
    """Same indirection as get_price_fetcher, for the same reason."""
    return get_ltf_atr


def _usable(value: float) -> bool:
    return value > 0 and value != float("inf")  # also False for NaN


def get_telegram_client() -> httpx.Client:
    # Same timeouts as send_telegram's own client: the 5 s httpx default cut
    # off a slow-but-delivered send (then reported, wrongly, as failed).
    return httpx.Client(timeout=TELEGRAM_TIMEOUT)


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
    if authorization != expected:
        raise HTTPException(status_code=401, detail="invalid or missing token")


def _plan_json(payload) -> dict:
    """The management plan stored with a signal/shadow (service/management.py):
    its method's rules, or the legacy ones for a method no longer in config."""
    try:
        rules = cfg.resolve_method(payload.method).management
    except ConfigError:
        rules = ManagementConfig()
    plan = resolve(payload.direction.value, payload.entry, payload.stop_loss, payload.take_profits,
                   rules, payload.invalidation_level)
    return plan.to_json()


def _record_shadow(
    store: SignalStore, payload: ShadowSetupPayload, errors: list | None = None
) -> tuple[int, dict]:
    """Shared by POST /shadow-setups and the REJECTED branch of POST /signals.
    Never notifies anyone. One ACTIVE shadow per (symbol, direction, method),
    and none while a live signal of that method on it is ACTIVE — a setup
    re-found hour after hour is one trade, not many, and counting each would
    inflate the sample."""
    geometry = geometry_errors(payload.direction, payload.entry, payload.stop_loss, payload.take_profits)
    if geometry:
        return 422, {"recorded": False, "errors": geometry}
    live_active = any(
        r.symbol == payload.symbol and r.direction == payload.direction.value and r.method == payload.method
        for r in store.list_open()
    )
    if live_active or store.has_active_shadow(payload.symbol, payload.direction, payload.method):
        return 200, {"duplicate": True}
    rr = geometry_rr(payload.entry, payload.stop_loss, payload.take_profits)
    record = store.save_shadow(payload, rr=rr, errors=errors, management=_plan_json(payload))
    return 201, {"id": record.id}


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/signals", status_code=201, dependencies=[Depends(require_api_token)])
def create_signal(
    payload: SignalPayload,
    store: SignalStore = Depends(get_store),
    price_fetcher: Callable[[str], float] = Depends(get_price_fetcher),
    atr_fetcher: Callable[[str], float] = Depends(get_atr_fetcher),
):
    try:
        method = cfg.resolve_method(payload.method)
    except ConfigError:
        method = None
    method_errors = (
        ["unknown_method"] if method is None
        else ["timeframe_mismatch"] if (payload.htf, payload.ltf) != (method.preset.htf, method.preset.ltf)
        else []
    )
    if method_errors:
        _journal(store, payload, "REJECTED", errors=method_errors)
        return JSONResponse(status_code=422, content={"accepted": False, "errors": method_errors})

    # Per method: an M15 candle_ts on the hour equals an H1 one, and a
    # liquidity-sweep signal is not a repeat of a trend-pullback one. A
    # shadow-mode method never writes `signals`; it dedupes in shadow_signals.
    if method.mode != "shadow":
        existing = store.find_by_candle(payload.symbol, payload.direction, payload.candle_ts, payload.method)
        if existing is not None:
            return JSONResponse(status_code=200, content={"duplicate": True, "id": existing.id})

    try:
        live_price = price_fetcher(payload.symbol)
    except Exception:
        return JSONResponse(
            status_code=503, content={"accepted": False, "errors": ["live_price_unavailable"]}
        )
    if not (live_price > 0) or live_price != live_price:  # non-positive, NaN, or inf guard
        return JSONResponse(
            status_code=503, content={"accepted": False, "errors": ["live_price_unavailable"]}
        )

    try:
        ltf_atr = atr_fetcher(payload.symbol, payload.ltf)
    except Exception:
        ltf_atr = float("nan")
    if not _usable(ltf_atr):
        return JSONResponse(
            status_code=503, content={"accepted": False, "errors": ["live_atr_unavailable"]}
        )

    if method.mode == "shadow":
        return _shadow_mode_signal(store, payload, live_price, ltf_atr)

    with _SIGNAL_WRITE_LOCK:
        result = validate_signal(
            payload, cfg.risk, cfg.signals, live_price, store.list_open_info(), ltf_atr=ltf_atr,
            method_max_active=method.max_active, min_rr=method.min_rr, min_rr_tp2=method.min_rr_tp2,
        )

        if not result.accepted:
            try:
                store.record_agent_run(
                    payload.symbol, payload.method, "REJECTED", errors=result.errors, model=payload.model,
                )
            except Exception:
                logger.exception("record_agent_run (REJECTED) thất bại cho symbol={}", payload.symbol)
            try:
                shadow = ShadowSetupPayload.from_signal(payload, SkipReason.REJECTED_BY_SERVICE)
                if "price_drift_exceeded" in result.errors:
                    # The agent's entry was unreachable when sent — score the
                    # honest counterfactual (entered at market, now) instead. If
                    # live price is already past SL/TP, geometry fails and no
                    # shadow is kept.
                    shadow = shadow.model_copy(update={"entry": live_price})
                _record_shadow(store, shadow, errors=result.errors)
            except Exception:
                logger.exception("record shadow (REJECTED) thất bại cho symbol={}", payload.symbol)
            return JSONResponse(
                status_code=422, content={"accepted": False, "errors": result.errors}
            )

        try:
            record = store.save(payload, management=_plan_json(payload))
        except Exception:
            # Concurrent identical POSTs can both miss find_by_candle above; the
            # unique constraint on (symbol, direction, method, candle_ts) is what
            # actually prevents a double-fire under a race, not this check-then-insert.
            existing = store.find_by_candle(payload.symbol, payload.direction, payload.candle_ts, payload.method)
            if existing is not None:
                return JSONResponse(status_code=200, content={"duplicate": True, "id": existing.id})
            raise

    try:
        store.record_agent_run(
            payload.symbol, payload.method, "ACCEPTED", signal_id=record.id, model=payload.model,
        )
    except Exception:
        logger.exception("record_agent_run (ACCEPTED) thất bại cho signal id={}", record.id)

    telegram_client = get_telegram_client()
    bot_token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    message_id = send_telegram(
        format_signal_message(payload, cfg.risk.risk_per_trade_usd, Plan.from_json(record.management),
                              expire_hours=_expire_hours(cfg, payload)),
        bot_token,
        chat_id,
        client=telegram_client,
    )
    notified = message_id is not None
    if not notified:
        # The main push (HTML, full signal body) failed — try a short
        # plain-text fallback on the same bot/chat so a silently-dropped
        # notification doesn't rely solely on someone polling
        # telegram_notified later. Most real failures here are a malformed
        # HTML body or a transient blip, not the bot itself being dead, so
        # this plain-text retry has real odds of getting through.
        send_error_alert(
            f"Không gửi được thông báo tín hiệu {payload.symbol} {payload.direction.value} "
            f"(id={record.id}) — xem log service để biết chi tiết.",
            bot_token,
            chat_id,
            client=telegram_client,
        )
    try:
        store.mark_notified(record.id, notified, message_id=message_id or None)
    except Exception:
        logger.exception("mark_notified thất bại cho signal id={}", record.id)
    return {"accepted": True, "id": record.id, "notified": notified}


def _journal(store: SignalStore, payload: SignalPayload, outcome: str, **kw) -> None:
    try:
        store.record_agent_run(payload.symbol, payload.method, outcome, model=payload.model, **kw)
    except Exception:
        logger.exception("record_agent_run ({}) thất bại cho symbol={}", outcome, payload.symbol)


def _shadow_mode_signal(store: SignalStore, payload: SignalPayload, live_price: float, ltf_atr: float):
    """A method in `mode: shadow`: the same guardrail checks as a live signal,
    minus the live caps/dedupe (it takes no slot), then stored as a shadow
    setup — scored by the tracker, never sent to Telegram."""
    method = cfg.resolve_method(payload.method)
    result = validate_signal(payload, cfg.risk, cfg.signals, live_price, [], ltf_atr=ltf_atr,
                             min_rr=method.min_rr, min_rr_tp2=method.min_rr_tp2)
    skip = SkipReason.METHOD_SHADOW_MODE if result.accepted else SkipReason.REJECTED_BY_SERVICE
    shadow = ShadowSetupPayload.from_signal(payload, skip)
    if "price_drift_exceeded" in result.errors:
        shadow = shadow.model_copy(update={"entry": live_price})  # see the REJECTED branch below
    status, body = _record_shadow(store, shadow, errors=result.errors or None)
    _journal(store, payload, "SHADOW" if result.accepted else "REJECTED", errors=result.errors or None,
             summary=f"mode=shadow, shadow={body}")
    if not result.accepted:
        return JSONResponse(status_code=422, content={"accepted": False, "errors": result.errors, "shadow": body})
    return JSONResponse(status_code=201 if status == 201 else 200,
                        content={"accepted": True, "mode": "shadow", "shadow": body, "notified": False})


@app.post("/signals/{signal_id}/review", dependencies=[Depends(require_api_token)])
def review_signal(signal_id: int, payload: ReviewPayload, store: SignalStore = Depends(get_store)):
    """Store the Trade Reviewer's verdict on a signal (once) and send it as a
    reply to the signal's Telegram message. Advisory only: the signal itself
    is never changed. FAILED reviews are stored, not sent."""
    status = store.set_review(signal_id, payload.model_dump(mode="json"), payload.verdict)
    if status == "missing":
        return JSONResponse(status_code=404, content={"stored": False, "errors": ["signal_not_found"]})
    if status == "exists":
        return JSONResponse(status_code=409, content={"stored": False, "errors": ["already_reviewed"]})
    notified = False
    if payload.verdict != "FAILED":
        record = store.get(signal_id)
        message_id = send_telegram(
            format_review_message(record, payload),
            os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"],
            client=get_telegram_client(), reply_to=record.telegram_message_id,
        )
        notified = message_id is not None
    return {"stored": True, "notified": notified}


@app.post("/agent-runs", status_code=201, dependencies=[Depends(require_api_token)])
def create_agent_run(payload: AgentRunPayload, store: SignalStore = Depends(get_store)):
    record = store.record_agent_run(
        payload.symbol, payload.method, "NO_SETUP", summary=payload.summary, model=payload.model,
    )
    return {"id": record.id}


@app.post("/shadow-setups", status_code=201, dependencies=[Depends(require_api_token)])
def create_shadow_setup(payload: ShadowSetupPayload, store: SignalStore = Depends(get_store)):
    with _SIGNAL_WRITE_LOCK:
        status_code, body = _record_shadow(store, payload)
    return JSONResponse(status_code=status_code, content=body)


@app.get("/signals", dependencies=[Depends(require_api_token)])
def list_signals(store: SignalStore = Depends(get_store)):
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
            "model": r.model,
            "mfe_r": r.mfe_r,
            "mae_r": r.mae_r,
            "last_price": r.last_price,
            "current_r": open_r(r, r.last_price, ManagementConfig()),
            "price_at": r.price_at.isoformat() if r.price_at else None,
            "tp1_hit_at": r.tp1_hit_at.isoformat() if r.tp1_hit_at else None,
            "be_hit_at": r.be_hit_at.isoformat() if r.be_hit_at else None,
            "partials_hit": r.partials_hit,
            "quality_tier": r.quality_tier,
            "invalidation_level": r.invalidation_level,
            "fib_zone": r.fib_zone,
            "zone_type": r.zone_type,
            "review_verdict": r.review_verdict,
            "management": r.management,
            "suggested_volume": suggested_volume(r.entry, r.stop_loss, cfg.risk.risk_per_trade_usd),
            "suggested_volume_usdt": suggested_notional_usdt(
                r.entry, r.stop_loss, cfg.risk.risk_per_trade_usd
            ),
        }
        for r in store.list_open()
    ]


@app.get("/agent-runs", dependencies=[Depends(require_api_token)])
def list_agent_runs(
    method: str | None = None,
    symbol: str | None = None,
    limit: int = 20,
    store: SignalStore = Depends(get_store),
):
    return [
        {
            "id": r.id,
            "symbol": r.symbol,
            "method": r.method,
            "outcome": r.outcome,
            "signal_id": r.signal_id,
            "errors": r.errors,
            "summary": r.summary,
            "ran_at": r.ran_at.isoformat(),
            "model": r.model,
        }
        for r in store.list_agent_runs(symbol=symbol, method=method, limit=limit)
    ]


@app.get("/stats", dependencies=[Depends(require_api_token)])
def get_stats(
    method: str | None = None,
    symbol: str | None = None,
    direction: str | None = None,
    source: Literal["live", "shadow"] = "live",
    store: SignalStore = Depends(get_store),
):
    # Default is live: the agent's get_setup_history never passes `source`,
    # so shadow outcomes stay a tool for the human tuning SKILL.md.
    records = store.list_all() if source == "live" else store.list_all_shadows()
    if method is not None:
        records = [r for r in records if r.method == method]
    if symbol is not None:
        records = [r for r in records if r.symbol == symbol]
    if direction is not None:
        records = [r for r in records if r.direction == direction]
    stats = compute_shadow_stats(records) if source == "shadow" else compute_stats(records)
    return stats
