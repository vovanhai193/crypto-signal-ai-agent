"""Pure statistics over closed signals — no network, no DB.

This is the shape GET /stats returns, and the shape service/sheets_sync.py's
Summary tab mirrors.
"""

from __future__ import annotations


def timed_out(record) -> bool:
    """Closed by its holding limit. It is also a win, loss or breakeven by its
    R; the EXPIRED status is how such a trade was stored until 2026-12-26."""
    return record.status == "EXPIRED" or (record.status != "ACTIVE" and getattr(record, "close_reason", None) == "EXPIRED")


def compute_stats(records: list, recent_limit: int = 5) -> dict:
    active = [r for r in records if r.status == "ACTIVE"]
    closed = [r for r in records if r.status in ("CLOSED_WIN", "CLOSED_LOSS")]
    wins = [r for r in closed if r.status == "CLOSED_WIN"]
    losses = [r for r in closed if r.status == "CLOSED_LOSS"]
    # Overlaps the three groups around it: how it ended, not how well.
    expired = [r for r in records if timed_out(r) and r.outcome_rr is not None]
    # Back at entry, or a profit under signals.min_win_r: neither win nor loss.
    breakeven = [r for r in records if r.status == "CLOSED_BE"]

    win_rate = len(wins) / len(closed) if closed else None
    avg_win_rr = sum(r.outcome_rr for r in wins) / len(wins) if wins else None
    avg_loss_rr = sum(r.outcome_rr for r in losses) / len(losses) if losses else None
    avg_expired_rr = sum(r.outcome_rr for r in expired) / len(expired) if expired else None

    expectancy_rr = None
    if win_rate is not None and avg_win_rr is not None and avg_loss_rr is not None:
        expectancy_rr = win_rate * avg_win_rr + (1 - win_rate) * avg_loss_rr

    # win_rate/expectancy cover only WIN/LOSS; overall_avg_rr and total_rr also
    # count breakevens, so they describe the whole book.
    resolved = [r for r in records if r.status in RESOLVED and r.outcome_rr is not None]
    overall_avg_rr = sum(r.outcome_rr for r in resolved) / len(resolved) if resolved else None
    # Sum of R over every closed trade: × risk_per_trade_usd = P&L before fees/funding.
    total_rr = sum(r.outcome_rr for r in resolved) if resolved else None

    # After fees and funding (service/costs.py): only trades already priced, so
    # compare it with total_rr only when net_count covers them all.
    net = [r.net_r for r in resolved if getattr(r, "net_r", None) is not None]

    # Shows the agent a recent pattern (e.g. "last 2 SHORTs on this exact
    # coin both lost") that a long-run win_rate average would smooth away —
    # includes breakevens like overall_avg_rr does, unlike win_rate/expectancy.
    recent = sorted(
        (r for r in resolved if r.closed_at is not None),
        key=lambda r: r.closed_at,
        reverse=True,
    )[:recent_limit]
    recent_outcomes = [
        {
            "symbol": r.symbol,
            "status": r.status,
            "outcome_rr": r.outcome_rr,
            "closed_at": r.closed_at.isoformat(),
        }
        for r in recent
    ]

    # Every record (not just closed): per strategy, and per model that
    # produced it (records from before the column existed fall under "unknown").
    by_method = _breakdown(records, lambda r: r.method)
    by_model = _breakdown(records, lambda r: getattr(r, "model", None) or "unknown")

    by_quality_tier = _counts(records, lambda r: getattr(r, "quality_tier", None) or "unlabelled")
    # trend-pullback's fib label (toolkit.market.ob_fib), forward-tested as a fact.
    by_fib_zone = _counts(records, lambda r: fib_label(getattr(r, "fib_zone", None)))
    # ...and its PoC label (toolkit.setup_zones.impulse_poc), likewise.
    by_poc_zone = _counts(records, lambda r: fib_label(getattr(r, "poc_zone", None)))
    # trend-pullback's setup zone (toolkit/setup_zones.py), e.g. "order_block+ema50".
    by_zone_type = _counts(records, lambda r: getattr(r, "zone_type", None) or "unlabelled")
    # wave-pullback's reaction candle, its ⭐ (toolkit/wave.py); none = entered on delta alone.
    by_pattern = _counts(records, lambda r: getattr(r, "pattern", None) or "unlabelled")
    # What surrounded it (toolkit/context.py): one breakdown per fact.
    seen = [r for r in records if getattr(r, "context", None)]
    by_context = {part: _counts([r for r in seen if r.context.get(part)], lambda r, part=part: r.context[part]["label"])
                  for part in ("mode", "activity", "d1", "btc", "market", "strength", "funding", "oi")} if seen else {}
    # Trade Reviewer verdict (advisory): does REJECT lose more than CONFIRM?
    by_review_verdict = _counts(records, review_label)
    answered = [r for r in records if (_reviewed_now(r) or {}).get("read")]
    by_review_read = _counts(answered, _read_label)
    by_review_risk = _counts(answered, lambda r: _reviewed_now(r)["review"]["main_risk"])
    by_review_regime = _counts(answered, lambda r: _reviewed_now(r)["read"]["regime"])
    review_odds = _review_odds(answered)
    # How closed trades ended (service/management.py): STOP / TP / INVALIDATED / EXPIRED.
    by_close_reason = _counts([r for r in records if r.status != "ACTIVE"],
                              lambda r: getattr(r, "close_reason", None) or "unknown")

    return {
        "total_signals": len(records),
        "active": len(active),
        "closed": len(closed),
        "expired": len(expired),
        "breakeven": len(breakeven),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": win_rate,
        "avg_win_rr": avg_win_rr,
        "avg_loss_rr": avg_loss_rr,
        "avg_expired_rr": avg_expired_rr,
        "overall_avg_rr": overall_avg_rr,
        "expectancy_rr": expectancy_rr,
        "total_rr": total_rr,
        "total_net_r": sum(net) if net else None,
        "net_count": len(net),
        "by_method": by_method,
        "by_model": by_model,
        "by_quality_tier": by_quality_tier,
        "by_fib_zone": by_fib_zone,
        "by_poc_zone": by_poc_zone,
        "by_zone_type": by_zone_type,
        "by_pattern": by_pattern,
        "by_context": by_context,
        "by_close_reason": by_close_reason,
        "by_review_verdict": by_review_verdict,
        "by_review_read": by_review_read,
        "by_review_risk": by_review_risk,
        "by_review_regime": by_review_regime,
        "review_odds": review_odds,
        "recent_outcomes": recent_outcomes,
    }


