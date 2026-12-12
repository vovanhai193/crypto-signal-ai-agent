"""The server-side guardrail.

This is enforced here, not in a prompt, because a prompt can be hallucinated
around or injected into; this module cannot be talked out of a check. The
agent proposes a signal; this function is what decides whether it is real.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from service.store import OpenSignalInfo
from shared.config import RiskConfig, SignalsConfig
from shared.schemas import Direction, SignalPayload

# 10% relative tolerance between the payload's claimed `rr` and the RR
# recomputed from entry/stop_loss/take_profits. Not in the spec; pinned here
# (see Task 9's plan brief).
RR_CLAIM_TOLERANCE = 0.10


@dataclass
class ValidationResult:
    accepted: bool
    errors: list[str] = field(default_factory=list)
    recomputed_rr: float | None = None


def validate_signal(
    payload: SignalPayload,
    risk_cfg: RiskConfig,
    signals_cfg: SignalsConfig,
    live_price: float,
    open_signals: list[OpenSignalInfo],
    now: datetime | None = None,
) -> ValidationResult:
    reference_now = now or datetime.now(timezone.utc)
    errors: list[str] = []

    # 1. SL side — stop here on failure, every later check assumes this holds.
    if payload.direction == Direction.LONG:
        sl_ok = payload.stop_loss < payload.entry
    else:
        sl_ok = payload.stop_loss > payload.entry
    if not sl_ok:
        return ValidationResult(accepted=False, errors=["invalid_sl_side"])

    # 2. TP side — stop here on failure, RR geometry below assumes this holds.
    if payload.direction == Direction.LONG:
        tp_ok = all(tp > payload.entry for tp in payload.take_profits)
    else:
        tp_ok = all(tp < payload.entry for tp in payload.take_profits)
    if not tp_ok:
        return ValidationResult(accepted=False, errors=["invalid_take_profit_side"])

    # 3. Recompute RR from geometry — the only number this function trusts.
    risk = abs(payload.entry - payload.stop_loss)
    reward = abs(payload.take_profits[-1] - payload.entry)
    recomputed_rr = reward / risk

    # 4. Claimed vs. recomputed RR.
    if abs(recomputed_rr - payload.rr) / recomputed_rr > RR_CLAIM_TOLERANCE:
        errors.append("rr_mismatch")

    # 5-6. RR band.
    if recomputed_rr < risk_cfg.min_rr:
        errors.append("rr_below_min")
    if recomputed_rr > risk_cfg.max_rr:
        errors.append("rr_above_max")

    # 7. Price drift.
    drift_pct = abs(payload.entry - live_price) / live_price * 100
    if drift_pct > risk_cfg.max_price_drift_pct:
        errors.append("price_drift_exceeded")

    # 8. Dedupe recent signals on the same symbol + direction.
    dedupe_window = timedelta(hours=signals_cfg.dedupe_hours)
    for open_signal in open_signals:
        if (
            open_signal.symbol == payload.symbol
            and open_signal.direction == payload.direction
            and (reference_now - open_signal.opened_at) < dedupe_window
        ):
            errors.append("duplicate_recent_signal")
            break

    # 9. Per-symbol cap.
    same_symbol_count = sum(1 for s in open_signals if s.symbol == payload.symbol)
    if same_symbol_count >= signals_cfg.max_active_per_symbol:
        errors.append("max_active_per_symbol_exceeded")

    # 10. Total cap.
    if len(open_signals) >= signals_cfg.max_active_total:
        errors.append("max_active_total_exceeded")

    return ValidationResult(
        accepted=not errors,
        errors=errors,
        recomputed_rr=recomputed_rr if risk > 0 else None,
    )
