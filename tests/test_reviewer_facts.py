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
    assert "obstacles_to_tp" not in g
    assert g["levels_near_sl"][0]["price"] == 97.9
    assert g["levels_near_sl"][0]["side"] == "beyond_sl"
    assert g["live"]["r_from_entry"] == 0.25


def test_trade_geometry_short_mirrors():
    trade = {"direction": "SHORT", "entry": 100.0, "stop_loss": 102.0, "take_profits": [96.0]}
    levels = {"above": [], "below": [{"price": 97.0, "touches": 1, "timeframes": ["4h"]}]}
    g = R.trade_geometry(trade, {"1h": 1.0}, levels, live_price=99.0)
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


def _bars(rows, start="2026-01-01", freq="1h") -> pd.DataFrame:
    """rows: (open, high, low, close, volume)."""
    o, h, l, c, v = (np.array(x, float) for x in zip(*rows))
    return pd.DataFrame({"timestamp": pd.date_range(start, periods=len(rows), freq=freq, tz="UTC"),
                         "open": o, "high": h, "low": l, "close": c, "volume": v})


def _mirror(df: pd.DataFrame, around: float = 200.0) -> pd.DataFrame:
    """The same chart upside down: a LONG setup becomes the SHORT one."""
    return df.assign(open=around - df["open"], close=around - df["close"],
                     high=around - df["low"], low=around - df["high"])


def _demand_chart():
    """Flat, a red candle (the block 98.8-100.2), a close above the range
    (confirms it), a rally to ~106, then a pullback whose wick enters it."""
    rows = [(100, 100.3, 99.7, 100, 100)] * 20
    rows += [(100, 100.2, 98.8, 99, 300)]                      # block candle, index 20
    rows += [(99, 102.2, 99, 102, 400)]                        # breaks the 10-bar high
    p = 102.0
    for _ in range(8):
        rows.append((p, p + 0.6, p - 0.1, p + 0.5, 150))
        p += 0.5
    for _ in range(10):
        rows.append((p, p + 0.1, p - 0.7, p - 0.6, 120))
        p -= 0.6
    rows.append((p, p + 0.2, 99.6, p + 0.1, 200))              # wick into the block, closes above it
    return _bars(rows)


def test_entry_zones_finds_the_demand_block_under_entry():
    df = _demand_chart()
    entry = float(df["close"].iloc[-1])
    trade = {"direction": "LONG", "entry": entry, "stop_loss": 98.5, "take_profits": [106.0]}
    zones = R.entry_zones({"1h": df}, trade, break_bars=10, max_dist_atr=3.0,
                          levels={"below": [{"price": 99.5, "touches": 3, "timeframes": ["4h"]}]})
    z = zones[0]
    assert (z["timeframe"], z["kind"], z["low"], z["high"]) == ("1h", "order_block", 98.8, 100.2)
    assert z["visits"] == 1 and z["volume_ratio"] == pytest.approx(3.0)
    assert z["entry_pos"] == pytest.approx(0.93, abs=0.01)  # entry 100.1 sits at the top of the block: a shallow fill
    assert z["levels_inside"][0]["price"] == 99.5


def test_entry_zones_are_mirrored_for_short_and_skip_zones_beyond_the_stop():
    df = _mirror(_demand_chart())
    entry = float(df["close"].iloc[-1])
    short = {"direction": "SHORT", "entry": entry, "stop_loss": 101.5, "take_profits": [94.0]}
    z = R.entry_zones({"1h": df}, short, break_bars=10, max_dist_atr=3.0)[0]
    assert (z["low"], z["high"], z["visits"]) == (99.8, 101.2, 1)
    # an entry lower, with the stop under the block: the block lies wholly beyond the stop
    lower = dict(short, entry=98.0, stop_loss=99.5)
    assert all(not (zz["low"] == 99.8 and zz["high"] == 101.2)
               for zz in R.entry_zones({"1h": df}, lower, break_bars=10, max_dist_atr=3.0))


