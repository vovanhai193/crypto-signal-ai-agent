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
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Literal

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.exc import IntegrityError

from service.alerts import alert_once_a_day
from service.deps import cfg, get_price_fetcher, get_store, require_api_token
from service.desk import blocked_by, week_start
from service.held_review import router as held_review_router
from service.management import open_r, plan_for, resolve
from service.open_signals import router as open_signals_router
from service.manual_api import router as manual_router
from service.real_api import router as real_router
from service.scan_api import router as scan_router
from service.real_messages import binance_button, signal_keyboard
from service.real_stats import choice_stats, compute_real_stats, typed_by_review
from service.real_store import RealTradeStore
from service.repeat import compare_repeat
from service.sizing import suggested_notional_usdt, suggested_volume
from service.report import router as report_router
from service.shadow_view import router as shadow_view_router, view_button
from service.stats import compute_shadow_stats, compute_stats
from service.store import SignalStore
from service.telegram import (
    format_review_brief, format_review_message, format_signal_message, format_watch_note, review_button, send_error_alert,
    send_signal, send_telegram,
)
from service.validate import geometry_errors, geometry_rr, validate_signal
from shared.config import ConfigError, ManagementConfig
from shared.schemas import AgentRunPayload, ReviewPayload, ShadowSetupPayload, SignalPayload, SkipReason
from toolkit.binance_client import timeframe_to_ms

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # docs/api.md
app.include_router(real_router)
app.include_router(manual_router)
app.include_router(scan_router)
app.include_router(held_review_router)
app.include_router(open_signals_router)
app.include_router(shadow_view_router)
app.include_router(report_router)

# Count-then-save must be atomic: the agent emits from parallel threads, and
# uvicorn runs these sync endpoints in a threadpool — two requests that both
# read "one slot left" before either saves would break max_active_total /
# dedupe. One uvicorn process (service/Dockerfile), so a process lock is
# enough. Network calls (Binance, Telegram) stay outside it.
_SIGNAL_WRITE_LOCK = threading.Lock()
# Errors that make a shadow of the setup meaningless: the tracker counts from
# its candle and scores to its last target.
_UNSCORABLE = {"stale_candle", "take_profits_not_in_order"}
_ALERTS = Path(tempfile.gettempdir()) / "service_alerts.json"  # kinds of error told today; lost with the container


@app.exception_handler(Exception)
def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Global catch-all: any exception a route doesn't handle itself (a bug,
    a DB hiccup) must not leak a raw traceback or drop the connection — and
    since this service's only operator-facing channel is Telegram, a crash
    that nobody is watching the logs for is a crash nobody hears about.
    send_error_alert never raises, so a Telegram outage can't turn this
    handler into a second unhandled exception."""
    logger.exception("Lỗi không xử lý được ở {} {}: {}", request.method, request.url.path, exc)
    path = getattr(request.scope.get("route"), "path", request.url.path)
    alert_once_a_day(
        f"service {request.method} {path} {type(exc).__name__}",
        f"Hệ thống gặp lỗi khi xử lý {request.method} {path} ({type(exc).__name__}). "
        "Chi tiết ở log của service. Lỗi này lặp lại trong hôm nay thì không báo nữa.",
        os.environ.get("TELEGRAM_BOT_TOKEN"),
        os.environ.get("TELEGRAM_CHAT_ID"),
        _ALERTS,
    )
    return JSONResponse(status_code=500, content={"error": "internal_error"})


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


def draw_signal_chart(payload: SignalPayload, signal_id: int) -> bytes:
    from toolkit.binance_client import make_exchange
    from toolkit.chart import signal_chart

    plan = resolve(payload.direction.value, payload.entry, payload.stop_loss, payload.take_profits,
                   cfg.resolve_method(payload.method).management)
    return signal_chart(make_exchange(), payload, signal_id, stop_moves_at=plan.lock_trigger if plan.no_target else None)


def get_chart_drawer() -> Callable[[SignalPayload, int], bytes]:
    """Same indirection as get_price_fetcher, for the same reason."""
    return draw_signal_chart


def _draw(draw, payload: SignalPayload, signal_id: int) -> bytes | None:
    """The signal's picture; None (never an error) when there is none to draw."""
    if not payload.chart:
        return None
    started = time.monotonic()
    try:
        photo = draw(payload, signal_id)
    except Exception:
        logger.exception("chart of signal id={} not drawn, sent without it", signal_id)
        return None
    logger.info("chart of signal id={} drawn in {:.1f}s", signal_id, time.monotonic() - started)
    return photo


