"""setup_geometry: deterministic SL/RR facts computed once in the toolkit so
the LLM no longer does the arithmetic (it was inconsistent run-to-run).
Formula chosen by the mechanical replay in docs/research/sl-geometry.md:
SL = pullback-leg extreme ∓ buffer×ATR(LTF); TP candidates = HTF swing levels."""

import pandas as pd
import pytest

from toolkit.market import pullback_leg, setup_geometry


def _df(highs, lows, closes=None):
    closes = closes or [(h + l) / 2 for h, l in zip(highs, lows)]
    ts = pd.date_range("2026-01-01", periods=len(highs), freq="h", tz="UTC")
    return pd.DataFrame({"timestamp": ts, "open": closes, "high": highs, "low": lows, "close": closes})


def test_long_leg_is_lowest_low_since_the_window_high():
    # Peak high 120 at index 3, then pullback down to 104 (index 6), recovering.
    highs = [101, 105, 110, 120, 115, 110, 108, 111, 113]
    lows = [99, 100, 104, 112, 108, 105, 104, 106, 109]
    leg = pullback_leg(_df(highs, lows), "LONG", window=30)
    assert leg["trend_extreme"] == 120
    assert leg["pullback_extreme"] == 104
    assert leg["bars_since_trend_extreme"] == 5


def test_short_leg_is_highest_high_since_the_window_low():
    highs = [110, 106, 102, 95, 100, 104, 105, 101]
    lows = [105, 100, 96, 88, 94, 98, 99, 96]
    leg = pullback_leg(_df(highs, lows), "SHORT", window=30)
    assert leg["trend_extreme"] == 88
    assert leg["pullback_extreme"] == 105


def test_no_leg_when_the_last_bar_is_the_window_extreme():
    # Price is making a new high right now: nothing has pulled back.
    highs = [100, 101, 102, 103, 104]
    lows = [99, 100, 101, 102, 103]
    assert pullback_leg(_df(highs, lows), "LONG", window=30) is None


def test_window_limits_how_far_back_the_trend_extreme_is_searched():
    highs = [200] + [101, 105, 110, 108, 107]
    lows = [190] + [99, 103, 106, 104, 103]
    leg = pullback_leg(_df(highs, lows), "LONG", window=5)  # 200 is outside
    assert leg["trend_extreme"] == 110


def test_geometry_long_sl_and_rr_per_level():
    g = setup_geometry(
        direction="LONG", entry=110.0, atr=2.0,
        leg={"trend_extreme": 120.0, "pullback_extreme": 104.0, "bars_since_trend_extreme": 5,
             "trend_extreme_ts": 0},
        htf_levels=[109.0, 122.0, 134.0], buffer_atr=0.5,
    )
    assert g["stop_loss"] == pytest.approx(103.0)          # 104 − 0.5×2
    assert g["sl_distance_atr"] == pytest.approx(3.5)      # 7 / 2
    # 109 is on the wrong side of entry for a LONG: listed nowhere.
    assert g["targets"] == [
        {"level": 122.0, "rr": pytest.approx(12 / 7)},
        {"level": 134.0, "rr": pytest.approx(24 / 7)},
    ]


def test_geometry_short_mirrors_long():
    g = setup_geometry(
        direction="SHORT", entry=100.0, atr=2.0,
        leg={"trend_extreme": 90.0, "pullback_extreme": 104.0, "bars_since_trend_extreme": 3,
             "trend_extreme_ts": 0},
        htf_levels=[95.0], buffer_atr=0.5,
    )
    assert g["stop_loss"] == pytest.approx(105.0)
    assert g["targets"] == [{"level": 95.0, "rr": pytest.approx(5 / 5)}]


def test_geometry_without_a_leg_has_no_sl_or_rr():
    g = setup_geometry(direction="LONG", entry=110.0, atr=2.0, leg=None,
                       htf_levels=[122.0], buffer_atr=0.5)
    assert g["stop_loss"] is None and g["sl_distance_atr"] is None
    assert g["targets"] == [{"level": 122.0, "rr": None}]


def test_geometry_with_sl_on_the_wrong_side_reports_no_rr():
    # Leg extreme above entry for a LONG (entry below the pullback low):
    # there is no valid stop below entry from this leg.
    g = setup_geometry(
        direction="LONG", entry=100.0, atr=2.0,
        leg={"trend_extreme": 120.0, "pullback_extreme": 105.0, "bars_since_trend_extreme": 2,
             "trend_extreme_ts": 0},
        htf_levels=[122.0], buffer_atr=0.5,
    )
    assert g["stop_loss"] is None
    assert g["targets"] == [{"level": 122.0, "rr": None}]


