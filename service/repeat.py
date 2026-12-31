"""A second signal on a coin + direction its method already has open
(trader's rule, 2026-12-26): sent only when the setup is better than every
open one, otherwise a shadow (`repeat_not_better`); a method with "never" sends
none while one is open. The first `dedupe_hours`
are still refused outright by service/validate.py.

"Better" is one number code computed (SignalPayload.setup_score), chosen per
method with `method.methods.<name>.repeat_by`: docs/research/better-repeat.md."""

from __future__ import annotations

from dataclasses import dataclass

_EPS = 1e-9


@dataclass(frozen=True)
class Repeat:
    better: bool
    by: str                 # "zones" | "confidence" | "never"
    opens: list             # the open signals it repeats, oldest first
    score: float | None     # the new setup's
    best: float | None      # the best open one's


def _zones(trade) -> int | None:
    return len(trade.zone_type.split("+")) if trade.zone_type else None


def _scores(trades: list, by: str) -> list[float | None]:
    """One measure for all of them. Trades opened before setup_score existed
    have none: then zones are counted from the stored label, for every trade
    (the label leaves out the Fibonacci point), and confidence is the stored one."""
    if by == "confidence":
        return [t.confidence if t.setup_score is None else t.setup_score for t in trades]
    if all(t.setup_score is not None for t in trades):
        return [t.setup_score for t in trades]
    return [_zones(t) for t in trades]


def compare_repeat(payload, open_signals: list, by: str | None) -> Repeat | None:
    """None when it repeats nothing (or the method does not compare). A score
    that is missing on either side is never "better"."""
    opens = sorted((s for s in open_signals if (s.symbol, s.direction, s.method)
                    == (payload.symbol, payload.direction.value, payload.method)), key=lambda s: s.created_at)
    if by is None or not opens:
        return None
    if by == "never":
        return Repeat(False, by, opens, None, None)
    score, *others = _scores([payload, *opens], by)
    known = [o for o in others if o is not None]
    best = max(known, default=None)
    better = score is not None and len(known) == len(opens) and score > best + _EPS
    return Repeat(better, by, opens, score, best)
