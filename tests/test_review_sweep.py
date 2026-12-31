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
    assert q["rel_volume"] == 2.5 and q["wick_ratio"] == pytest.approx(5.7 / 6.3, abs=1e-3)
    assert q["close_position"] == pytest.approx(0.4 / 6.3, abs=1e-3)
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
    full = L.sweep_confidence("SHORT", 0.5, q, -1.0, 0.0001, REVIEW, f)
    assert full["score"] == pytest.approx(0.5 + 0.10 + 0.10 + 0.08 + 0.10)
    weak = L.sweep_confidence("SHORT", 0.49, {"rel_volume": 1.2, "close_position": 0.6}, None, None, REVIEW, f)
    assert weak["score"] == 0.5 and weak["parts"] == {}
    breakout = L.sweep_confidence("SHORT", 0.8, {"rel_volume": 4.0, "close_position": 0.1}, 2.5, 0.0008, REVIEW, f)
    assert breakout["parts"]["oi_building"] == -0.15 and breakout["parts"]["funding_with_breakout"] == -0.10
    assert breakout["parts"]["extreme_volume_oi_up"] == -0.05
    assert breakout["score"] == pytest.approx(0.5 + 0.10 + 0.10 + 0.08 - 0.30)
    near = L.sweep_confidence("SHORT", 0.5, q, -1.0, 0.0001, REVIEW, f, room_r=0.49)
    assert near["parts"]["near_obstacle"] == -0.10 and near["score"] == pytest.approx(full["score"] - 0.10)
    assert L.sweep_confidence("SHORT", 0.5, q, -1.0, 0.0001, REVIEW, f, room_r=0.5) == full
    # LONG: the sweep broke down; crowded shorts = funding below the short cap
    assert "funding_with_breakout" in L.sweep_confidence("LONG", None, q, None, -0.0005, REVIEW, f)["parts"]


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


def test_live_targets_need_tp2_at_3r_else_only_tp1():
    p = load_config().liquidity
    assert L.review_targets(100.0, 102.0, [94.1], p, 1.0, 10.0)["take_profits"] == [pytest.approx(96.6)]  # 2.95R
    assert L.review_targets(100.0, 102.0, [94.1, 94.0], p, 1.0, 10.0)["take_profits"] == [pytest.approx(96.6), 94.0]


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
    # mandatory: fail-hard, sweep volume, confidence floor, weekday (last: a `weekend` shadow failed nothing else)
    assert list(facts["checks"]) == ["no_close_back", "sweep_volume", "internal_fvg", "confidence", "weekday"]
    assert set(facts["flags"]) == {"pool_score", "wick", "rejection_wick", "entry_near_pool", "room"}
    assert facts["confidence"]["score"] >= 0.5 and facts["high_q"]["passed"] is False
    # the Telegram score line is built from these real facts
    from toolkit.scorecard import liquidity_sweep
    line = liquidity_sweep(facts)
    assert "Cú quét: quét " in line and "Đảo chiều: M15 đã phá " in line and "\nChưa đạt ⭐: " in line


def test_a_fast_choch_blocks_nothing():
    cfg = _review_cfg()
    h4, h1, m15 = chart()
    [setup] = [s for s in S.latest_setups(h4, h1, m15, cfg) if s["choch"] is not None]
    assert setup["choch"].bars < 5
    facts = S.review_facts(setup, h4, h1, m15, cfg, S.sweep_geometry(setup, h4, h1, m15, cfg), {}, None, None)
    assert "choch_bars" not in facts["checks"] and "choch_bars" not in facts["high_q"]


@pytest.mark.parametrize("days,weekend", [(4, False), (5, True), (6, True), (7, False)])
def test_weekend_is_saturday_and_sunday_utc(days, weekend):
    assert L.is_weekend(DAY0 + days * L.DAY_MS) is weekend
    assert L.is_weekend(DAY0 + (days + 1) * L.DAY_MS - 1) is weekend


