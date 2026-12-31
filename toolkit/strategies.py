"""Strategy registry: what each trading method runs on the agent side.

A strategy is a method's two pieces of deterministic code:

- its **screener**: `run_screener(cfg, method) -> list[candidate]`, each
  candidate with a `.symbol`. Only excludes coins (CLAUDE.md rule 3);
- its **snapshot**: `build_snapshot(exchange, symbol, cfg, method, now=None)
  -> dict`, the data contract its SKILL.md reads.

Everything else that differs per method is config (`method.methods.<name>`:
mode, timeframes, cron, caps) or prose (`.claude/skills/<name>/SKILL.md`).
Nothing outside this module branches on a method's name.

Adding a method:
  1. `.claude/skills/<name>/SKILL.md`
  2. a toolkit module with the two functions above and `computed_setup`
  3. one `Strategy(...)` line in STRATEGIES below
  4. `method.methods.<name>` in config/config.yaml, then re-run
     deploy/provision.sh (the cron line comes from its `cron`)

Functions are named as "module:function" and imported on first use, so the
service (which only needs this module's names, if anything) never imports
pandas-heavy strategy code.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from shared.config import AppConfig, ConfigError, ResolvedMethod


def _load(target: str) -> Callable[..., Any]:
    module, _, attr = target.partition(":")
    return getattr(importlib.import_module(module), attr)


@dataclass(frozen=True)
class Strategy:
    name: str      # = the SKILL directory and the config key
    screener: str  # "module:function"
    snapshot: str  # "module:function"
    style: str     # what kind of trade it makes, in a few words for the Trade Reviewer
    setup: str     # "module:function": the trade code computed in a snapshot, or None (computed_setup)
    facts: str = "review"  # the snapshot block that holds `checks`, the mandatory conditions
    # (check, skip_reason) in the SKILL's order: scripts/prefilter.py drops a coin
    # failing one without asking the model. Empty = the model is always asked.
    skip_reasons: tuple[tuple[str, str], ...] = ()
    # Of those, the ones that still send a THEO DÕI note, when the method has `shadow_watch`.
    watch_reasons: tuple[str, ...] = ()
    chart: str | None = None  # "module:function": what a signal's picture points at (toolkit/chart.py); None = no picture
    scan: str | None = None   # "module:function": what a scan saw, for /scan (toolkit/scan.py); None = not listed there

    coins: str | None = None  # the config block whose `symbols` are the only coins it reads; None = the universe
    scan_all: bool = False  # its screener also tells what it saw of the coins it dropped, for /scan
    waits: bool = False  # its snapshot function can also list the sweeps that wait for their turn (`waiting`), for /scan

    def screen(self, cfg: AppConfig, method: ResolvedMethod, seen: list | None = None) -> list:
        """`seen`: filled with what `scan` reads of every coin, where `scan_all`."""
        if self.scan_all and seen is not None:
            return _load(self.screener)(cfg, method, seen=seen)
        return _load(self.screener)(cfg, method)

    def build_snapshot(self, exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod,
                       now: datetime | None = None, waiting: list | None = None) -> dict:
        """`waiting`: filled where `waits`. Never part of the snapshot, which the agent reads."""
        if self.waits and waiting is not None:
            return _load(self.snapshot)(exchange, symbol, cfg, method, now=now, waiting=waiting)
        return _load(self.snapshot)(exchange, symbol, cfg, method, now=now)

    def reads(self, symbol: str, cfg: AppConfig) -> bool:
        return self.coins is None or symbol in getattr(cfg, self.coins).symbols

    def chart_notes(self, snapshot: dict) -> dict | None:
        return _load(self.chart)(snapshot) if self.chart else None

    def scan_view(self, snapshot: dict, cfg: AppConfig) -> dict | None:
        return _load(self.scan)(snapshot, cfg) if self.scan else None

    def computed_setup(self, snapshot: dict, cfg: AppConfig) -> dict | None:
        """{direction, entry, stop_loss, take_profits, candle_ts, sl_in_range,
        confidence, invalidation_level}, or None without a concrete setup."""
        return _load(self.setup)(snapshot, cfg)


STRATEGIES: dict[str, Strategy] = {
    s.name: s
    for s in (
        Strategy("trend-pullback", "toolkit.screener:run_screener", "toolkit.market:build_snapshot",
                 "hồi về một vùng giá trong xu hướng rồi đi tiếp", "toolkit.market:computed_setup",
                 skip_reasons=(("trend_strength", "weak_trend"), ("pullback_age", "pullback_too_young"),
                               ("setup_zone", "no_setup_zone"), ("pullback_depth", "shallow_pullback"),
                               ("confirmation", "no_confirmation"), ("near_zone", "far_from_zone"),
                               ("volatility", "volatility_out_of_band"), ("not_crowded", "crowded_futures"),
                               ("clear_of_d1_zone", "d1_zone")),
                 chart="toolkit.chart:trend_notes", scan="toolkit.scan:trend_view"),
        Strategy("liquidity-sweep", "toolkit.sweep:run_screener", "toolkit.sweep:build_snapshot",
                 "đảo chiều sau khi giá quét qua một đỉnh/đáy cũ (vốn hay đi ngược khung lớn)",
                 "toolkit.sweep:computed_setup",
                 skip_reasons=(("no_close_back", "closed_back_beyond_pool"), ("sweep_volume", "weak_sweep"),
                               ("internal_fvg", "no_internal_fvg"),
                               ("confidence", "low_confidence"), ("weekday", "weekend")),
                 chart="toolkit.chart:sweep_notes", scan="toolkit.scan:sweep_view", scan_all=True, waits=True),
        Strategy("breakout-volume", "toolkit.breakout:run_screener", "toolkit.breakout:build_snapshot",
                 "theo đà ngay sau khi phá một đỉnh/đáy (vốn vào sau một nến mạnh)",
                 "toolkit.breakout:computed_setup", facts="breakout"),  # its screener already applies the checks
        Strategy("daily-breakout", "toolkit.daily_breakout:run_screener", "toolkit.daily_breakout:build_snapshot",
                 "theo đà sau một nến ngày mạnh, giữ vài ngày (SL gần, thua nhiều lần, lãi ở vài lệnh chạy xa)",
                 "toolkit.daily_breakout:computed_setup", facts="daily_breakout", coins="daily_breakout"),  # as above
        Strategy("wave-pullback", "toolkit.wave:run_screener", "toolkit.wave:build_snapshot",
                 "hồi về một hay nhiều vùng trong một sóng H4 chưa phá đáy cũ (SHORT: đỉnh cũ) rồi đi tiếp",
                 "toolkit.wave:computed_setup", facts="wave_pullback",
                 skip_reasons=(("structure", "weak_trend"), ("ema_gap", "weak_trend"), ("depth", "shallow_pullback"), ("delta", "no_confirmation"),
                               ("zone", "no_setup_zone"), ("volume", "low_volume"), ("fast_ema", "below_fast_ema"),
                               ("d1_adx", "d1_adx_high")),
                 watch_reasons=("low_volume", "below_fast_ema", "d1_adx_high"), chart="toolkit.chart:wave_notes",
                 scan="toolkit.scan:wave_view", scan_all=True, coins="wave"),
        Strategy("sweep-shift", "toolkit.sweep_shift:run_screener", "toolkit.sweep_shift:build_snapshot",
                 "giá quét một đỉnh/đáy lớn rồi H1 đổi hướng, giữ nhiều ngày để ăn sóng (SL xa, không có TP)",
                 "toolkit.sweep_shift:computed_setup", facts="sweep_shift", skip_reasons=(("stop", "sl_out_of_range"),),
                 chart="toolkit.chart:shift_notes", scan="toolkit.scan:shift_view", scan_all=True, waits=True, coins="sweep_shift"),
    )
}


def get_strategy(name: str) -> Strategy:
    try:
        return STRATEGIES[name]
    except KeyError:
        raise ConfigError(
            f"method '{name}' has no strategy code: register it in toolkit/strategies.py "
            f"(registered: {', '.join(STRATEGIES)})"
        ) from None
