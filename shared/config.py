"""Shared config schema — the single source of truth for every tunable parameter.

Loaded from config/config.yaml by toolkit/, scripts/ (agent loop) and service/
(all on the same VPS), so neither directory needs to depend on
the other's code.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from typing import Annotated, Literal

from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ConfigError(Exception):
    """Raised when config/config.yaml fails validation."""


class UniverseConfig(BaseModel):
    mode: str
    limit: int
    quote: str
    min_quote_volume_24h: float
    include: list[str] = []
    exclude: list[str] = []
    static: list[str] = []
    # Binance `underlyingType` allowlist (COIN = crypto; EQUITY/COMMODITY/FX...
    # are TradFi perps). Empty = no filter. `include` bypasses it.
    underlying_types: list[str] = []
    # Liquidity: quote value resting within ±depth_band_pct% of mid on the
    # thinner side of the book must reach min_depth_usd (0 = off). Separates
    # real coins from wash-traded/pumped ones that a volume rank promotes.
    min_depth_usd: float = Field(default=0, ge=0)
    depth_band_pct: float = Field(default=2.0, gt=0)
    # Days since Binance listing (market `created`); 0 = off.
    min_listing_days: int = Field(default=0, ge=0)


class TimeframePreset(BaseModel):
    htf: str
    ltf: str
    htf_bars: int
    ltf_bars: int
    # Optional middle frame (liquidity-sweep: H4 context, H1 sweep, M15 entry).
    mid: str | None = None
    mid_bars: int = 0


class TimeframesConfig(BaseModel):
    active: str
    presets: dict[str, TimeframePreset]


class ManagementConfig(BaseModel):
    """Trade management of one method (service/management.py), resolved into
    prices when a signal is stored. Defaults = the rules every method used
    before 2026-12-19 ("legacy"): half at TP1 (two TPs) or at 3R (one TP
    beyond it), stop to entry there, or at 2R when the first target is
    further. Records stored before plans existed are scored with these."""

    # (level, fraction): level "tp1" / "tp" or an R multiple. Two or more TPs:
    # the rest closes at the final TP. One TP: "tp" is the TP itself.
    partials_two_tp: list[tuple[str | float, float]] = Field(default_factory=lambda: [("tp1", 0.5)])
    partials_one_tp: list[tuple[str | float, float]] = Field(default_factory=lambda: [(3.0, 0.5)])
    # Two TPs: close at least this many R at TP1. The share there is then
    # tp1_bank_r / (R of TP1), rounded up to a whole %, instead of the one in
    # partials_two_tp; a TP1 nearer than this closes the whole trade.
    tp1_bank_r: float | None = Field(default=None, gt=0)
    # One TP: the rest (all of it without partials) does not close at the TP, it
    # runs on (trailing/expiry).
    one_tp_runner: bool = False
    stop_to_entry_after_partial: bool = True
    # Once price reaches lock_at_r, the stop moves to lock_stop_r (0 = entry).
    lock_at_r: float | None = Field(default=2.0, gt=0)
    lock_stop_r: float = Field(default=0.0, ge=0)
    lock_only_before_first_target: bool = True
    # Runner after the last partial: stop trails the latest confirmed LTF swing.
    # "distance": from the entry on, the stop stays trail_r × 1R behind the best
    # price of the LTF candles already closed.
    trail: Literal["none", "ltf_swing", "distance"] = "none"
    trail_fractal: int = Field(default=2, ge=1)
    trail_r: float | None = Field(default=None, gt=0)
    # A close (tracker timeframe) back beyond the signal's invalidation_level
    # within this many bars after entry closes the trade at that close.
    invalidation_bars: int | None = Field(default=None, ge=1)

    @field_validator("partials_two_tp", "partials_one_tp")
    @classmethod
    def _levels(cls, value: list) -> list:
        for at, fraction in value:
            if isinstance(at, str) and at not in ("tp1", "tp"):
                raise ValueError(f"partial level '{at}' must be 'tp1', 'tp' or a number of R")
            if not 0 < fraction <= 1:
                raise ValueError(f"partial fraction {fraction} must be in (0, 1]")
        if sum(f for _, f in value) > 1 + 1e-9:
            raise ValueError("partial fractions add up to more than 1")
        return value

    @model_validator(mode="after")
    def _trail_width(self) -> "ManagementConfig":
        if self.trail == "distance" and self.trail_r is None:
            raise ValueError("trail: distance needs trail_r")
        return self


class MethodSettings(BaseModel):
    """Per-method settings under `method.methods.<skill name>`. Unset fields
    fall back to the global ones. The method's code is registered in
    toolkit/strategies.py, its rules live in .claude/skills/<name>/SKILL.md."""

    # shadow: every signal of this method is stored as a shadow setup
    # (skip_reason=method_shadow_mode) — scored, never sent to Telegram, never
    # counted against the live caps/dedupe.
    mode: Literal["live", "shadow"] = "live"
    # One THEO DÕI message (no entry/SL/TP) per shadow stored: every valid setup
    # in mode shadow; in any mode, one code dropped for a `watch_reasons` of the
    # method (toolkit/strategies.py). Needs a `watch_note` in the method's snapshot (breakout-volume, daily-breakout, wave-pullback).
    shadow_watch: bool = False
    timeframes: str | None = None  # a preset name in timeframes.presets
    max_candidates_per_run: int | None = Field(default=None, gt=0)
    # Overrides agent.max_parallel. 1 = one coin after the other in the screener's
    # order, so its best one also reaches the service (and the Desk) first.
    max_parallel: int | None = Field(default=None, ge=1)
    expire_after_bars: int | None = Field(default=None, gt=0)  # in this method's LTF bars
    # Cron schedule (5 fields) of this method's agent run; deploy/provision.sh
    # writes one cron line per method from it (scripts/deploy_cron.py). None =
    # no cron, run by hand only.
    cron: str | None = None
    # Cap on this method's ACTIVE live signals, on top of the shared
    # signals.max_active_total/per_symbol — keeps a frequent method from
    # taking every slot. None = only the shared caps.
    max_active: int | None = Field(default=None, gt=0)
    # Trade management of this method's signals; None = the legacy rules.
    management: ManagementConfig | None = None
    # Stricter RR floors for this method (service/validate.py). May only
    # tighten risk.min_rr / risk.min_rr_tp2 (load_config checks).
    min_rr: float | None = Field(default=None, gt=0)
    min_rr_tp2: float | None = Field(default=None, gt=0)
    # Hours a real trade of this method waits for its entry; None = real.pending_hours.
    real_pending_hours: float | None = Field(default=None, gt=0)
    # D1 zone check (toolkit/htf_zones.py): off = facts still returned, check always true.
    d1_zone_check: bool = True
    # Hours a coin + direction this method has open is refused outright; None =
    # signals.dedupe_hours. The Desk keeps the global one.
    dedupe_hours: float | None = Field(default=None, gt=0)
    # A coin + direction this method already has open, after dedupe_hours:
    # send it only if it beats every open one by this score (service/repeat.py).
    # "never" = not while one is open. None = no comparison, always sent.
    repeat_by: Literal["zones", "confidence", "never"] | None = None

    @field_validator("cron")
    @classmethod
    def _five_fields(cls, value: str | None) -> str | None:
        if value is not None and len(value.split()) != 5:
            raise ValueError(f"cron '{value}' must have 5 fields (minute hour day month weekday)")
        return value



class MethodConfig(BaseModel):
    active: str  # the method `scripts.local_run` runs without --method
    # scripts/local_run.py slices a candidate list with this (candidates[:n])
    # — non-positive truncates from the wrong end or silently empties the
    # list, so it must be rejected here rather than produce a misleading
    # "no candidates found" downstream.
    max_candidates_per_run: int = Field(gt=0)
    methods: dict[str, MethodSettings] = Field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedMethod:
    """Everything that differs per method, with the global fallbacks applied."""

    name: str
    mode: str
    preset_name: str
    preset: TimeframePreset
    max_candidates_per_run: int
    expire_after_bars: int
    max_parallel: int = 1
    cron: str | None = None
    max_active: int | None = None
    is_default: bool = False  # = method.active, run when local_run gets no --method
    management: ManagementConfig = field(default_factory=ManagementConfig)
    min_rr: float = 1.0
    min_rr_tp2: float = 2.0
    d1_zone_check: bool = True
    real_pending_hours: float = 4
    shadow_watch: bool = False
    repeat_by: str | None = None
    dedupe_hours: float = 12

    @property
    def log_file(self) -> str:
        """Its cron log (repo root). The default method keeps the original name."""
        return "agent_run.log" if self.is_default else f"agent_{self.name}.log"


class ScreenerConfig(BaseModel):
    require_htf_trend: bool
    min_atr_pct: float
    max_atr_pct: float
    max_distance_to_ema_atr: float
    ema_fast: int
    ema_slow: int
    # LTF EMA order must agree with the HTF direction (close > fast > slow for
    # LONG). Default False keeps older configs' behavior; config.yaml sets it.
    require_ltf_alignment: bool = False
    # docs/strategies-review.md trend strength, as a cheap exclusion:
    # |EMA fast − EMA slow| on the HTF in HTF ATR, and the last LTF close
    # within this many HTF ATR of the HTF EMA fast. None = off (old behavior).
    min_htf_ema_gap_atr: float | None = None
    max_close_to_htf_ema_atr: float | None = None


class RiskConfig(BaseModel):
    min_rr: float                   # the first (or only) take-profit
    max_rr: float
    min_rr_tp2: float = 2.0         # every take-profit after the first
    max_price_drift_pct: float      # hard ceiling, % of live price
    max_price_drift_atr: float      # main drift limit, in LTF ATR units (service-computed ATR)
    require_sl_side_check: bool
    atr_period: int
    risk_per_trade_usd: float
    # A signal's newest candle closed at most this many LTF candles ago; None = not checked.
    max_candle_age_bars: float | None = Field(default=2, gt=0)


class CostsConfig(BaseModel):
    """Exchange fees in % of the traded value (service/costs.py), for net_r."""

    model_config = ConfigDict(extra="forbid")

    maker_pct: float = Field(default=0.02, ge=0)
    taker_pct: float = Field(default=0.05, ge=0)


def _manual_management() -> ManagementConfig:
    return ManagementConfig(tp1_bank_r=1.0, partials_one_tp=[], lock_at_r=None)


class ManualTradeConfig(BaseModel):
    """Trades the trader types in with /vao, with no signal behind them."""

    model_config = ConfigDict(extra="forbid")

    draft_hours: float = Field(default=4, gt=0)  # typed but not entered for longer: type it again
    pending_hours: float = Field(default=12, gt=0)
    drift_warn_r: float = Field(default=0.25, gt=0)  # price moved this far since the review: say so when entering
    management: ManagementConfig = Field(default_factory=_manual_management)


class RealConfig(BaseModel):
    """Trades the trader really takes, followed over Telegram
    (service/real_trades.py). Tracking only: nothing is ever sent to an exchange."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    pending_hours: float = Field(default=4, gt=0)  # unfilled for longer = no longer tracked
    # A typed entry/SL (TP) further than this from the price is taken for a typo.
    max_edit_distance_pct: float = Field(default=15, gt=0)
    max_tp_distance_pct: float = Field(default=50, gt=0)
    trail_notify_r: float = Field(default=0.25, gt=0)  # smallest trailing-stop move worth a message
    near_entry_r: float = Field(default=0.25, gt=0)  # /tinhieu: the price still counts as near the entry
    manual: ManualTradeConfig = Field(default_factory=ManualTradeConfig)


