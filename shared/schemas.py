"""The signal wire format — what toolkit/emit.py sends and service/app.py receives.

Both halves import this from a neutral location so neither directory appears
to depend on the other's code.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class SignalPayload(BaseModel):
    symbol: str
    direction: Direction
    entry: float
    stop_loss: float
    take_profits: list[float]
    rr: float
    confidence: float = Field(ge=0.0, le=1.0)
    reasons: list[str]
    method: str
    htf: str
    ltf: str
    candle_ts: int
    # Stamped by scripts/local_run.py (not a tool-schema field the LLM fills).
    model: str | None = None
    # The snapshot's High-Q label (all of the method's High-Q facts hold),
    # copied by the agent; display and per-tier stats only.
    quality_tier: Literal["high_q", "standard"] | None = None
    # A close back beyond this level early in the trade ends it (the method's
    # management.invalidation_bars; liquidity-sweep: the swept pool). Must lie
    # between entry and the stop side (service/validate.py).
    invalidation_level: float | None = None
    # The latest snapshot's `scorecard` (toolkit/scorecard.py), stamped by
    # scripts/local_run.py (not a tool-schema field the LLM fills): one line
    # of scores for the Telegram message. Display only, not stored.
    scorecard: str | None = None
    # The latest snapshot's `watch_note`, stamped like `scorecard`: the body of
    # the THEO DÕI message a shadow-mode method with `shadow_watch` sends.
    watch_note: str | None = None
    # What the picture of the signal points at (toolkit/chart.py), stamped like
    # `scorecard`. Not stored; None or unusable = the message goes without one.
    chart: dict | None = None
    # trend-pullback: the touched block overlaps fib 0.5-0.618 of the impulse
    # (snapshot review.ob_fib.in_zone), stamped by scripts/local_run.py like
    # `scorecard`. Stored for per-label stats; never a bar.
    fib_zone: bool | None = None
    # trend-pullback: the confirmation candle reacted at the volume PoC of the
    # impulse (snapshot review.poc.at_poc). Stamped and stored like `fib_zone`; never a bar.
    poc_zone: bool | None = None
    # trend-pullback: the zones the confirmation candle reacted at, "+"-joined
    # (review setup_zone.zone_type: order_block / prior_high / ema50), stamped
    # by scripts/local_run.py like `fib_zone`. Stored for per-zone stats.
    zone_type: str | None = Field(default=None, max_length=64)
    # How good the setup is by the method's own code-computed number, stamped
    # like `zone_type`: trend-pullback setup_zone.confluence, liquidity-sweep
    # review.confidence.score (wave-pullback: a zone score until 2026-12-31, none since). Only compared within one method (service/repeat.py).
    setup_score: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    # wave-pullback: the reaction candle ("engulfing", "morning_star"...), stamped and stored like `zone_type`.
    pattern: str | None = Field(default=None, max_length=32)
    # wave-pullback: the snapshot's `context` (toolkit/context.py), stored for
    # per-label stats; `context_lines` = the same in words, for Telegram only.
    # Stamped like `scorecard`; never a bar.
    context: dict | None = None
    context_lines: str | None = None

    @field_validator("candle_ts")
    @classmethod
    def candle_ts_in_seconds(cls, value: int) -> int:
        # Epoch SECONDS (< year 2286). A millisecond value would overflow the
        # tracker's pd.Timestamp(unit="s") and leave the record stuck ACTIVE.
        if not 0 <= value < 10_000_000_000:
            raise ValueError("candle_ts must be a Unix timestamp in seconds, not milliseconds")
        return value

    @field_validator("take_profits")
    @classmethod
    def take_profits_non_empty(cls, value: list[float]) -> list[float]:
        if not value:
            raise ValueError("take_profits must not be empty")
        return value

    @field_validator("reasons")
    @classmethod
    def reasons_non_empty(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("reasons must not be empty")
        return value


class ReviewPayload(BaseModel):
    """POST /signals/{id}/review — the Trade Reviewer's opinion of an accepted
    signal (scripts/chart_review.py). Advisory: stored and sent as a Telegram
    reply, never changes the signal. FAILED = the review could not be
    completed (stored so the cron does not retry forever; no Telegram)."""

    # Stored rows also hold 1 (or none) = the scorecard reviewer until 2026-12-23,
    # 2 = this reviewer before it had to price its lean and TP1's odds,
    # and 3 = before it judged the factors behind those odds one by one.
    version: Literal[4] = 4
    verdict: Literal["CONFIRM", "CAUTION", "REJECT", "FAILED"]
    # The signal against the reviewer's own blind read: what it decided, and
    # the side it leaned to even when it would not enter.
    relation: Literal["same", "opposite", "none"] | None = None
    lean_relation: Literal["same", "opposite"] | None = None
    read: dict | None = None    # shared/review.py::READ_SCHEMA
    review: dict | None = None  # shared/review.py::REVIEW_SCHEMA
    breakeven_pct: float | None = None  # how often TP1 must be reached to pay
    barrier_r: float | None = None      # R to the nearest level in the way
    model: str | None = None
    cost_usd: float | None = None
    resubmits: int | None = None
    error: str | None = None

    @model_validator(mode="after")
    def _has_answers(self):
        if self.verdict != "FAILED" and not (self.read and self.review and self.lean_relation):
            raise ValueError("a verdict needs read, review and lean_relation")
        return self


class AgentRunPayload(BaseModel):
    """What the agent reports when it concludes there's no setup — the one
    outcome the service never otherwise sees, since nothing gets POSTed to
    /signals in that case."""

    symbol: str
    method: str
    summary: str
    model: str | None = None


class HeldReviewPayload(BaseModel):
    """/review: an open real trade or a signal not entered, by id, by coin, or
    neither (choose)."""

    trade_id: int | None = None
    signal_id: int | None = None
    coin: str | None = Field(default=None, max_length=40)
    reply_to: int | None = None


class ScanPayload(BaseModel):
    """What one scan of a method saw (toolkit/scan.py), kept for /scan."""

    method: str
    found: int = Field(ge=0)  # coins the screener kept, before max_candidates_per_run
    coins: list[dict] = Field(max_length=100)


class SkipReason(str, Enum):
    """Why a computed setup was not sent as a live signal. A closed set, so
    shadow outcomes can be grouped and judged per rule."""

    RR_BELOW_MIN = "rr_below_min"
    RR_ABOVE_MAX = "rr_above_max"
    SL_OUT_OF_RANGE = "sl_out_of_range"
    LOW_CONFIDENCE = "low_confidence"
    # Retired 2026-12-15: zone_gap_atr > 0.1 was briefly a hard SKILL rule; the
    # replay showed the setups it dropped did no worse. Kept so any stored row
    # stays valid; not offered to the agent.
    PULLBACK_NOT_REACHED = "pullback_not_reached"
    # Entry rules since 2026-12-15: the pullback must last min_pullback_bars,
    # reach an H1/H4 order block (setup_geometry.order_block_touch), and the LTF
    # must show a reaction (setup_geometry.pullback_reaction).
    PULLBACK_TOO_YOUNG = "pullback_too_young"
    NO_ORDER_BLOCK_TOUCH = "no_order_block_touch"    # retired 2026-12-20: no_setup_zone
    NO_LTF_REACTION = "no_ltf_reaction"              # retired 2026-12-20: no_confirmation
    # trend-pullback since 2026-12-20 (review.checks, toolkit/setup_zones.py): the
    # pullback reacted at no zone (OB / prior swing / EMA50), went less than
    # min_pullback_fib of its impulse, the candle has no pattern+volume+EMA50
    # close, or entry is too far from the zone.
    NO_SETUP_ZONE = "no_setup_zone"
    SHALLOW_PULLBACK = "shallow_pullback"
    NO_CONFIRMATION = "no_confirmation"
    FAR_FROM_ZONE = "far_from_zone"
    # 2026-12-21: the pullback ran into a strong D1 zone against the trade
    # (review.checks.clear_of_d1_zone, toolkit/htf_zones.py).
    D1_ZONE = "d1_zone"
    # docs/strategies-review.md (2026-12-19), trend-pullback: the review's
    # mandatory bars, read from the snapshot's `review.checks`.
    WEAK_TREND = "weak_trend"                    # EMA gap / stretch from the HTF EMA
    LOW_OB_SCORE = "low_ob_score"                # retired after the 2026-12-19 replay (score is a fact)
    WEAK_REACTION = "weak_reaction"              # retired 2026-12-20: no_confirmation
    # wave-pullback (toolkit/wave.py): the pattern came without the volume, or
    # price is not back beyond the fast H4 EMA. Both still send a note to watch.
    LOW_VOLUME = "low_volume"
    BELOW_FAST_EMA = "below_fast_ema"
    D1_ADX_HIGH = "d1_adx_high"                  # all else held, but the D1 trend is too strong
    # Both methods.
    VOLATILITY_OUT_OF_BAND = "volatility_out_of_band"
    CROWDED_FUTURES = "crowded_futures"          # funding + OI against the trade
    # liquidity-sweep.
    WEAK_SWEEP = "weak_sweep"                    # sweep bar volume below min_sweep_volume
    NO_INTERNAL_FVG = "no_internal_fvg"          # the move into the CHoCH left no gap (liquidity.choch_min_fvg_atr)
    WEEKEND = "weekend"                          # sweep bar on Saturday/Sunday UTC (liquidity.weekdays_only)
    CHOCH_TOO_FAST = "choch_too_fast"            # retired 2026-12-22: CHoCH timing is a fact
    CLOSED_BACK_BEYOND_POOL = "closed_back_beyond_pool"
    # breakout-volume (toolkit/breakout.py `checks`).
    WEAK_BREAKOUT_CANDLE = "weak_breakout_candle"  # breakout-volume: body too small (ATR or share of the range)
    AGAINST_HTF_TREND = "against_htf_trend"      # breakout-volume: H4 trend is not with the trade
    SMALL_BREAKOUT = "small_breakout"            # closed < min_break_atr beyond the structure level
    WEAK_BREAKOUT_VOLUME = "weak_breakout_volume"
    # Retired after the 2026-12-19 replay (now facts, `review.flags`); kept so
    # a stored row stays valid, not offered to the agent.
    LOW_POOL_SCORE = "low_pool_score"
    ENTRY_FAR_FROM_POOL = "entry_far_from_pool"
    NO_ROOM_TO_POOL = "no_room_to_pool"
    REJECTED_BY_SERVICE = "rejected_by_service"
    # The method runs in `mode: shadow` (config method.methods): the service
    # stores its valid signals here instead of sending them.
    METHOD_SHADOW_MODE = "method_shadow_mode"
    # The Desk (service/desk.py): a valid signal held back.
    DESK_SAME_TIME = "desk_same_time"            # too many of its direction at the same moment
    DESK_WEEK_FULL = "desk_week_full"
    # service/repeat.py: the method already has this coin + direction open and
    # the new setup is not better than it.
    REPEAT_NOT_BETTER = "repeat_not_better"
    # Better, but within dedupe_hours of the open one: refused, scored to judge that rule.
    REPEAT_TOO_SOON = "repeat_too_soon"
    OTHER = "other"


class ShadowSetupPayload(BaseModel):
    """A setup with concrete entry/SL/TP that was dropped — tracked like a
    signal (never notified) so the rule that dropped it can be judged on
    outcomes. No `rr`: the service recomputes it from geometry."""

    symbol: str
    direction: Direction
    entry: float
    stop_loss: float
    take_profits: list[float]
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reasons: list[str]
    method: str
    htf: str
    ltf: str
    candle_ts: int
    skip_reason: SkipReason
    model: str | None = None
    quality_tier: Literal["high_q", "standard"] | None = None
    invalidation_level: float | None = None
    fib_zone: bool | None = None  # as SignalPayload.fib_zone
    poc_zone: bool | None = None  # as SignalPayload.poc_zone
    zone_type: str | None = Field(default=None, max_length=64)  # as SignalPayload.zone_type
    setup_score: float | None = Field(default=None, ge=0, allow_inf_nan=False)  # as SignalPayload.setup_score
    pattern: str | None = Field(default=None, max_length=32)  # as SignalPayload.pattern
    context: dict | None = None  # as SignalPayload.context
    # The note of a setup code dropped but the method still wants watched
    # (toolkit/strategies.py `watch_reasons`). Not stored; never the agent's text.
    watch_note: str | None = None

    _non_empty_tps = field_validator("take_profits")(SignalPayload.take_profits_non_empty.__func__)
    _candle_ts_seconds = field_validator("candle_ts")(SignalPayload.candle_ts_in_seconds.__func__)
    _non_empty_reasons = field_validator("reasons")(SignalPayload.reasons_non_empty.__func__)

    @classmethod
    def from_signal(cls, signal: SignalPayload, skip_reason: SkipReason | str) -> "ShadowSetupPayload":
        return cls(**signal.model_dump(exclude={"rr"}), skip_reason=skip_reason)


class RealEditPayload(BaseModel):
    """Numbers the trader typed for a real trade; what is left out stays."""

    model_config = ConfigDict(extra="forbid")

    entry: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    stop_loss: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    take_profits: list[Annotated[float, Field(gt=0, allow_inf_nan=False)]] | None = Field(
        default=None, min_length=1, max_length=5)
    risk_usd: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    fill_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reason: str | None = Field(default=None, min_length=1, max_length=300)  # only for a trade the trader typed


class ManualTradePayload(RealEditPayload):
    """/vao: a trade of the trader's own."""

    coin: str = Field(min_length=1, max_length=40)
    direction: Direction
    stop_loss: float = Field(gt=0, allow_inf_nan=False)
    take_profits: list[Annotated[float, Field(gt=0, allow_inf_nan=False)]] = Field(min_length=1, max_length=5)
    message_id: int  # the message it was typed in; the same one twice is one trade


class CloseCoinPayload(BaseModel):
    """/dong: the open real trade on `coin`, or a choice."""

    model_config = ConfigDict(extra="forbid")

    coin: str | None = Field(default=None, max_length=40)
    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class RealEntryPayload(RealEditPayload):
    action: Literal["enter", "skip"]


class PricePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class TelegramMessagePayload(BaseModel):
    """A message the bot sent, and what it is about."""

    model_config = ConfigDict(extra="forbid")

    message_id: int
    signal_id: int | None = None
    real_trade_id: int | None = None
