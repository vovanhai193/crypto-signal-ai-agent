"""How prices are written for people and models."""

from __future__ import annotations

from decimal import Decimal


def plain_number(value: float) -> str:
    """7 significant digits, never as a power of ten (1.234e-05): prices the
    trader reads, copies and types back, and the reviewer compares."""
    return format(Decimal(f"{value:.7g}"), "f")