class SignalsConfig(BaseModel):
    dedupe_hours: float
    max_active_per_symbol: int
    max_active_total: int
    expire_after_bars: int
    # Khung nến tracker dùng để xét chạm SL/TP (kể cả nến đang chạy) — nhỏ hơn
    # LTF để ít gặp cảnh 1 nến chạm cả SL lẫn TP. EXPIRED vẫn đếm theo LTF.
    tracker_timeframe: str = "15m"
    # A closed trade that made less than this many R is a breakeven, not a win
    # (service/management.py::status_of). 0 = any profit is a win.
    min_win_r: float = Field(default=0.0, ge=0)
    # Telegram when a scanner signal hits TP1, moves its stop or closes. False =
    # only new signals; real trades always report (service/real_tracker.py).
    notify_updates: bool = True


class DeskConfig(BaseModel):
    """service/desk.py: which valid signals are held back (stored as shadows)."""

    enabled: bool = False
    max_same_direction: int = Field(default=2, ge=1)   # LONGs (or SHORTs) sent within window_minutes, all methods
    window_minutes: float = Field(default=45, gt=0)
    max_per_week: int = Field(default=40, ge=1)        # from Monday 0:00 in Vietnam


class AgentConfig(BaseModel):
    model: str
    per_session_budget_usd: float
    schedule_timezone: str
    schedule_offset_minutes: int
    # Candidates analyzed at once (threads). 1 = sequential (old behavior).
    max_parallel: int = Field(default=1, ge=1)
    # Per-request OpenRouter timeout — the SDK default (600 s × 3 attempts)
    # lets one hung request hold a whole hourly run.
    request_timeout_seconds: float = Field(default=300.0, gt=0)
    max_retries: int = Field(default=1, ge=0)
    # Tried in order by OpenRouter when `model` errors/429s/times out (its
    # `models` request param). The model that actually answered is what gets
    # stored on each signal/shadow/agent_run.
    fallback_models: list[str] = Field(default_factory=list)
    # Drop a coin that fails a mandatory condition without asking the model
    # (scripts/prefilter.py).
    prefilter: bool = True


