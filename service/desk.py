"""The Desk: holds back a valid signal when too many of its direction came at
the same moment (one BTC move decides them all) or the week is full
(docs/superpowers/specs/2026-12-24-prefilter-desk-design.md).

Counts across every method on purpose: the risk is the trader's. A held-back
signal becomes a shadow, so what the Desk drops is scored like the rest."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared.config import DeskConfig
from shared.schemas import SkipReason

_VIETNAM = timezone(timedelta(hours=7))


def week_start(now: datetime) -> datetime:
    """Monday 0:00 in Vietnam of `now`'s week, in UTC."""
    local = now.astimezone(_VIETNAM)
    monday = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=local.weekday())
    return monday.astimezone(timezone.utc)


def blocked_by(symbol: str, direction: str, method: str, signals: list, open_shadows: list, cfg: DeskConfig,
               dedupe_hours: float, now: datetime) -> SkipReason | None:
    """`signals`: every signal sent since week_start(now) or within the window,
    whatever became of it. `open_shadows`: ACTIVE shadows."""
    if not cfg.enabled:
        return None
    # Held back once, the same setup is not sent by the next scan either.
    if any((s.symbol, s.direction, s.method, s.skip_reason) == (symbol, direction, method, SkipReason.DESK_SAME_TIME.value)
           and now - s.created_at < timedelta(hours=dedupe_hours) for s in open_shadows):
        return SkipReason.DESK_SAME_TIME
    window = timedelta(minutes=cfg.window_minutes)
    if sum(s.direction == direction and now - s.created_at < window for s in signals) >= cfg.max_same_direction:
        return SkipReason.DESK_SAME_TIME
    if sum(s.created_at >= week_start(now) for s in signals) >= cfg.max_per_week:
        return SkipReason.DESK_WEEK_FULL
    return None