def test_snapshot_carries_geometry_for_the_htf_trend_direction():
    from datetime import datetime, timezone

    from shared.config import load_config
    from tests.test_market import FakeExchange, _rows
    from toolkit.market import build_snapshot

    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    # Steady uptrend: HTF EMA order is bullish -> LONG geometry; the last
    # bar is the window high, so there is no pullback leg (stop_loss None).
    rows = _rows(120, int(now.timestamp() * 1000) - 120 * hour_ms, hour_ms)
    cfg = load_config("config/config.yaml")
    snap = build_snapshot(FakeExchange(rows), "BTC/USDT:USDT", cfg, now=now)
    geo = snap["setup_geometry"]
    assert geo["direction"] == "LONG"
    assert geo["entry_reference"] == snap["timeframes"]["ltf"]["last_close"]
    assert geo["pullback_leg"] is None and geo["stop_loss"] is None
    # cautious-entry hint: a buy-stop beyond the last closed bar's high
    assert geo["stop_entry"]["level"] == geo["entry_reference"] + 1  # _rows: high = close + 1
    assert geo["stop_entry"]["valid_bars"] == cfg.setup_geometry.stop_entry_valid_bars
    assert geo["params"] == {
        "leg_lookback_bars": cfg.setup_geometry.leg_lookback_bars,
        "sl_buffer_atr": cfg.setup_geometry.sl_buffer_atr,
        "sl_buffer_used_atr": geo["params"]["sl_buffer_used_atr"],
        "min_pullback_bars": cfg.setup_geometry.min_pullback_bars,
        "min_ob_score": cfg.setup_geometry.min_ob_score,
        "min_pullback_fib": cfg.setup_geometry.min_pullback_fib,
        "max_entry_to_zone_atr": cfg.setup_geometry.max_entry_to_zone_atr,
        "reaction_volume": cfg.setup_geometry.reaction_volume,
    }
    review = snap["review"]
    assert set(review) == {"trend_strength", "ob_score", "ob_fib", "poc", "confirmation", "pullback_break", "wait_zone", "filters",
                           "d1_zone", "checks", "high_q"}
    assert review["ob_fib"] is None and "ob_fib" not in review["checks"]  # no block touched; never a bar
    assert review["poc"] is None and "poc" not in review["checks"]  # no pullback; never a bar
    assert review["ob_score"] is None and "ob_score" not in review["checks"]  # a fact, not a bar
    assert set(review["checks"]) == {"trend_strength", "pullback_age", "setup_zone", "pullback_depth",
                                     "confirmation", "near_zone", "volatility", "not_crowded", "clear_of_d1_zone"}
    assert not review["checks"]["pullback_age"] and not review["checks"]["setup_zone"]  # no pullback yet
    assert review["high_q"]["confluence"] is False and not review["high_q"]["passed"]
    assert "pullback_reaction" not in geo and geo["order_block_touch"] is None and geo["setup_zone"] is None


def test_a_failed_m15_fetch_only_loses_the_poc_label():
    from datetime import datetime, timezone

    from shared.config import load_config
    from tests.test_market import FakeExchange, _rows
    from toolkit.market import build_snapshot

    class NoM15(FakeExchange):
        def fetch_ohlcv(self, symbol, timeframe, *args, **kwargs):
            if timeframe == "15m":
                raise RuntimeError("down")
            return super().fetch_ohlcv(symbol, timeframe, *args, **kwargs)

    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    rows = _rows(120, int(now.timestamp() * 1000) - 120 * 3_600_000, 3_600_000)
    snap = build_snapshot(NoM15(rows), "BTC/USDT:USDT", load_config("config/config.yaml"), now=now)
    assert snap["review"]["poc"] is None and "PoC:" not in snap["scorecard"]
    assert "không đo được PoC" in snap["scorecard"] and snap["review"]["high_q"]["poc"] is False
    assert snap["setup_geometry"]["direction"] == "LONG"


def test_snapshot_geometry_is_null_without_an_htf_ema_order():
    from datetime import datetime, timezone

    from shared.config import load_config
    from tests.test_market import FakeExchange
    from toolkit.market import build_snapshot

    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    start = int(now.timestamp() * 1000) - 120 * hour_ms
    flat = [[start + i * hour_ms, 100.0, 101.0, 99.0, 100.0, 1.0] for i in range(120)]
    snap = build_snapshot(FakeExchange(flat), "BTC/USDT:USDT", load_config("config/config.yaml"), now=now)
    assert snap["setup_geometry"] is None