def _breakdown(records: list, key) -> dict[str, dict]:
    """total / active / wins / losses / breakeven / expired (overlaps those
    three, see timed_out) / win_rate /
    overall_avg_rr / total_rr per key(record) — the same definitions as the
    top-level fields."""
    out: dict[str, dict] = {}
    for record in records:
        b = out.setdefault(key(record), {"total": 0, "active": 0, "wins": 0, "losses": 0, "expired": 0,
                                         "breakeven": 0, "_rr": []})
        b["total"] += 1
        field = _STATUS_FIELD.get(record.status)
        if field:
            b[field] += 1
        b["expired"] += timed_out(record)
        if record.status in RESOLVED and record.outcome_rr is not None:
            b["_rr"].append(record.outcome_rr)
    for b in out.values():
        decided = b["wins"] + b["losses"]
        b["win_rate"] = b["wins"] / decided if decided else None
        rr = b.pop("_rr")
        b["overall_avg_rr"] = sum(rr) / len(rr) if rr else None
        b["total_rr"] = sum(rr) if rr else None
    return out


_STATUS_FIELD = {"ACTIVE": "active", "CLOSED_WIN": "wins", "CLOSED_LOSS": "losses",
                 "CLOSED_BE": "breakeven"}
RESOLVED = ("CLOSED_WIN", "CLOSED_LOSS", "CLOSED_BE", "EXPIRED")


def _reviewed_now(record) -> dict | None:
    """The record's review by the current reviewer (`version` 3)."""
    review = getattr(record, "review", None)
    return review if isinstance(review, dict) and review.get("version") == 4 else None


def review_label(record) -> str:
    """The Trade Reviewer's verdict; "old" for earlier versions of
    the reviewer, whose verdicts answered other questions."""
    verdict = getattr(record, "review_verdict", None)
    if not verdict:
        return "unreviewed"
    return verdict if _reviewed_now(record) else "old"


def _read_label(record) -> str:
    """The reviewer's blind read against the signal: would it have entered or
    stood aside, and was the side it favoured the signal's."""
    review = _reviewed_now(record)
    return f"{'aside' if review['relation'] == 'none' else 'enter'}_{review['lean_relation']}"


