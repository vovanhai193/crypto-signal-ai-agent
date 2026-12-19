"""liquidity-sweep facts added for docs/strategies-review.md (toolkit/liquidity.py, toolkit/sweep.py)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from shared.config import FiltersConfig, LiquidityConfig, load_config
from toolkit import liquidity as L
from toolkit import sweep as S
from tests.test_sweep import chart, mirror

REVIEW = LiquidityConfig(sl_min_atr=0.45, tp1_r=1.7)
DAY0 = 1_766_966_400_000  # 2025-12-29 00:00 UTC, a Monday


def _h1(highs, lows=None, t0=DAY0, volume=None):
    highs = np.asarray(highs, float)
    lows = highs - 1 if lows is None else np.asarray(lows, float)
    closes = (highs + lows) / 2
    return pd.DataFrame({"ts": t0 + L.H1_MS * np.arange(len(highs)), "open": closes, "high": highs,
                         "low": lows, "close": closes, "volume": volume if volume is not None else 1.0})


# --- period pools ---------------------------------------------------------------

def test_previous_day_and_week_levels_become_pools_when_the_period_closes():
    highs = [100 + (i % 24 == 5) * 5 + (i // 24) for i in range(24 * 8)]  # day d peaks at 105+d, bar 5
    pools = L.period_pools(_h1(highs), "SHORT")
    days = [p for p in pools if p.kind == "day"]
    assert len(days) == 8 and days[0].level == 105 and days[0].confirmed_ts == DAY0 + L.DAY_MS
    assert days[0].bar == 5 and days[0].max_age_h4 == 6
    [week] = [p for p in pools if p.kind == "week"]
    assert week.level == 111 and week.confirmed_ts == DAY0 + 7 * L.DAY_MS
    # a period the data does not cover from its start is skipped
    assert all(p.kind != "day" or p.formed_ts >= DAY0 + L.DAY_MS
               for p in L.period_pools(_h1(highs[3:], t0=DAY0 + 3 * L.H1_MS), "SHORT"))


def test_period_pools_long_are_lows():
    lows = [100 - (i % 24 == 7) * 5 for i in range(48)]
    pools = L.period_pools(_h1([x + 1 for x in lows], lows), "LONG")
    assert [L.real_price(p.level, "LONG") for p in pools if p.kind == "day"] == [95, 95]


# --- pool score -----------------------------------------------------------------

def test_pool_score_counts_equal_swings_tests_period_levels_and_poc():
    h4_highs = [100, 101, 102, 103, 110, 104, 103, 102, 110.05, 104, 103, 102, 101, 109.9, 103, 102] + [101] * 6
    h4 = pd.DataFrame({"ts": DAY0 + L.H4_MS * np.arange(len(h4_highs)), "open": 100.0,
                       "high": h4_highs, "low": [h - 2 for h in h4_highs], "close": [h - 1 for h in h4_highs],
                       "volume": 1.0})
    pools = L.find_pools(h4, "SHORT", swing=3, eq_tol_atr=0.1)
    first, second = pools[0], pools[1]
    assert (first.level, second.level) == (110, 110.05)
    at = int(h4.ts.iloc[-1]) + L.H4_MS
    # H1 volume concentrated around 109.5-110: POC near the pool
    h1 = _h1([110.2] * 10 + [103] * 2, [109.4] * 10 + [102] * 2, t0=at - 12 * L.H1_MS,
             volume=[50.0] * 10 + [1.0] * 2)
    day = L.Pool(bar=0, level=110.1, formed_ts=at - L.DAY_MS, confirmed_ts=at - L.H4_MS, touches=0,
                 kind="day", max_age_h4=6)
    out = L.pool_score(second, pools + [day], h4, h1, at, "SHORT", REVIEW)
    assert out["parts"]["equal"] == 1.0 and out["parts"]["tight"] == 0.5
    assert out["tests"] == 3 and out["parts"]["tests"] == 1.0  # 110, 110.05, 109.9
    assert out["parts"]["period"] == 1.5 and out["parts"]["poc"] == 1.0
    assert out["score"] == 5.0
    alone = L.pool_score(second, [second], h4, h1, at, "SHORT", REVIEW.model_copy(update={"score_tests": 4}))
    assert alone["parts"] == {"equal": 0.0, "tight": 0.0, "tests": 0.0, "period": 0.0, "poc": 1.0}


# --- sweep quality, OI, confidence ----------------------------------------------

def _sweep_frame():
    # 20 quiet bars, then the sweep bar: open 104, high 110.3, close 104.4 (near the low), heavy volume
    df = _h1([105.0] * 20 + [110.3], [104.0] * 20 + [104.0], volume=[100.0] * 20 + [250.0])
    df.loc[20, ["open", "close"]] = [104.6, 104.4]
    pool = L.Pool(bar=0, level=110.0, formed_ts=DAY0, confirmed_ts=DAY0, touches=0)
    sw = L.Sweep(h1=20, pool=pool, depth_atr=0.3, number=1, extreme=110.3, pools_swept=1, pool_age_h4=5)
    return df, sw


def test_sweep_quality_measures_wick_volume_close_and_absorption():
    df, sw = _sweep_frame()
    q = L.sweep_quality(df, sw, "SHORT", 0.6, REVIEW)
    assert q["rel_volume"] == 2.5 and q["close_position"] == pytest.approx(0.4 / 6.3, abs=1e-3)
    assert q["wick"] == pytest.approx(110.3 - 104.6) and q["absorbed"] is True
    assert L.sweep_quality(df, sw, "SHORT", 0.4, REVIEW)["absorbed"] is False
    assert L.sweep_quality(df, sw, "SHORT", None, REVIEW)["absorbed"] is None


def test_oi_change_after_needs_data_on_both_ends():
    ts = DAY0 + 300_000 * np.arange(30)
    oi = np.linspace(1000, 980, 30)
    assert L.oi_change_pct(ts, oi, int(ts[0]), int(ts[-1])) == pytest.approx(-2.0)
    assert L.oi_change_pct(ts, oi, int(ts[0]) - 2 * L.H1_MS, int(ts[-1])) is None
    assert L.oi_change_pct(ts, oi, int(ts[5]), int(ts[5])) is None


def test_confidence_adds_bonuses_and_breakout_penalties():
    f = FiltersConfig()
    q = {"rel_volume": 2.0, "close_position": 0.1}
    full = L.sweep_confidence("SHORT", 6, q, -1.0, 0.0001, REVIEW, f)
    assert full["score"] == pytest.approx(0.5 + 0.12 + 0.10 + 0.08 + 0.10)
    weak = L.sweep_confidence("SHORT", 3, {"rel_volume": 1.2, "close_position": 0.6}, None, None, REVIEW, f)
    assert weak["score"] == 0.5 and weak["parts"] == {}
    breakout = L.sweep_confidence("SHORT", 6, {"rel_volume": 4.0, "close_position": 0.1}, 2.5, 0.0008, REVIEW, f)
    assert breakout["parts"]["oi_building"] == -0.15 and breakout["parts"]["funding_with_breakout"] == -0.10
    assert breakout["parts"]["extreme_volume_oi_up"] == -0.05
    assert breakout["score"] == pytest.approx(0.5 + 0.12 + 0.10 + 0.08 - 0.30)
    # LONG: the sweep broke down; crowded shorts = funding below the short cap
    assert "funding_with_breakout" in L.sweep_confidence("LONG", 6, q, None, -0.0005, REVIEW, f)["parts"]


# --- stop and targets -----------------------------------------------------------

def test_review_stop_buffer_from_atr_or_wick():
    q = {"atr_h1": 1.0, "wick": 1.0, "wick_atr": 1.0}
    assert L.review_stop(110.0, q, REVIEW) == pytest.approx(110.45)                       # 0.45 ATR > 0.3 x 1
    assert L.review_stop(110.0, {"atr_h1": 1.0, "wick": 2.0, "wick_atr": 2.0}, REVIEW) == pytest.approx(110.9)  # 0.6 + 0.3
    assert L.review_stop(110.0, q, LiquidityConfig()) == pytest.approx(110.1)            # old: 0.1 ATR


def test_review_targets_fixed_tp1_and_pool_tp2():
    t = L.review_targets(100.0, 102.0, [97.0, 95.0], REVIEW, 1.0, 10.0)  # pools at 1.5R and 2.5R
    assert t["take_profits"] == [pytest.approx(96.6), 95.0] and t["room_r"] == 1.5 and t["rr1"] == 1.7
    t = L.review_targets(100.0, 102.0, [97.0], REVIEW, 1.0, 10.0)
    assert t["take_profits"] == [pytest.approx(96.6)] and t["rr"] == pytest.approx(1.7)
    assert L.review_targets(100.0, 99.0, [97.0], REVIEW, 1.0, 10.0) is None


# --- snapshot -------------------------------------------------------------------

def _review_cfg():
    cfg = load_config()
    return cfg.model_copy(update={"liquidity": cfg.liquidity.model_copy(update={"sl_min_atr": 0.45, "tp1_r": 1.7})})


@pytest.mark.parametrize("flip", [False, True])
def test_review_facts_for_the_test_chart(flip):
    cfg = _review_cfg()
    h4, h1, m15 = (mirror(x) for x in chart()) if flip else chart()
    [setup] = [s for s in S.latest_setups(h4, h1, m15, cfg) if s["choch"] is not None]
    geo = S.sweep_geometry(setup, h4, h1, m15, cfg)
    risk = abs(geo["stop_loss"] - geo["entry_reference"])
    assert geo["rr1"] == 1.7 and abs(geo["take_profits"][0] - geo["entry_reference"]) == pytest.approx(1.7 * risk)
    facts = S.review_facts(setup, h4, h1, m15, cfg, geo, {}, None, None)
    assert facts["invalidation_level"] == (90.0 if flip else 110.0)
    assert facts["choch_bars"] == setup["choch"].bars and facts["closed_back_within_fail_bars"] is False
    # mandatory since the replay: CHoCH timing, sweep volume, fail-hard, confidence floor
    assert set(facts["checks"]) == {"no_close_back", "choch_bars", "sweep_volume", "confidence"}
    assert set(facts["flags"]) == {"pool_score", "wick", "entry_near_pool", "room"}
    assert facts["confidence"]["score"] >= 0.5 and facts["high_q"]["passed"] is False
    # the Telegram score line is built from these real facts
    from toolkit.scorecard import liquidity_sweep
    line = liquidity_sweep(facts)
    assert line.startswith("Setup ") and f"CHoCH) sau {setup['choch'].bars} nến" in line and "Pool thanh khoản" in line
