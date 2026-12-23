"""Results of the trader's real trades, and of the choice between signals.
For the trader (GET /stats?source=real, the Sheet); no agent tool reads it."""

from __future__ import annotations

_FILLED = ("OPEN", "CLOSED")


def net_usd(trade) -> float | None:
    if trade.net_r is None:
        return None
    return trade.net_r * abs(trade.fill_price - trade.initial_stop) * trade.qty


def _net(values: list[float]) -> dict:
    n = len(values)
    return {"win_rate": sum(v > 0 for v in values) / n if n else None,
            "total_net_r": sum(values) if n else None,
            "avg_net_r": sum(values) / n if n else None}


def _group(trades: list) -> dict:
    count = {s: sum(t.status == s for t in trades) for s in ("SKIPPED", "PENDING", "OPEN", "CLOSED", "CANCELLED")}
    filled = count["OPEN"] + count["CLOSED"]
    decided = filled + count["CANCELLED"]
    usd = [net_usd(t) for t in trades if t.net_r is not None]
    return {
        "total": len(trades) - count["SKIPPED"], "skipped": count["SKIPPED"], "pending": count["PENDING"],
        "filled": filled, "cancelled": count["CANCELLED"], "closed": count["CLOSED"],
        "fill_rate": filled / decided if decided else None,
        **_net([t.net_r for t in trades if t.net_r is not None]),
        "total_net_usd": sum(usd) if usd else None,
    }


def compute_real_stats(trades: list) -> dict:
    """Win/loss by the sign of net_r. USD at the size each trade really had."""
    methods = sorted({t.method for t in trades})
    return {**_group(trades), "by_method": {m: _group([t for t in trades if t.method == m]) for m in methods}}


def choice_stats(signals: list, trades: list) -> dict[str, dict]:
    """Signals the trader entered, skipped, or left unanswered, each judged by
    the signal's own net_r: whether the choice was good, apart from how the
    trade was then run. Starts at the first signal ever answered; older ones
    were never put to the trader."""
    entered = {t.signal_id for t in trades if t.status != "SKIPPED"}
    answered = {t.signal_id for t in trades}
    groups: dict[str, list] = {"entered": [], "skipped": [], "no_answer": []}
    for s in signals:
        if answered and s.id >= min(answered):
            groups["entered" if s.id in entered else "skipped" if s.id in answered else "no_answer"].append(s)
    return {name: {"count": len(group), "closed": sum(s.status != "ACTIVE" for s in group),
                   **_net([s.net_r for s in group if s.net_r is not None])}
            for name, group in groups.items()}
