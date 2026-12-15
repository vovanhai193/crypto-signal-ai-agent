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


# Trade management when a signal has >= 2 TPs: at TP1 this fraction of the
# position is closed and the stop moves to entry (service/tracker.py scores
# it; telegram.py announces it). A signal with a single TP runs to it whole.
PARTIAL_FRACTION = 0.5


def partial_tp(direction: str, entry: float, take_profits: list[float]) -> float | None:
    """TP1 if the signal has a usable partial target: at least 2 TPs, TP1 on
    the profit side of entry and strictly before the final TP. Else None."""
    if not take_profits or len(take_profits) < 2:
        return None
    tp1, final = take_profits[0], take_profits[-1]
    if direction == "LONG":
        ok = entry < tp1 < final
    else:
        ok = final < tp1 < entry
    return tp1 if ok else None


def position_r(
    direction: str, entry: float, stop_loss: float, take_profits: list[float],
    price: float | None, tp1_hit: bool,
) -> float | None:
    """Open P&L of the whole position in R at `price`: before TP1 the full
    position marked to price; after TP1 the banked half at TP1 plus the
    remaining half marked to price."""
    mark = r_multiple(direction, entry, stop_loss, price)
    tp1 = partial_tp(direction, entry, take_profits)
    if mark is None or not tp1_hit or tp1 is None:
        return mark
    banked = r_multiple(direction, entry, stop_loss, tp1)
    return PARTIAL_FRACTION * banked + (1 - PARTIAL_FRACTION) * mark
