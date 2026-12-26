from types import SimpleNamespace as NS

import pytest

from service.real_stats import choice_stats, compute_real_stats


def trade(status, net_r=None, signal_id=1, method="trend-pullback", qty=10.0):
    return NS(status=status, net_r=net_r, signal_id=signal_id, method=method, fill_price=100.0, initial_stop=98.0,
              qty=qty)


def test_real_stats():
    s = compute_real_stats([
        trade("CLOSED", 1.5), trade("CLOSED", -1.0, qty=5.0), trade("CLOSED"), trade("OPEN"), trade("PENDING"),
        trade("CANCELLED"), trade("SKIPPED"), trade("CLOSED", 0.5, method="liquidity-sweep")])
    assert (s["total"], s["filled"], s["cancelled"], s["skipped"], s["closed"]) == (7, 5, 1, 1, 4)
    assert s["fill_rate"] == pytest.approx(5 / 6)          # a pending order is not decided yet
    assert s["win_rate"] == pytest.approx(2 / 3)           # of the three priced ones
    assert s["total_net_r"] == pytest.approx(1.0) and s["avg_net_r"] == pytest.approx(1 / 3)
    assert s["total_net_usd"] == pytest.approx(1.5 * 20 - 1.0 * 10 + 0.5 * 20)
    assert s["by_method"]["liquidity-sweep"]["total_net_r"] == 0.5


def test_real_stats_with_nothing():
    s = compute_real_stats([])
    assert (s["total"], s["fill_rate"], s["win_rate"], s["total_net_r"]) == (0, None, None, None)


def test_choice_is_judged_by_the_signals_own_result():
    signals = [NS(id=i, status=st, net_r=r) for i, st, r in [
        (1, "CLOSED_WIN", 9.0),                                  # before the first real trade
        (5, "CLOSED_WIN", 2.0), (6, "CLOSED_LOSS", -1.0), (7, "ACTIVE", None), (8, "CLOSED_LOSS", -1.1)]]
    trades = [trade("SKIPPED", signal_id=5), trade("CLOSED", -5.0, signal_id=5), trade("SKIPPED", signal_id=6)]
    c = choice_stats(signals, trades)
    assert (c["entered"]["count"], c["entered"]["total_net_r"], c["entered"]["win_rate"]) == (1, 2.0, 1.0)
    assert (c["skipped"]["count"], c["skipped"]["total_net_r"]) == (1, -1.0)
    assert (c["no_answer"]["count"], c["no_answer"]["closed"], c["no_answer"]["avg_net_r"]) == (2, 1, -1.1)


def test_choice_without_trades_is_empty():
    assert all(g["count"] == 0 for g in choice_stats([NS(id=1, status="ACTIVE", net_r=None)], []).values())


def test_a_small_profit_is_neither_a_win_nor_a_loss():
    s = compute_real_stats([trade("CLOSED", 1.0), trade("CLOSED", 0.3), trade("CLOSED", -1.0)], 0.5)
    assert (s["win_rate"], s["breakeven"]) == (0.5, 1) and s["total_net_r"] == pytest.approx(0.3)
    c = choice_stats([NS(id=1, status="CLOSED_BE", net_r=0.3)], [trade("CLOSED", 1.0)], 0.5)
    assert (c["entered"]["breakeven"], c["entered"]["win_rate"]) == (1, None)
