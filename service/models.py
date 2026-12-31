"""SQLAlchemy ORM model for a stored, accepted signal."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SignalRecord(Base):
    __tablename__ = "signals"
    __table_args__ = (
        # A candle only closes once — one method can never send two genuinely
        # distinct signals on the same (symbol, direction, candle_ts). Per
        # method: an M15 candle on the hour shares its timestamp with an H1
        # one, and two strategies agreeing is not a repeat. The DB-level
        # backstop for concurrent identical POSTs that both miss the
        # application-level find_by_candle check (a client retry that fires
        # before the first request has committed). Older databases had
        # (symbol, direction, candle_ts): SignalStore._migrate_candle_key.
        UniqueConstraint("symbol", "direction", "method", "candle_ts", name="uq_signal_candle_method"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    direction: Mapped[str] = mapped_column(String, nullable=False)
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profits: Mapped[list] = mapped_column(JSON, nullable=False)
    rr: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reasons: Mapped[list] = mapped_column(JSON, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    htf: Mapped[str] = mapped_column(String, nullable=False)
    ltf: Mapped[str] = mapped_column(String, nullable=False)
    candle_ts: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    outcome_rr: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # OpenRouter model that actually answered (fallback included) — stamped
    # by scripts/local_run.py from the API response, never by the LLM.
    model: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # Max favorable / adverse excursion in R (|entry−SL|) on the scored
    # candles — updated by the tracker every run, final at close.
    mfe_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    mae_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # Latest price the tracker saw (close of its newest, possibly still-forming
    # candle) and when — display only (Sheet / GET /signals current_r).
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    price_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # First time the first partial exit of the management plan was taken
    # (service/management.py; legacy: TP1, or 3R for a single TP beyond it).
    # Set once by the tracker; also what makes its Telegram note go out only once.
    tp1_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Same, for the plan's lock level (legacy: 2R before the first target; stop moved to entry).
    be_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Trade management resolved when stored (service/management.py::Plan.to_json,
    # absolute prices). NULL = stored before plans existed: legacy rules.
    management: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    # Partial exits taken so far (tracker), for the open P&L.
    partials_hit: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    # Fees and funding in R and what is left after them (service/costs.py),
    # filled once the trade has closed; status/outcome_rr stay before costs.
    fee_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    funding_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    net_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # How it closed: STOP | TP | INVALIDATED | EXPIRED (tracker).
    close_reason: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # "high_q" | "standard" — the snapshot's High-Q label the agent copied.
    quality_tier: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # A close back beyond it early in the trade ends it (liquidity-sweep: the pool).
    invalidation_level: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # trend-pullback: the touched block overlaps fib 0.5-0.618 (stamped by
    # scripts/local_run.py from the snapshot). Label for stats only.
    fib_zone: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    poc_zone: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    # trend-pullback: zones the confirmation candle reacted at (SignalPayload.zone_type).
    zone_type: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    # The method's own setup score (SignalPayload.setup_score).
    setup_score: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # wave-pullback: the reaction candle (SignalPayload.pattern).
    pattern: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    # wave-pullback: D1, BTC, market, funding, OI when it was found (SignalPayload.context).
    context: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    # Whether send_telegram_message actually succeeded — previously computed
    # in service/app.py and returned to the caller as `notified`, but never
    # persisted, so a failed notification left no trace to audit later.
    telegram_notified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Telegram message_id of the signal message — the tracker replies to it
    # when the signal closes. Null for signals sent before this existed.
    telegram_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    # Trade Reviewer (scripts/trade_review.py): the stored ReviewPayload and
    # its verdict (CONFIRM | CAUTION | REJECT | FAILED; NULL = not reviewed).
    # Advisory only — set once by POST /signals/{id}/review.
    review: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    review_verdict: Mapped[str | None] = mapped_column(String, nullable=True, default=None)


class ScanRunRecord(Base):
    """One scan of a method: what it saw of each coin (toolkit/scan.py). Read by
    /scan, and later to measure which waiting coins became signals."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    method: Mapped[str] = mapped_column(String, nullable=False, index=True)
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    found: Mapped[int] = mapped_column(Integer, nullable=False)
    coins: Mapped[list] = mapped_column(JSON, nullable=False)