class ServiceConfig(BaseModel):
    base_url: str
    binance_host: str


class SheetsConfig(BaseModel):
    enabled: bool
    spreadsheet_id: str = ""
    # DB giữ signal mãi mãi, Sheet thì không nên — xem comment trong
    # service/sheets_sync.py::sync_to_sheet.
    max_rows: int = 500


class SetupGeometryConfig(BaseModel):
    """Parameters of the deterministic SL/RR facts in the snapshot
    (toolkit/market.py::setup_geometry). Defaults come from the mechanical
    replay in docs/research/sl-geometry.md."""

    # LTF bars searched back for the trend extreme the pullback started from.
    leg_lookback_bars: int = Field(default=30, ge=3)
    # SL = pullback-leg extreme ∓ this × ATR(LTF).
    sl_buffer_atr: float = Field(default=0.5, ge=0)
    # ±bars that define a swing for resistance_levels/support_levels (TP).
    htf_level_swing_lookback: int = Field(default=8, ge=1)
    # LTF bars since the trend extreme below which the pullback is too young
    # to enter (read by SKILL.md from the snapshot's `params`).
    min_pullback_bars: int = Field(default=3, ge=1)
    # pullback_reaction: a body of at most this × ATR is "small"; so is a candle
    # whose wick against the trade is at least this share of its range.
    small_body_atr: float = Field(default=0.3, gt=0)
    long_wick_ratio: float = Field(default=0.5, gt=0, le=1)
    # Order blocks (toolkit/order_blocks.py): a close beyond the extremes of
    # this many candles is the break of structure that forms one...
    order_block_break_bars: int = Field(default=10, ge=2)
    # ...and it is ignored this many candles of its own timeframe later.
    order_block_max_age_htf: int = Field(default=60, ge=1)
    order_block_max_age_ltf: int = Field(default=120, ge=1)
    # Validity (toolkit/order_blocks.py::BlockRules): what is not a block at
    # all. Ages above count from the block candle too. Defaults = no bar.
    order_block_min_body_atr: float = Field(default=0.0, ge=0)        # block candle body, ATR of its TF
    order_block_max_height_atr: float | None = Field(default=None, gt=0)  # zone height (wick to wick)
    order_block_breaker_break_atr: float = Field(default=0.0, ge=0)   # breaker: close through by ≥ N ATR
    order_block_leave_atr: float = Field(default=0.0, ge=0)           # trend extreme beyond near edge, LTF ATR

    # --- docs/strategies-review.md (2026-12-19). Facts in the snapshot; the
    # thresholds that decide are SKILL.md's, these only shape the numbers.
    # Order-block score (toolkit/order_blocks.py::score_order_block), 0..5.5.
    ob_score_body_atr: tuple[float, float] = (0.6, 0.4)          # body >= full / half, ATR
    ob_score_volume: tuple[float, float] = (1.4, 1.2)            # volume / median of 20 before
    ob_score_from_extreme_atr: tuple[float, float, float, float] = (0.8, 2.2, 0.5, 2.8)  # full band, half band
    ob_score_untested_bars: int = Field(default=10, ge=1)        # no close beyond the block in N bars
    ob_score_ema_atr: tuple[float, float] = (1.0, 1.5)           # block's near edge to EMA20
    # Reaction quality (toolkit/market.py::reaction_quality), 3 conditions.
    reaction_engulf: float = Field(default=0.6, gt=0, le=1)      # of the last pullback body
    reaction_volume: float = Field(default=1.4, gt=0)            # x median of 12 bars
    reaction_volume_bars: int = Field(default=12, ge=3)
    reaction_pin_wick_body: float = Field(default=1.5, gt=0)     # wick against the pullback >= N x body
    # Stop: pullback extreme ∓ max(buffer by ATR% regime, share x leg), floor.
    # Defaults = the old fixed sl_buffer_atr; config.yaml sets the review's values.
    sl_regime: list[tuple[float, float]] = Field(default_factory=list)  # (ATR% of LTF close below, buffer ATR)
    sl_leg_share: float = Field(default=0.0, ge=0)               # x |entry − pullback extreme|
    sl_min_atr: float = Field(default=0.0, ge=0)                 # stop never closer than this, ATR
    # Targets: TP1 = fixed R, or a high-volume swing nearer than tp1_volume_max_r.
    tp1_r: float | None = Field(default=None, gt=0)              # None = the old structural plan
    tp1_volume_max_r: float = Field(default=2.0, gt=0)
    tp1_volume_ratio: float = Field(default=1.3, gt=0)           # swing candle volume / median 20
    tp1_swing_fractal: int = Field(default=2, ge=1)
    tp2_min_r: float = Field(default=2.8, gt=0)                  # HTF swing at least this far
    one_tp_r: float | None = Field(default=2.0, gt=0)            # no TP2: one TP here (None = at TP1)
    two_tp_min_rr1: float = Field(default=0.0, ge=0)             # a TP1 nearer than this is the only TP
    # Cautious-entry hint (setup_geometry.stop_entry): a stop order beyond the
    # reaction bar, valid this many LTF bars (docs/research/trend-confirmation.md).
    stop_entry_valid_bars: int = Field(default=3, gt=0)
    # Trend strength (HTF).
    min_htf_ema_gap_atr: float = Field(default=0.5, ge=0)
    max_htf_close_to_ema_atr: float = Field(default=2.2, gt=0)
    # Fibonacci position of the touched block (review.ob_fib): fact and label
    # only, never a bar. Impulse = from the extreme of the `fib_impulse_bars`
    # LTF bars before the trend extreme to the trend extreme.
    fib_impulse_bars: int = Field(default=48, ge=2)
    fib_zone: tuple[float, float] = (0.5, 0.618)
    # Volume PoC of that impulse (review.poc, docs/research/trend-poc.md): a label and a High-Q condition, never a bar.
    poc_bin_atr: float = Field(default=0.1, gt=0)   # price bin of the M15 volume profile
    poc_tol_atr: float = Field(default=0.25, ge=0)  # a wick this near the PoC touched it
    order_block_breakers: bool = False   # breaker blocks count as touched blocks too
    # The review's mandatory bars, shown in the snapshot's `checks`.
    min_ob_score: float = 3.5   # fact only (`ob_score`): not a mandatory bar since the 2026-12-19 replay
    min_reaction_count: int = Field(default=2, ge=0, le=3)  # retired 2026-12-20 (replays of the old rules only)
    # --- Setup zones and confirmation candle (toolkit/setup_zones.py, 2026-12-20).
    # A zone counts when one of the last N LTF candles (the confirmation included) wicked into it.
    zone_reaction_bars: int = Field(default=2, ge=1)
    ema_touch_tol_atr: float = Field(default=0.1, ge=0)          # EMA50 zone: wick within N ATR of it
    prior_high_fractal: int = Field(default=3, ge=1)             # earlier swing high/low: ±N LTF candles
    prior_high_break_atr: float = Field(default=0.3, ge=0)       # ...closed through by ≥ N ATR on the impulse
    prior_high_tol_atr: float = Field(default=0.25, ge=0)        # ...retested: wick within N ATR
    pin_wick_body: float = Field(default=2.0, gt=0)              # pinbar: wick against the pullback ≥ N × body
    pin_wick_range: float = Field(default=0.5, gt=0, le=1)       # ...and ≥ this share of the candle
    engulf_max_bars: int = Field(default=2, ge=1)                # engulfing may cover a run of up to N against-trade candles
    engulf_max_pause: int = Field(default=0, ge=0, le=3)         # ...with up to N small candles in between; 0 = none
    min_pullback_fib: float = Field(default=0.382, ge=0, lt=1)   # pullback depth on its impulse (Fibonacci)
    max_entry_to_zone_atr: float = Field(default=1.0, gt=0)      # entry to the reacted zone, LTF ATR
    high_q_min_confluence: int = Field(default=2, ge=1)          # High-Q: zones reacted at (+1 in the fib band)
    # High-Q label (all must hold).
    high_q_ob_score: float = 4.0
    high_q_min_rr1: float = 1.8


