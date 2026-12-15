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



def test_partial_tp_needs_two_ordered_targets():
    from service.sizing import partial_tp

    assert partial_tp("LONG", 100.0, 95.0, [105.0, 110.0]) == 105.0
    assert partial_tp("SHORT", 57.06, 58.17, [55.93, 51.74]) == 55.93
    assert partial_tp("LONG", 100.0, 95.0, [110.0]) is None
    assert partial_tp("LONG", 100.0, 95.0, [112.0, 110.0]) is None   # TP1 beyond final
    assert partial_tp("LONG", 100.0, 95.0, [99.0, 110.0]) is None    # TP1 on the loss side


def test_position_r_before_and_after_tp1():
    from service.sizing import position_r

    assert position_r("LONG", 100.0, 95.0, [105.0, 110.0], 103.0, False) == pytest.approx(0.6)
    assert position_r("LONG", 100.0, 95.0, [105.0, 110.0], 103.0, True) == pytest.approx(0.5 + 0.3)
    assert position_r("LONG", 100.0, 95.0, [110.0], 103.0, True) == pytest.approx(0.6)  # no partial


def test_single_tp_takes_half_at_3r_only_when_the_tp_is_beyond_it():
    from service.sizing import partial_tp, position_r

    assert partial_tp("LONG", 100.0, 95.0, [120.0]) == pytest.approx(115.0)
    assert partial_tp("SHORT", 100.0, 105.0, [80.0]) == pytest.approx(85.0)
    assert partial_tp("LONG", 100.0, 95.0, [115.0]) is None  # exactly 3R: the TP itself
    assert position_r("LONG", 100.0, 95.0, [120.0], 100.0, True) == pytest.approx(1.5)


def test_breakeven_trigger_is_2r_when_the_first_target_is_beyond_it():
    from service.sizing import breakeven_trigger

    assert breakeven_trigger("LONG", 100.0, 95.0, [112.0]) == pytest.approx(110.0)
    assert breakeven_trigger("SHORT", 100.0, 105.0, [80.0]) == pytest.approx(90.0)
    assert breakeven_trigger("LONG", 100.0, 95.0, [110.0]) is None
    assert breakeven_trigger("LONG", 100.0, 95.0, [105.0, 120.0]) is None  # TP1 comes first
    assert breakeven_trigger("LONG", 100.0, 95.0, [112.0, 124.0]) == pytest.approx(110.0)
    assert breakeven_trigger("SHORT", 100.0, 105.0, [80.0, 70.0]) == pytest.approx(90.0)
    assert breakeven_trigger("LONG", 100.0, 100.0, [120.0]) is None