def _review_odds(records: list) -> dict[str, dict]:
    """Are the reviewer's odds true? Closed trades by the chance it gave TP1:
    {"40-49%": {total, predicted_pct, reached_pct}}. Reached = the price got to
    TP1 while the trade was open (`mfe_r`)."""
    groups: dict[str, list[tuple[float, bool]]] = {}
    for r in records:
        if r.status not in RESOLVED or r.mfe_r is None:
            continue
        chance = _reviewed_now(r)["review"]["tp1_chance"]
        low = min(max(int(chance // 10) * 10, 20), 70)
        name = {20: "<30%", 70: "70%+"}.get(low, f"{low}-{low + 9}%")
        tp1_r = abs(r.take_profits[0] - r.entry) / abs(r.entry - r.stop_loss)
        groups.setdefault(name, []).append((chance, r.mfe_r >= tp1_r - 1e-6))
    return {name: {"total": len(g), "predicted_pct": round(sum(c for c, _ in g) / len(g), 1),
                   "reached_pct": round(100 * sum(hit for _, hit in g) / len(g), 1)}
            for name, g in sorted(groups.items())}


def fib_label(value: bool | None) -> str:
    """`fib_zone` (or `poc_zone`) as a group name: in_zone / outside / unlabelled."""
    return "unlabelled" if value is None else "in_zone" if value else "outside"


def _counts(records: list, key) -> dict[str, dict]:
    """total / wins / losses / win_rate / overall_avg_rr per key(record)."""
    out: dict[str, dict] = {}
    for record in records:
        b = out.setdefault(key(record), {"total": 0, "wins": 0, "losses": 0, "_rr": [], "win_rate": None,
                                         "overall_avg_rr": None})
        b["total"] += 1
        b["wins"] += record.status == "CLOSED_WIN"
        b["losses"] += record.status == "CLOSED_LOSS"
        if record.status in RESOLVED and record.outcome_rr is not None:
            b["_rr"].append(record.outcome_rr)
    for b in out.values():
        decided = b["wins"] + b["losses"]
        b["win_rate"] = b["wins"] / decided if decided else None
        rr = b.pop("_rr")
        b["overall_avg_rr"] = sum(rr) / len(rr) if rr else None
    return out


def compute_shadow_stats(records: list) -> dict:
    """compute_stats over shadow setups, plus the two breakdowns that make
    them useful: per skip_reason (which SKILL.md rule dropped it) and per
    guardrail error (for rejected_by_service; a shadow with several errors
    counts under each). Shared by GET /stats?source=shadow and the Sheet."""
    stats = compute_stats(records)
    reasons = sorted({r.skip_reason for r in records})
    stats["by_skip_reason"] = {
        reason: compute_stats([r for r in records if r.skip_reason == reason]) for reason in reasons
    }
    service_errors = sorted({e for r in records for e in (r.errors or [])})
    stats["by_service_error"] = {
        error: compute_stats([r for r in records if error in (r.errors or [])])
        for error in service_errors
    }
    return stats


def weekly_stats(records: list, tz) -> list[dict]:
    """Closed trades grouped by the week (Monday–Sunday in `tz`) they closed
    in: the R banked that week. Newest week first. Each row: week_start
    (date), opened (signals created that week), closed, wins, losses,
    breakeven, expired (closed by time, also in one of the three), win_rate (WIN/LOSS only, like compute_stats),
    total_rr, avg_rr, by_method {method: total_rr}. A naive timestamp is
    read as UTC (how the DB stores it)."""
    from datetime import timedelta, timezone

    def week(dt):
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        day = dt.astimezone(tz).date()
        return day - timedelta(days=day.weekday())

    out: dict = {}

    def row(start):
        return out.setdefault(start, {"week_start": start, "opened": 0, "closed": 0, "wins": 0, "losses": 0,
                                      "breakeven": 0, "expired": 0, "_rr": [], "by_method": {}})

    for r in records:
        start = week(r.created_at)
        if start is not None:
            row(start)["opened"] += 1
        if r.status not in RESOLVED or r.outcome_rr is None:
            continue
        start = week(r.closed_at)
        if start is None:
            continue
        b = row(start)
        b["closed"] += 1
        if r.status in _STATUS_FIELD:
            b[_STATUS_FIELD[r.status]] += 1
        b["expired"] += timed_out(r)
        b["_rr"].append(r.outcome_rr)
        b["by_method"][r.method] = b["by_method"].get(r.method, 0.0) + r.outcome_rr
    for b in out.values():
        decided = b["wins"] + b["losses"]
        b["win_rate"] = b["wins"] / decided if decided else None
        rr = b.pop("_rr")
        b["total_rr"] = sum(rr) if rr else None
        b["avg_rr"] = sum(rr) / len(rr) if rr else None
    return [out[k] for k in sorted(out, reverse=True)]