class LiquidityConfig(BaseModel):
    """Parameters of the liquidity-sweep facts (toolkit/liquidity.py) and its
    screener. Defaults = the base rules of the replay in
    docs/research/liquidity-sweep.md (mechanically slightly negative after
    fees; the method is a scanner for the trader, see its SKILL.md)."""

    pool_swing: int = Field(default=5, ge=2)          # H4 bars each side of a pool
    pool_max_age_htf: int = Field(default=60, ge=1)   # pool lifetime, H4 bars
    equal_tol_atr: float = Field(default=0.1, ge=0)   # "equal highs" tolerance, H4 ATR
    max_depth_atr: float = Field(default=1.5, gt=0)   # deeper wick = not a sweep, H1 ATR
    choch_fractal: int = Field(default=2, ge=1)       # M15 swing low/high: ±N bars
    choch_window_bars: int = Field(default=16, ge=1)  # M15 bars after the sweep hour
    # Early CHoCH: newest swing of candle bodies, close beyond it by N ATR M15 (toolkit/liquidity.py::find_choch).
    choch_break_atr: float | None = Field(default=None, ge=0)
    choch_min_fvg_atr: float | None = Field(default=None, gt=0)  # the CHoCH must leave a gap >= N ATR M15; None = not required
    choch_break_wick: bool = False       # ...and its wick must pass the swing's lowest wick
    # Targets / nearest opposite level: skip H4 swings a later H4 bar closed through.
    standing_levels_only: bool = False
    # Old D1 high/low still standing: ±N daily bars; "reached" within N ATR D1. A fact, never a check.
    d1_swing: int = Field(default=2, ge=1)
    d1_near_atr: float = Field(default=0.25, ge=0)
    sl_buffer_atr: float = Field(default=0.1, ge=0)   # beyond the extreme, H1 ATR

    # --- docs/strategies-review.md (2026-12-19). Defaults reproduce the rules
    # before it; config.yaml sets the review's values.
    # Previous day / week high-low as pools too ("pdh", "pwh"...).
    period_pools: bool = False
    # Pool score (toolkit/liquidity.py::pool_score).
    score_equal_atr: float = 0.25        # another swing within N ATR H4: +1
    score_tight_atr: float = 0.15        # ... within N ATR: +0.5 more
    score_tests: int = 3                 # >= N tests of the zone in score_test_bars H4 bars: +1
    score_test_bars: int = 20
    score_period_atr: float = 0.25       # matches PDH/PDL/PWH/PWL within N ATR H4: +1.5
    score_poc_atr: float = 0.5           # volume-profile POC within N ATR H4: +1
    score_poc_bars: int = 20             # H4 bars of the profile
    # Stop: cluster extreme + max(sl_min_atr, sl_wick_share x sweep wick), H1 ATR;
    # + sl_long_wick_extra_atr when the wick is longer than sl_long_wick_atr.
    sl_min_atr: float | None = None      # None = the old fixed sl_buffer_atr
    sl_wick_share: float = 0.3
    sl_long_wick_atr: float = 1.5
    sl_long_wick_extra_atr: float = 0.3
    # Targets: TP1 at a fixed R (None = old: nearest opposite pool >= min_rr),
    # TP2 = first opposite pool at least tp2_min_r away; without one, a single
    # TP at the nearest pool.
    tp1_r: float | None = None
    tp2_min_r: float = 2.4
    # Order flow window after the sweep bar, H1 bars, for the OI change.
    oi_after_bars: int = 2
    # Sweep quality: aggressive buyers' share (SHORT; 1 − it for LONG) that a
    # rejected sweep candle "absorbed".
    taker_absorbed: float = 0.55
    # The bars. Mandatory (`checks`): min_sweep_volume, fail_close_back_bars,
    # min_confidence, weekdays_only. CHoCH timing is only a fact since
    # 2026-12-22 (docs/research/sweep-smc.md). The rest are facts (`flags`,
    # High-Q): the 2026-12-19 replay found pool score / entry distance harmful.
    min_pool_score: float = 2.5
    min_wick_atr: float = 0.35           # wick beyond the pool, H1 ATR
    min_sweep_volume: float = 1.7        # sweep bar volume / median of the 20 H1 before
    min_wick_ratio: float = Field(default=0.0, ge=0, le=1)  # sweep bar: rejection wick / whole candle
    weekdays_only: bool = True           # sweep bar on Saturday/Sunday (UTC) = shadow `weekend`, not sent
    max_entry_to_pool_atr: float = 1.8   # H1 ATR
    fail_close_back_bars: int = 4        # M15 closes back beyond the pool within N bars = invalid
    min_room_r: float = 1.4              # nearest opposite pool at least this far, R
    # Confidence score (sweep_confidence): base + bonuses - breakout penalties.
    conf_base: float = 0.5
    conf_fvg_atr: float = 0.5            # the move into the CHoCH left a fair value gap >= N ATR M15
    conf_fvg_bonus: float = 0.10
    conf_room_r: float = 0.5             # nearest opposite H4 pool closer than N R: obstacle, still sent
    conf_room_penalty: float = 0.10
    conf_volume: float = 1.8
    conf_volume_bonus: float = 0.10
    conf_close_extreme: float = 0.25     # close in this share of the candle at the far end
    conf_close_bonus: float = 0.08
    conf_oi_drop_pct: float = 0.8        # OI down at least this % within oi_after_bars
    conf_oi_bonus: float = 0.10
    conf_oi_up_penalty: float = 0.15     # OI up >= filters.oi_up_pct after the sweep
    conf_funding_penalty: float = 0.10   # funding extreme in the breakout's direction
    conf_extreme_volume: float = 3.5     # this volume AND OI up: one more penalty
    conf_extreme_volume_penalty: float = 0.05
    # SKILL's SL distance range, H1 ATR: only used to choose between sweeps that
    # confirmed together (toolkit/sweep.py::pick_setup).
    sl_range_atr: tuple[float, float] = (0.5, 3.5)
    min_confidence: float = 0.40  # send floor; was the review's 0.70 (see docs/research/strategies-review-replay.md)
    # High-Q label.
    high_q_confidence: float = 0.75
    high_q_volume: float = 2.0
    high_q_min_rr1: float = 1.6