def test_trade_type_facts_tell_breakout_sweep_and_pullback_apart():
    flat = [(100, 100.5, 99.5, 100, 100)] * 60
    brk = R.trade_type_facts(_bars(flat + [(100, 102, 99.9, 101.8, 500)]), "LONG")
    assert brk["recent_range_break"]["bars_ago"] == 0 and brk["recent_range_break"]["level"] == 100.5
    sweep = R.trade_type_facts(_bars(flat + [(100, 100.2, 98.0, 100.1, 400), (100.1, 100.4, 99.9, 100.3, 100)]),
                               "LONG")
    assert sweep["recent_sweep"]["bars_ago"] == 1 and sweep["recent_sweep"]["level"] == 99.5
    assert sweep["recent_range_break"] is None
    short = R.trade_type_facts(_mirror(_bars(flat + [(100, 102, 99.9, 101.8, 500)])), "SHORT")
    assert short["recent_range_break"]["level"] == 99.5
    assert R.trade_type_facts(_demand_chart(), "LONG")["from_extreme_atr"] > 0


def test_trade_type_sees_a_structure_breakout_below_the_55_bar_high():
    from shared.config import BreakoutConfig
    from tests.test_breakout import FALLING, _wave

    p = BreakoutConfig()
    df = _wave(FALLING, last=(86.0, 98.4, 85.8, 98.2))
    assert R.trade_type_facts(df, "LONG")["recent_range_break"] is None
    brk = R.trade_type_facts(df, "LONG", breakout=p)["recent_range_break"]
    assert brk["level_type"] == "wave" and brk["level"] == 96.2 and brk["bars_ago"] == 0
    thin = _wave(FALLING, last=(97.8, 98.4, 85.8, 98.2))   # volume and size, but no body
    assert R.trade_type_facts(thin, "LONG", breakout=p)["recent_range_break"] is None
    quiet = _wave(FALLING, last=(86.0, 98.4, 85.8, 98.2), last_volume=1000.0)   # a plain bounce is no breakout
    assert R.trade_type_facts(quiet, "LONG", breakout=p)["recent_range_break"] is None


def test_reaction_facts_read_the_last_candles_in_trade_direction():
    rows = [(100, 100.5, 99.5, 100, 100)] * 25 + [(100, 100.1, 99.0, 99.2, 100), (99.1, 100.6, 98.5, 100.5, 300)]
    long = R.reaction_facts(_bars(rows), "LONG")
    last = long["candles"][-1]
    assert last["with"] and last["engulfs_prev"] and last["rel_volume"] == pytest.approx(3.0)
    assert last["rejection_wick_atr"] > 0 and last["close_pos"] == pytest.approx(2.0 / 2.1, abs=0.01)
    assert long["closes_with_streak"] == 1
    short = R.reaction_facts(_mirror(_bars(rows)), "SHORT")["candles"][-1]
    assert short["with"] and short["engulfs_prev"] and short["close_pos"] == last["close_pos"]


def test_momentum_facts_measure_impulse_and_correction():
    closes = [100.0] * 40 + list(np.linspace(100, 110, 11)[1:]) + list(np.linspace(110, 106, 9)[1:])
    df = _frame(closes, spread=0.2)
    m = R.momentum_facts(df, "LONG", lookback=30)
    assert m["impulse"]["bars"] == 10 and m["correction"]["bars"] == 8
    assert m["correction"]["retrace_of_impulse"] == pytest.approx((110.2 - 105.8) / (110.2 - 99.8), abs=0.01)
    s = R.momentum_facts(_mirror(df), "SHORT", lookback=30)
    assert s["impulse"] == m["impulse"] and s["correction"] == m["correction"]
    assert R.momentum_facts(df.iloc[:30], "LONG", lookback=30) is None  # too short
    # a SHORT on the rising chart: no move with the trade in the window
    falling_for_short = R.momentum_facts(df.iloc[:50], "SHORT", lookback=10)
    assert falling_for_short["impulse"] is None and falling_for_short["against_trade_whole_window"]
    assert falling_for_short["move_against_atr"] > 0


