"""trend-pullback facts added for docs/strategies-review.md (toolkit only: facts, no decision)."""

from __future__ import annotations

import pandas as pd
import pytest

from shared.config import FiltersConfig, SetupGeometryConfig
from toolkit.filters import crowding, session, volatility
from toolkit.market import reaction_quality, review_tp_plan, setup_geometry, stop_buffer, volume_swing_levels
from toolkit.order_blocks import find_breaker_blocks, find_order_blocks, score_order_block

REVIEW = SetupGeometryConfig(sl_regime=[(1.2, 0.6), (2.0, 0.8), (1e9, 1.0)], sl_leg_share=0.35, sl_min_atr=0.7,
                             tp1_r=1.5)


def _df(rows, volume=None):
    ts = pd.date_range("2026-12-01", periods=len(rows), freq="1h", tz="UTC")
    o, h, l, c = zip(*rows)
    return pd.DataFrame({"timestamp": ts, "open": o, "high": h, "low": l, "close": c,
                         "volume": volume or [100.0] * len(rows)})


# --- stop -----------------------------------------------------------------------

def test_stop_buffer_follows_the_atr_regime_and_the_leg():
    leg = {"pullback_extreme": 98.0}
    # ATR 1 on 100 = 1% -> 0.6 ATR; leg share 0.35 x 2 = 0.7 is larger
    assert stop_buffer(100.0, 1.0, leg, REVIEW) == (pytest.approx(0.7), pytest.approx(0.7))
    # ATR 1.5% -> 0.8 ATR = 1.2 > 0.35 x 1 = 0.35
    assert stop_buffer(100.0, 1.5, {"pullback_extreme": 99.0}, REVIEW)[0] == pytest.approx(1.2)
    # ATR 3% -> 1.0 ATR
    assert stop_buffer(100.0, 3.0, {"pullback_extreme": 99.5}, REVIEW)[0] == pytest.approx(3.0)
    # the old rule when no regime is configured
    assert stop_buffer(100.0, 1.0, leg, SetupGeometryConfig()) == (pytest.approx(0.5), 0.0)


def test_stop_is_never_closer_than_the_floor():
    leg = {"trend_extreme": 105.0, "pullback_extreme": 99.9}
    geo = setup_geometry("LONG", 100.0, 1.0, leg, [], 0.5, buffer_price=0.1, min_distance=0.7)
    assert geo["stop_loss"] == pytest.approx(99.3) and geo["sl_distance_atr"] == pytest.approx(0.7)
    short = setup_geometry("SHORT", 100.0, 1.0, {"trend_extreme": 95.0, "pullback_extreme": 100.1}, [], 0.5,
                           buffer_price=0.1, min_distance=0.7)
    assert short["stop_loss"] == pytest.approx(100.7)


# --- targets --------------------------------------------------------------------

def test_tp_plan_uses_a_high_volume_swing_nearer_than_2r_else_a_fixed_1_5r():
    p = review_tp_plan("LONG", 100.0, 98.0, [104.0, 106.0], [103.0], REVIEW, 1.0, 10.0)
    assert p["take_profits"] == [103.0, 106.0] and p["tp1_source"] == "volume_swing"  # 1.5R swing, TP2 3R
    p = review_tp_plan("LONG", 100.0, 98.0, [106.0], [104.5], REVIEW, 1.0, 10.0)        # swing at 2.25R: too far
    assert p["take_profits"] == [103.0, 106.0] and p["tp1_source"] == "fixed_r"
    p = review_tp_plan("SHORT", 100.0, 102.0, [95.0], [], REVIEW, 1.0, 10.0)            # TP2 at 2.5R < 2.8R
    assert p == {"take_profits": [96.0], "rr": 2.0, "rr1": 2.0, "tp1_source": "one_tp", "one_tp": True}
    assert review_tp_plan("LONG", 100.0, None, [106.0], [], REVIEW, 1.0, 10.0) is None