def test_htf_levels_use_the_configured_swing_lookback():
    from shared.config import load_config
    from toolkit.market import _summarize_timeframe

    cfg = load_config("config/config.yaml")
    # Two highs above the close: 130 is a swing over ±2 bars but not over ±8.
    highs = [100] * 10 + [110, 130, 110] + [100] * 3 + [150] + [100] * 10
    lows = [h - 5 for h in highs]
    df = _df(highs, lows, closes=[95.0] * len(highs))
    cfg.setup_geometry.htf_level_swing_lookback = 2
    assert 130 in _summarize_timeframe(df, cfg, level_lookback=2)["resistance_levels"]
    assert 130 not in _summarize_timeframe(df, cfg, level_lookback=8)["resistance_levels"]


# --- pullback_touch_after_extreme: did price come back to the EMA zone AFTER
# the trend extreme (push → pull back to zone → resume), judged per bar with
# the EMA values of that bar, not today's.

def _flat(value, n):
    return pd.Series([float(value)] * n)


def test_short_touch_after_the_low_is_a_real_pullback():
    # Low 88 at index 3, then bars 5-6 reach the zone (100-104).
    highs = [110, 106, 102, 95, 98, 101, 103, 98]
    lows = [105, 100, 96, 88, 92, 96, 98, 95]
    n = len(highs)
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), _flat(100, n), _flat(104, n), _flat(4, n), "SHORT", window=30)
    assert t == {"pullback_touch_after_extreme": True, "bars_since_zone_touch": 1, "zone_gap_atr": 0.0}


def test_short_touches_only_before_the_low_do_not_count():
    # The ARB shape: bars 0-2 cut DOWN through the zone, low at 3, then a
    # bounce that has not reached the zone yet (high 97 < 100 - 0.25*4 = 99).
    highs = [106, 104, 101, 95, 94, 97]
    lows = [101, 99, 95, 88, 89, 91]
    n = len(highs)
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), _flat(100, n), _flat(104, n), _flat(4, n), "SHORT", window=30)
    # Closest bar after the low: high 97 vs zone edge 99 → 2 / ATR 4.
    assert t == {"pullback_touch_after_extreme": False, "bars_since_zone_touch": None, "zone_gap_atr": 0.5}


def test_near_band_around_ema_fast_counts_as_a_touch():
    # High 99.2 is below the zone but within 0.25 ATR (=1) of ema_fast 100.
    highs = [104, 95, 99.2]
    lows = [98, 88, 93]
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), _flat(100, 3), _flat(104, 3), _flat(4, 3), "SHORT", window=30)
    assert t["pullback_touch_after_extreme"] is True


def test_long_mirrors_short_and_uses_each_bars_own_ema():
    # High 120 at index 2. The zone moves: at bar 4 it is 108-110, bar 4's
    # low 109 touches it; with bar 4's zone at today's 100-102 it would not.
    highs = [105, 112, 120, 116, 114, 117]
    lows = [100, 106, 114, 111, 109, 112]
    fast = pd.Series([95.0, 98, 104, 107, 110, 102])
    slow = pd.Series([93.0, 95, 100, 104, 108, 100])
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), fast, slow, _flat(4, 6), "LONG", window=30)
    assert t == {"pullback_touch_after_extreme": True, "bars_since_zone_touch": 1, "zone_gap_atr": 0.0}


def test_extreme_on_the_last_bar_means_no_pullback_yet():
    highs = [100, 101, 102, 103]
    lows = [99, 100, 101, 102]
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), _flat(101, 4), _flat(100, 4), _flat(1, 4), "LONG", window=30)
    assert t == {"pullback_touch_after_extreme": False, "bars_since_zone_touch": None, "zone_gap_atr": None}


def test_gap_uses_each_bars_own_atr():
    # LONG, high 120 at index 1; bar 2 low 112 vs zone top 110+0.25*2=110.5
    # → 1.5 / ATR 2 = 0.75; bar 3 low 115 is farther (4.5 / 4 = 1.125).
    highs = [110, 120, 118, 119]
    lows = [105, 114, 112, 115]
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), _flat(110, 4), _flat(108, 4), pd.Series([2.0, 2, 2, 4]), "LONG", window=30)
    assert t["pullback_touch_after_extreme"] is False and t["zone_gap_atr"] == pytest.approx(0.75)


