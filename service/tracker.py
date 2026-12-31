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
from datetime import datetime, timedelta, timezone

import pandas as pd
from loguru import logger

from service.store import SignalRecord, SignalStore
from shared.config import AppConfig, ConfigError
from shared.schemas import Direction
from service.management import Plan, PathResult, distance_levels, mark, plan_for, status_of, to_r, trail_levels, walk_r
from service.sizing import r_multiple
from shared.config import ManagementConfig


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Outcome:
    status: str  # "CLOSED_WIN" | "CLOSED_LOSS" | "CLOSED_BE"
    outcome_rr: float
    closed_at: datetime
    # When the first partial exit was taken; None if never, or if there is none.
    tp1_hit_at: object = None
    close_reason: str | None = None  # STOP | TP | INVALIDATED | EXPIRED


@dataclass(frozen=True)
class _Walk:
    """One pass over the hit candles (see service/management.py::walk_r)."""
    event: str | None  # "STOP" | "TP" | "INVALIDATED" | None (still open)
    at: object
    tp1_at: object     # first partial exit
    be_at: object      # lock (stop moved to entry or beyond)
    mfe: float
    mae: float
    partials: int = 0
    path: PathResult | None = None


def _seen_on(candle_ts, hit_at) -> bool:
    """Whether a stage an earlier run stored (be_hit_at / tp1_hit_at) was
    reached on this candle. SQLite returns the stored UTC time without tz."""
    if hit_at is None:
        return False
    seen = pd.Timestamp(hit_at)
    return (seen.tz_localize("UTC") if seen.tzinfo is None else seen) == candle_ts


def _aware(at) -> pd.Timestamp:
    """SQLite returns the stored UTC time without tz."""
    at = pd.Timestamp(at)
    return at.tz_localize("UTC") if at.tzinfo is None else at


def _seen_index(scan: pd.DataFrame, hit_at) -> int | None:
    if hit_at is None:
        return None
    for i, ts in enumerate(scan["timestamp"]):
        if _seen_on(ts, hit_at):
            return i
    return None


def _walk(record, scan: pd.DataFrame, plan: Plan | None = None, closed=None, trail=None,
          bar_ends=None, ltf_ms: int | None = None) -> _Walk:
    """Candle-by-candle trade path under the record's management plan
    (service/management.py: stop first inside a candle, stages move the stop
    from the NEXT candle, excursions up to the closing candle, the favorable
    side not counted on a stop candle).

    Exception: a stage an earlier run already saw on the then-forming candle,
    with the stop still untouched, came first for certain — a later touch of
    the stop on that candle no longer outranks it."""
    plan = plan if plan is not None else plan_for(record, ManagementConfig())
    direction = str(getattr(record.direction, "value", record.direction))
    long = Direction(direction) == Direction.LONG
    risk = abs(record.entry - record.stop_loss)
    high, low, close = (scan[c].to_numpy(float) for c in ("high", "low", "close"))
    if long:
        fav, adv, cl = (high - record.entry) / risk, (low - record.entry) / risk, (close - record.entry) / risk
    else:
        fav, adv, cl = (record.entry - low) / risk, (record.entry - high) / risk, (record.entry - close) / risk
    in_r = to_r(plan, direction, record.entry, record.stop_loss)
    if in_r.trail_width is not None and bar_ends is not None and ltf_ms is not None:
        trail = distance_levels(fav, bar_ends, ltf_ms, in_r.trail_width)
    path = walk_r(
        in_r, fav, adv, cl, closed=closed, trail=trail,
        seen_exit_bar=_seen_index(scan, getattr(record, "tp1_hit_at", None)),
        seen_lock_bar=_seen_index(scan, getattr(record, "be_hit_at", None)),
    )
    at = (lambda i: None if i is None else scan["timestamp"].iloc[i])
    return _Walk(path.event, at(path.at), at(path.exits_at[0] if path.exits_at else None), at(path.lock_at),
                 path.mfe, path.mae, len(path.exits_at), path)