def _usable(value: float) -> bool:
    return value > 0 and value != float("inf")  # also False for NaN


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
    store: SignalStore, payload: ShadowSetupPayload, errors: list | None = None, again: bool = False,
) -> tuple[int, dict]:
    """Shared by POST /shadow-setups and the REJECTED branch of POST /signals.
    Never notifies anyone. One ACTIVE shadow per (symbol, direction, method),
    and none while a live signal of that method on it is ACTIVE — a setup
    re-found hour after hour is one trade, not many, and counting each would
    inflate the sample. `again`: store it next to an ACTIVE shadow."""
    geometry = geometry_errors(payload.direction, payload.entry, payload.stop_loss, payload.take_profits)
    if geometry:
        return 422, {"recorded": False, "errors": geometry}
    live_active = any(
        r.symbol == payload.symbol and r.direction == payload.direction.value and r.method == payload.method
        for r in store.list_open()
    )
    if not again and (live_active or store.has_active_shadow(payload.symbol, payload.direction, payload.method)):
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
    draw_chart: Callable[[SignalPayload, int], bytes] = Depends(get_chart_drawer),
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
    if not _usable(live_price):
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
        decided = _decide(store, payload, method, live_price, ltf_atr)
    if isinstance(decided, JSONResponse):
        return decided
    record, repeat = decided
    _journal(store, payload, "ACCEPTED", signal_id=record.id)
    notified = _announce(store, payload, record, repeat, method, draw_chart)
    return {"accepted": True, "id": record.id, "notified": notified}


def _decide(store: SignalStore, payload: SignalPayload, method, live_price: float, ltf_atr: float):
    """(the stored signal, the open one it repeats or None), or the answer for
    one that is not sent. Inside _SIGNAL_WRITE_LOCK: it counts, then saves."""
    result = validate_signal(
        payload, cfg.risk, cfg.signals, live_price, store.list_open_info(), ltf_atr=ltf_atr,
        method_max_active=method.max_active, min_rr=method.min_rr, min_rr_tp2=method.min_rr_tp2,
        dedupe_hours=method.dedupe_hours, ltf_ms=timeframe_to_ms(payload.ltf),
    )
    repeat = compare_repeat(payload, store.list_open(), method.repeat_by)

    if not result.accepted:
        return _reject(store, payload, result.errors, repeat, live_price)

    if repeat is not None and not repeat.better:
        return _hold_back(store, payload, SkipReason.REPEAT_NOT_BETTER)

    held_back = _desk(store, payload)
    if held_back is not None:
        return held_back

    try:
        return store.save(payload, management=_plan_json(payload)), repeat
    except IntegrityError:
        # Concurrent identical POSTs can both miss find_by_candle above; the
        # unique constraint on (symbol, direction, method, candle_ts) is what
        # actually prevents a double-fire under a race, not this check-then-insert.
        existing = store.find_by_candle(payload.symbol, payload.direction, payload.candle_ts, payload.method)
        if existing is not None:
            return JSONResponse(status_code=200, content={"duplicate": True, "id": existing.id})
        raise


