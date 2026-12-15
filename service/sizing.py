"""Suggested position size — a pure, reference-only formula.

1R is a fixed USD amount (config: risk.risk_per_trade_usd). Volume is
recomputed at display time from entry/stop_loss, never stored as its own
column, so changing risk_per_trade_usd updates every past and present
display consistently. This is advisory only: it does not account for an
exchange's lot-size/step-size rules, and the system never places orders.
"""

from __future__ import annotations


def suggested_volume(entry: float, stop_loss: float, risk_per_trade_usd: float) -> float:
    risk_per_unit = abs(entry - stop_loss)
    if risk_per_unit <= 0:
        return 0.0
    return risk_per_trade_usd / risk_per_unit


def suggested_notional_usdt(entry: float, stop_loss: float, risk_per_trade_usd: float) -> float:
    """suggested_volume expressed as a USDT position value (quantity × entry)
    rather than a coin quantity — some exchange order UIs (e.g. Binance
    Futures' "Cost" tab) take the order size in quote currency directly."""
    return suggested_volume(entry, stop_loss, risk_per_trade_usd) * entry


def r_multiple(direction: str, entry: float, stop_loss: float, price: float | None) -> float | None:
    """Where `price` sits relative to entry, in R (1R = |entry − stop_loss|),
    signed by direction: +1 = one risk unit in profit, −1 = at the SL.
    None when there is no price or no risk distance."""
    risk = abs(entry - stop_loss)
    if price is None or risk <= 0:
        return None
    move = price - entry if direction == "LONG" else entry - price
    return move / risk


# Trade management (service/tracker.py scores it; telegram.py announces it).
# PARTIAL_FRACTION is closed at TP1 (two TPs) or at SINGLE_TP_PARTIAL_R (one
# TP, beyond it); the stop moves to entry there, or already at BREAKEVEN_AT_R
# when the first target is beyond that.
# Replay: docs/research/trade-management.md.
PARTIAL_FRACTION = 0.5
BREAKEVEN_AT_R = 2.0
SINGLE_TP_PARTIAL_R = 3.0


def _level_before(
    direction: str, entry: float, stop_loss: float, target: float, at_r: float,
) -> float | None:
    """Price at `at_r` if `target` lies beyond it, else None."""
    target_r = r_multiple(direction, entry, stop_loss, target)
    if target_r is None or target_r <= at_r + 1e-9:
        return None
    move = at_r * abs(entry - stop_loss)
    return entry + move if direction == "LONG" else entry - move


def partial_tp(direction: str, entry: float, stop_loss: float, take_profits: list[float]) -> float | None:
    """Price where half the position is closed: TP1 with two or more TPs (if
    it is on the profit side of entry and strictly before the final TP), the
    SINGLE_TP_PARTIAL_R level with a single TP beyond it. Else None."""
    if not take_profits:
        return None
    if len(take_profits) == 1:
        return _level_before(direction, entry, stop_loss, take_profits[0], SINGLE_TP_PARTIAL_R)
    tp1, final = take_profits[0], take_profits[-1]
    if direction == "LONG":
        ok = entry < tp1 < final
    else:
        ok = final < tp1 < entry
    return tp1 if ok else None


def breakeven_trigger(direction: str, entry: float, stop_loss: float, take_profits: list[float]) -> float | None:
    """Price at BREAKEVEN_AT_R, where the stop moves to entry, if the first
    target (TP1, or the final TP when there is no usable TP1) is beyond it.
    None otherwise: TP1 moves the stop first, or the trade ends before."""
    if not take_profits:
        return None
    tp1 = partial_tp(direction, entry, stop_loss, take_profits) if len(take_profits) > 1 else None
    first = tp1 if tp1 is not None else take_profits[-1]
    return _level_before(direction, entry, stop_loss, first, BREAKEVEN_AT_R)


def position_r(
    direction: str, entry: float, stop_loss: float, take_profits: list[float],
    price: float | None, tp1_hit: bool,
) -> float | None:
    """Open P&L of the whole position in R at `price`: the full position
    marked to price, or, once the partial level (partial_tp) was hit, the half
    banked there plus the remaining half marked to price."""
    mark = r_multiple(direction, entry, stop_loss, price)
    tp1 = partial_tp(direction, entry, stop_loss, take_profits)
    if mark is None or not tp1_hit or tp1 is None:
        return mark
    banked = r_multiple(direction, entry, stop_loss, tp1)
    return PARTIAL_FRACTION * banked + (1 - PARTIAL_FRACTION) * mark