def _score(record, walk: _Walk, candles: pd.DataFrame, expire_after_bars: int,
           min_win_r: float = 0.0) -> Outcome | None:
    path = walk.path
    if path.event is not None:
        # Recomputed from geometry by the walk, never record.rr (the agent's
        # claimed value) — the one place the system reports its own edge back
        # to itself must not inherit the agent's arithmetic error.
        return Outcome(status_of(path.r, min_win_r=min_win_r), float(path.r), walk.at, walk.tp1_at, path.event)
    if len(candles) >= expire_after_bars:
        mtm = r_multiple(record.direction, record.entry, record.stop_loss, candles.iloc[-1].close)
        r = float(mark(path, mtm))
        return Outcome(status_of(r, min_win_r=min_win_r), r, candles.iloc[-1].timestamp, walk.tp1_at, "EXPIRED")
    return None


def scan_trade(
    record,
    candles: pd.DataFrame,
    expire_after_bars: int,
    hit_candles: pd.DataFrame | None = None,
    window_end=None,
    plan: Plan | None = None,
    closed_until=None,
    hit_tf_ms: int | None = None,
    trail_candles: pd.DataFrame | None = None,
    ltf_ms: int | None = None,
    min_win_r: float = 0.0,
) -> tuple[Outcome | None, _Walk]:
    """Pure: (outcome or None if still ACTIVE, the walk with stage times and
    excursions).

    `candles` is expected to already exclude the signal's own candle_ts bar
    (that candle closed *before* entry was placed — scanning it would score
    pre-trade price action as if it were the trade's own outcome). The
    window is also bounded here to exactly `expire_after_bars`, regardless
    of how many rows the caller passed in, so a delayed tracker run can
    never evaluate a signal differently than a prompt one would have.

    `hit_candles` (finer timeframe, may include the still-forming candle) is
    what SL/TP touches are scanned on when given; `candles` (closed LTF bars)
    then only drives expiry. `window_end` (same type as the timestamps) bounds
    the hit scan to the expire_after_bars window, for the same reason.
    `plan`: the management plan (default: the record's stored one, else legacy).
    `closed_until` + `hit_tf_ms`: hit candles closing after it are still
    forming (invalidation reads closed candles only). `trail_candles` + `ltf_ms`:
    closed LTF bars whose swings the runner's stop trails.
    """
    candles = candles.iloc[:expire_after_bars]
    scan = candles if hit_candles is None else hit_candles
    if window_end is not None and len(scan):
        scan = scan[scan["timestamp"] < window_end]
    plan = plan if plan is not None else plan_for(record, ManagementConfig())
    closed = trail = ends = None
    if len(scan) and hit_tf_ms is not None:
        ends = scan["timestamp"].dt.as_unit("ms").astype("int64").to_numpy() + hit_tf_ms
    if len(scan) and closed_until is not None and hit_tf_ms is not None:
        close_ts = scan["timestamp"] + pd.Timedelta(milliseconds=hit_tf_ms)
        closed = (close_ts <= closed_until).to_numpy()
    if plan.trail and trail_candles is not None and ltf_ms is not None and len(scan) and hit_tf_ms is not None:
        direction = str(getattr(record.direction, "value", record.direction))
        ms = lambda col: (col.dt.as_unit("ms").astype("int64")).to_numpy()  # noqa: E731
        trail = trail_levels(
            direction, trail_candles["high"].to_numpy(float), trail_candles["low"].to_numpy(float),
            ms(trail_candles["timestamp"]) + ltf_ms, ms(scan["timestamp"]) + hit_tf_ms,
            plan.trail_fractal, record.entry, abs(record.entry - record.stop_loss),
        )
    walk = _walk(record, scan, plan, closed, trail, ends, ltf_ms)
    return _score(record, walk, candles, expire_after_bars, min_win_r), walk


def check_signal(
    record: SignalRecord,
    candles: pd.DataFrame,
    expire_after_bars: int,
    hit_candles: pd.DataFrame | None = None,
    window_end=None,
    **kwargs,
) -> Outcome | None:
    """Pure: determine if/how a signal closed. None means still ACTIVE."""
    return scan_trade(record, candles, expire_after_bars, hit_candles, window_end, **kwargs)[0]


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
    partials: int = 0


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