class AgentRunRecord(Base):
    """Journal of every conclusion the agent reaches, not just the ones that
    became a stored signal — ACCEPTED/REJECTED are logged by the service
    itself inside POST /signals (it already has everything it needs);
    NO_SETUP is the one outcome only the agent ever sees, reported via
    POST /agent-runs. Read back via GET /agent-runs (store.list_agent_runs,
    filterable by symbol/method) — scripts/local_run.py's agent reads its
    own recent conclusions through the `get_agent_run_history` tool before
    deciding, so a setup just REJECTED for an unaddressed reason isn't
    proposed again next run. Feeding this into confidence scoring
    numerically (vs. just giving the agent the raw history) remains out of
    scope."""

    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_method_symbol", "method", "symbol", "ran_at"),
                      Index("ix_agent_runs_ran_at", "ran_at"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)  # ACCEPTED | REJECTED | NO_SETUP
    signal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    errors: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
    summary: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # OpenRouter model that actually answered (fallback included) — stamped
    # by scripts/local_run.py from the API response, never by the LLM.
    model: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ShadowSignalRecord(Base):
    """A setup that was computed but not sent live — dropped by the agent's
    own rules (skip_reason) or rejected by validate.py (skip_reason
    "rejected_by_service", with `errors`). Tracked by service/tracker.py
    exactly like a live signal, so each dropping rule can be judged on
    outcomes. A separate table on purpose: nothing that reads `signals`
    (caps, dedupe, GET /signals, Telegram, live /stats, Sheets) can ever
    see a shadow by forgetting a filter."""

    __tablename__ = "shadow_signals"
    # The tracker, the Desk and the duplicate checks all ask for the ACTIVE ones.
    __table_args__ = (Index("ix_shadow_signals_status", "status", "symbol"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    direction: Mapped[str] = mapped_column(String, nullable=False)
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profits: Mapped[list] = mapped_column(JSON, nullable=False)
    rr: Mapped[float] = mapped_column(Float, nullable=False)  # recomputed from geometry
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    reasons: Mapped[list] = mapped_column(JSON, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    htf: Mapped[str] = mapped_column(String, nullable=False)
    ltf: Mapped[str] = mapped_column(String, nullable=False)
    candle_ts: Mapped[int] = mapped_column(Integer, nullable=False)
    skip_reason: Mapped[str] = mapped_column(String, nullable=False)
    errors: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
    status: Mapped[str] = mapped_column(String, nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    outcome_rr: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # OpenRouter model that actually answered (fallback included) — stamped
    # by scripts/local_run.py from the API response, never by the LLM.
    model: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # Max favorable / adverse excursion in R (|entry−SL|) on the scored
    # candles — updated by the tracker every run, final at close.
    mfe_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    mae_r: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # Latest price the tracker saw (close of its newest, possibly still-forming
    # candle) and when — display only (Sheet / GET /signals current_r).
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    price_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # First time the first partial exit of the management plan was taken
    # (service/management.py; legacy: TP1, or 3R for a single TP beyond it).
    # Set once by the tracker; also what makes its Telegram note go out only once.
    tp1_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Same, for the plan's lock level (legacy: 2R before the first target; stop moved to entry).
    be_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # Trade management resolved when stored (service/management.py::Plan.to_json,
    # absolute prices). NULL = stored before plans existed: legacy rules.
    management: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    # Partial exits taken so far (tracker), for the open P&L.
    partials_hit: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    # How it closed: STOP | TP | INVALIDATED | EXPIRED (tracker).
    close_reason: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # "high_q" | "standard" — the snapshot's High-Q label the agent copied.
    quality_tier: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # A close back beyond it early in the trade ends it (liquidity-sweep: the pool).
    invalidation_level: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # trend-pullback: the touched block overlaps fib 0.5-0.618 (stamped by
    # scripts/local_run.py from the snapshot). Label for stats only.
    fib_zone: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    poc_zone: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    # trend-pullback: zones the confirmation candle reacted at (SignalPayload.zone_type).
    zone_type: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    # The method's own setup score (SignalPayload.setup_score).
    setup_score: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # wave-pullback: the reaction candle (SignalPayload.pattern).
    pattern: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    # wave-pullback: D1, BTC, market, funding, OI when it was found (SignalPayload.context).
    context: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