class FiltersConfig(BaseModel):
    """Filters the review applies to both methods (docs/strategies-review.md,
    "Filter chung"). Facts in each snapshot; SKILL.md decides."""

    # ATR of the entry-side H1 frame / close, % (outside = too quiet / too wild).
    atr_pct_h1: tuple[float, float] = (0.8, 2.8)
    # Sessions, hours in UTC+7 as the review wrote them: [start, end).
    session_prime_utc7: tuple[int, int] = (14, 21)
    session_thin_utc7: tuple[int, int] = (0, 7)
    # Crowded futures: funding beyond these with open interest up >= oi_up_pct (4h).
    funding_long_max: float = 0.0005     # 0.05%
    funding_short_min: float = -0.0004   # -0.04%
    oi_up_pct: float = 2.0


class BreakoutConfig(BaseModel):
    """Facts of the breakout-volume method (toolkit/breakout.py): an H1 close
    beyond the structure level (last lower high of a falling wave / top of a
    sideways range, SHORT mirrored) by >= min_break_atr ATR, on >=
    min_rel_volume x the mean volume of the previous volume_mean_bars bars.
    Stop sl_atr ATR H1 from entry, one target at tp_r R.
    docs/research/breakout-structure.md."""

    model_config = ConfigDict(extra="forbid")  # a leftover range_bars must not be ignored silently

    swing: int = Field(default=5, gt=0)             # H1 swing high/low: ± N bars
    sideway_bars: int = Field(default=24, gt=1)     # sideways = the last N bars...
    sideway_max_atr: float = Field(default=6.0, gt=0)  # ...no taller than this many ATR
    min_rel_volume: float = Field(default=2.0, gt=0)
    volume_mean_bars: int = Field(default=50, gt=1)
    min_break_atr: float = Field(default=0.5, ge=0)
    # Candle momentum: body in ATR (of the bar before) and as a share of the bar's range.
    min_body_atr: float = Field(default=1.5, ge=0)
    min_body_ratio: float = Field(default=0.5, ge=0, le=1)
    # Facts shown on Telegram, never a bar (toolkit/breakout.py::break_quality).
    squeeze_bars: int = Field(default=12, gt=0)      # mean bar range of the last N bars...
    squeeze_ref_bars: int = Field(default=60, gt=0)  # ...against the N bars before them
    squeeze_max_ratio: float = Field(default=0.85, gt=0)
    touch_tol_atr: float = Field(default=0.3, ge=0)  # a high this close to the level touched it
    clear_touches: int = Field(default=2, gt=0)
    decisive_close: float = Field(default=0.7, ge=0, le=1)
    # The trade must go with the HTF (H4) trend: close > EMA fast > EMA slow for LONG.
    require_htf_trend: bool = True
    sl_atr: float = Field(default=2.0, gt=0)
    tp_r: float = Field(default=2.0, gt=0)
    ema_period: int = Field(default=20, gt=1)   # distance to it is a fact only
    # The replay found nothing that ranks setups inside the rule: one fixed
    # confidence, lowered by the SKILL only (losing streak).
    confidence: float = Field(default=0.6, ge=0, le=1)


class DailyBreakoutConfig(BaseModel):
    """daily-breakout (toolkit/daily_breakout.py): a D1 close further than
    break_ratio x the previous day's range from the previous close, on more
    than min_rel_volume x the mean volume. docs/research/daily-breakout.md."""

    model_config = ConfigDict(extra="forbid")

    # The only coins read: the rule fails on the rest of the universe.
    symbols: list[str] = Field(default_factory=lambda: ["BTC/USDT:USDT", "ETH/USDT:USDT"], min_length=1)
    break_ratio: float = Field(default=0.4, gt=0)
    min_rel_volume: float = Field(default=1.2, gt=0)
    volume_mean_bars: int = Field(default=20, gt=1)     # the breakout day included
    sl_pct: float = Field(default=1.5, gt=0, lt=100)
    # The rule has no target; one is required, and risk.max_rr caps it. Some room
    # below the cap: the service recomputes the RR from prices the model may round.
    tp_r: float = Field(default=9.5, gt=0)
    # Later than this after the daily close, nothing is recorded: a late entry is another trade.
    max_delay_minutes: float = Field(default=60, gt=0)
    confidence: float = Field(default=0.5, ge=0, le=1)


