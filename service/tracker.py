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
from datetime import datetime

import pandas as pd
from loguru import logger

from service.store import SignalRecord, SignalStore
from shared.config import AppConfig
from shared.schemas import Direction


@dataclass(frozen=True)
class Outcome:
    status: str  # "CLOSED_WIN" | "CLOSED_LOSS" | "EXPIRED"
    outcome_rr: float
    closed_at: datetime


def check_signal(
    record: SignalRecord,
    candles: pd.DataFrame,
    expire_after_bars: int,
    hit_candles: pd.DataFrame | None = None,
    window_end=None,
) -> Outcome | None:
    """Pure: determine if/how a signal closed. None means still ACTIVE.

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
    direction = Direction(record.direction)
    risk = abs(record.entry - record.stop_loss)
    final_tp = record.take_profits[-1]
    reward = abs(final_tp - record.entry)
    candles = candles.iloc[:expire_after_bars]
    scan = candles if hit_candles is None else hit_candles
    if window_end is not None:
        scan = scan[scan["timestamp"] < window_end]

    for candle in scan.itertuples():
        if direction == Direction.LONG:
            sl_hit = candle.low <= record.stop_loss
            tp_hit = candle.high >= final_tp
        else:
            sl_hit = candle.high >= record.stop_loss
            tp_hit = candle.low <= final_tp

        # SL checked first — conservative: a candle touching both counts as a loss.
        if sl_hit:
            return Outcome("CLOSED_LOSS", -1.0, candle.timestamp)
        if tp_hit:
            # Recomputed from geometry, not record.rr (the agent's claimed value,
            # which validate.py only bounds to within 10% of this at creation
            # time) — the one place the system reports its own edge back to
            # itself must not inherit the agent's arithmetic error.
            return Outcome("CLOSED_WIN", reward / risk, candle.timestamp)

    if len(candles) >= expire_after_bars:
        last_close = candles.iloc[-1].close
        if direction == Direction.LONG:
            mtm_rr = (last_close - record.entry) / risk
        else:
            mtm_rr = (record.entry - last_close) / risk
        return Outcome("EXPIRED", mtm_rr, candles.iloc[-1].timestamp)

    return None


def excursions(record, candles: pd.DataFrame) -> tuple[float, float]:
    """Pure: (max favorable, max adverse) excursion in R over `candles`, up
    to and including the candle the trade closed on. Mirrors check_signal's
    conservative SL-first rule: on the candle that hits the SL the favorable
    side is not counted (which came first is unknown)."""
    long = Direction(record.direction) == Direction.LONG
    risk = abs(record.entry - record.stop_loss)
    final_tp = record.take_profits[-1]
    mfe = mae = 0.0
    for candle in candles.itertuples():
        fav = (candle.high - record.entry if long else record.entry - candle.low) / risk
        adv = (record.entry - candle.low if long else candle.high - record.entry) / risk
        mae = max(mae, adv)
        sl_hit = candle.low <= record.stop_loss if long else candle.high >= record.stop_loss
        if sl_hit:
            break
        mfe = max(mfe, fav)
        tp_hit = candle.high >= final_tp if long else candle.low <= final_tp
        if tp_hit:
            break
    return mfe, mae


def _evaluate(record, cfg: AppConfig, exchange) -> tuple[Outcome | None, tuple[float, float]]:
    """Fetch the candles one open record needs and score it. Works on live
    signals and shadow setups alike (same fields, same rules)."""
    from toolkit.binance_client import _timeframe_to_ms, fetch_ohlcv

    preset = cfg.timeframes.presets[cfg.timeframes.active]
    ltf_ms = _timeframe_to_ms(preset.ltf)
    hit_tf = cfg.signals.tracker_timeframe
    hit_tf_ms = _timeframe_to_ms(hit_tf)

    # Window = expire_after_bars LTF candles after the confirmation
    # candle at candle_ts; it ends when the Nth one closes.
    window_end_ms = record.candle_ts * 1000 + (cfg.signals.expire_after_bars + 1) * ltf_ms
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
        exchange, record.symbol, preset.ltf,
        limit=cfg.signals.expire_after_bars + 5, since=since_ms,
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
    outcome = check_signal(
        record, candles, cfg.signals.expire_after_bars,
        hit_candles=hit_candles, window_end=window_end,
    )
    scanned = hit_candles[hit_candles["timestamp"] < window_end] if len(hit_candles) else hit_candles
    return outcome, excursions(record, scanned)


def run_tracker(cfg: AppConfig, store: SignalStore, exchange, notify=None) -> list[int]:
    """Check every open signal, close the ones that resolved. Returns closed IDs.

    `notify(closed_record)` is called for each signal closed this run (the
    CLI passes a Telegram sender). Best-effort: a failure is logged and never
    keeps the signal ACTIVE."""
    closed_ids: list[int] = []

    for record in store.list_open():
        try:
            outcome, (mfe, mae) = _evaluate(record, cfg, exchange)
            store.set_excursions(record.id, mfe, mae)
            if outcome is not None:
                closed = store.close_signal(record.id, outcome.status, outcome.outcome_rr, outcome.closed_at)
                closed_ids.append(record.id)
                if notify is not None:
                    try:
                        notify(closed)
                    except Exception:
                        logger.exception("Close notification failed for signal id={}", record.id)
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
            outcome, (mfe, mae) = _evaluate(record, cfg, exchange)
            store.set_excursions(record.id, mfe, mae, shadow=True)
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

    def _notify_close(record) -> None:
        from service.telegram import format_close_message, send_telegram

        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if not token or not chat:
            logger.warning("TELEGRAM_* missing — close of signal id={} not notified", record.id)
            return
        if send_telegram(format_close_message(record), token, chat, reply_to=record.telegram_message_id) is None:
            logger.error("Close notification for signal id={} was not delivered", record.id)

    closed = run_tracker(app_cfg, store, exchange, notify=_notify_close)
    print(f"closed {len(closed)} signal(s): {closed}")
    closed_shadows = run_shadow_tracker(app_cfg, store, exchange)
    print(f"closed {len(closed_shadows)} shadow setup(s): {closed_shadows}")

    if app_cfg.sheets.enabled:
        try:
            from service.sheets_sync import sync_to_sheet
            from service.stats import compute_stats

            all_records = store.list_all()
            sync_to_sheet(
                app_cfg.sheets.spreadsheet_id, all_records, compute_stats(all_records),
                risk_per_trade_usd=app_cfg.risk.risk_per_trade_usd,
                max_rows=app_cfg.sheets.max_rows,
            )
        except Exception as exc:
            # Sheets is a convenience mirror, not the system of record — a sync
            # failure must never roll back or mask the DB updates above.
            logger.error("Google Sheets sync failed: {}", exc)
        # Own try: a shadow-tab failure must not hide the live tabs' sync
        # result (or vice versa).
        try:
            from service.sheets_sync import sync_shadow_to_sheet

            sync_shadow_to_sheet(
                app_cfg.sheets.spreadsheet_id, store.list_all_shadows(),
                max_rows=app_cfg.sheets.max_rows,
            )
        except Exception as exc:
            logger.error("Google Sheets shadow sync failed: {}", exc)
