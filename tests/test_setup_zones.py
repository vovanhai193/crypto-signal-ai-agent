"""trend-pullback setup zones (OB / prior swing / EMA50) and the confirmation
candle (pattern + volume + close beyond EMA50): toolkit/setup_zones.py."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from shared.config import SetupGeometryConfig, load_config
from toolkit.setup_zones import (block_at_reaction, confirmation_candle, ema_touch, prior_high_retest, pullback_break, pullback_fib,
                                 setup_zone_facts, wait_zone)

P = SetupGeometryConfig(order_block_leave_atr=1.0)


def _df(rows, vol=None):
    """rows: (open, high, low, close); volume 100 unless given."""
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"]).astype(float)
    df["volume"] = vol if vol is not None else 100.0
    df["timestamp"] = pd.date_range("2026-01-01", periods=len(df), freq="h", tz="UTC")
    return df


def _mirror(rows):
    """LONG rows -> the SHORT image around 200."""
    return [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in rows]


# --- confirmation candle --------------------------------------------------------

_QUIET = [(100, 100.5, 99.5, 100)] * 13
_RED = (101, 101.2, 99.4, 99.5)            # body 1.5 against a LONG
_ENGULF = (99.4, 101.6, 99.2, 101.4)       # green, body covers 99.5..101


@pytest.mark.parametrize("long", [True, False])
def test_engulfing_with_volume_above_ema50_confirms(long):
    rows = _QUIET + [_RED, _ENGULF]
    vol = [100.0] * 14 + [180.0]
    df = _df(rows if long else _mirror(rows), vol)
    ema = 99.0 if long else 101.0
    out = confirmation_candle(df, "LONG" if long else "SHORT", 1.0, ema, P)
    assert out["pattern"] == "engulfing" and out["volume_ratio"] == 1.8
    assert out["volume_ok"] and out["close_beyond_ema_slow"] and out["ok"]


def test_each_of_the_three_is_required():
    rows = _QUIET + [_RED, _ENGULF]
    low_volume = confirmation_candle(_df(rows, [100.0] * 14 + [85.0]), "LONG", 1.0, 99.0, P)
    assert low_volume["pattern"] == "engulfing" and not low_volume["volume_ok"] and not low_volume["ok"]
    below_ema = confirmation_candle(_df(rows, [100.0] * 14 + [180.0]), "LONG", 1.0, 102.0, P)
    assert not below_ema["close_beyond_ema_slow"] and not below_ema["ok"]
    no_pattern = confirmation_candle(_df(_QUIET + [_RED, (99.5, 100.4, 99.4, 100.2)], [100.0] * 14 + [180.0]),
                                     "LONG", 1.0, 99.0, P)
    assert no_pattern["pattern"] is None and not no_pattern["ok"]


def test_engulfing_a_doji_is_not_a_pattern():
    rows = _QUIET + [(100.05, 100.3, 99.8, 100.0), (99.9, 101.0, 99.8, 100.9)]
    assert confirmation_candle(_df(rows, [100.0] * 14 + [180.0]), "LONG", 1.0, 99.0, P)["pattern"] is None


@pytest.mark.parametrize("long", [True, False])
def test_engulfing_two_red_candles_when_the_last_is_small(long):
    # ENA 2026-12-20 12:00 UTC (ATR 1 = 0.00228): a 0.25-ATR red, a 0.13-ATR red,
    # then a green closing above the first red's open: together 0.38 ATR > 0.3.
    rows = _QUIET + [(100.0, 100.1, 99.7, 99.75), (99.75, 99.8, 99.5, 99.62), (99.62, 100.4, 99.6, 100.1)]
    df = _df(rows if long else _mirror(rows), [100.0] * 15 + [180.0])
    out = confirmation_candle(df, "LONG" if long else "SHORT", 1.0, 99.0 if long else 101.0, P)
    assert out["pattern"] == "engulfing" and out["engulfed_bars"] == 2 and out["ok"]


def test_engulfing_two_bars_needs_both_red_covered_and_a_real_body():
    two_red = [(100.0, 100.1, 99.7, 99.75), (99.75, 99.8, 99.5, 99.62)]
    short_close = _QUIET + two_red + [(99.62, 100.0, 99.6, 99.9)]           # below the first red's open
    assert confirmation_candle(_df(short_close), "LONG", 1.0, 99.0, P)["pattern"] is None
    tiny = _QUIET + [(99.8, 99.9, 99.7, 99.75), (99.75, 99.8, 99.6, 99.65), (99.65, 100.2, 99.6, 100.1)]
    assert confirmation_candle(_df(tiny), "LONG", 1.0, 99.0, P)["pattern"] is None     # 0.15 ATR together
    green_between = _QUIET + [(100.0, 100.1, 99.5, 99.55), (99.55, 99.7, 99.5, 99.6),
                              (99.6, 99.7, 99.4, 99.5), (99.5, 100.4, 99.4, 100.1)]
    assert confirmation_candle(_df(green_between), "LONG", 1.0, 99.0, P)["pattern"] is None
    one_bar = SetupGeometryConfig(order_block_leave_atr=1.0, engulf_max_bars=1)
    rows = _QUIET + two_red + [(99.62, 100.4, 99.6, 100.1)]
    assert confirmation_candle(_df(rows), "LONG", 1.0, 99.0, one_bar)["pattern"] is None


@pytest.mark.parametrize("long", [True, False])
def test_morning_and_evening_star(long):
    # TAO 2026-12-20 10:00-12:00 UTC (ATR 1 ≈ 2.05): a big red, a doji, a green
    # closing past the red body's midpoint but under its open (no engulfing).
    star = [(101.0, 101.1, 99.0, 99.2), (99.2, 99.5, 99.0, 99.25), (99.25, 100.4, 99.2, 100.3)]
    df = _df(_QUIET + star if long else _mirror(_QUIET + star), [100.0] * 15 + [180.0])
    out = confirmation_candle(df, "LONG" if long else "SHORT", 1.0, 99.0 if long else 101.0, P)
    assert out["pattern"] == ("morning_star" if long else "evening_star") and out["ok"]


def test_star_needs_a_real_first_body_a_small_middle_and_a_close_past_the_midpoint():
    def pattern(rows):
        return confirmation_candle(_df(_QUIET + rows), "LONG", 1.0, 99.0, P)["pattern"]
    assert pattern([(101.0, 101.1, 99.0, 99.2), (99.2, 99.5, 99.0, 99.25), (99.25, 100.2, 99.2, 100.0)]) is None
    assert pattern([(99.4, 99.5, 99.0, 99.2), (99.2, 99.5, 99.0, 99.25), (99.25, 100.4, 99.2, 100.3)]) is None
    assert pattern([(101.0, 101.1, 99.0, 99.2), (99.2, 99.9, 99.1, 99.8), (99.8, 100.4, 99.7, 100.3)]) is None   # middle body 0.6
    assert pattern([(99.2, 101.1, 99.0, 101.0), (101.0, 101.2, 100.8, 101.05), (101.05, 102, 101, 101.9)]) is None


def test_star_needs_a_bottom_middle_and_a_real_third_body():
    """Code review 2026-12-20: a green middle already past the midpoint, then a
    doji, is not a morning star."""
    def pattern(rows):
        return confirmation_candle(_df(_QUIET + rows), "LONG", 1.0, 99.0, P)["pattern"]
    red = (101.0, 101.05, 100.6, 100.69)
    assert pattern([red, (100.69, 101.0, 100.6, 100.98), (100.98, 101.05, 100.9, 100.99)]) is None
    # middle at the bottom, then a doji that gapped past the midpoint
    assert pattern([(101.0, 101.1, 99.0, 99.2), (99.2, 99.5, 99.0, 99.25), (100.15, 100.25, 100.1, 100.2)]) is None
    # middle sits above the midpoint of the first body
    assert pattern([(101.0, 101.1, 99.0, 99.2), (100.1, 100.4, 100.0, 100.3), (100.3, 101.0, 100.2, 100.9)]) is None


@pytest.mark.parametrize("long", [True, False])
def test_pinbar_long_lower_wick_closing_in_the_top_third(long):
    pin = (100.0, 100.4, 98.0, 100.3)     # wick 2.0, body 0.3, range 2.4, close in top third
    rows = _QUIET + [_RED, pin]
    df = _df(rows if long else _mirror(rows), [100.0] * 14 + [150.0])
    out = confirmation_candle(df, "LONG" if long else "SHORT", 1.0, 99.0 if long else 101.0, P)
    assert out["pattern"] == "pinbar" and out["ok"]


def test_pinbar_closing_low_is_not_a_pinbar():
    rows = _QUIET + [_RED, (99.0, 100.4, 98.0, 99.1)]   # long wick but closes in the lower half
    assert confirmation_candle(_df(rows), "LONG", 1.0, 97.0, P)["pattern"] is None


# --- EMA50 zone -------------------------------------------------------------------

def _pullback(last_lows):
    """LONG: climb to 110 (bar 5), then a pullback whose last bars have these lows."""
    rows = [(100 + 2 * i, 102 + 2 * i, 99.5 + 2 * i, 102 + 2 * i) for i in range(5)] + [(108, 110, 107.5, 109.5)]
    for low in last_lows:
        rows.append((low + 1.0, low + 1.5, low, low + 1.2))
    return _df(rows)


def test_ema_touch_at_the_reaction_candles():
    df = _pullback([107.0, 106.0, 105.05])
    ema = pd.Series([105.0] * len(df))
    t = ema_touch(df, ema, 1.0, "LONG", bars_since_extreme=3, params=P)
    assert t == {"level": 105.0, "bars_ago": 0}
    # touched 2 bars ago, then left: too early for the reaction window (2 bars)
    df = _pullback([105.0, 106.5, 106.8])
    assert ema_touch(df, ema, 1.0, "LONG", 3, P) is None
    # a wick 0.5 ATR short of the EMA is no touch
    assert ema_touch(_pullback([107.0, 106.0, 105.5]), ema, 1.0, "LONG", 3, P) is None


def test_ema_touch_needs_the_extreme_to_have_left_it():
    df = _pullback([109.4, 109.3])
    ema = pd.Series([109.3] * len(df))           # trend extreme 110 is only 0.7 ATR above
    assert ema_touch(df, ema, 1.0, "LONG", 2, P) is None


# --- prior swing high --------------------------------------------------------------

def _impulse(break_close=106.5, pullback_low=105.1, pullback_close=105.8):
    """LONG: low 100, swing high 105 at bar 4 (±3 lower highs), dip, a close
    through it, extreme 110 at bar 12, then a pullback to `pullback_low`."""
    rows = [
        (101, 101.5, 100.0, 101.2), (101.2, 102.5, 101.0, 102.3), (102.3, 103.5, 102.0, 103.3),
        (103.3, 104.2, 103.0, 104.0), (104.0, 105.0, 103.8, 104.5), (104.5, 104.6, 103.0, 103.2),
        (103.2, 103.6, 102.6, 103.4), (103.4, 104.0, 103.0, 103.8), (103.8, break_close + 0.2, 103.6, break_close),
        (break_close, 108.0, break_close - 0.2, 107.8), (107.8, 109.0, 107.5, 108.8), (108.8, 109.6, 108.5, 109.4),
        (109.4, 110.0, 109.2, 109.6), (109.6, 109.7, 107.5, 107.7), (107.7, 107.9, 106.2, 106.4),
        (106.4, 106.6, pullback_low, pullback_close),
    ]
    return _df(rows)


@pytest.mark.parametrize("long", [True, False])
def test_prior_high_broken_cleanly_and_retested(long):
    df = _impulse()
    if not long:
        df = _df(_mirror(list(df[["open", "high", "low", "close"]].itertuples(index=False, name=None))))
    atr = np.full(len(df), 1.0)
    got = prior_high_retest(df, atr, "LONG" if long else "SHORT", bars_since_extreme=3, params=P)
    assert got is not None and got["level"] == (105.0 if long else 95.0) and got["bars_ago"] == 0


def test_prior_high_only_wicked_through_is_no_level():
    # the impulse pokes 5 above 105 with wicks, but no close gets 0.3 ATR beyond it
    rows = list(_impulse()[["open", "high", "low", "close"]].itertuples(index=False, name=None))
    rows[8:13] = [(103.8, 105.3, 103.6, 105.1), (105.1, 108.0, 104.9, 105.2), (105.2, 109.0, 104.9, 105.2),
                  (105.2, 109.6, 104.9, 105.1), (105.1, 110.0, 104.9, 105.2)]
    rows[13:] = [(105.2, 105.4, 105.0, 105.2)] * 3
    assert prior_high_retest(_df(rows), np.full(16, 1.0), "LONG", 3, P) is None


def test_prior_high_closed_through_on_the_pullback_failed():
    atr = np.full(16, 1.0)
    assert prior_high_retest(_impulse(pullback_low=104.0, pullback_close=104.3), atr, "LONG", 3, P) is None


def test_prior_high_not_reached_is_no_zone():
    atr = np.full(16, 1.0)
    assert prior_high_retest(_impulse(pullback_low=105.6, pullback_close=106.0), atr, "LONG", 3, P) is None


# --- OB at the reaction, zone facts, fib ---------------------------------------------

def test_block_reacted_at_only_in_the_last_candles():
    df = _pullback([108.0, 106.0, 107.0])
    block = {"low": 105.5, "high": 106.2, "timeframe": "1h", "kind": "order_block"}
    assert block_at_reaction(block, df, "LONG", 3, zone_reaction_bars=2) == 1
    assert block_at_reaction(block, _pullback([106.0, 107.0, 107.5]), "LONG", 3, zone_reaction_bars=2) is None


def test_zone_facts_join_types_count_confluence_and_measure_entry_distance():
    df = _impulse()
    leg = {"trend_extreme": 110.0, "pullback_extreme": 105.1, "bars_since_trend_extreme": 3}
    block = {"low": 104.6, "high": 105.4, "timeframe": "4h", "kind": "order_block"}
    ema = pd.Series([105.2] * len(df))
    out = setup_zone_facts(df, "LONG", leg, block, ema, np.full(len(df), 1.0), P)
    assert out["zone_type"] == "order_block+prior_high+ema50"
    # impulse 100 -> 110: 105 is fib 0.5, so the reacted zones sit in the band (+1)
    assert out["fib_band"] and out["confluence"] == 4
    assert out["entry_to_zone_atr"] == pytest.approx(0.4)        # entry 105.8 - OB top 105.4
    assert out["pullback_fib"]["pullback_depth"] == pytest.approx(0.49)


def test_pullback_fib_depth_and_entry():
    df = _impulse()
    leg = {"trend_extreme": 110.0, "pullback_extreme": 105.1, "bars_since_trend_extreme": 3}
    fib = pullback_fib(df, "LONG", leg, 48, 105.8)
    assert (fib["impulse_start"], fib["trend_extreme"]) == (100.0, 110.0)
    assert fib["entry_fib"] == pytest.approx(0.42) and fib["levels"]["0.382"] == pytest.approx(106.18)
    assert pullback_fib(df, "LONG", None, 48, 105.8) is None


# --- ADA #40 end to end --------------------------------------------------------------

def test_ada_signal_40_fails_zone_depth_and_confirmation():
    """ADA #40 (19/12 16:00 UTC, LONG 0.1342): no valid OB, the pullback only
    27% deep, and the 'confirmation' candle traded 0.85x volume."""
    from toolkit.market import _snapshot_geometry, _summarize_timeframe, review_facts

    fx = Path(__file__).parent / "fixtures"
    frames = {}
    for tf in ("1h", "4h"):
        df = pd.read_csv(fx / f"ada_{tf}_2026-12-19T16.csv")
        df["timestamp"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        frames[tf] = df
    cfg = load_config("config/config.yaml")
    preset = cfg.resolve_method("trend-pullback").preset
    ltf = _summarize_timeframe(frames["1h"], cfg)
    htf = _summarize_timeframe(frames["4h"], cfg, level_reference=ltf["last_close"],
                               level_lookback=cfg.setup_geometry.htf_level_swing_lookback)
    geo = _snapshot_geometry(htf, ltf, frames["4h"], frames["1h"], cfg, preset)
    review = review_facts(htf, ltf, frames["4h"], frames["1h"], geo, cfg, preset, 0.0001, None)
    assert geo["direction"] == "LONG" and geo["order_block_touch"] is None
    assert geo["setup_zone"]["pullback_fib"]["pullback_depth"] == pytest.approx(0.274, abs=1e-3)
    checks = review["checks"]
    assert not checks["pullback_depth"] and not checks["confirmation"]
    assert review["confirmation"]["volume_ratio"] < 1.0 and not review["confirmation"]["volume_ok"]


def test_pullback_depth_ignores_the_trend_extreme_candles_own_wick():
    """A tall impulse candle's low is not part of the pullback: 99.8 -> 110,
    peak candle 104 -> 110 (low 103.8), pullback only to 108.5 = 14.7%."""
    rows = [(100, 100.5, 99.8, 100.2)] * 5 + [(100.2, 104.2, 100, 104), (104, 110, 103.8, 109.8),
                                              (109.8, 109.9, 108.6, 108.8), (108.8, 109.2, 108.5, 109)]
    df = _df(rows)
    leg = {"trend_extreme": 110.0, "pullback_extreme": 103.8, "bars_since_trend_extreme": 2}
    fib = pullback_fib(df, "LONG", leg, 48, 109.0)
    assert fib["pullback_extreme"] == 108.5
    assert fib["pullback_depth"] == pytest.approx(0.147, abs=0.001)
    short = pullback_fib(_df(_mirror(rows)), "SHORT", leg | {"trend_extreme": 90.0}, 48, 91.0)
    assert short["pullback_depth"] == pytest.approx(0.147, abs=0.001)


def test_a_block_reacted_at_now_wins_over_one_touched_earlier_in_the_pullback():
    df = _pullback([108.0, 106.0, 107.0])
    early = {"low": 103.0, "high": 104.0, "timeframe": "4h", "kind": "order_block"}   # not in the last 2 bars
    recent = {"low": 105.5, "high": 106.2, "timeframe": "1h", "kind": "order_block"}
    ema = pd.Series([90.0] * len(df))
    leg = {"trend_extreme": 110.0, "pullback_extreme": 106.0, "bars_since_trend_extreme": 3}
    atr = np.full(len(df), 1.0)
    assert setup_zone_facts(df, "LONG", leg, early, ema, atr, P)["zone_type"] is None
    out = setup_zone_facts(df, "LONG", leg, early, ema, atr, P, reacted_block=recent)
    assert out["zone_type"] == "order_block"


# --- D1 zone check (clear_of_d1_zone) ---------------------------------------------

def _ada_review(d1=None, **kw):
    from toolkit.market import _snapshot_geometry, _summarize_timeframe, review_facts

    fx = Path(__file__).parent / "fixtures"
    frames = {}
    for tf in ("1h", "4h"):
        df = pd.read_csv(fx / f"ada_{tf}_2026-12-19T16.csv")
        df["timestamp"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        frames[tf] = df
    cfg = load_config("config/config.yaml")
    preset = cfg.resolve_method("trend-pullback").preset
    ltf = _summarize_timeframe(frames["1h"], cfg)
    htf = _summarize_timeframe(frames["4h"], cfg, level_reference=ltf["last_close"],
                               level_lookback=cfg.setup_geometry.htf_level_swing_lookback)
    geo = _snapshot_geometry(htf, ltf, frames["4h"], frames["1h"], cfg, preset)
    return review_facts(htf, ltf, frames["4h"], frames["1h"], geo, cfg, preset, 0.0001, None, d1=d1, **kw), ltf


def _blocked_d1(entry):
    """Downtrend D1 (lower highs) whose last lower high sits just above `entry`."""
    from tests.test_htf_zones import DOWN, LH, frame

    d1 = frame(DOWN)
    k = entry / (LH - 0.1)
    for col in ("open", "high", "low", "close"):
        d1[col] = d1[col] * k
    return d1


def test_trend_checks_end_with_d1_zone():
    review, _ = _ada_review()
    keys = list(review["checks"])
    assert keys[-1] == "clear_of_d1_zone"
    assert keys[:-1] == ["trend_strength", "pullback_age", "setup_zone", "pullback_depth", "confirmation",
                         "near_zone", "volatility", "not_crowded"]


def test_trend_d1_zone_blocks():
    _, ltf = _ada_review()
    review, _ = _ada_review(d1=_blocked_d1(ltf["last_close"]))
    assert review["d1_zone"]["blocked"] is True
    assert review["checks"]["clear_of_d1_zone"] is False
    assert review["high_q"]["passed"] is False


def test_trend_d1_zone_switch_off():
    _, ltf = _ada_review()
    review, _ = _ada_review(d1=_blocked_d1(ltf["last_close"]), d1_zone_check=False)
    assert review["checks"]["clear_of_d1_zone"] is True
    assert review["d1_zone"]["blocked"] is True


def test_trend_no_d1_passes():
    review, _ = _ada_review(d1=None)
    assert review["checks"]["clear_of_d1_zone"] is True
    assert review["d1_zone"]["blocked"] is False


def test_trend_snapshot_survives_a_failing_d1_fetch():
    """A raising 1d fetch still gives a snapshot; no D1 data means the check passes."""
    from datetime import datetime, timezone

    from toolkit.market import build_snapshot

    fx = Path(__file__).parent / "fixtures"
    rows = {tf: pd.read_csv(fx / f"ada_{tf}_2026-12-19T16.csv")[["ts", "open", "high", "low", "close", "volume"]]
            .values.tolist() for tf in ("1h", "4h")}

    class Ex:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if timeframe == "1d":
                raise RuntimeError("binance 1d down")
            return rows[timeframe]

        def fetch_funding_rate(self, symbol):
            return {"fundingRate": 0.0001}

        def fetch_order_book(self, symbol, limit=5):
            return {"bids": [[0.5, 1.0]], "asks": [[0.51, 1.0]]}

        def fetch_open_interest_hist(self, *a, **k):
            return []

    cfg = load_config("config/config.yaml")
    now = datetime(2026, 12, 19, 17, tzinfo=timezone.utc)
    snap = build_snapshot(Ex(), "ADA/USDT:USDT", cfg, now=now)
    assert snap["review"]["checks"]["clear_of_d1_zone"] is True
    assert snap["review"]["d1_zone"]["counter_trend"] is None


# --- engulfing after a pause (PUMP 2026-12-27 01:00 VN) ----------------------------

PAUSE = SetupGeometryConfig(order_block_leave_atr=1.0, engulf_max_pause=2)
_DROP = (100.0, 100.1, 99.3, 99.5)


def _conf(rows, long=True, params=PAUSE):
    df = _df(_QUIET + rows if long else _mirror(_QUIET + rows), [100.0] * (12 + len(rows)) + [180.0])
    return confirmation_candle(df, "LONG" if long else "SHORT", 1.0, 99.0 if long else 101.0, params)


# the rest candle sits above the midpoint of the drop: not a morning star
@pytest.mark.parametrize("long", [True, False])
@pytest.mark.parametrize("rests", [1, 2])
def test_engulfing_over_one_or_two_small_candles_confirms(long, rests):
    rows = [_DROP, (99.5, 99.9, 99.4, 99.78)] + [(99.78, 99.9, 99.6, 99.76)] * (rests - 1) + [(99.76, 100.9, 99.6, 100.7)]
    out = _conf(rows, long)
    assert (out["pattern"], out["pause_bars"], out["ok"]) == ("engulfing_after_pause", rests, True)
    assert _conf(rows, long, P)["pattern"] is None                      # engulf_max_pause 0 = off


def test_pause_engulfing_needs_small_rests_a_real_run_and_full_cover():
    rest = (99.5, 99.9, 99.4, 99.78)
    assert _conf([_DROP, rest, rest, rest, (99.76, 100.9, 99.6, 100.7)])["pattern"] is None        # three rests
    assert _conf([_DROP, (99.5, 100.2, 99.4, 99.95), (99.95, 100.9, 99.6, 100.7)])["pattern"] is None  # rest body 0.45
    assert _conf([_DROP, rest, (99.76, 100.2, 99.6, 99.98)])["pattern"] is None                    # drop not covered
    assert _conf([(99.7, 99.8, 99.4, 99.5), rest, (99.76, 100.9, 99.6, 100.7)])["pattern"] is None  # drop only 0.2 ATR
    assert _conf([_RED, _ENGULF])["pause_bars"] == 0                     # the plain pattern keeps its name


# --- the pullback's newest high, and where to wait -----------------------------------

@pytest.mark.parametrize("long", [True, False])
def test_pullback_break_is_measured_on_the_newest_high(long):
    rows = [(104, 105, 103, 104), (104, 104.2, 101, 101.5), (101.5, 101.8, 100.9, 101.5), (101.5, 102.5, 101, 102), (102, 102.1, 100, 100.5),
            (100.5, 102.4, 100.4, 102.3)]
    side = "LONG" if long else "SHORT"
    brk = pullback_break(_df(rows if long else _mirror(rows)), side, 5)
    assert (brk["level"], brk["body"]) == ((102.5, 102) if long else (97.5, 98))
    assert brk["broken"] and brk["first"] and not brk["beyond_wick"]
    again = rows + [(102.3, 103, 102.2, 102.9)]
    second = pullback_break(_df(again if long else _mirror(again)), side, 6)
    assert second["broken"] and second["beyond_wick"] and not second["first"]


def test_no_high_inside_the_pullback_is_no_break():
    rows = [(104, 105, 103, 104), (104, 104.2, 101, 101.5), (101.5, 101.8, 100, 100.5), (100.5, 104, 100, 103.9)]
    assert pullback_break(_df(rows), "LONG", 3) is None
    assert pullback_break(_df(rows), "LONG", 0) is None


def test_wait_zone_is_gone_once_price_is_there():
    long, short = _df([(100, 110, 100, 109)]), _df([(110, 110, 100, 101)])
    assert wait_zone(long, "LONG", 109) == pytest.approx([105, 106.2])
    assert wait_zone(short, "SHORT", 101) == pytest.approx([103.8, 105])
    assert wait_zone(long, "LONG", 106) is None and wait_zone(short, "SHORT", 104) is None