class WaveConfig(BaseModel):
    """wave-pullback (toolkit/wave.py): a pullback in an H4 wave that kept its
    old low, turning at a zone. docs/research/wave-pullback.md."""

    model_config = ConfigDict(extra="forbid")

    ema_fast: int = Field(default=34, gt=1)          # H4
    ema_slow: int = Field(default=89, gt=1)
    min_ema_gap_atr: float = Field(default=0.3, ge=0)  # closer than this the two EMAs say nothing
    late_gap_atr: float = Field(default=1.5, gt=0)     # wider = a late wave: a warning line, never a bar
    # The old low is the low of a pullback that gave back at least this share of
    # the rise before it; a smaller dip inside the leg does not start a new one.
    leg_depth: float = Field(default=0.382, ge=0, le=1)
    min_depth: float = Field(default=0.382, ge=0, le=1)  # share of the leg (old low -> top) the pullback must give back
    # The coins it reads, not the universe (the trader's choice, 2026-12-31).
    symbols: list[str] = Field(default_factory=lambda: ["BTC/USDT:USDT"], min_length=1)
    # D1 trend strength (ADX) above this = no trade; None = not asked.
    max_d1_adx: float | None = Field(default=30, gt=0)
    d1_adx_period: int = Field(default=14, gt=1)
    # Reaction candle (H1): this share of its volume traded by market orders of the trade's side.
    min_delta: float = Field(default=0.55, gt=0, lt=1)
    # A reversal pattern is not required: it makes the signal a ⭐.
    engulf_bars: int = Field(default=3, gt=0)          # closes over the bodies of the N candles before
    engulf_min_body_atr: float = Field(default=0.5, ge=0)
    pin_wick_range: float = Field(default=0.6, gt=0, le=1)
    min_volume: float = Field(default=1.4, gt=0)       # x the median of the 12 candles before
    # Zones.
    min_zones: int = Field(default=1, gt=0)
    level_tol_atr: float = Field(default=0.25, ge=0)   # a wick this close (ATR H1) to a level touched it
    min_block_gap_atr: float = Field(default=0.1, ge=0)  # an order block or breaker must have left an FVG this wide (ATR H4)
    poc_bin_atr: float = Field(default=0.1, gt=0)
    fib_zone: tuple[float, float] = (0.5, 0.618)       # of the last H4 low -> the top; an old high inside it is one zone, neither counts alone
    fib_tol: float = Field(default=0.02, ge=0)
    old_low_tol_atr: float = Field(default=0.25, ge=0)  # ATR H4
    # The trade.
    sl_atr: float = Field(default=3.0, gt=0)           # stop distance from the entry (ATR H1)
    tp_r: float = Field(default=3.0, gt=0)             # a mark only: the trade is not closed there (method management)
    confidence: float = Field(default=0.5, ge=0, le=1)


class SweepShiftConfig(BaseModel):
    """sweep-shift (toolkit/sweep_shift.py): an H1 sweep of a large high/low, then
    an H1 close beyond the last swing, where the market's mode allows the side.
    The trader's spec of 2027-01-01; docs/research/sweep-shift.md."""

    model_config = ConfigDict(extra="forbid")

    symbols: list[str] = Field(default_factory=lambda: ["BTC/USDT:USDT"], min_length=1)
    # The mode, read when the sweep candle closes. gap = (EMA fast - EMA slow) / ATR on H4.
    ema_fast: int = Field(default=34, gt=1)
    ema_slow: int = Field(default=89, gt=1)
    adx_period: int = Field(default=14, gt=1)               # D1
    trend_min_gap_atr: float = Field(default=0.3, ge=0)     # TREND: the gap on the trade's side is wider
    trend_max_adx: float = Field(default=30, gt=0)          # ...and neither the coin's nor BTC's D1 ADX is above
    trend_max_btc_gap_atr: float = Field(default=1.4, gt=0)  # ...and BTC has not run too far that way
    sideway_max_adx: float = Field(default=22, gt=0)        # SIDEWAY: D1 ADX under this...
    sideway_max_gap_atr: float = Field(default=1.0, gt=0)   # ...and the gap within this, either way
    # Pools: previous day, previous week, and swings of H4 and D1 (candles each side).
    h4_swing: int = Field(default=5, gt=0)
    h4_pool_bars: int = Field(default=60, gt=0)             # H4 candles a swing stays a pool
    d1_swing: int = Field(default=3, gt=0)
    d1_pool_days: int = Field(default=60, gt=0)
    # The CHoCH: the last H1 swing at least this many candles before the sweep.
    h1_swing: int = Field(default=5, gt=0)
    choch_min_bars_ago: int = Field(default=6, gt=0)
    wait_bars: int = Field(default=48, gt=0)                # H1 candles the sweep waits for it
    # The trade.
    sl_buffer_atr: float = Field(default=0.3, ge=0)         # ATR H1 beyond the lowest low since the sweep
    min_sl_atr: float = Field(default=0.4, gt=0)
    max_sl_atr: float = Field(default=10.0, gt=0)           # further = no trade
    tp_r: float = Field(default=3.0, gt=0)                  # a mark only: the trade is not closed there (method management)
    confidence: float = Field(default=0.5, ge=0, le=1)

    @model_validator(mode="after")
    def _swing_known_before_the_sweep(self) -> "SweepShiftConfig":
        if self.choch_min_bars_ago <= self.h1_swing:
            raise ValueError("choch_min_bars_ago must be greater than h1_swing: the swing must be confirmed before the sweep")
        return self


class ContextConfig(BaseModel):
    """The "Bối cảnh" lines (toolkit/context.py): shown and stored, never a bar."""

    model_config = ConfigDict(extra="forbid")

    volume_days: int = Field(default=20, gt=0)                # 24h volume is compared with the mean of these closed days
    volume_high: float = Field(default=1.5, gt=0)             # labels only: high from here, low up to volume_low
    volume_low: float = Field(default=0.7, gt=0)
    d1_ema: int = Field(default=50, gt=1)
    market_coins: int = Field(default=100, gt=0)              # the coins traded most in 24h
    market_with: float = Field(default=0.6, gt=0.5, le=1)     # this share moving with the trade = the market is with it
    funding_apr_max: float = Field(default=33, gt=0)          # %/year, either way: beyond it a warning line
    oi_flat_pct: float = Field(default=2.0, ge=0)             # less than this in 4h = unchanged


