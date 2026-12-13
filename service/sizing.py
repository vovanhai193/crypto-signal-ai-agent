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
