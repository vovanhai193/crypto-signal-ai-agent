"""toolkit/reviewer.py — facts for the Trade Reviewer, on known price series."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from toolkit import reviewer as R


def _frame(closes, spread=0.5, start="2026-01-01", freq="1h", volume=None) -> pd.DataFrame:
    """Bars centred on each close (open = close): every peak/trough of the
    close path is a single-bar swing."""
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "timestamp": pd.date_range(start, periods=len(closes), freq=freq, tz="UTC"),
        "open": closes,
        "high": closes + spread,
        "low": closes - spread,
        "close": closes,
        "volume": np.ones(len(closes)) * 100 if volume is None else np.asarray(volume, float),
    })


def _legs(points, n=8):
    """Piecewise-linear path through `points`, `n` bars per leg, no repeated joints."""
    out = [float(points[0])]
    for a, b in zip(points, points[1:]):
        out += list(np.linspace(a, b, n + 1)[1:])
    return out


def _zigzag_up(n_legs=8, leg=10, up=6.0, down=3.0, base=100.0):
    """Rising staircase: each leg up `up`, then back `down` — higher highs and higher lows."""
    out, p = [], base
    for _ in range(n_legs):
        for _ in range(leg):
            p += up / leg
            out.append(p)
        for _ in range(leg):
            p -= down / leg
            out.append(p)
    # final push through the last high
    for _ in range(leg):
        p += up / leg
        out.append(p)
    return out


def test_timeframe_view_uptrend_structure():
    df = _frame(_zigzag_up())
    v = R.timeframe_view(df, swing=3)
    st = v["structure"]
    assert st["highs_sequence"][-3:] == ["HH", "HH", "HH"]
    assert st["lows_sequence"][-3:] == ["HL", "HL", "HL"]
    assert st["last_break"]["direction"] == "up"
    assert v["ema"]["20"]["dist_atr"] > 0
    assert 0.8 <= v["range_position_50"] <= 1.0


def test_timeframe_view_short_history_has_no_ema200():
    df = _frame(np.linspace(100, 110, 150))
    v = R.timeframe_view(df, swing=3)
    assert v["ema"]["200"] is None
    assert v["ema"]["50"] is not None


def test_timeframe_view_relative_volume():
    vol = np.ones(80) * 100
    vol[-3:] = 300
    v = R.timeframe_view(_frame(np.linspace(100, 110, 80), volume=vol), swing=3)
    assert v["rel_volume_3"] == pytest.approx(3.0)


def test_key_levels_merges_close_swings():
    # Two separate swing highs at ~110 and ~110.2 (merged) and price below.
    df = _frame(_legs([100, 110, 104, 110.2, 103]) + [103] * 5, spread=0.1)
    levels = R.key_levels({"1h": df}, price=103.0, atr=1.0, swing=3, merge_atr=0.5)
    merged = [lv for lv in levels["above"] if lv["touches"] == 2]
    assert len(merged) == 1
    assert merged[0]["price"] == pytest.approx(110.2, abs=0.01)
    assert merged[0]["timeframes"] == ["1h"]
    assert merged[0]["dist_atr"] == pytest.approx(merged[0]["price"] - 103.0, abs=1e-6)
    # sorted nearest first
    assert [lv["price"] for lv in levels["above"]] == sorted(lv["price"] for lv in levels["above"])


def test_period_levels_previous_day_and_week():
    # 21 closed daily bars starting Monday 2026-11-30.
    closes = np.arange(21) + 100.0
    d1 = _frame(closes, spread=1.0, start="2026-11-30", freq="1D")
    p = R.period_levels(d1)
    last = d1.iloc[-1]
    assert p["prev_day_high"] == last["high"]
    assert p["prev_day_low"] == last["low"]
    # Last closed day is Sun 2026-12-20, so "now" is in the week of 12-21 and the
    # previous full week is 12-14..12-20 = bars 14..20.
    assert p["prev_week_high"] == d1["high"].iloc[14:21].max()
    assert p["prev_week_low"] == d1["low"].iloc[14:21].min()


def test_trade_geometry_lists_obstacle_between_entry_and_tp():
    trade = {"direction": "LONG", "entry": 100.0, "stop_loss": 98.0, "take_profits": [104.0, 106.0]}
    levels = {"above": [{"price": 103.0, "touches": 3, "timeframes": ["4h"]},
                        {"price": 110.0, "touches": 1, "timeframes": ["1d"]}],
              "below": [{"price": 97.9, "touches": 2, "timeframes": ["1h"]}]}
    g = R.trade_geometry(trade, {"1h": 1.0, "4h": 2.0}, levels, live_price=100.5)
    assert g["risk"] == 2.0
    assert g["sl_atr"] == {"1h": 2.0, "4h": 1.0}
    assert g["targets"][0]["r"] == 2.0
    assert [o["price"] for o in g["obstacles_to_tp"]] == [103.0]
    assert g["obstacles_to_tp"][0]["r"] == 1.5
    assert g["levels_near_sl"][0]["price"] == 97.9
    assert g["levels_near_sl"][0]["side"] == "beyond_sl"
    assert g["live"]["r_from_entry"] == 0.25


def test_trade_geometry_short_mirrors():
    trade = {"direction": "SHORT", "entry": 100.0, "stop_loss": 102.0, "take_profits": [96.0]}
    levels = {"above": [], "below": [{"price": 97.0, "touches": 1, "timeframes": ["4h"]}]}
    g = R.trade_geometry(trade, {"1h": 1.0}, levels, live_price=99.0)
    assert g["obstacles_to_tp"][0]["r"] == 1.5
    assert g["live"]["r_from_entry"] == 0.5


def test_equal_levels_finds_unswept_equal_highs():
    df = _frame(_legs([100, 110, 105, 110, 104]) + [104] * 4, spread=0.05)
    pools = R.equal_levels(df, swing=3, tol_atr=0.3)
    highs = [p for p in pools if p["side"] == "high"]
    assert len(highs) == 1
    assert highs[0]["count"] == 2
    assert highs[0]["price"] == pytest.approx(110.05, abs=0.01)


def test_equal_levels_drops_swept_pool():
    df = _frame(_legs([100, 110, 105, 110, 104, 112]), spread=0.05)
    assert [p for p in R.equal_levels(df, swing=3, tol_atr=0.3) if p["side"] == "high"] == []


def test_orderbook_walls():
    book = {"bids": [[99.9, 1], [99.0, 50], [90.0, 1000]], "asks": [[100.1, 1], [101.0, 20], [101.5, 5]]}
    w = R.orderbook_walls(book, band_pct=3.0, top=2)
    assert w["bids"][0]["price"] == 99.0
    assert w["asks"][0]["price"] == 101.0
    assert all(b["price"] != 90.0 for b in w["bids"])  # outside ±3%
    assert w["bid_usd"] == pytest.approx(99.9 + 99.0 * 50)


def test_setup_odds_uptrend_favours_tp_and_is_deterministic():
    m15 = _frame(np.linspace(100, 130, 600), spread=0.05, freq="15min")
    trade = {"direction": "LONG", "entry": 100.0, "stop_loss": 99.0, "take_profits": [102.0]}
    a = R.setup_odds(m15, trade, horizon_bars=96, paths=500, block=8, seed=7)
    b = R.setup_odds(m15, trade, horizon_bars=96, paths=500, block=8, seed=7)
    assert a == b
    assert a["p_tp_first"] > a["p_sl_first"]
    assert a["p_tp_first"] + a["p_sl_first"] + a["p_neither"] == pytest.approx(1.0)
    assert a["breakeven_winrate"] == pytest.approx(1 / 3, abs=1e-3)


def test_setup_odds_sl_checked_first_in_same_bar():
    # Every bar spans ±5%: both levels touched in the first bar -> stop first.
    m15 = _frame([100.0] * 300, spread=5.0, freq="15min")
    trade = {"direction": "SHORT", "entry": 100.0, "stop_loss": 101.0, "take_profits": [99.0]}
    o = R.setup_odds(m15, trade, horizon_bars=10, paths=100, block=4, seed=1)
    assert o["p_sl_first"] == 1.0


def test_return_correlation_identical_series():
    a = pd.Series(np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.01, 200))))
    c = R.return_correlation(a, a * 2)
    assert c["corr"] == pytest.approx(1.0)
    assert c["beta"] == pytest.approx(1.0)


def test_key_levels_zone_width_is_bounded():
    # Swing highs stepping 0.3 apart: a chain would merge them all; a zone is <= 0.5 wide.
    pts = [100]
    for k in range(6):
        pts += [110 + 0.3 * k, 104]
    df = _frame(_legs(pts) + [104] * 4, spread=0.01)
    levels = R.key_levels({"1h": df}, price=100.0, atr=1.0, swing=3, merge_atr=0.5)
    highs = [lv for lv in levels["above"] if lv["price"] > 109]
    assert all(lv["touches"] <= 2 for lv in highs)
    assert len(highs) >= 3