def test_snapshot_geometry_carries_the_touch_fact():
    from datetime import datetime, timezone

    from shared.config import load_config
    from tests.test_market import FakeExchange, _rows
    from toolkit.market import build_snapshot

    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms = 3_600_000
    rows = _rows(120, int(now.timestamp() * 1000) - 120 * hour_ms, hour_ms)
    snap = build_snapshot(FakeExchange(rows), "BTC/USDT:USDT", load_config("config/config.yaml"), now=now)
    geo = snap["setup_geometry"]
    # Steady uptrend, last bar is the high: nothing has pulled back, so no zone.
    # The EMA20 "pullback zone" facts are retired (2026-12-20).
    assert geo["setup_zone"] is None and "zone_gap_atr" not in geo


def test_bars_without_an_atr_scale_are_left_out_of_the_gap():
    # Dead-flat ATR (0) or warm-up NaN must not leak inf/NaN into the JSON.
    highs = [104, 95, 97]
    lows = [98, 88, 93]
    from toolkit.market import pullback_zone_touch
    t = pullback_zone_touch(_df(highs, lows), _flat(100, 3), _flat(104, 3), _flat(0, 3), "SHORT", window=30)
    assert t["zone_gap_atr"] is None and t["pullback_touch_after_extreme"] is False
    nan_atr = pd.Series([float("nan")] * 3)
    t = pullback_zone_touch(_df(highs, lows), _flat(100, 3), _flat(104, 3), nan_atr, "SHORT", window=30)
    assert t["zone_gap_atr"] is None


@pytest.mark.parametrize("rrs, expected", [
    ([1.0, 2.0], [1.0, 2.0]),
    ([0.6, 1.2, 2.5], [1.2, 2.5]),      # too close for TP1: skipped
    ([1.2, 1.7, 2.5], [1.2, 2.5]),      # too close for TP2: skipped
    ([1.2, 1.7], [1.2]),                # no TP2: a single target
    ([2.4, 4.0], [2.4, 4.0]),
    ([1.5, 12.0], [1.5]),               # TP2 beyond max_rr: left out
    ([0.4, 0.9], None),
    ([12.0], None),
    ([], None),
    ([None, None], None),               # no valid SL
])
def test_take_profit_plan(rrs, expected):
    from toolkit.market import take_profit_plan
    targets = [{"level": 100.0 + i, "rr": rr} for i, rr in enumerate(rrs)]
    plan = take_profit_plan(targets, min_rr=1.0, min_rr_tp2=2.0, max_rr=10.0)
    if expected is None:
        assert plan is None
    else:
        assert plan == {"take_profits": [100.0 + rrs.index(r) for r in expected], "rr": expected[-1],
                        "tp1_is_trend_extreme": False}


@pytest.mark.parametrize("rrs, extreme_rr, expected", [
    ([6.38], 1.93, [1.93, 6.38]),        # SOL #15: recent low 54.39 before 51.74
    ([3.0, 5.0], 1.5, [1.5, 3.0]),       # the old TP1 becomes TP2
    ([1.4, 4.0], 1.2, [1.2, 4.0]),       # old TP1 too close to be a TP2
    ([1.5], 1.2, [1.5]),                 # no TP2 worth 2R left: unchanged
    ([6.38], 0.9, [6.38]),               # extreme below min_rr
    ([1.5, 4.0], 2.5, [1.5, 4.0]),       # extreme beyond TP1: unchanged
    ([0.5], 1.5, None),                  # never admits a setup that had no plan
    ([12.0], 1.5, None),
])
def test_trend_extreme_becomes_tp1_only_in_front_of_a_valid_plan(rrs, extreme_rr, expected):
    from toolkit.market import take_profit_plan

    targets = [{"level": 100.0 + rr, "rr": rr} for rr in rrs]
    plan = take_profit_plan(targets, min_rr=1.0, min_rr_tp2=2.0, max_rr=10.0,
                            trend_extreme={"level": 100.0 + extreme_rr, "rr": extreme_rr})
    if expected is None:
        assert plan is None
        return
    assert plan["take_profits"] == [100.0 + rr for rr in expected] and plan["rr"] == expected[-1]
    assert plan["tp1_is_trend_extreme"] is (expected[0] == extreme_rr)


