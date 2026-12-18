"""Shared config schema — the single source of truth for every tunable parameter.

Loaded from config/config.yaml by toolkit/, scripts/ (agent loop) and service/
(all on the same VPS), so neither directory needs to depend on
the other's code.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from typing import Literal

from dataclasses import dataclass

from pydantic import BaseModel, Field, field_validator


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


class MethodSettings(BaseModel):
    """Per-method settings under `method.methods.<skill name>`. Unset fields
    fall back to the global ones. The method's code is registered in
    toolkit/strategies.py, its rules live in .claude/skills/<name>/SKILL.md."""

    # shadow: every signal of this method is stored as a shadow setup
    # (skip_reason=method_shadow_mode) — scored, never sent to Telegram, never
    # counted against the live caps/dedupe.
    mode: Literal["live", "shadow"] = "live"
    timeframes: str | None = None  # a preset name in timeframes.presets
    max_candidates_per_run: int | None = Field(default=None, gt=0)
    expire_after_bars: int | None = Field(default=None, gt=0)  # in this method's LTF bars
    # Cron schedule (5 fields) of this method's agent run; deploy/provision.sh
    # writes one cron line per method from it (scripts/deploy_cron.py). None =
    # no cron, run by hand only.
    cron: str | None = None
    # Cap on this method's ACTIVE live signals, on top of the shared
    # signals.max_active_total/per_symbol — keeps a frequent method from
    # taking every slot. None = only the shared caps.
    max_active: int | None = Field(default=None, gt=0)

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
    cron: str | None = None
    max_active: int | None = None
    is_default: bool = False  # = method.active, run when local_run gets no --method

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


class RiskConfig(BaseModel):
    min_rr: float                   # the first (or only) take-profit
    max_rr: float
    min_rr_tp2: float = 2.0         # every take-profit after the first
    max_price_drift_pct: float      # hard ceiling, % of live price
    max_price_drift_atr: float      # main drift limit, in LTF ATR units (service-computed ATR)
    require_sl_side_check: bool
    atr_period: int
    risk_per_trade_usd: float


class SignalsConfig(BaseModel):
    dedupe_hours: float
    max_active_per_symbol: int
    max_active_total: int
    expire_after_bars: int
    # Khung nến tracker dùng để xét chạm SL/TP (kể cả nến đang chạy) — nhỏ hơn
    # LTF để ít gặp cảnh 1 nến chạm cả SL lẫn TP. EXPIRED vẫn đếm theo LTF.
    tracker_timeframe: str = "15m"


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
    sl_buffer_atr: float = Field(default=0.1, ge=0)   # beyond the extreme, H1 ATR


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


class AppConfig(BaseModel):
    universe: UniverseConfig
    timeframes: TimeframesConfig
    method: MethodConfig
    screener: ScreenerConfig
    risk: RiskConfig
    signals: SignalsConfig
    agent: AgentConfig
    service: ServiceConfig
    sheets: SheetsConfig
    setup_geometry: SetupGeometryConfig = Field(default_factory=SetupGeometryConfig)
    liquidity: LiquidityConfig = Field(default_factory=LiquidityConfig)
    monitor: MonitorConfig = Field(default_factory=MonitorConfig)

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
            preset_name=preset_name,
            preset=self.timeframes.presets[preset_name],
            max_candidates_per_run=o.max_candidates_per_run or self.method.max_candidates_per_run,
            expire_after_bars=o.expire_after_bars or self.signals.expire_after_bars,
            cron=o.cron,
            max_active=o.max_active,
            is_default=name == self.method.active,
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
        preset_name = cfg.method.methods.get(name, MethodSettings()).timeframes
        if preset_name is not None and preset_name not in cfg.timeframes.presets:
            raise ConfigError(
                f"method.methods.{name}.timeframes '{preset_name}' is not a known preset"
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