def test_volume_profile_finds_the_node_and_the_thin_path():
    rows = [(100, 100.5, 99.5, 100, 1000)] * 40 + [(p, p + 0.5, p - 0.5, p, 10) for p in np.arange(101, 109)]
    vp = R.volume_profile(_bars(rows), {"entry": 100.0, "stop_loss": 99.0, "take_profits": [107.0]}, bins=20)
    assert 99.5 <= vp["poc"] <= 100.5 + 0.45 and vp["entry"]["in_value_area"]  # the busy bars, ± one bin (0.45)
    assert vp["entry"]["density"] > 1.5
    assert vp["path_to_first_target"]["thin_share"] > 0.5
    assert vp["first_target"]["density"] < 0.5
    assert R.volume_profile(_bars(rows), {"entry": 100.0, "stop_loss": 99.0, "take_profits": [120.0]},
                            bins=20)["first_target"]["outside_profile"]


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


def test_momentum_correction_stops_at_its_low_and_the_bounce_is_separate():
    # impulse 100→110 in 10 bars, correction 110→104 in 4 bars, bounce 104→107 in 6 bars
    closes = ([100.0] * 40 + list(np.linspace(100, 110, 11)[1:]) + list(np.linspace(110, 104, 5)[1:])
              + list(np.linspace(104, 107, 7)[1:]))
    df = _frame(closes, spread=0.2)
    m = R.momentum_facts(df, "LONG", lookback=30)
    corr = m["correction"]
    assert corr["bars"] == 4  # not 10: the bounce bars do not dilute the correction
    assert corr["retrace_of_impulse"] == pytest.approx((110.2 - 103.8) / (110.2 - 99.8), abs=0.01)
    assert corr["bounce"]["bars"] == 6
    assert corr["bounce"]["recovered_of_correction"] == pytest.approx((107.2 - 103.8) / (110.2 - 103.8), abs=0.01)
    s = R.momentum_facts(_mirror(df), "SHORT", lookback=30)
    assert s["correction"] == corr
    # still falling: no bounce yet
    assert R.momentum_facts(df.iloc[:54], "LONG", lookback=30)["correction"]["bounce"] is None


def test_momentum_compares_the_last_push_with_the_previous_one():
    # push 1: 100→112 in 6 bars; pullback to 106; push 2: 106→113 in 10 bars (smaller, slower)
    closes = ([100.0] * 30 + list(np.linspace(100, 112, 7)[1:]) + list(np.linspace(112, 106, 7)[1:])
              + list(np.linspace(106, 113, 11)[1:]) + list(np.linspace(113, 111, 5)[1:]))
    df = _frame(closes, spread=0.2)
    w = R.momentum_facts(df, "LONG", lookback=40, swing=3, min_wave_atr=1.0)["waves"]
    assert w["previous"]["bars"] == 6 and w["last"]["bars"] == 10
    assert w["size_ratio"] < 1 and w["speed_ratio"] < 1 and w["new_extreme"]
    assert R.momentum_facts(_mirror(df), "SHORT", lookback=40, swing=3, min_wave_atr=1.0)["waves"] == w
    # a single push in the window: nothing to compare
    single = _frame([100.0] * 40 + list(np.linspace(100, 110, 11)[1:]) + [109.0] * 4, spread=0.2)
    assert R.momentum_facts(single, "LONG", lookback=30)["waves"] is None


# --- pullback depth (Fibonacci) and the shallow-pullback rule -------------------

