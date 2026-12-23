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
  2. a toolkit module with the two functions above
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

    def screen(self, cfg: AppConfig, method: ResolvedMethod) -> list:
        return _load(self.screener)(cfg, method)

    def build_snapshot(self, exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod,
                       now: datetime | None = None) -> dict:
        return _load(self.snapshot)(exchange, symbol, cfg, method, now=now)


STRATEGIES: dict[str, Strategy] = {
    s.name: s
    for s in (
        Strategy("trend-pullback", "toolkit.screener:run_screener", "toolkit.market:build_snapshot",
                 "hồi về một vùng giá trong xu hướng rồi đi tiếp"),
        Strategy("liquidity-sweep", "toolkit.sweep:run_screener", "toolkit.sweep:build_snapshot",
                 "đảo chiều sau khi giá quét qua một đỉnh/đáy cũ (vốn hay đi ngược khung lớn)"),
        Strategy("breakout-volume", "toolkit.breakout:run_screener", "toolkit.breakout:build_snapshot",
                 "theo đà ngay sau khi phá một đỉnh/đáy (vốn vào sau một nến mạnh)"),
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