def test_live_tp_plan_needs_tp2_at_3r_else_only_tp1():
    from shared.config import load_config

    p = load_config().setup_geometry
    assert review_tp_plan("LONG", 100.0, 98.0, [106.0], [], p, 1.0, 10.0)["take_profits"] == [103.0, 106.0]
    for direction, stop, level, tp in (("LONG", 98.0, 105.9, 103.0), ("SHORT", 102.0, 94.1, 97.0)):  # 2.95R
        plan = review_tp_plan(direction, 100.0, stop, [level], [], p, 1.0, 10.0)
        assert plan["take_profits"] == [tp] and plan["one_tp"] and plan["rr"] == plan["rr1"] == pytest.approx(1.5)
    # TP1 at 1.05R: banking 1R there leaves nothing worth running.
    assert review_tp_plan("LONG", 100.0, 98.0, [106.0], [102.1], p, 1.0, 10.0)["take_profits"] == [102.1]


def test_volume_swing_levels_keep_swings_on_heavy_volume():
    rows = [(10, 11, 9, 10)] * 25 + [(10, 13, 9, 12), (12, 12.5, 10, 11), (11, 11.5, 9, 10), (10, 11, 9, 10)]
    vol = [100.0] * 25 + [300.0, 100.0, 100.0, 100.0]
    assert volume_swing_levels(_df(rows, vol), "LONG", 2, 1.3) == [13.0]
    assert volume_swing_levels(_df(rows), "LONG", 2, 1.3) == []


# --- reaction ---------------------------------------------------------------------

def test_reaction_quality_counts_ema_engulf_volume_and_pattern():
    # pullback candle 104 -> 102 (body 2), then a green candle closing at 103.4 (70%) above EMA 103,
    # body 102 -> 103.4 covers the previous body? no (needs >= 104). Long lower wick: pinbar.
    rows = [(100, 101, 99, 100)] * 12 + [(104, 104.2, 101.9, 102.0), (102.0, 103.5, 99.0, 103.4)]
    vol = [100.0] * 13 + [150.0]
    q = reaction_quality(_df(rows, vol), "LONG", 1.0, 103.0, 3, SetupGeometryConfig())
    assert q["close_beyond_ema_engulf"] and q["engulfed_share"] == pytest.approx(0.7)
    assert q["volume_ok"] and q["volume_ratio"] == pytest.approx(1.5)
    assert q["pattern"] == "pinbar" and q["count"] == 3
    weak = reaction_quality(_df(rows), "LONG", 1.0, 104.0, 3, SetupGeometryConfig())
    assert not weak["close_beyond_ema_engulf"] and not weak["volume_ok"] and weak["count"] == 1


def test_reaction_quality_engulfing_for_a_short():
    rows = [(100, 101, 99, 100)] * 12 + [(98.0, 99.5, 97.8, 99.4), (99.6, 99.7, 97.5, 97.6)]
    q = reaction_quality(_df(rows), "SHORT", 1.0, 99.0, 3, SetupGeometryConfig())
    assert q["pattern"] == "engulfing" and q["close_beyond_ema_engulf"]


# --- order blocks ---------------------------------------------------------------

def _ob_frame():
    # LONG demand block: red candle at 5, then a break up above the 10 bars before (bar 11).
    rows = [(100, 101, 99, 100)] * 5 + [(100.5, 100.8, 98.5, 98.8)] + [(99, 100, 98.9, 99.8)] * 5 \
        + [(100, 103, 99.9, 102.8)] + [(102.8, 104, 102.5, 103.8), (103.8, 106, 103.5, 105.8)] \
        + [(105.8, 106, 104, 104.2), (104.2, 104.4, 100.5, 101.0)]
    vol = [100.0] * 5 + [180.0] + [100.0] * 10
    return _df(rows, vol)


def test_order_block_score_parts():
    df = _ob_frame()
    blocks = find_order_blocks(df, "LONG", 10)
    assert [b["index"] for b in blocks] == [5]
    cfg = SetupGeometryConfig()
    # trend extreme 106 at bar 13; ATR 1.5; EMA20 at 99.5
    out = score_order_block(df, 5, 2.0, "LONG", df, 13, 1.5, 99.5, 106.0, cfg, formed_index=11)
    assert out["parts"]["body"] == 1.0          # body 1.7 >= 0.6 x 2
    assert out["parts"]["volume"] == 1.0        # 180 / 100
    assert out["from_extreme_atr"] == pytest.approx((106 - 98.5) / 1.5)  # 5.0: outside both bands
    assert out["parts"]["position"] == 0.0
    assert out["parts"]["untested"] == 1.5 and not out["tested_before"]
    assert out["parts"]["ema"] == 1.0           # |98.5 - 99.5| / 1.5
    assert out["score"] == 4.5