class D1ZonesConfig(BaseModel):
    """D1 zone facts (toolkit/htf_zones.py): counter-trend D1 + a strong D1 zone at entry."""

    bars: int = Field(default=150, gt=0)  # D1 bars fetched (EMA50 + lookback)
    swing: int = Field(default=3, gt=0)  # fractal bars each side
    lookback_days: int = Field(default=90, gt=0)
    below_tol_atr: float = Field(default=0.3, ge=0)  # entry short of the zone by at most this = touched
    above_tol_atr: float = Field(default=0.3, ge=0)  # entry past the zone by at most this = still inside
    zone_types: list[Literal["lower_high", "broken_support", "ema50"]] = Field(
        default_factory=lambda: ["lower_high", "broken_support", "ema50"]
    )
    counter_trend: Literal["ema50", "structure", "any"] = "any"


class MonitorConfig(BaseModel):
    """Thresholds for scripts/monitor.py (cron health report)."""

    window_hours: float = Field(default=4, gt=0)
    notify: Literal["always", "problems"] = "always"
    disk_warn_pct: float = 80
    disk_fail_pct: float = 90
    min_mem_available_mb: float = 250
    max_load_per_cpu: float = 1.5
    agent_stale_minutes: float = 90
    tracker_stale_minutes: float = 20
    sheet_stale_minutes: float = 70
    key_limit_warn_pct: float = 80
    min_credit_usd: float = 2.0


