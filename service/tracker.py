"""Outcome tracker — closes ACTIVE signals once they hit SL, hit the final
take-profit, or expire without hitting either.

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
) -> Outcome | None:
    """Pure: determine if/how a signal closed. None means still ACTIVE.

    `candles` is expected to already exclude the signal's own candle_ts bar
    (that candle closed *before* entry was placed — scanning it would score
    pre-trade price action as if it were the trade's own outcome). The
    window is also bounded here to exactly `expire_after_bars`, regardless
    of how many rows the caller passed in, so a delayed tracker run can
    never evaluate a signal differently than a prompt one would have.
    """
    direction = Direction(record.direction)
    risk = abs(record.entry - record.stop_loss)
    final_tp = record.take_profits[-1]
    reward = abs(final_tp - record.entry)
    candles = candles.iloc[:expire_after_bars]

    for candle in candles.itertuples():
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


def run_tracker(cfg: AppConfig, store: SignalStore, exchange) -> list[int]:
    """Check every open signal, close the ones that resolved. Returns closed IDs."""
    from toolkit.binance_client import fetch_ohlcv

    preset = cfg.timeframes.presets[cfg.timeframes.active]
    closed_ids: list[int] = []

    for record in store.list_open():
        try:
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

            outcome = check_signal(record, candles, cfg.signals.expire_after_bars)
            if outcome is not None:
                store.close_signal(record.id, outcome.status, outcome.outcome_rr, outcome.closed_at)
                closed_ids.append(record.id)
        except Exception:
            # One bad symbol (delisted, renamed, exchange hiccup) must not
            # wedge every other open signal — leave it ACTIVE and keep going.
            logger.exception(
                "Tracker failed to evaluate {} (id={}); leaving ACTIVE",
                record.symbol, record.id,
            )

    return closed_ids


if __name__ == "__main__":
    from shared.config import load_config
    from toolkit.binance_client import make_exchange

    app_cfg = load_config()
    store = SignalStore(os.environ["DATABASE_URL"])
    exchange = make_exchange()

    closed = run_tracker(app_cfg, store, exchange)
    print(f"closed {len(closed)} signal(s): {closed}")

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