def _reject(store: SignalStore, payload: SignalPayload, errors: list[str], repeat, live_price: float) -> JSONResponse:
    """422, journaled, and scored as a shadow where that means something."""
    _journal(store, payload, "REJECTED", errors=errors)
    answer = JSONResponse(status_code=422, content={"accepted": False, "errors": errors})
    if _UNSCORABLE & set(errors):
        return answer
    try:
        if repeat is not None and repeat.better and errors == ["duplicate_recent_signal"]:
            # Only its timing is wrong: scored, to judge dedupe_hours.
            _record_held(store, payload, SkipReason.REPEAT_TOO_SOON, errors=errors)
            return answer
        shadow = ShadowSetupPayload.from_signal(payload, SkipReason.REJECTED_BY_SERVICE)
        if "price_drift_exceeded" in errors:
            # The agent's entry was unreachable when sent — score the
            # honest counterfactual (entered at market, now) instead. If
            # live price is already past SL/TP, geometry fails and no
            # shadow is kept.
            shadow = shadow.model_copy(update={"entry": live_price})
        _record_shadow(store, shadow, errors=errors)
    except Exception:
        logger.exception("record shadow (REJECTED) thất bại cho symbol={}", payload.symbol)
    return answer


def _announce(store: SignalStore, payload: SignalPayload, record, repeat, method, draw_chart) -> bool:
    """Send an accepted signal to Telegram; whether it arrived."""
    bot_token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    message_id = send_signal(
        format_signal_message(payload, cfg.risk.risk_per_trade_usd, signal_id=record.id, repeat=repeat,
                              # Shown only where it ranks setups; trend-pullback's own grade does not.
                              show_confidence=method.repeat_by == "confidence", plan=plan_for(record, ManagementConfig())),
        _draw(draw_chart, payload, record.id),
        bot_token,
        chat_id,
        # Own buttons only where someone can press them: the bot answers
        # nobody but TELEGRAM_OWNER_ID.
        reply_markup=signal_keyboard(record.id, payload.symbol,
                                     can_enter=cfg.real.enabled and bool(os.environ.get("TELEGRAM_OWNER_ID"))),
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
            f"Có tín hiệu {payload.symbol.split('/')[0]} {payload.direction.value} (#{record.id}) nhưng không gửi được tin. "
            "Gõ /tinhieu để xem.",
            bot_token,
            chat_id,
        )
    try:
        store.mark_notified(record.id, notified, message_id=message_id or None)
    except Exception:
        logger.exception("mark_notified thất bại cho signal id={}", record.id)
    return notified


def _journal(store: SignalStore, payload: SignalPayload, outcome: str, **kw) -> None:
    try:
        store.record_agent_run(payload.symbol, payload.method, outcome, model=payload.model, **kw)
    except Exception:
        logger.exception("record_agent_run ({}) thất bại cho symbol={}", outcome, payload.symbol)


def _send_watch_note(payload: SignalPayload | ShadowSetupPayload, shadow_id: int) -> bool:
    """The THEO DÕI message of a newly stored shadow, when its method has
    `shadow_watch` and code wrote a note. Best effort."""
    try:
        method = cfg.resolve_method(payload.method)
    except ConfigError:
        return False
    if not method.shadow_watch or not payload.watch_note:
        return False
    # Only the bot reads a press, and it does not run without an owner.
    view = [[view_button(shadow_id)]] if os.environ.get("TELEGRAM_OWNER_ID") else []
    try:
        return send_telegram(format_watch_note(payload), os.environ["TELEGRAM_BOT_TOKEN"],
                             os.environ["TELEGRAM_CHAT_ID"],
                             reply_markup={"inline_keyboard": [*view, [binance_button(payload.symbol)]]}) is not None
    except Exception:
        logger.exception("tin THEO DÕI thất bại cho symbol={}", payload.symbol)
        return False


def _open_shadow_of(store: SignalStore, payload: SignalPayload, reason: SkipReason) -> bool:
    return any((s.symbol, s.direction, s.method, s.skip_reason)
               == (payload.symbol, payload.direction.value, payload.method, reason.value)
               for s in store.list_open_shadows())