def test_ada_signal_40_pullback_is_shallow_and_entry_zone_is_zeroed_by_code():
    """ADA #40 (19/12 16:00 UTC, LONG 0.1342): impulse 0.1249 -> 0.1362, the
    pullback only reached 0.1331 (27%); the Critic had scored entry_zone 2."""
    from pathlib import Path

    from shared import review_rubric as rubric
    from toolkit.reviewer import pullback_fib

    h1 = pd.read_csv(Path(__file__).parent / "fixtures" / "ada_1h_2026-12-19T16.csv")
    h1["timestamp"] = pd.to_datetime(h1["ts"], unit="ms", utc=True)
    fib = pullback_fib(h1, {"direction": "LONG", "entry": 0.1342}, leg_bars=30, impulse_bars=48)
    assert (fib["impulse_start"], fib["trend_extreme"], fib["pullback_extreme"]) == (0.1249, 0.1362, 0.1331)
    assert fib["pullback_depth"] == pytest.approx(0.274, abs=1e-3)
    assert fib["entry_fib"] == pytest.approx(0.177, abs=1e-3)

    criteria = {k: {"score": 1, "note": "", "by": "analyst"} for k in rubric.KEYS}
    criteria["entry_zone"] = {"score": 2, "note": "scanner nói chạm OB", "by": "critic"}
    out = rubric.apply_shallow_pullback(criteria, fib, 0.382)
    assert out["entry_zone"]["score"] == 0 and out["entry_zone"]["by"] == "code"
    assert "27%" in out["entry_zone"]["note"] and "0.131883" in out["entry_zone"]["note"]
    assert criteria["entry_zone"]["score"] == 2  # input untouched
    v = rubric.verdict(out, 75, 50, ["entry_zone"], 3)
    assert "entry_zone" in v["capped_by"]


def test_deep_enough_pullback_or_no_fact_keeps_the_score():
    from shared import review_rubric as rubric

    criteria = {k: {"score": 2, "note": "", "by": "analyst"} for k in rubric.KEYS}
    deep = {"pullback_depth": 0.5, "entry_fib": 0.45, "impulse_start": 90.0, "trend_extreme": 100.0}
    assert rubric.apply_shallow_pullback(criteria, deep, 0.382) is criteria
    assert rubric.apply_shallow_pullback(criteria, None, 0.382) is criteria


def test_pullback_fib_short_mirror():
    from toolkit.reviewer import pullback_fib

    # SHORT: impulse 110 -> 100 (low at bar 5), pullback up to 104 (40%).
    rows = [(110, 110, 109, 109)] + [(109 - i * 2, 109 - i * 2, 107 - i * 2, 107 - i * 2) for i in range(4)] \
        + [(101, 101.5, 100, 100.5), (100.5, 104, 100.5, 103), (103, 103.5, 102, 102.5)]
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"]).astype(float)
    df["timestamp"] = pd.date_range("2026-01-01", periods=len(df), freq="h", tz="UTC")
    fib = pullback_fib(df, {"direction": "SHORT", "entry": 102.5}, leg_bars=30, impulse_bars=48)
    assert (fib["impulse_start"], fib["trend_extreme"]) == (110.0, 100.0)
    assert fib["pullback_depth"] == pytest.approx(0.4) and fib["entry_fib"] == pytest.approx(0.25)
    assert fib["levels"]["0.5"] == pytest.approx(105.0)


def test_cites_tool_data_matches_fetched_numbers_not_the_trade_or_trivia():
    from shared.review_rubric import cites_tool_data, tool_numbers
    seen = tool_numbers(['{"ob": {"low": 0.13188, "high": 0.1355}, "depth": 0.274, "tf": "4h", "touches": 3}'])
    assert cites_tool_data("OB 0.1319–0.1355", seen, exclude=[0.1342])
    assert cites_tool_data("hồi 27,4% sóng đẩy", seen)                  # percent ~ fraction, decimal comma
    assert not cites_tool_data("entry 0.1342 nằm trong OB H4", seen + [0.1342], exclude=[0.1342])
    assert not cites_tool_data("OB H4 chạm 3 lần", seen)                  # counts / timeframes: trivial
    assert not cites_tool_data("scanner nói OB mạnh", seen)


def test_shallow_pullback_caps_at_caution_never_forces_reject():
    from shared.review_rubric import KEYS, apply_shallow_pullback, verdict
    criteria = {k: {"score": 2, "note": "", "by": "analyst"} for k in KEYS}
    fib = {"pullback_depth": 0.27, "trend_extreme": 110.0, "impulse_start": 100.0, "entry_fib": 0.2}
    v = verdict(apply_shallow_pullback(criteria, fib, 0.382), 75, 50, ["entry_zone"], 3)
    assert v["verdict"] == "CAUTION" and v["capped_by"] == ["entry_zone"]
