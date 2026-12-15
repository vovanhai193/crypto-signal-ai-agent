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


def geometry_errors(
    direction: Direction, entry: float, stop_loss: float, take_profits: list[float]
) -> list[str]:
    """SL on the losing side of entry, every TP on the winning side. Shared
    with shadow setups: without this, neither RR nor an SL/TP outcome means
    anything."""
    if direction == Direction.LONG:
        if not stop_loss < entry:
            return ["invalid_sl_side"]
        if not all(tp > entry for tp in take_profits):
            return ["invalid_take_profit_side"]
    else:
        if not stop_loss > entry:
            return ["invalid_sl_side"]
        if not all(tp < entry for tp in take_profits):
            return ["invalid_take_profit_side"]
    return []


def geometry_rr(entry: float, stop_loss: float, take_profits: list[float]) -> float:
    """RR to the FINAL take-profit — the only TP the tracker scores."""
    return abs(take_profits[-1] - entry) / abs(entry - stop_loss)


def validate_signal(
    payload: SignalPayload,
    risk_cfg: RiskConfig,
    signals_cfg: SignalsConfig,
    live_price: float,
    open_signals: list[OpenSignalInfo],
    now: datetime | None = None,
    *,
    ltf_atr: float,
) -> ValidationResult:
    """`ltf_atr` must be computed server-side from exchange candles — never
    taken from the payload, or the agent could talk its way past check 7."""
    reference_now = now or datetime.now(timezone.utc)
    errors: list[str] = []

    # 1-2. SL side, then TP side — stop here on failure, every later check
    # (RR geometry included) assumes both hold.
    geometry = geometry_errors(payload.direction, payload.entry, payload.stop_loss, payload.take_profits)
    if geometry:
        return ValidationResult(accepted=False, errors=geometry)

    # 3. Recompute RR from geometry — the only number this function trusts.
    risk = abs(payload.entry - payload.stop_loss)
    reward = abs(payload.take_profits[-1] - payload.entry)
    recomputed_rr = reward / risk

    # 4. Claimed vs. recomputed RR.
    if abs(recomputed_rr - payload.rr) / recomputed_rr > RR_CLAIM_TOLERANCE:
        errors.append("rr_mismatch")

    # 5-6. RR band: the first (or only) TP needs min_rr, every later one
    # min_rr_tp2; max_rr applies to the final TP.
    if abs(payload.take_profits[0] - payload.entry) / risk < risk_cfg.min_rr:
        errors.append("rr_below_min")
    if any(abs(tp - payload.entry) / risk < risk_cfg.min_rr_tp2 for tp in payload.take_profits[1:]):
        errors.append("tp2_rr_below_min")
    if recomputed_rr > risk_cfg.max_rr:
        errors.append("rr_above_max")

    # 7. Price drift — measured in LTF ATR units so the same limit means the
    # same thing on a 1%-ATR coin and an 8%-ATR one; the % limit stays as a
    # hard ceiling for when ATR itself is blown out by a violent candle.
    drift = abs(payload.entry - live_price)
    drift_pct = drift / live_price * 100
    drift_atr = drift / ltf_atr if ltf_atr > 0 else float("inf")
    if drift_pct > risk_cfg.max_price_drift_pct or drift_atr > risk_cfg.max_price_drift_atr:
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
