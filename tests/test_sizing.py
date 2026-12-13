import pytest

from service.sizing import suggested_volume


def test_volume_for_long():
    assert suggested_volume(entry=100.0, stop_loss=95.0, risk_per_trade_usd=20.0) == pytest.approx(4.0)


def test_volume_for_short_is_symmetric():
    # Trọng tâm review: công thức không được phụ thuộc hướng lệnh.
    assert suggested_volume(entry=100.0, stop_loss=105.0, risk_per_trade_usd=20.0) == pytest.approx(4.0)


def test_zero_risk_does_not_crash():
    # Trọng tâm review: entry == stop_loss không nên xảy ra với signal đã qua
    # validate_signal, nhưng hàm thuần không nên giả định điều đó.
    assert suggested_volume(entry=100.0, stop_loss=100.0, risk_per_trade_usd=20.0) == 0.0
