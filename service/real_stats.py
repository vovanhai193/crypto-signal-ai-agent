"""Results of the trader's real trades, and of the choice between signals.
For the trader (GET /stats?source=real, the Sheet); no agent tool reads it."""

from __future__ import annotations

from service.management import status_of
from service.real_models import MANUAL


def net_usd(trade) -> float | None:
    if trade.net_r is None:
        return None
    return trade.net_r * abs(trade.fill_price - trade.initial_stop) * trade.qty


def _net(values: list[float], min_win_r: float) -> dict:
    """win_rate = wins / (wins + losses), breakevens left out as in compute_stats."""
    n = len(values)
    status = [status_of(v, min_win_r=min_win_r) for v in values]
    wins, losses = status.count("CLOSED_WIN"), status.count("CLOSED_LOSS")
    return {"breakeven": status.count("CLOSED_BE"),
            "win_rate": wins / (wins + losses) if wins + losses else None,
            "total_net_r": sum(values) if n else None,
            "avg_net_r": sum(values) / n if n else None}


def _group(trades: list, min_win_r: float) -> dict:
    count = {s: sum(t.status == s for t in trades) for s in ("SKIPPED", "PENDING", "OPEN", "CLOSED", "CANCELLED")}
    filled = count["OPEN"] + count["CLOSED"]
    decided = filled + count["CANCELLED"]
    usd = [net_usd(t) for t in trades if t.net_r is not None]
    return {
        "total": len(trades) - count["SKIPPED"], "skipped": count["SKIPPED"], "pending": count["PENDING"],
        "filled": filled, "cancelled": count["CANCELLED"], "closed": count["CLOSED"],
        "fill_rate": filled / decided if decided else None,
        **_net([t.net_r for t in trades if t.net_r is not None], min_win_r),
        "total_net_usd": sum(usd) if usd else None,
    }


def compute_real_stats(trades: list, min_win_r: float = 0.0) -> dict:
    """Win / breakeven / loss by net_r (config signals.min_win_r). USD at the size each trade really had."""
    trades = [t for t in trades if t.status != "DRAFT"]  # typed, never decided
    methods = sorted({t.method for t in trades})
    return {**_group(trades, min_win_r), "by_method": {m: _group([t for t in trades if t.method == m], min_win_r) for m in methods}}


def choice_stats(signals: list, trades: list, min_win_r: float = 0.0) -> dict[str, dict]:
    """Signals the trader entered, skipped, or left unanswered, each judged by
    the signal's own net_r: whether the choice was good, apart from how the
    trade was then run. Starts at the first signal ever answered; older ones
    were never put to the trader."""
    trades = [t for t in trades if t.signal_id is not None]  # not the trader's own ideas
    entered = {t.signal_id for t in trades if t.status != "SKIPPED"}
    answered = {t.signal_id for t in trades}
    groups: dict[str, list] = {"entered": [], "skipped": [], "no_answer": []}
    for s in signals:
        if answered and s.id >= min(answered):
            groups["entered" if s.id in entered else "skipped" if s.id in answered else "no_answer"].append(s)
    return {name: {"count": len(group), "closed": sum(s.status != "ACTIVE" for s in group),
                   **_net([s.net_r for s in group if s.net_r is not None], min_win_r)}
            for name, group in groups.items()}


def typed_by_review(trades: list, verdicts: dict[int, str], min_win_r: float = 0.0) -> dict[str, dict]:
    """The trades the trader typed, by what the Reviewer said of the numbers
    they decided on (`verdicts`: {entry review id: verdict}); NONE = no review of those."""
    groups: dict[str, list] = {"CONFIRM": [], "CAUTION": [], "REJECT": [], "NONE": []}
    for t in trades:
        if t.method == MANUAL and t.status != "DRAFT":
            groups[verdicts.get(t.review_id) or "NONE"].append(t)
    return {name: {"entered": sum(t.status != "SKIPPED" for t in group), "skipped": sum(t.status == "SKIPPED" for t in group),
                   "closed": sum(t.status == "CLOSED" for t in group),
                   **_net([t.net_r for t in group if t.net_r is not None], min_win_r)}
            for name, group in groups.items() if group}
