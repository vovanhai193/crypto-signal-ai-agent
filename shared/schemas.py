"""The signal wire format — what toolkit/emit.py sends and service/app.py receives.

Both halves import this from a neutral location so neither directory appears
to depend on the other's code.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class SignalPayload(BaseModel):
    symbol: str
    direction: Direction
    entry: float
    stop_loss: float
    take_profits: list[float]
    rr: float
    confidence: float = Field(ge=0.0, le=1.0)
    reasons: list[str]
    method: str
    htf: str
    ltf: str
    candle_ts: int

    @field_validator("take_profits")
    @classmethod
    def take_profits_non_empty(cls, value: list[float]) -> list[float]:
        if not value:
            raise ValueError("take_profits must not be empty")
        return value

    @field_validator("reasons")
    @classmethod
    def reasons_non_empty(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("reasons must not be empty")
        return value
