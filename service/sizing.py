"""Suggested position size — a pure, reference-only formula.

1R is a fixed USD amount (config: risk.risk_per_trade_usd). Volume is
recomputed at display time from entry/stop_loss, never stored as its own
column, so changing risk_per_trade_usd updates every past and present
display consistently. This is advisory only: it does not account for an
exchange's lot-size/step-size rules, and the system never places orders.
"""

from __future__ import annotations

from shared.numbers import plain_number  # noqa: F401 — used through this module by the service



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


def qty_text(value: float) -> str:
    """A number of coins, as precise as an order needs: 59457, 5.97."""
    return f"{value:.0f}" if value >= 100 else format(float(f"{value:.3g}"), "g")


def r_multiple(direction: str, entry: float, stop_loss: float, price: float | None) -> float | None:
    """Where `price` sits relative to entry, in R (1R = |entry − stop_loss|),
    signed by direction: +1 = one risk unit in profit, −1 = at the SL.
    None when there is no price or no risk distance."""
    risk = abs(entry - stop_loss)
    if price is None or risk <= 0:
        return None
    move = price - entry if direction == "LONG" else entry - price
    return move / risk


# Trade management (partial exits, stop moves) lives in service/management.py.
