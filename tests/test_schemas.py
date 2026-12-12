import pytest
from pydantic import ValidationError

from shared.schemas import Direction, SignalPayload


def _valid_kwargs(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0,
        stop_loss=49000.0, take_profits=[51000.0, 52000.0], rr=2.0,
        confidence=0.7, reasons=["htf uptrend", "pullback to ema20"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return base


def test_valid_payload_constructs():
    SignalPayload(**_valid_kwargs())


def test_empty_take_profits_rejected():
    with pytest.raises(ValidationError):
        SignalPayload(**_valid_kwargs(take_profits=[]))


def test_empty_reasons_rejected():
    with pytest.raises(ValidationError):
        SignalPayload(**_valid_kwargs(reasons=[]))


def test_confidence_out_of_range_rejected():
    with pytest.raises(ValidationError):
        SignalPayload(**_valid_kwargs(confidence=1.5))
