"""Outcome tracker — closes ACTIVE signals once they hit SL, hit the final
take-profit, or expire without hitting either. SL/TP touches are scanned on
signals.tracker_timeframe candles including the still-forming one (a touch
that happened is final); expiry counts closed LTF candles.

check_signal is a pure function (no network, no DB) so the outcome logic is
fully unit-tested; run_tracker is the thin glue that fetches candles and
writes the result back to the store. Invoked from cron on the VPS, not from
inside the FastAPI app — polling and serving are kept separate.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
from loguru import logger

from service.store import SignalRecord, SignalStore
from shared.config import AppConfig, ConfigError
from shared.schemas import Direction
from service.sizing import PARTIAL_FRACTION, breakeven_trigger, partial_tp, r_multiple


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Outcome:
    status: str  # "CLOSED_WIN" | "CLOSED_LOSS" | "CLOSED_BE" | "EXPIRED"
    outcome_rr: float
    closed_at: datetime
    # When the partial level (TP1, or 3R for a far single TP) was touched;
    # None if never, or if the signal has none.
    tp1_hit_at: object = None


@dataclass(frozen=True)
class _Walk:
    """One pass over the hit candles: how the trade ended on them (if it did),
    when TP1 was hit, and the excursions up to that point."""
    event: str | None  # "SL" (full loss) | "BE" (stopped at entry) | "TP" | None
    at: object
    tp1_at: object
    be_at: object  # when 2R moved the stop to entry
    mfe: float
    mae: float


def _seen_on(candle_ts, hit_at) -> bool:
    """Whether a stage an earlier run stored (be_hit_at / tp1_hit_at) was
    reached on this candle. SQLite returns the stored UTC time without tz."""
    if hit_at is None:
        return False
    seen = pd.Timestamp(hit_at)
    return (seen.tz_localize("UTC") if seen.tzinfo is None else seen) == candle_ts


def _walk(record, scan: pd.DataFrame) -> _Walk:
    """Candle-by-candle trade path. SL is checked before any TP on the same
    candle (conservative: order inside a candle is unknown). Touching the
    partial level or, when the first target is further, the 2R level
    (service/sizing.py::partial_tp / breakeven_trigger) moves the stop to entry
    from the NEXT candle — the TP1 candle usually crossed entry on its way,
    so applying the new stop inside it would turn nearly every TP1 into a
    breakeven. Excursions are counted up to the closing candle; on a stop
    candle the favorable side is not counted.

    Exception: a stage an earlier run already saw on the then-forming candle,
    with the stop still untouched, came first for certain — a later touch of
    the stop on that candle closes at entry, not as a full loss."""
    long = Direction(record.direction) == Direction.LONG
    risk = abs(record.entry - record.stop_loss)
    final_tp = record.take_profits[-1]
    tp1 = partial_tp(record.direction, record.entry, record.stop_loss, record.take_profits)
    be_level = breakeven_trigger(record.direction, record.entry, record.stop_loss, record.take_profits)
    stop = record.stop_loss
    tp1_at = be_at = None
    mfe = mae = 0.0
    for candle in scan.itertuples():
        fav = (candle.high - record.entry if long else record.entry - candle.low) / risk
        adv = (record.entry - candle.low if long else candle.high - record.entry) / risk
        mae = max(mae, adv)
        if (candle.low <= stop) if long else (candle.high >= stop):
            if tp1_at is None and tp1 is not None and _seen_on(candle.timestamp, getattr(record, "tp1_hit_at", None)):
                tp1_at, mfe = candle.timestamp, max(mfe, fav)
            if be_at is None and be_level is not None and _seen_on(candle.timestamp, getattr(record, "be_hit_at", None)):
                be_at, mfe = candle.timestamp, max(mfe, fav)
            moved = tp1_at is not None or be_at is not None
            return _Walk("BE" if moved else "SL", candle.timestamp, tp1_at, be_at, mfe, mae)
        mfe = max(mfe, fav)
        reached = (lambda level: candle.high >= level) if long else (lambda level: candle.low <= level)
        if be_level is not None and be_at is None and reached(be_level):
            be_at = candle.timestamp
            stop = record.entry  # effective from the next candle
        if reached(final_tp):
            if tp1 is not None and tp1_at is None:
                tp1_at = candle.timestamp
            return _Walk("TP", candle.timestamp, tp1_at, be_at, mfe, mae)
        if tp1 is not None and tp1_at is None and reached(tp1):
            tp1_at = candle.timestamp
            stop = record.entry  # effective from the next candle
    return _Walk(None, None, tp1_at, be_at, mfe, mae)


def _score(record, walk: _Walk, candles: pd.DataFrame, expire_after_bars: int) -> Outcome | None:
    risk = abs(record.entry - record.stop_loss)
    # Recomputed from geometry, not record.rr (the agent's claimed value,
    # which validate.py only bounds to within 10% of this at creation time)
    # — the one place the system reports its own edge back to itself must not
    # inherit the agent's arithmetic error.
    rr_final = abs(record.take_profits[-1] - record.entry) / risk
    tp1 = partial_tp(record.direction, record.entry, record.stop_loss, record.take_profits)
    rr1 = abs(tp1 - record.entry) / risk if tp1 is not None else 0.0
    half1 = PARTIAL_FRACTION * rr1 if walk.tp1_at is not None else None

    if walk.event == "SL":
        return Outcome("CLOSED_LOSS", -1.0, walk.at)
    if walk.event == "BE" and half1 is None:
        return Outcome("CLOSED_BE", 0.0, walk.at)
    if walk.event == "BE":
        return Outcome("CLOSED_WIN", half1, walk.at, walk.tp1_at)
    if walk.event == "TP":
        rr = half1 + (1 - PARTIAL_FRACTION) * rr_final if half1 is not None else rr_final
        return Outcome("CLOSED_WIN", rr, walk.at, walk.tp1_at)

    if len(candles) >= expire_after_bars:
        mtm_rr = r_multiple(record.direction, record.entry, record.stop_loss, candles.iloc[-1].close)
        if half1 is not None:
            mtm_rr = half1 + (1 - PARTIAL_FRACTION) * mtm_rr
        return Outcome("EXPIRED", mtm_rr, candles.iloc[-1].timestamp, walk.tp1_at)
    return None


def scan_trade(
    record,
    candles: pd.DataFrame,
    expire_after_bars: int,
    hit_candles: pd.DataFrame | None = None,
    window_end=None,
) -> tuple[Outcome | None, _Walk]:
    """Pure: (outcome or None if still ACTIVE, the walk with TP1 time and
    excursions).

    `candles` is expected to already exclude the signal's own candle_ts bar
    (that candle closed *before* entry was placed — scanning it would score
    pre-trade price action as if it were the trade's own outcome). The
    window is also bounded here to exactly `expire_after_bars`, regardless
    of how many rows the caller passed in, so a delayed tracker run can
    never evaluate a signal differently than a prompt one would have.

    `hit_candles` (finer timeframe, may include the still-forming candle) is
    what SL/TP touches are scanned on when given; `candles` (closed LTF bars)
    then only drives EXPIRED. `window_end` (same type as the timestamps) bounds
    the hit scan to the expire_after_bars window, for the same reason.
    """
    candles = candles.iloc[:expire_after_bars]
    scan = candles if hit_candles is None else hit_candles
    if window_end is not None and len(scan):
        scan = scan[scan["timestamp"] < window_end]
    walk = _walk(record, scan)
    return _score(record, walk, candles, expire_after_bars), walk


def check_signal(
    record: SignalRecord,
    candles: pd.DataFrame,
    expire_after_bars: int,
    hit_candles: pd.DataFrame | None = None,
    window_end=None,
) -> Outcome | None:
    """Pure: determine if/how a signal closed. None means still ACTIVE."""
    return scan_trade(record, candles, expire_after_bars, hit_candles, window_end)[0]


def excursions(record, candles: pd.DataFrame) -> tuple[float, float]:
    """Pure: (max favorable, max adverse) excursion in R over `candles`, up
    to and including the candle the trade closed on (see _walk)."""
    walk = _walk(record, candles)
    return walk.mfe, walk.mae


@dataclass(frozen=True)
class Evaluation:
    outcome: Outcome | None
    mfe: float
    mae: float
    last_price: float | None
    tp1_hit_at: object
    be_hit_at: object


def _expire_after_bars(cfg: AppConfig, method: str) -> int:
    try:
        return cfg.resolve_method(method).expire_after_bars
    except ConfigError:
        return cfg.signals.expire_after_bars


def _preset_ltf(cfg: AppConfig, method: str) -> str:
    try:
        return cfg.resolve_method(method).preset.ltf
    except ConfigError:
        return cfg.resolve_method().preset.ltf


def _evaluate(record, cfg: AppConfig, exchange) -> Evaluation:
    """Fetch the candles one open record needs and score it. Works on live
    signals and shadow setups alike (same fields, same rules). Also returns
    the latest price seen (close of the newest tracker candle, which may still
    be forming) — display only, no extra request."""
    from toolkit.binance_client import _timeframe_to_ms, fetch_ohlcv

    # The record's own LTF (each method has its own timeframes) and its
    # method's expiry; a method no longer in config falls back to the globals.
    ltf = record.ltf
    expire_after_bars = _expire_after_bars(cfg, record.method)
    try:
        ltf_ms = _timeframe_to_ms(ltf)
    except ValueError:
        # The agent wrote ltf (POST /shadow-setups does not check it): an
        # unknown string must not wedge the record ACTIVE forever.
        ltf = _preset_ltf(cfg, record.method)
        ltf_ms = _timeframe_to_ms(ltf)
    hit_tf = cfg.signals.tracker_timeframe
    hit_tf_ms = _timeframe_to_ms(hit_tf)

    # Window = expire_after_bars LTF candles after the confirmation
    # candle at candle_ts; it ends when the Nth one closes.
    window_end_ms = record.candle_ts * 1000 + (expire_after_bars + 1) * ltf_ms
    # SL/TP touches: finer candles from the one containing created_at
    # (not from candle_ts — the first LTF bar after it also holds
    # price action from before the signal existed), forming one included.
    created_ms = int(record.created_at.timestamp() * 1000)
    hit_since_ms = (created_ms // hit_tf_ms) * hit_tf_ms
    hit_limit = min(1500, max(1, (window_end_ms - hit_since_ms) // hit_tf_ms + 2))
    hit_candles = fetch_ohlcv(
        exchange, record.symbol, hit_tf,
        limit=hit_limit, since=hit_since_ms, include_open=True,
    )

    since_ms = record.candle_ts * 1000
    candles = fetch_ohlcv(
        exchange, record.symbol, ltf,
        limit=expire_after_bars + 5, since=since_ms,
    )
    # fetch_ohlcv's `timestamp` column is tz-aware pandas.Timestamp;
    # candle_ts is a plain epoch-second int — compare in the same
    # type, or the filter below silently matches nothing/everything.
    # Strictly greater-than: the candle AT candle_ts is the
    # confirmation candle itself, which closed before entry was
    # placed — including it would score pre-trade price action.
    candle_ts_aware = pd.Timestamp(record.candle_ts, unit="s", tz="UTC")
    candles = candles[candles["timestamp"] > candle_ts_aware]

    window_end = pd.Timestamp(window_end_ms, unit="ms", tz="UTC")
    outcome, walk = scan_trade(
        record, candles, expire_after_bars,
        hit_candles=hit_candles, window_end=window_end,
    )
    last_price = float(hit_candles.iloc[-1].close) if len(hit_candles) else None
    tp1_at = walk.tp1_at.to_pydatetime() if walk.tp1_at is not None else None
    be_at = walk.be_at.to_pydatetime() if walk.be_at is not None else None
    return Evaluation(outcome, walk.mfe, walk.mae, last_price, tp1_at, be_at)


def _safe(fn, record, what: str) -> None:
    if fn is None:
        return
    try:
        fn(record)
    except Exception:
        logger.exception("{} notification failed for signal id={}", what, record.id)


def run_tracker(cfg: AppConfig, store: SignalStore, exchange, notify=None, notify_tp1=None, notify_be=None) -> list[int]:
    """Check every open signal, close the ones that resolved. Returns closed IDs.

    `notify(closed_record)` is called for each signal closed this run and
    `notify_tp1(record)` / `notify_be(record)` once when the partial level / 2R
    is first seen hit on a signal that is still open (the CLI passes Telegram
    senders). Several in one run: only the latest stage is sent
    (close > partial > 2R).
    Best-effort: a failure is logged and never keeps the signal ACTIVE."""
    closed_ids: list[int] = []

    for record in store.list_open():
        try:
            ev = _evaluate(record, cfg, exchange)
            first_tp1 = ev.tp1_hit_at is not None and record.tp1_hit_at is None
            first_be = ev.be_hit_at is not None and record.be_hit_at is None
            updated = store.set_excursions(
                record.id, ev.mfe, ev.mae, last_price=ev.last_price, price_at=_utcnow(),
                tp1_hit_at=ev.tp1_hit_at, be_hit_at=ev.be_hit_at,
            )
            if ev.outcome is not None:
                outcome = ev.outcome
                closed = store.close_signal(record.id, outcome.status, outcome.outcome_rr, outcome.closed_at)
                closed_ids.append(record.id)
                _safe(notify, closed, "Close")
            elif first_tp1:
                _safe(notify_tp1, updated, "TP1")
            elif first_be:
                _safe(notify_be, updated, "2R")
        except Exception:
            # One bad symbol (delisted, renamed, exchange hiccup) must not
            # wedge every other open signal — leave it ACTIVE and keep going.
            logger.exception(
                "Tracker failed to evaluate {} (id={}); leaving ACTIVE",
                record.symbol, record.id,
            )

    return closed_ids


def run_shadow_tracker(cfg: AppConfig, store: SignalStore, exchange) -> list[int]:
    """Same scoring for shadow setups, written to their own table. Returns
    closed shadow IDs."""
    closed_ids: list[int] = []
    for record in store.list_open_shadows():
        try:
            ev = _evaluate(record, cfg, exchange)
            store.set_excursions(
                record.id, ev.mfe, ev.mae, shadow=True, last_price=ev.last_price,
                price_at=_utcnow(), tp1_hit_at=ev.tp1_hit_at, be_hit_at=ev.be_hit_at,
            )
            outcome = ev.outcome
            if outcome is not None:
                store.close_shadow(record.id, outcome.status, outcome.outcome_rr, outcome.closed_at)
                closed_ids.append(record.id)
        except Exception:
            logger.exception(
                "Tracker failed to evaluate shadow {} (id={}); leaving ACTIVE",
                record.symbol, record.id,
            )
    return closed_ids


if __name__ == "__main__":
    from shared.config import load_config
    from toolkit.binance_client import make_exchange

    app_cfg = load_config()
    store = SignalStore(os.environ["DATABASE_URL"])
    exchange = make_exchange()

    def _sender(formatter, what: str):
        def send(record) -> None:
            from service.telegram import send_telegram

            token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
            if not token or not chat:
                logger.warning("TELEGRAM_* missing — {} of signal id={} not notified", what, record.id)
                return
            if record.telegram_message_id is None:
                logger.warning("signal id={} has no stored message id — {} sent without reply", record.id, what)
            if send_telegram(
                formatter(record), token, chat,
                reply_to=record.telegram_message_id,
            ) is None:
                logger.error("{} notification for signal id={} was not delivered", what, record.id)
        return send

    from service.telegram import format_be_message, format_close_message, format_tp1_message

    risk_usd = app_cfg.risk.risk_per_trade_usd
    closed = run_tracker(
        app_cfg, store, exchange,
        notify=_sender(lambda r: format_close_message(r, risk_usd), "close"),
        notify_tp1=_sender(lambda r: format_tp1_message(r, risk_usd), "TP1"),
        notify_be=_sender(format_be_message, "2R"),
    )
    print(f"closed {len(closed)} signal(s): {closed}")
    closed_shadows = run_shadow_tracker(app_cfg, store, exchange)
    print(f"closed {len(closed_shadows)} shadow setup(s): {closed_shadows}")