class TrendWatchConfig(BaseModel):
    """"Watch" notes for trend-pullback (scripts/watch.py, toolkit/watch.py): a
    reversal pattern at a zone while price is still short of the LTF EMA50, or
    a break of the pullback's newest high/low without a pattern.
    Not signals: no entry/SL/TP, no slot, no stats."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    cron: str | None = None
    # htf_order_block: only at an HTF order/breaker block. any: also LTF blocks,
    # prior swings and EMA50 (about twice the messages).
    zones: Literal["htf_order_block", "any"] = "htf_order_block"
    # True: HTF EMA20 beyond EMA50 and price beyond the HTF EMA50 is enough;
    # False: the last HTF close must be beyond EMA20 too, as the entry rule.
    allow_htf_pullback: bool = True
    # Also note a first close beyond the pullback's newest high/low when every
    # entry condition holds except the candle pattern.
    pullback_break: bool = False
    # One note per (symbol, direction) within this many hours.
    dedupe_hours: float = Field(default=12, gt=0)


_CandleCount = Annotated[int, Field(ge=20, le=500)]


class ReviewerConfig(BaseModel):
    """Trade Reviewer (scripts/trade_review.py, service/chart_review.py): one
    model reads candles blind, commits to its own trade, then judges the
    signal (docs/superpowers/specs/2026-12-23-single-reviewer-design.md).
    Advisory only."""

    enabled: bool = False
    model: str = "openai/gpt-6-luna"
    # The first one is asked once when `model` cannot hand in a usable answer.
    fallback_models: list[str] = Field(default_factory=list)
    # Output cap per LLM reply, hidden reasoning included. Set explicitly: a
    # provider default (seen: ~2.5k tokens) cut the submit call's JSON mid-way.
    max_output_tokens: int = Field(default=8000, ge=1000)
    # OpenRouter `reasoning.effort`. None = provider default.
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = "high"
    # Closed candles of each timeframe the reviewer reads: of the coin, of BTC.
    candles: dict[Literal["1d", "4h", "1h", "15m"], _CandleCount] = Field(
        default_factory=lambda: {"1d": 60, "4h": 90, "1h": 120, "15m": 96}, min_length=1)
    btc_candles: dict[Literal["4h", "1h"], _CandleCount] = Field(default_factory=lambda: {"4h": 60, "1h": 48})
    # Signals older than this when the reviewer cron sees them are skipped:
    # a late review is noise on a trade that has already moved.
    max_age_minutes: float = Field(default=90, gt=0)
    # /review of a trade being held (service/held_review.py): reviews a day, Vietnam time.
    held_max_per_day: int = Field(default=10, ge=0)
    cron: str | None = None


class AppConfig(BaseModel):
    universe: UniverseConfig
    timeframes: TimeframesConfig
    method: MethodConfig
    screener: ScreenerConfig
    risk: RiskConfig
    signals: SignalsConfig
    desk: DeskConfig = Field(default_factory=DeskConfig)
    costs: CostsConfig = Field(default_factory=CostsConfig)
    real: RealConfig = Field(default_factory=RealConfig)
    agent: AgentConfig
    service: ServiceConfig
    sheets: SheetsConfig
    setup_geometry: SetupGeometryConfig = Field(default_factory=SetupGeometryConfig)
    liquidity: LiquidityConfig = Field(default_factory=LiquidityConfig)
    filters: FiltersConfig = Field(default_factory=FiltersConfig)
    breakout: BreakoutConfig = Field(default_factory=BreakoutConfig)
    daily_breakout: DailyBreakoutConfig = Field(default_factory=DailyBreakoutConfig)
    wave: WaveConfig = Field(default_factory=WaveConfig)
    sweep_shift: SweepShiftConfig = Field(default_factory=SweepShiftConfig)
    context: ContextConfig = Field(default_factory=ContextConfig)
    d1_zones: D1ZonesConfig = Field(default_factory=D1ZonesConfig)
    monitor: MonitorConfig = Field(default_factory=MonitorConfig)
    reviewer: ReviewerConfig = Field(default_factory=ReviewerConfig)
    trend_watch: TrendWatchConfig = Field(default_factory=TrendWatchConfig)

    def method_names(self) -> list[str]:
        return [self.method.active] + [m for m in self.method.methods if m != self.method.active]

    def resolve_method(self, name: str | None = None) -> ResolvedMethod:
        """Settings of method `name` (default: method.active). Raises ConfigError
        for a method that is neither method.active nor under method.methods."""
        name = name or self.method.active
        if name != self.method.active and name not in self.method.methods:
            raise ConfigError(
                f"method '{name}' chưa được khai báo: thêm vào method.methods trong config.yaml "
                f"(đang có: {', '.join(self.method_names())})"
            )
        o = self.method.methods.get(name, MethodSettings())
        preset_name = o.timeframes or self.timeframes.active
        return ResolvedMethod(
            name=name,
            mode=o.mode,
            shadow_watch=o.shadow_watch,
            repeat_by=o.repeat_by,
            dedupe_hours=o.dedupe_hours or self.signals.dedupe_hours,
            preset_name=preset_name,
            preset=self.timeframes.presets[preset_name],
            max_candidates_per_run=o.max_candidates_per_run or self.method.max_candidates_per_run,
            expire_after_bars=o.expire_after_bars or self.signals.expire_after_bars,
            max_parallel=o.max_parallel or self.agent.max_parallel,
            cron=o.cron,
            max_active=o.max_active,
            is_default=name == self.method.active,
            management=o.management or ManagementConfig(),
            min_rr=o.min_rr if o.min_rr is not None else self.risk.min_rr,
            min_rr_tp2=o.min_rr_tp2 if o.min_rr_tp2 is not None else self.risk.min_rr_tp2,
            d1_zone_check=o.d1_zone_check,
            real_pending_hours=o.real_pending_hours or self.real.pending_hours,
        )

    def resolved_methods(self) -> list[ResolvedMethod]:
        return [self.resolve_method(name) for name in self.method_names()]


def load_config(path: str | Path = "config/config.yaml") -> AppConfig:
    """Parse and validate config.yaml, raising ConfigError with a clear message."""
    path = Path(path)
    raw = yaml.safe_load(path.read_text())
    cfg = AppConfig.model_validate(raw)

    if cfg.timeframes.active not in cfg.timeframes.presets:
        available = ", ".join(sorted(cfg.timeframes.presets))
        raise ConfigError(
            f"timeframes.active '{cfg.timeframes.active}' is not a known preset. "
            f"Available presets: {available}"
        )

    if cfg.risk.min_rr >= cfg.risk.max_rr:
        raise ConfigError(
            f"risk.min_rr ({cfg.risk.min_rr}) must be strictly less than "
            f"risk.max_rr ({cfg.risk.max_rr})"
        )

    if not cfg.risk.min_rr <= cfg.risk.min_rr_tp2 < cfg.risk.max_rr:
        raise ConfigError(
            f"risk.min_rr_tp2 ({cfg.risk.min_rr_tp2}) must be at least risk.min_rr "
            f"({cfg.risk.min_rr}) and strictly less than risk.max_rr ({cfg.risk.max_rr})"
        )

    # A non-positive or non-finite value here is not merely unusual, it is
    # unusable: suggested_volume (service/sizing.py) divides it by a price
    # gap and the result goes straight into a Telegram message, GET
    # /signals, and the Sheet — a NaN would otherwise surface hours later as
    # an unhandled 500 from GET /signals (JSON cannot encode NaN/inf), and a
    # negative value would silently advertise a negative position size.
    if not (cfg.risk.risk_per_trade_usd > 0) or cfg.risk.risk_per_trade_usd == float("inf"):
        raise ConfigError(
            f"risk.risk_per_trade_usd ({cfg.risk.risk_per_trade_usd}) phải là số dương hữu hạn "
            "— 1R tính bằng USD."
        )

    # Anchored to this module's own location, not to wherever `path` was
    # loaded from — resolving via the config file's own parent directories
    # (as an earlier version of this function did) breaks for any config
    # not literally at <repo_root>/config/config.yaml, including every
    # tmp_path-based test config.
    repo_root = Path(__file__).resolve().parent.parent
    for name in cfg.method_names():
        skill_path = repo_root / ".claude" / "skills" / name / "SKILL.md"
        if not skill_path.exists():
            label = "method.active" if name == cfg.method.active else "method.methods"
            raise ConfigError(f"{label} '{name}' has no SKILL.md at expected path {skill_path}")
        settings = cfg.method.methods.get(name, MethodSettings())
        preset_name = settings.timeframes
        if preset_name is not None and preset_name not in cfg.timeframes.presets:
            raise ConfigError(
                f"method.methods.{name}.timeframes '{preset_name}' is not a known preset"
            )
        # Guardrails only get stricter per method (CLAUDE.md: never loosen risk).
        if settings.min_rr is not None and settings.min_rr < cfg.risk.min_rr:
            raise ConfigError(
                f"method.methods.{name}.min_rr ({settings.min_rr}) is below risk.min_rr "
                f"({cfg.risk.min_rr}): a method may only tighten it"
            )
        if settings.min_rr_tp2 is not None and settings.min_rr_tp2 < cfg.risk.min_rr_tp2:
            raise ConfigError(
                f"method.methods.{name}.min_rr_tp2 ({settings.min_rr_tp2}) is below risk.min_rr_tp2 "
                f"({cfg.risk.min_rr_tp2}): a method may only tighten it"
            )
        resolved = cfg.resolve_method(name)
        if not resolved.min_rr <= resolved.min_rr_tp2 < cfg.risk.max_rr:
            raise ConfigError(
                f"method {name}: min_rr ({resolved.min_rr}) <= min_rr_tp2 ({resolved.min_rr_tp2}) "
                f"< risk.max_rr ({cfg.risk.max_rr}) does not hold"
            )

    # The following three checks reject config values the schema accepts
    # but the code does not yet implement any behavior for (Phase 0). A
    # config knob that is silently ignored is worse than one that doesn't
    # exist — see CLAUDE.md's "mọi thứ đều config" rule.
    if not cfg.screener.require_htf_trend:
        raise ConfigError(
            "screener.require_htf_trend=false is not implemented in Phase 0 — "
            "toolkit/screener.py always requires a clear HTF trend. Set it to true."
        )

    if cfg.universe.mode != "top_volume":
        raise ConfigError(
            f"universe.mode '{cfg.universe.mode}' is not implemented in Phase 0 — "
            "only 'top_volume' is supported (toolkit/binance_client.fetch_top_symbols)."
        )

    if not cfg.risk.require_sl_side_check:
        raise ConfigError(
            "risk.require_sl_side_check=false is not supported — service/validate.py "
            "always checks the stop-loss side as a non-negotiable guardrail. Set it to true."
        )

    if cfg.sheets.enabled and not cfg.sheets.spreadsheet_id:
        raise ConfigError(
            "sheets.enabled=true nhưng sheets.spreadsheet_id rỗng — điền spreadsheet_id "
            "lấy từ URL của Google Sheet, hoặc đặt sheets.enabled=false."
        )

    return cfg
