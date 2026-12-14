import pytest

from service.sizing import suggested_notional_usdt, suggested_volume


def test_volume_for_long():
    assert suggested_volume(entry=100.0, stop_loss=95.0, risk_per_trade_usd=20.0) == pytest.approx(4.0)


def test_volume_for_short_is_symmetric():
    # Trọng tâm review: công thức không được phụ thuộc hướng lệnh.
    assert suggested_volume(entry=100.0, stop_loss=105.0, risk_per_trade_usd=20.0) == pytest.approx(4.0)


def test_zero_risk_does_not_crash():
    # Trọng tâm review: entry == stop_loss không nên xảy ra với signal đã qua
    # validate_signal, nhưng hàm thuần không nên giả định điều đó.
    assert suggested_volume(entry=100.0, stop_loss=100.0, risk_per_trade_usd=20.0) == 0.0


def test_notional_usdt_for_long():
    # entry=100, stop_loss=95, risk=20 -> volume=4.0 coin -> notional = 4.0*100 = 400 USDT
    assert suggested_notional_usdt(entry=100.0, stop_loss=95.0, risk_per_trade_usd=20.0) == pytest.approx(400.0)


def test_notional_usdt_for_short_is_symmetric():
    assert suggested_notional_usdt(entry=100.0, stop_loss=105.0, risk_per_trade_usd=20.0) == pytest.approx(400.0)


def test_notional_usdt_zero_risk_does_not_crash():
    assert suggested_notional_usdt(entry=100.0, stop_loss=100.0, risk_per_trade_usd=20.0) == 0.0


def test_r_multiple_is_signed_by_direction():
    from service.sizing import r_multiple

    assert r_multiple("LONG", 100.0, 95.0, 104.0) == pytest.approx(0.8)
    assert r_multiple("LONG", 100.0, 95.0, 97.5) == pytest.approx(-0.5)
    # BTC #8 SHORT: (46976.9 − 46575.5) / (47473.01 − 46976.9)
    assert r_multiple("SHORT", 46976.9, 47473.01, 46575.5) == pytest.approx(0.8091, abs=1e-4)
    assert r_multiple("SHORT", 100.0, 105.0, None) is None
    assert r_multiple("LONG", 100.0, 100.0, 101.0) is None  # zero risk