def test_setup_geometry_prices_the_trend_extreme():
    from toolkit.market import setup_geometry

    leg = {"trend_extreme": 54.39, "pullback_extreme": 55.81}
    geometry = setup_geometry("SHORT", 55.54, 0.65, leg, [51.74], 0.5)
    assert geometry["trend_extreme_target"] == {"level": 54.39, "rr": pytest.approx(1.933, abs=1e-3)}
    assert setup_geometry("SHORT", 55.54, 0.65, None, [51.74], 0.5)["trend_extreme_target"] is None


# --- pullback_reaction: has the LTF started to turn back with the trend?
# Candles are (open, high, low, close), SHORT wording; each case also runs
# mirrored as a LONG.

def _ohlc(rows, long: bool):
    if long:
        rows = [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in rows]
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"])


_UP = (100, 104, 100, 103)            # midpoint 102


@pytest.mark.parametrize("long", [False, True])
@pytest.mark.parametrize("rows, bars_since, expected", [
    ([_UP, _UP, (103, 103.5, 101, 101.9)], 5, "swallow50"),       # red, closes below the midpoint
    ([_UP, _UP, (103, 103.5, 101, 102.1)], 5, None),              # red, not past the midpoint
    ([_UP, _UP, (101, 103.5, 100.5, 101.5)], 5, None),            # below the midpoint but still green
    ([_UP, (104, 104, 100, 101), (103, 103, 100, 101)], 5, "swallow50"),  # second candle down, still past _UP
    ([_UP, (103, 105.5, 102.8, 103.1), (103.1, 103.2, 102.1, 102.3)], 5, None),         # swallows only the doji, not _UP behind it
    ([_UP, (103, 105.5, 102.8, 103.1), (103.1, 103.2, 101.5, 101.9)], 5, "swallow50"),  # SOL 2026-12-15 14:00 UTC: past _UP
    ([(110, 110, 104, 105), (105, 105, 100, 101), (101, 101, 96, 97)], 5, None),         # no pullback candle to swallow
    ([_UP, (103, 103, 98, 99), (101, 101.5, 98.5, 99)], 1, None),                         # _UP is older than the trend extreme
    ([(100, 101, 99, 100.5), (100.5, 102, 100, 101), (101, 102, 100, 101.2)], 5, "small_bodies"),
    ([(100, 101, 99, 100.5), (100, 103.5, 100, 101.5), (101, 102, 100, 101.2)], 5, "small_bodies"),  # long upper wick counts
    ([(100, 101, 99, 100.5), (100, 102, 97, 102), (101, 102, 100, 101.2)], 5, None),      # wick on the other side does not
    ([(100, 101, 99, 100.5), (100.5, 102, 100, 101), (101, 102, 100, 101.2)], 2, None),   # one of the three is the extreme itself
    ([(100, 100, 100, 100)] * 3, 5, "small_bodies"),              # zero-range candles must not divide by zero
])
def test_pullback_reaction(rows, bars_since, expected, long):
    from toolkit.market import pullback_reaction

    got = pullback_reaction(_ohlc(rows, long), "LONG" if long else "SHORT", atr=4.0, bars_since_extreme=bars_since,
                            small_body_atr=0.3, long_wick_ratio=0.5)
    assert got == expected


def test_snapshot_reports_the_reaction_of_the_last_closed_candle():
    from shared.config import load_config
    from toolkit.market import _snapshot_geometry

    cfg = load_config("config/config.yaml")
    closes = [200.0 - i for i in range(60)] + [143.0, 145.0, 147.0, 143.5]   # low, three up candles, then a swallow
    opens = [closes[0]] + closes[:-1]
    df = pd.DataFrame({"open": opens, "close": closes, "volume": 1.0})
    df["high"], df["low"] = df[["open", "close"]].max(axis=1) + 0.2, df[["open", "close"]].min(axis=1) - 0.2
    df["timestamp"] = pd.date_range("2026-01-01", periods=len(df), freq="h", tz="UTC")
    htf = {"last_close": 140.0, "ema_fast": 150.0, "ema_slow": 160.0, "support_levels": [120.0], "resistance_levels": []}
    geo = _snapshot_geometry(htf, {"last_close": 143.5, "atr": 1.5}, df, df, cfg, cfg.resolve_method().preset)
    assert geo["direction"] == "SHORT"
    assert geo["pullback_leg"]["bars_since_trend_extreme"] == 4
    assert "pullback_reaction" not in geo  # retired 2026-12-20: review.confirmation