def test_order_block_visited_before_the_pullback_is_tested():
    df = _ob_frame()
    df.loc[12, "low"] = 100.7  # a wick back into the zone (98.5-100.8) before the extreme
    out = score_order_block(df, 5, 2.0, "LONG", df, 13, 1.5, 99.5, 106.0, SetupGeometryConfig(), formed_index=11)
    assert out["tested_before"] and out["parts"]["untested"] == 0.0


def test_breaker_block_is_a_broken_opposite_block():
    # supply block (last green before a down-break), then a close above it: support for a LONG
    rows = [(100, 101, 99, 100)] * 5 + [(100, 102, 99.8, 101.8)] + [(101, 101.5, 100.5, 101)] * 5 \
        + [(100.5, 100.6, 97, 97.2)] + [(97.2, 99, 97, 98.8), (98.8, 103, 98.5, 102.8), (102.8, 104, 102.2, 103.5)]
    df = _df(rows)
    breakers = find_breaker_blocks(df, "LONG", 10)
    assert len(breakers) == 1 and breakers[0]["index"] == 5 and breakers[0]["formed_index"] == 13
    assert breakers[0]["kind"] == "breaker"
    assert find_breaker_blocks(df.iloc[:13], "LONG", 10) == []  # not broken yet


# --- shared filters -------------------------------------------------------------

def test_filters_volatility_session_crowding():
    f = FiltersConfig()
    assert volatility(1.0, 100.0, (0.8, 2.8))["ok"] and not volatility(3.0, 100.0, (0.8, 2.8))["ok"]
    ms = int(pd.Timestamp("2026-12-19 08:00", tz="UTC").timestamp() * 1000)  # 15:00 UTC+7
    assert session(ms, (14, 21), (0, 7)) == {"hour_utc7": 15, "label": "prime", "prime_utc7": [14, 21],
                                             "thin_utc7": [0, 7]}
    night = int(pd.Timestamp("2026-12-19 20:00", tz="UTC").timestamp() * 1000)  # 03:00 UTC+7
    assert session(night, (14, 21), (0, 7))["label"] == "thin"
    assert crowding("LONG", 0.0006, 2.5, f)["crowded"] is True
    assert crowding("LONG", 0.0006, 1.0, f)["crowded"] is False
    assert crowding("SHORT", -0.0005, 3.0, f)["crowded"] is True
    assert crowding("SHORT", None, 3.0, f)["crowded"] is None


# --- fib position of the touched block (review.ob_fib) ------------------------------------

def _fib_rows(lows_highs):
    return _df([(lo, hi, lo, hi) for lo, hi in lows_highs])


def test_ob_fib_measures_the_block_on_the_impulse_long():
    from toolkit.market import ob_fib

    # an older, lower low (50) lies outside the 4-bar impulse window: start = 100
    df = _fib_rows([(50, 60), (100, 110), (120, 150), (150, 180), (170, 200), (150, 190), (145, 160)])
    leg = {"trend_extreme": 200.0, "pullback_extreme": 145.0, "bars_since_trend_extreme": 2}
    f = ob_fib(df, "LONG", leg, {"low": 140.0, "high": 150.0}, impulse_bars=3, zone=(0.5, 0.618))
    assert f["impulse_start"] == 100.0 and f["trend_extreme"] == 200.0
    assert (f["ob_fib_near"], f["ob_fib_far"]) == (0.5, 0.6)
    assert f["pullback_depth"] == 0.55 and f["in_zone"] is True
    shallow = ob_fib(df, "LONG", leg, {"low": 175.0, "high": 185.0}, impulse_bars=3, zone=(0.5, 0.618))
    assert (shallow["ob_fib_near"], shallow["ob_fib_far"], shallow["in_zone"]) == (0.15, 0.25, False)