def _open_of(records, payload) -> list:
    return [s for s in records
            if (s.symbol, s.direction, s.method) == (payload.symbol, payload.direction.value, payload.method)]


def _hides_note(store: SignalStore, payload: ShadowSetupPayload) -> bool:
    """One THEO DÕI note a coin and side: an open signal or shadow of the method
    is enough. A setup that only misses the D1 ADX is the strongest of them, so
    only its own kind hides it, not a weaker shadow left open for days."""
    shadows = _open_of(store.list_open_shadows(), payload)
    if payload.skip_reason == SkipReason.D1_ADX_HIGH:
        shadows = [s for s in shadows if s.skip_reason == SkipReason.D1_ADX_HIGH.value]
    return bool(_open_of(store.list_open(), payload) or shadows)


def _beats_open_shadows(store: SignalStore, payload: SignalPayload, reason: SkipReason) -> bool:
    """True when code scored this setup above every open shadow of `reason` of
    its coin, side and method."""
    rivals = [s for s in _open_of(store.list_open_shadows(), payload) if s.skip_reason == reason.value]
    return payload.setup_score is not None and all(
        s.setup_score is not None and payload.setup_score > s.setup_score for s in rivals)


def _shadow_mode_signal(store: SignalStore, payload: SignalPayload, live_price: float, ltf_atr: float):
    """A method in `mode: shadow`: the same guardrail checks as a live signal,
    minus the live caps/dedupe (it takes no slot), then stored as a shadow
    setup — scored by the tracker, never sent as a signal. With
    `shadow_watch`, a newly stored one sends a THEO DÕI note (best effort)."""
    method = cfg.resolve_method(payload.method)
    result = validate_signal(payload, cfg.risk, cfg.signals, live_price, [], ltf_atr=ltf_atr,
                             min_rr=method.min_rr, min_rr_tp2=method.min_rr_tp2, ltf_ms=timeframe_to_ms(payload.ltf))
    skip = SkipReason.METHOD_SHADOW_MODE if result.accepted else SkipReason.REJECTED_BY_SERVICE
    shadow = ShadowSetupPayload.from_signal(payload, skip)
    if "price_drift_exceeded" in result.errors:
        shadow = shadow.model_copy(update={"entry": live_price})  # see _reject
    # A shadow an earlier, weaker candle left open (`low_volume`...) is another
    # setup: it must not hide this one. The same reason twice is one trade,
    # unless this one is better (a stronger zone after a weak one).
    again = result.accepted and (not _open_shadow_of(store, payload, skip) or _beats_open_shadows(store, payload, skip))
    status, body = (422, {"recorded": False}) if _UNSCORABLE & set(result.errors) else \
        _record_shadow(store, shadow, errors=result.errors or None, again=again)
    _journal(store, payload, "SHADOW" if result.accepted else "REJECTED", errors=result.errors or None,
             summary=f"mode=shadow, shadow={body}")
    notified = False
    if result.accepted and status == 201:
        notified = _send_watch_note(payload, body["id"])
    if not result.accepted:
        return JSONResponse(status_code=422, content={"accepted": False, "errors": result.errors, "shadow": body})
    return JSONResponse(status_code=201 if status == 201 else 200,
                        content={"accepted": True, "mode": "shadow", "shadow": body, "notified": notified})


def _desk(store: SignalStore, payload: SignalPayload):
    """None, or the answer for a valid signal the Desk (service/desk.py) holds
    back: scored as a shadow, nobody is told. Inside _SIGNAL_WRITE_LOCK, so
    signals arriving together are counted one after the other."""
    now = datetime.now(timezone.utc)
    since = min(week_start(now), now - timedelta(minutes=cfg.desk.window_minutes))
    open_shadows = store.list_open_shadows()
    reason = blocked_by(payload.symbol, payload.direction.value, payload.method, store.list_created_since(since),
                        open_shadows, cfg.desk, cfg.signals.dedupe_hours, now)
    return None if reason is None else _hold_back(store, payload, reason)


