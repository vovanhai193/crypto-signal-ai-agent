"""Pure statistics over closed signals — no network, no DB.

This is the shape GET /stats returns, and the shape service/sheets_sync.py's
Summary tab mirrors.
"""

from __future__ import annotations


def compute_stats(records: list) -> dict:
    active = [r for r in records if r.status == "ACTIVE"]
    closed = [r for r in records if r.status in ("CLOSED_WIN", "CLOSED_LOSS")]
    wins = [r for r in closed if r.status == "CLOSED_WIN"]
    losses = [r for r in closed if r.status == "CLOSED_LOSS"]
    expired = [r for r in records if r.status == "EXPIRED"]

    win_rate = len(wins) / len(closed) if closed else None
    avg_win_rr = sum(r.outcome_rr for r in wins) / len(wins) if wins else None
    avg_loss_rr = sum(r.outcome_rr for r in losses) / len(losses) if losses else None

    expectancy_rr = None
    if win_rate is not None and avg_win_rr is not None and avg_loss_rr is not None:
        expectancy_rr = win_rate * avg_win_rr + (1 - win_rate) * avg_loss_rr

    by_method: dict[str, dict] = {}
    for record in closed:
        bucket = by_method.setdefault(record.method, {"wins": 0, "losses": 0})
        bucket["wins" if record.status == "CLOSED_WIN" else "losses"] += 1
    for bucket in by_method.values():
        total = bucket["wins"] + bucket["losses"]
        bucket["win_rate"] = bucket["wins"] / total if total else None

    return {
        "total_signals": len(records),
        "active": len(active),
        "closed": len(closed),
        "expired": len(expired),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": win_rate,
        "avg_win_rr": avg_win_rr,
        "avg_loss_rr": avg_loss_rr,
        "expectancy_rr": expectancy_rr,
        "by_method": by_method,
    }