def test_ob_fib_mirrors_for_short_and_needs_a_block_and_a_leg():
    from toolkit.market import ob_fib

    df = _fib_rows([(190, 200), (150, 180), (100, 130), (110, 150), (140, 160)])
    leg = {"trend_extreme": 100.0, "pullback_extreme": 160.0, "bars_since_trend_extreme": 2}
    f = ob_fib(df, "SHORT", leg, {"low": 145.0, "high": 155.0}, impulse_bars=48, zone=(0.5, 0.618))
    assert f["impulse_start"] == 200.0
    assert (f["ob_fib_near"], f["ob_fib_far"], f["in_zone"]) == (0.45, 0.55, True)
    assert f["pullback_depth"] == 0.6
    # touching the zone's far edge counts; ending short of it does not
    assert ob_fib(df, "SHORT", leg, {"low": 160.0, "high": 170.0}, 48, (0.5, 0.618))["in_zone"] is True
    assert ob_fib(df, "SHORT", leg, {"low": 163.0, "high": 170.0}, 48, (0.5, 0.618))["in_zone"] is False
    assert ob_fib(df, "SHORT", leg, None, 48, (0.5, 0.618)) is None
    assert ob_fib(df, "SHORT", None, {"low": 1.0, "high": 2.0}, 48, (0.5, 0.618)) is None


def test_scorecard_names_the_zone_depth_and_what_the_confirmation_lacks():
    from toolkit import scorecard

    review = {
        "trend_strength": {"htf_ema_gap_atr": 0.73}, "ob_score": None,
        "confirmation": {"pattern": "engulfing", "volume_ratio": 0.89, "volume_ok": False,
                         "close_beyond_ema_slow": True, "ok": False},
        "filters": {"volatility": {"atr_pct_h1": 1.0}, "session": {"label": "normal"}},
        "high_q": {"passed": False},
        "checks": {"trend_strength": True, "setup_zone": True, "pullback_depth": False, "confirmation": False,
                   "near_zone": False},
    }
    geometry = {"direction": "SHORT", "params": {"min_pullback_fib": 0.382, "reaction_volume": 1.4},
                "setup_zone": {"zones": [{"type": "prior_high", "at_reaction": True}], "fib_band": False,
                               "entry_to_zone_atr": 1.6, "pullback_fib": {"pullback_depth": 0.274}}}
    lines = scorecard.trend_pullback(review, geometry).splitlines()
    assert "⚠️ Vùng vào: đáy sóng trước — entry đã cách vùng 1.6 ATR" in lines
    assert "⚠️ Nhịp hồi: nông, mới 27% sóng đẩy (cần ≥ 38.2%)" in lines
    assert "⚠️ Phản ứng: chưa đủ, nến nhấn chìm, volume 0.9× (cần 1.4×), đóng dưới EMA50" in lines
    no_zone = scorecard.trend_pullback(review, {"direction": "LONG", "setup_zone": None})
    assert "⚠️ Không có vùng vào (OB, đỉnh/đáy sóng trước, EMA50)" in no_zone.splitlines()


# --- volume PoC of the impulse (review.poc) ----------------------------------------------

def _m15(rows, start="2026-12-01"):
    """rows: (low, high, volume) per M15 candle."""
    lo, hi, v = zip(*rows)
    return pd.DataFrame({"timestamp": pd.date_range(start, periods=len(rows), freq="15min", tz="UTC"),
                         "open": lo, "high": hi, "low": lo, "close": hi, "volume": v})


def _poc_case(reaction_low=111.0):
    # H1: impulse 100 -> 130 (bars 0-3), pullback (4-6). Most M15 volume traded at 110-112, in bar 1.
    h1 = _df([(100, 108, 100, 107), (107, 115, 107, 114), (114, 123, 114, 122), (122, 130, 121, 129),
              (129, 129, 120, 121), (121, 121, 113, 114), (113, 118, reaction_low, 117)])
    leg = {"trend_extreme": 130.0, "pullback_extreme": reaction_low, "bars_since_trend_extreme": 3}
    m15 = _m15([(100, 108, 10)] * 4 + [(110, 112, 500)] * 4 + [(114, 123, 10)] * 4 + [(121, 130, 10)] * 4
               + [(120, 122, 9000)] * 12)  # the pullback's own volume must not count
    return h1, m15, leg