@pytest.mark.parametrize("on,passed", [(True, False), (False, True)])
def test_weekend_sweep_fails_the_weekday_check_unless_switched_off(on, passed):
    cfg = _review_cfg()
    cfg = cfg.model_copy(update={"liquidity": cfg.liquidity.model_copy(update={"weekdays_only": on})})
    frames = chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    sweep_ts = int(frames[1]["ts"].iloc[setup["sweep"].h1])
    # move the whole chart by whole days until the sweep bar is on a Saturday
    shift = next(k for k in range(7) if (sweep_ts + k * L.DAY_MS - DAY0) // L.DAY_MS % 7 == 5) * L.DAY_MS
    h4, h1, m15 = (f.assign(ts=f["ts"] + shift) for f in frames)
    [setup] = [s for s in S.latest_setups(h4, h1, m15, cfg) if s["choch"] is not None]
    facts = S.review_facts(setup, h4, h1, m15, cfg, S.sweep_geometry(setup, h4, h1, m15, cfg), {}, None, None)
    assert facts["weekend"] is True and facts["checks"]["weekday"] is passed
    if on:
        assert facts["high_q"]["passed"] is False


@pytest.mark.parametrize("flip", [False, True])
def test_leg_fvg_is_the_widest_gap_between_extreme_and_choch(flip):
    # sweep hour = bars 4..7, extreme at bar 5; bars 5-7 leave 108-108.8, 6-8 leave 106-107, 8-10 leave 104.6-104.8
    highs = [105, 106, 107, 108, 109, 110.3, 109, 108, 106.0, 105.5, 104.6, 103.0]
    lows = [104, 105, 106, 107, 108, 108.8, 107.0, 105.9, 104.8, 104.5, 103.5, 102.0]
    m15 = pd.DataFrame({"ts": DAY0 + L.M15_MS * np.arange(12), "open": highs, "high": highs, "low": lows,
                        "close": lows, "volume": 1.0}).astype({"high": float, "low": float})
    side = "SHORT"
    if flip:
        m15, side = mirror(m15), "LONG"
    out = L.leg_fvg(m15, DAY0 + 4 * L.M15_MS, 10, side)
    want = (93.0, 94.0) if flip else (106.0, 107.0)
    assert (out["low"], out["high"]) == pytest.approx(want) and out["size_atr"] > 0
    # gaps completed only after the CHoCH bar are not known yet
    early = L.leg_fvg(m15, DAY0 + 4 * L.M15_MS, 7, side)
    assert (early["low"], early["high"]) == pytest.approx((91.2, 92.0) if flip else (108.0, 108.8))
    assert L.leg_fvg(m15, DAY0 + 4 * L.M15_MS, 6, side) is None


# --- several sweeps confirmed together (TAO, 2026-12-21) -------------------------

def _double_sweep(first_vol, second_vol):
    """Pool 110 swept in hour 18 and again in hour 19; one CHoCH in hour 20."""
    h4, h1, m15 = chart()
    h1.loc[19, ["open", "high", "close", "low"]] = [107.5, 110.2, 107.0, 106.0]  # a clear rejection wick
    h1.loc[18, "volume"], h1.loc[19, "volume"] = (h1["volume"].iloc[0] * v for v in (first_vol, second_vol))
    m15 = m15.iloc[:8]
    rows = [(110.2, 108.5, 109), (109, 108, 108.5), (108.5, 107, 107.5), (108, 106.5, 107),
            (107.5, 105.5, 106), (106.5, 105, 105.5), (106, 103.5, 104)]
    t = int(m15["ts"].iloc[-1]) + L.M15_MS
    more = pd.DataFrame([{"ts": t + i * L.M15_MS, "open": c, "high": h, "low": lo, "close": c, "volume": 1.0}
                         for i, (h, lo, c) in enumerate(rows)])
    return h4, h1, pd.concat([m15, more], ignore_index=True)


class _SweepExchange:
    """Only what build_snapshot needs; everything optional is unavailable."""


@pytest.mark.parametrize("first,second,want", [(3.0, 1.0, 3.0), (1.0, 3.0, 3.0), (3.0, 2.5, 2.5), (1.0, 0.8, 0.8)])
@pytest.mark.parametrize("flip", [False, True])
def test_snapshot_describes_the_sweep_that_qualifies_then_the_newest(monkeypatch, first, second, want, flip):
    frames = dict(zip(("4h", "1h", "15m"), _double_sweep(first, second)))
    if flip:
        frames = {k: mirror(v) for k, v in frames.items()}
    monkeypatch.setattr("toolkit.binance_client.fetch_ohlcv", lambda ex, sym, tf, n, now=None: frames[tf])
    snap = S.build_snapshot(_SweepExchange(), "X/USDT:USDT", _review_cfg())
    assert len(snap["setup_1h"]["sweeps"]) == 2
    assert snap["trigger_15m"]["choch"]["confirmed"] is True
    assert snap["review"]["sweep_quality"]["rel_volume"] == pytest.approx(want, rel=0.01)
    assert snap["review"]["checks"]["sweep_volume"] is (want >= 1.7)


@pytest.mark.parametrize("flip", [False, True])
def test_a_sweep_waits_for_its_choch_until_an_hour_closes_beyond_the_pool(monkeypatch, flip):
    cfg, (h4, h1, m15) = _review_cfg(), _double_sweep(3.0, 3.0)
    def waits(*closes):
        """The M15 closes after the second sweep's hour."""
        ts = int(m15["ts"].iloc[11])
        more = pd.DataFrame([{"ts": ts + i * L.M15_MS, "open": c, "high": c + 0.2, "low": c - 0.2, "close": c, "volume": 1.0}
                             for i, c in enumerate(closes, 1)])
        cut = pd.concat([m15.iloc[:12], more], ignore_index=True)
        return S.waiting_sweeps(*(mirror(x) if flip else x for x in (h4, h1, cut)), cfg)

    end = int(m15["ts"].iloc[11]) + L.M15_MS
    still = [{"direction": "LONG" if flip else "SHORT", "kind": "swing", "pool": 90.0 if flip else 110.0,
              "until_ts": (end + cfg.liquidity.choch_window_bars * L.M15_MS) // 1000}]
    assert waits() == waits(109, 109, 109, 109) == still
    assert waits(109, 109, 111) == still         # only a full hour's close says it was a breakout
    assert waits(109, 109, 109, 111) == []
    assert waits(*[109] * 15) == still and waits(*[109] * 16) == []      # the window is over
    assert S.waiting_sweeps(*(mirror(x) if flip else x for x in (h4, h1, m15)), cfg) == []       # turned


def test_pick_setup_ranks_by_checks_in_order_then_sl_range():
    cfg = _review_cfg()

    def item(name, n_ok, sl=2.0, valid=True):
        keys = ["no_close_back", "sweep_volume", "internal_fvg", "confidence", "weekday"]
        return name, {"valid_geometry": valid, "sl_distance_atr": sl}, {"checks": {k: i < n_ok for i, k in enumerate(keys)}}

    pick = lambda *items: S.pick_setup(list(items), cfg)[0]  # noqa: E731
    assert pick(item("weak", 1), item("weekend", 4)) == "weekend"
    assert pick(item("wide", 5, sl=4.9), item("good", 5)) == "good"
    assert pick(item("newest", 5), item("older", 5)) == "newest"
    assert pick(item("broken", 5, valid=False), item("weak", 0)) == "weak"


@pytest.mark.parametrize("flip,word", [(False, "Hỗ trợ"), (True, "Kháng cự")])
def test_a_near_opposite_pool_is_a_warning_not_a_gate(flip, word):
    from toolkit.scorecard import liquidity_sweep
    cfg = _review_cfg()
    frames = [mirror(x) for x in chart()] if flip else chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    geo = {**S.sweep_geometry(setup, *frames, cfg), "room_to_first_pool_r": 0.1, "sl_pct": 2.0}
    facts = S.review_facts(setup, *frames, cfg, geo, {}, None, None)
    assert facts["pool_kind"] == "swing" and "near_obstacle" in facts["confidence"]["parts"]
    assert list(facts["checks"]) == ["no_close_back", "sweep_volume", "internal_fvg", "confidence", "weekday"]
    card = liquidity_sweep(facts)
    assert f"⚠️ {word} H4 {105 if flip else 95} rất gần, chỉ cách entry 0.2%" in card and "đủ khoảng trống" not in card.split("\n", 1)[1]
    far = S.review_facts(setup, *frames, cfg, {**geo, "room_to_first_pool_r": 1.0}, {}, None, None)
    assert "rất gần" not in liquidity_sweep(far)


def test_the_live_scan_uses_the_early_choch():
    """config.yaml liquidity.choch_break_atr reaches latest_setups: same chart, the bodies of the old swing
    end at 105 (its wick at 104.5), so a close at 104.7 whose wick reaches 104.4 confirms only with the early
    rule; a wick that stops at 104.6 confirms with neither (choch_break_wick)."""
    cfg = _review_cfg()
    assert cfg.liquidity.choch_break_atr == 0.1
    h4, h1, m15 = chart()
    m15.loc[m15.index[-1], ["low", "close"]] = [104.4, 104.7]
    retired = cfg.model_copy(update={"liquidity": cfg.liquidity.model_copy(update={"choch_break_atr": None})})
    found = lambda c: [s["choch"].level for s in S.latest_setups(h4, h1, m15, c) if s["choch"] is not None]  # noqa: E731
    assert found(cfg) == [105.0] and found(retired) == []
    m15.loc[m15.index[-1], "low"] = 104.6
    assert found(cfg) == []


def test_no_wait_for_a_pullback_line():
    from toolkit.scorecard import liquidity_sweep
    cfg, frames = _review_cfg(), chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    facts = S.review_facts(setup, *frames, cfg, S.sweep_geometry(setup, *frames, cfg), {}, None, None)
    assert "retest" not in facts and "chờ giá" not in liquidity_sweep(facts)


# --- the old D1 high/low (TRUMP #59, 2026-12-23) ---------------------------------

def test_signs_of_a_real_break_are_never_left_out():
    from toolkit.scorecard import liquidity_sweep
    cfg, frames = _review_cfg(), chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    geo = S.sweep_geometry(setup, *frames, cfg)
    quiet = liquidity_sweep(S.review_facts(setup, *frames, cfg, geo, {}, 0.0, 0.0))
    assert "OI" not in quiet and "Funding" not in quiet
    loud = liquidity_sweep(S.review_facts(setup, *frames, cfg, geo, {}, 9.0, 0.01))
    assert "⚠️ OI: tăng 9.0% sau cú quét" in loud and "⚠️ Funding: lệch mạnh theo hướng cú phá" in loud


def test_no_opposite_pool_is_not_called_a_near_one():
    from toolkit.scorecard import liquidity_sweep
    cfg, frames = _review_cfg(), chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    geo = {**S.sweep_geometry(setup, *frames, cfg), "room_to_first_pool_r": None}
    card = liquidity_sweep(S.review_facts(setup, *frames, cfg, geo, {}, None, None))
    assert "không đo được pool đối diện" in card and "quá gần" not in card


def _d1(highs, closes=None, flip=False):
    """Daily bars 2 high; `closes` defaults to 1 below the high."""
    h = [float(x) for x in highs]
    c = [x - 1 for x in h] if closes is None else [float(x) for x in closes]
    df = pd.DataFrame({"ts": [DAY0 + i * L.DAY_MS for i in range(len(h))], "open": c, "high": h,
                       "low": [x - 2 for x in h], "close": c, "volume": 1.0})
    return mirror(df) if flip else df


TWO_TOPS = [100, 101, 102, 110, 102, 101, 100, 106, 101, 100, 99]  # tops at 110 and, newer, 106


@pytest.mark.parametrize("flip", [False, True])
def test_old_d1_level_is_the_newest_top_no_daily_close_has_passed(flip):
    side, real = ("LONG", lambda x: 200 - x) if flip else ("SHORT", lambda x: x)
    got = lambda d1, top: L.old_d1_level(d1, side, L.real_price(real(top), side), 0.25, 2)  # noqa: E731
    far = got(_d1(TWO_TOPS, flip=flip), 103)
    assert far == {"level": real(106.0), "reached": False}
    assert got(_d1(TWO_TOPS, flip=flip), 106.4)["reached"] is True
    assert got(_d1(TWO_TOPS, flip=flip), 105.9)["reached"] is True  # within 0.25 ATR of it
    closes = [x - 1 for x in TWO_TOPS] + [107]  # a later day closed above 106: 110 is the one still standing
    assert got(_d1(TWO_TOPS + [108], closes, flip), 107)["level"] == real(110.0)
    assert got(_d1(TWO_TOPS + [112], [x - 1 for x in TWO_TOPS] + [111], flip), 112) is None  # none left
    assert got(None, 103) is None and got(_d1([100, 101], flip=flip), 103) is None


@pytest.mark.parametrize("flip,word,move", [(False, "đỉnh", "tăng"), (True, "đáy", "giảm")])
def test_the_card_says_where_the_sweep_is_on_d1(flip, word, move):
    from toolkit.scorecard import liquidity_sweep
    cfg = _review_cfg()
    frames = [mirror(x) for x in chart()] if flip else chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    facts = S.review_facts(setup, *frames, cfg, S.sweep_geometry(setup, *frames, cfg), {}, None, None)
    card = lambda **d1: liquidity_sweep({**facts, "d1_level": d1})  # noqa: E731
    base = {"level": 120.5, "pct": 6.02}
    assert f"✅ Vùng D1: quét đúng {word} cũ 120.5" in card(**base, reached=True, h4_against=True)
    side = lambda ag, **d1: liquidity_sweep({**facts, "h4_against": ag, "d1_level": d1 or None})  # noqa: E731
    against = side(True, **base, reached=False, h4_against=True)
    assert f"⚠️ Vùng D1: chưa tới {word} cũ 120.5 (cách entry 6.0%)" in against
    assert against.startswith(f"⚠️ Xu hướng: H4 đang {move}, ngược lệnh\n")
    other = "giảm" if move == "tăng" else "tăng"
    assert side(False).startswith(f"✅ Xu hướng: H4 đang {other}, thuận lệnh\n")
    assert side(True).startswith(f"⚠️ Xu hướng: H4 đang {move}, ngược lệnh\n")   # said without an old D1 level too
    line = f"➖ Vùng D1: chưa tới {word} cũ 120.5 (cách entry 6.0%)"
    assert line in card(**base, reached=False, h4_against=False).split("\n")
    assert "D1" not in liquidity_sweep({**facts, "d1_level": None}) and "D1" not in liquidity_sweep(facts)


@pytest.mark.parametrize("flip", [False, True])
def test_snapshot_carries_the_d1_level_and_lives_without_it(monkeypatch, flip):
    frames = dict(zip(("4h", "1h", "15m"), chart()))
    frames["1d"] = _d1([100, 101, 102, 118, 102, 101, 100, 99])
    if flip:
        frames = {k: mirror(v) for k, v in frames.items()}
    monkeypatch.setattr("toolkit.binance_client.fetch_ohlcv", lambda ex, sym, tf, n, now=None: frames[tf])
    snap = lambda: S.build_snapshot(_SweepExchange(), "X/USDT:USDT", _review_cfg())  # noqa: E731
    with_d1 = snap()
    fact, entry = with_d1["review"]["d1_level"], with_d1["sweep_geometry"]["entry_reference"]
    assert fact["level"] == (82.0 if flip else 118.0) and fact["reached"] is False
    assert fact["pct"] == pytest.approx(abs(fact["level"] - entry) / entry * 100, abs=0.01)
    assert isinstance(fact["h4_against"], bool)
    del frames["1d"]  # the D1 request fails: same setup, no fact, nothing blocked
    without = snap()
    assert without["review"]["d1_level"] is None
    assert without["review"]["checks"] == with_d1["review"]["checks"] and without["sweep_geometry"] == with_d1["sweep_geometry"]


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("close,passed", [(104.4, True), (109.5, False)])
def test_a_sweep_candle_without_a_wick_is_a_warning_not_a_gate(flip, close, passed):
    """Closed near its high: buyers are not weak there, it looks like a coming breakout (STRK #102)."""
    cfg = _review_cfg()
    assert cfg.liquidity.min_wick_ratio == 0.33 and cfg.liquidity.choch_break_wick is True
    frames = chart()
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    j = setup["sweep"].h1
    frames[1].loc[j, ["open", "low", "close"]] = [104.0, 103.5, close]
    frames = [mirror(x) for x in frames] if flip else frames
    [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
    facts = S.review_facts(setup, *frames, cfg, S.sweep_geometry(setup, *frames, cfg), {}, None, None)
    from toolkit.scorecard import liquidity_sweep
    assert facts["flags"]["rejection_wick"] is passed and "rejection_wick" not in facts["checks"]
    assert ("dễ là sắp breakout" in liquidity_sweep(facts)) is not passed
    if not passed:
        assert facts["high_q"]["passed"] is False


@pytest.mark.parametrize("flip", [False, True])
def test_the_choch_must_leave_a_gap(flip):
    cfg = _review_cfg()
    assert cfg.liquidity.choch_min_fvg_atr == 0.1
    side = (lambda fr: [mirror(x) for x in fr]) if flip else list

    def check(frames):
        frames = side(frames)
        [setup] = [s for s in S.latest_setups(*frames, cfg) if s["choch"] is not None]
        facts = S.review_facts(setup, *frames, cfg, S.sweep_geometry(setup, *frames, cfg), {}, None, None)
        return facts["checks"]["internal_fvg"]

    h4, h1, m15 = chart()
    assert check((h4, h1, m15)) is True  # 107 - 106 left open
    last = m15.index[-1]
    m15.loc[last, "high"], m15.loc[last - 1, "high"] = 107.2, 108.2  # both gaps (107-106, 108-107.5) filled
    assert check((h4, h1, m15)) is False
    # the CHoCH bar's own gap (low before it 106.5) shows once the next bar closes below it
    after = m15.loc[[last]].assign(ts=m15["ts"].iloc[-1] + L.M15_MS, open=104.0, high=105.0, low=103.0, close=103.8)
    assert check((h4, h1, pd.concat([m15, after], ignore_index=True))) is True