def _record_held(store: SignalStore, payload: SignalPayload, reason: SkipReason, errors: list | None = None) -> dict:
    """The shadow of a signal held back for `reason`, stored even next to an
    open signal or another shadow of the coin, but once per reason."""
    # A shadow an earlier candle left on this coin (`no_confirmation`...) is
    # another setup; only one already held back for the same reason is this one again.
    known = _open_shadow_of(store, payload, reason)
    _, body = _record_shadow(store, ShadowSetupPayload.from_signal(payload, reason), errors=errors, again=not known)
    return body


def _hold_back(store: SignalStore, payload: SignalPayload, reason: SkipReason) -> JSONResponse:
    """Store a valid signal as a shadow of `reason` and tell nobody."""
    body = _record_held(store, payload, reason)
    _journal(store, payload, "SHADOW", summary=f"{reason.value}, shadow={body}")
    return JSONResponse(status_code=201, content={"accepted": True, "mode": "shadow", "held_back": reason.value,
                                                  "shadow": body, "notified": False})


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
            format_review_brief(record, payload),
            os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"],
            reply_to=record.telegram_message_id,
            # Only the bot reads a press, and it does not run without an owner.
            reply_markup=review_button(signal_id) if os.environ.get("TELEGRAM_OWNER_ID") else None,
        )
        notified = message_id is not None
    return {"stored": True, "notified": notified}


@app.get("/signals/{signal_id}/review/message", dependencies=[Depends(require_api_token)])
def show_review(signal_id: int, store: SignalStore = Depends(get_store)):
    """The whole review, for the button under the short one."""
    record = store.get(signal_id)
    try:
        text = format_review_message(record, ReviewPayload(**record.review))
    except Exception:  # none, a failed one, or one of an older reviewer
        return JSONResponse(status_code=404, content={"errors": ["review_not_found"],
                                                      "message": "Không tìm thấy review của tín hiệu này."})
    return {"message": {"text": text, "reply_markup": None}}


@app.post("/agent-runs", status_code=201, dependencies=[Depends(require_api_token)])
def create_agent_run(payload: AgentRunPayload, store: SignalStore = Depends(get_store)):
    record = store.record_agent_run(
        payload.symbol, payload.method, "NO_SETUP", summary=payload.summary, model=payload.model,
    )
    return {"id": record.id}


@app.post("/shadow-setups", status_code=201, dependencies=[Depends(require_api_token)])
def create_shadow_setup(payload: ShadowSetupPayload, store: SignalStore = Depends(get_store)):
    with _SIGNAL_WRITE_LOCK:
        status_code, body = _record_shadow(store, payload, again=bool(payload.watch_note) and not _hides_note(store, payload))
    if status_code == 201 and _send_watch_note(payload, body["id"]):
        body = body | {"notified": True}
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
            "poc_zone": r.poc_zone,
            "zone_type": r.zone_type,
            "pattern": r.pattern,
            "context": r.context,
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
    source: Literal["live", "shadow", "real"] = "live",
    store: SignalStore = Depends(get_store),
):
    # Default is live: the agent's get_setup_history never passes `source`,
    # so shadow outcomes stay a tool for the human tuning SKILL.md.
    records = store.list_all_shadows() if source == "shadow" else store.list_all()
    trades = RealTradeStore(store.engine).list() if source == "real" else []
    for name, wanted in (("method", method), ("symbol", symbol), ("direction", direction)):
        if wanted is not None:
            records = [r for r in records if getattr(r, name) == wanted]
            trades = [t for t in trades if getattr(t, name) == wanted]
    if source == "real":
        return {"trades": compute_real_stats(trades, cfg.signals.min_win_r),
                "choice": choice_stats(records, trades, cfg.signals.min_win_r),
                "typed_by_review": typed_by_review(trades, RealTradeStore(store.engine).entry_verdicts(), cfg.signals.min_win_r)}
    stats = compute_shadow_stats(records) if source == "shadow" else compute_stats(records)
    return stats
