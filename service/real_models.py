"""Tables of the trader's real trades (service/real_trades.py).

A real trade starts as a copy of a signal, or as numbers the trader typed
(/vao: no signal, method "manual"), and lives on its own from then on: nothing
here ever writes back to `signals`."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from service.models import Base, _utcnow

ACTIVE_STATUSES = ("PENDING", "OPEN")
MANUAL = "manual"  # `method` of a trade that came from no scanner


class RealTradeRecord(Base):
    __tablename__ = "real_trades"
    __table_args__ = (
        # One trade at a time per signal; after a cancel or a close, another
        # may start. Also what stops a double tap from making two.
        Index("uq_real_active_signal", "signal_id", unique=True,
              sqlite_where=text("status IN ('PENDING', 'OPEN')")),
        # Telegram may deliver one /vao twice: still one trade.
        Index("uq_real_source_message", "source_message_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)  # None = typed by the trader
    status: Mapped[str] = mapped_column(String, nullable=False)  # DRAFT (typed, not entered) | SKIPPED | PENDING | OPEN | CLOSED | CANCELLED
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    direction: Mapped[str] = mapped_column(String, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    ltf: Mapped[str] = mapped_column(String, nullable=False)
    # What the trader wants now (edited in place).
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profits: Mapped[list] = mapped_column(JSON, nullable=False)
    risk_usd: Mapped[float] = mapped_column(Float, nullable=False)
    qty: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Only candles opening from here on can fill the order.
    fill_scan_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # As above for "TP1 came first": moves when the nearest TP is edited.
    target_scan_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    fill_price: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    fill_source: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # candle | user | market
    # 1R = |fill_price - initial_stop|, whatever happens to the stop later.
    initial_stop: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    management: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)  # Plan.to_json at the fill
    # Edits while open: [{"at", "stop_loss"?, "exits"?: [[price, fraction, label]], "final"?}]
    edits: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    exits: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # taken: [{price, fraction, at, label}]
    partials_hit: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mfe_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    mae_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)  # of what closed last
    close_reason: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # STOP | TP | USER
    cancel_reason: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # TIMEOUT | TP_BEFORE_FILL | USER
    gross_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    fee_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    funding_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    net_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    notified: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # one-time notes already sent
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # +1 per write (RealTradeStore.update)
    # Of a trade the trader typed. `expires_at` is the draft's deadline until it is entered.
    reason: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # why, in their words; never shown to an AI
    source_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)  # the /vao message
    market_entry: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)  # no entry typed: the price when entered
    entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    review_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)  # entry_reviews: of these very numbers


class TelegramMessageRecord(Base):
    """Which trade (or signal) a bot message is about, so a reply to it can be
    understood. Signal messages themselves are found by signals.telegram_message_id."""

    __tablename__ = "telegram_messages"

    chat_id: Mapped[str] = mapped_column(String, primary_key=True)
    message_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    signal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    real_trade_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)


class HeldReviewRecord(Base):
    """One /review of an open real trade. `r_now`: what the trade would have
    made if closed at that moment, to compare with what it made in the end."""

    __tablename__ = "held_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    real_trade_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    status: Mapped[str] = mapped_column(String, nullable=False, default="RUNNING")  # RUNNING | DONE | FAILED
    verdict: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # HOLD | CAREFUL | EXIT
    r_now: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    error: Mapped[str | None] = mapped_column(String, nullable=True, default=None)


class SignalRecheckRecord(Base):
    """One /review of an open signal the trader has not entered, at the price
    of that moment. Apart from `signals.review`, which stays the first one."""

    __tablename__ = "signal_rechecks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    status: Mapped[str] = mapped_column(String, nullable=False, default="RUNNING")  # RUNNING | DONE | FAILED
    verdict: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # CONFIRM | CAUTION | REJECT
    price: Mapped[float] = mapped_column(Float, nullable=False)  # the entry that was judged
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    error: Mapped[str | None] = mapped_column(String, nullable=True, default=None)


class EntryReviewRecord(Base):
    """One review of a trade the trader typed, before entering. The levels are
    the ones that were judged: an edit afterwards leaves the review behind."""

    __tablename__ = "entry_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    real_trade_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    status: Mapped[str] = mapped_column(String, nullable=False, default="RUNNING")  # RUNNING | DONE | FAILED
    verdict: Mapped[str | None] = mapped_column(String, nullable=True, default=None)  # CONFIRM | CAUTION | REJECT
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profits: Mapped[list] = mapped_column(JSON, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    error: Mapped[str | None] = mapped_column(String, nullable=True, default=None)


class RealOutboxRecord(Base):
    """A message about a real trade that Telegram has not taken yet. Written
    together with the change it tells about, deleted once delivered, so an
    outage or a crash delays it instead of losing it."""

    __tablename__ = "real_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    real_trade_id: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(String, nullable=False)
    reply_markup: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