def test_impulse_poc_is_the_most_traded_price_of_the_impulse_only():
    from toolkit.setup_zones import impulse_poc

    h1, m15, leg = _poc_case()
    p = impulse_poc(h1, m15, "LONG", leg, atr=10.0, entry=117.0, params=REVIEW)
    assert 110 <= p["level"] <= 112 and p["impulse_ts"] == int(h1["timestamp"].iloc[0].timestamp())
    assert p["at_poc"] is True and p["entry_to_poc_atr"] == pytest.approx((117 - p["level"]) / 10, abs=1e-3)


def test_impulse_poc_needs_the_reaction_at_the_level_and_the_entry_just_past_it():
    from toolkit.setup_zones import impulse_poc

    h1, m15, leg = _poc_case(reaction_low=116.0)
    h1.loc[5, "low"] = 116.0
    assert impulse_poc(h1, m15, "LONG", leg, 10.0, 117.0, REVIEW)["at_poc"] is False  # wicks stop > 0.25 ATR above it
    h1, m15, leg = _poc_case()
    assert impulse_poc(h1, m15, "LONG", leg, 10.0, 109.0, REVIEW)["at_poc"] is False  # price is below the PoC
    assert impulse_poc(h1, m15, "LONG", leg, 10.0, 125.0, REVIEW)["at_poc"] is False  # more than 1 ATR past it


def test_the_impulse_candle_itself_is_not_a_reaction_at_the_poc():
    from toolkit.setup_zones import impulse_poc

    # The extreme candle (low 108, through the PoC) is one bar ago; the pullback's only candle stays far above.
    h1 = _df([(100, 108, 100, 107), (107, 115, 107, 114), (109, 130, 108, 129), (129, 129, 126, 127)])
    m15 = _m15([(100, 108, 10)] * 4 + [(119, 121, 500)] * 4 + [(108, 130, 10)] * 4)
    leg = {"trend_extreme": 130.0, "pullback_extreme": 126.0, "bars_since_trend_extreme": 1}
    p = impulse_poc(h1, m15, "LONG", leg, 10.0, 127.0, REVIEW)
    assert 119 <= p["level"] <= 121 and p["at_poc"] is False


def test_impulse_poc_mirrors_for_short():
    from toolkit.setup_zones import impulse_poc

    h1, m15, leg = _poc_case()

    def flip(df):
        return df.assign(open=300 - df.open, close=300 - df.close, high=300 - df.low, low=300 - df.high)

    short = {**leg, "trend_extreme": 170.0, "pullback_extreme": 189.0}
    p = impulse_poc(flip(h1), flip(m15), "SHORT", short, 10.0, 183.0, REVIEW)
    assert 188 <= p["level"] <= 190 and p["at_poc"] is True


def test_impulse_poc_is_none_without_a_leg_or_candles_for_the_whole_impulse():
    from toolkit.setup_zones import impulse_poc

    h1, m15, leg = _poc_case()
    assert impulse_poc(h1, m15, "LONG", None, 10.0, 117.0, REVIEW) is None
    assert impulse_poc(h1, None, "LONG", leg, 10.0, 117.0, REVIEW) is None
    assert impulse_poc(h1, m15.iloc[2:], "LONG", leg, 10.0, 117.0, REVIEW) is None   # its start is missing
    assert impulse_poc(h1, m15.iloc[:14], "LONG", leg, 10.0, 117.0, REVIEW) is None  # its end is missing
    assert impulse_poc(h1, m15, "LONG", leg, float("nan"), 117.0, REVIEW) is None


def test_poc_line_in_the_scorecard():
    from toolkit.scorecard import poc_line

    assert poc_line({"level": 28.36, "at_poc": True}) == "✅ PoC: trùng 28.36"
    assert poc_line({"level": 28.36, "at_poc": False}) == "➖ PoC: không trùng"
    assert poc_line(None) is None