def _since_signal(hit: pd.DataFrame, minutes: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """`hit` with its first candle, the one the signal was sent in, cut to the
    1-minute candles that open in [start, end): what the price did before the
    signal is not the trade's. Its close is later than the signal and stays, so
    with no such minute yet the candle is that one price."""
    inside = minutes[(minutes["timestamp"] >= start) & (minutes["timestamp"] < end)]
    out, close = hit.copy(), float(hit["close"].iloc[0])
    row = out.index[0]
    out.loc[row, "high"] = max([close, *inside["high"]])
    out.loc[row, "low"] = min([close, *inside["low"]])
    return out


def _evaluate(record, cfg: AppConfig, exchange) -> Evaluation:
    """Fetch the candles one open record needs and score it. Works on live
    signals and shadow setups alike (same fields, same rules). Also returns
    the latest price seen (close of the newest tracker candle, which may still
    be forming) — display only, no extra request."""
    from toolkit.binance_client import MAX_CANDLES, fetch_ohlcv, fetch_ohlcv_range, timeframe_to_ms

    # The record's own LTF (each method has its own timeframes) and its
    # method's expiry; a method no longer in config falls back to the globals.
    ltf = record.ltf
    expire_after_bars = _expire_after_bars(cfg, record.method)
    try:
        ltf_ms = timeframe_to_ms(ltf)
    except ValueError:
        # The agent wrote ltf (POST /shadow-setups does not check it): an
        # unknown string must not wedge the record ACTIVE forever.
        ltf = _preset_ltf(cfg, record.method)
        ltf_ms = timeframe_to_ms(ltf)
    hit_tf = cfg.signals.tracker_timeframe
    hit_tf_ms = timeframe_to_ms(hit_tf)

    # Window = expire_after_bars LTF candles after the confirmation
    # candle at candle_ts; it ends when the Nth one closes.
    window_end_ms = record.candle_ts * 1000 + (expire_after_bars + 1) * ltf_ms
    # SL/TP touches: finer candles from the one containing created_at
    # (not from candle_ts — the first LTF bar after it also holds
    # price action from before the signal existed), forming one included.
    created_ms = int(_aware(record.created_at).timestamp() * 1000)
    hit_since_ms = (created_ms // hit_tf_ms) * hit_tf_ms
    hit_limit = max(1, (window_end_ms - hit_since_ms) // hit_tf_ms + 2)
    if hit_limit <= MAX_CANDLES:
        hit_candles = fetch_ohlcv(
            exchange, record.symbol, hit_tf,
            limit=hit_limit, since=hit_since_ms, include_open=True,
        )
    else:
        # More than Binance gives in one call: cut short, the newest candles
        # would be the missing ones.
        hit_candles = fetch_ohlcv_range(
            exchange, record.symbol, hit_tf, hit_since_ms, window_end_ms + 2 * hit_tf_ms, include_open=True,
        )
    # That first candle began before the signal (PUMP shadow #282: "stopped" by
    # a low four minutes older than itself). The minute it was sent in is left
    # out too: its low may be from before.
    minute = 60_000
    start_ms, end_ms = -(-created_ms // minute) * minute, hit_since_ms + hit_tf_ms
    first = pd.Timestamp(hit_since_ms, unit="ms", tz="UTC")
    if hit_tf_ms > minute and start_ms > hit_since_ms and len(hit_candles) and hit_candles["timestamp"].iloc[0] == first:
        minutes = fetch_ohlcv(
            exchange, record.symbol, "1m", limit=(end_ms - start_ms) // minute, since=start_ms, include_open=True,
        ) if start_ms < end_ms else hit_candles.iloc[:0]
        hit_candles = _since_signal(hit_candles, minutes, pd.Timestamp(start_ms, unit="ms", tz="UTC"),
                                    pd.Timestamp(end_ms, unit="ms", tz="UTC"))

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
        plan=plan_for(record, ManagementConfig()),
        closed_until=pd.Timestamp(_utcnow()), hit_tf_ms=hit_tf_ms,
        trail_candles=candles, ltf_ms=ltf_ms, min_win_r=cfg.signals.min_win_r,
    )
    last_price = float(hit_candles.iloc[-1].close) if len(hit_candles) else None
    tp1_at = walk.tp1_at.to_pydatetime() if walk.tp1_at is not None else None
    be_at = walk.be_at.to_pydatetime() if walk.be_at is not None else None
    return Evaluation(outcome, walk.mfe, walk.mae, last_price, tp1_at, be_at, walk.partials)


def told_by_real_trade(trades, signal_id: int, event_at) -> bool:
    """Whether the trader's own trade on this signal was being followed when
    the event happened: its messages (service/real_tracker.py) tell it, with the
    real prices. A trade that ended with the same event counts: its tracker
    runs every minute, so it is usually already closed here. `event_at` is a
    candle's open time, never later than the real event."""
    at = pd.Timestamp(event_at)
    at = at.tz_localize("UTC") if at.tzinfo is None else at
    return any(t.signal_id == signal_id
               and (t.status in ("PENDING", "OPEN") or (t.closed_at is not None and t.closed_at >= at))
               for t in trades)


def follow_ups(cfg: AppConfig, sender) -> dict:
    """run_tracker's notifiers for scanner signals; none when
    `signals.notify_updates` is off. `sender(formatter, what, happened)`."""
    from service.telegram import format_be_message, format_close_message, format_tp1_message

    if not cfg.signals.notify_updates:
        return {}
    risk_usd = cfg.risk.risk_per_trade_usd
    return {"notify": sender(lambda r: format_close_message(r, risk_usd), "close", lambda r: r.closed_at),
            "notify_tp1": sender(lambda r: format_tp1_message(r, risk_usd), "TP1", lambda r: r.tp1_hit_at),
            "notify_be": sender(format_be_message, "2R", lambda r: r.be_hit_at)}


def _safe(fn, record, what: str) -> None:
    if fn is None:
        return
    try:
        fn(record)
    except Exception:
        logger.exception("{} notification failed for signal id={}", what, record.id)


def _closed_at(record, outcome: Outcome):
    """The open time of the candle it closed on, but never before the trade
    itself: it may close on the candle it was sent in."""
    return max(_aware(outcome.closed_at), _aware(record.created_at)).to_pydatetime()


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
                tp1_hit_at=ev.tp1_hit_at, be_hit_at=ev.be_hit_at, partials_hit=ev.partials,
            )
            if ev.outcome is not None:
                outcome = ev.outcome
                closed = store.close_signal(
                    record.id, outcome.status, outcome.outcome_rr, _closed_at(record, outcome), outcome.close_reason,
                )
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
                price_at=_utcnow(), tp1_hit_at=ev.tp1_hit_at, be_hit_at=ev.be_hit_at, partials_hit=ev.partials,
            )
            outcome = ev.outcome
            if outcome is not None:
                store.close_shadow(
                    record.id, outcome.status, outcome.outcome_rr, _closed_at(record, outcome), outcome.close_reason,
                )
                closed_ids.append(record.id)
        except Exception:
            logger.exception(
                "Tracker failed to evaluate shadow {} (id={}); leaving ACTIVE",
                record.symbol, record.id,
            )
    return closed_ids


if __name__ == "__main__":
    from shared.config import load_config
    from service.real_store import RealTradeStore
    from toolkit.binance_client import make_exchange

    app_cfg = load_config()
    store = SignalStore(os.environ["DATABASE_URL"])
    exchange = make_exchange()

    def _has_real_trade(record, event_at) -> bool:
        if not app_cfg.real.enabled:
            return False
        try:
            return told_by_real_trade(RealTradeStore(store.engine).list(), record.id, event_at)
        except Exception:  # a doubled message beats a missing one
            logger.exception("real trades not read; signal id={} notified as usual", record.id)
            return False

    def _sender(formatter, what: str, happened):
        def send(record) -> None:
            from service.telegram import send_telegram

            if _has_real_trade(record, happened(record)):
                logger.info("{} of signal id={} not sent: the real trade's messages tell it", what, record.id)
                return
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

    # Trades closed under another signals.min_win_r, or while EXPIRED was a status, so that the win rate has one definition.
    try:
        if relabelled := store.relabel_closed(app_cfg.signals.min_win_r):
            print(f"relabelled {relabelled} closed trade(s) for min_win_r={app_cfg.signals.min_win_r:g}")
    except Exception:
        logger.exception("relabelling closed trades failed; retried next run")

    closed = run_tracker(app_cfg, store, exchange, **follow_ups(app_cfg, _sender))
    print(f"closed {len(closed)} signal(s): {closed}")
    closed_shadows = run_shadow_tracker(app_cfg, store, exchange)
    print(f"closed {len(closed_shadows)} shadow setup(s): {closed_shadows}")
    # After everything else and on its own: costs never hold up a close.
    try:
        from service.costs import fill_signal_costs

        fill_signal_costs(store, exchange, app_cfg, since=_utcnow() - timedelta(days=7))
    except Exception:
        logger.exception("net_r of closed signals failed; retried next run")
