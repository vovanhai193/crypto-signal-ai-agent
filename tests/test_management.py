"""service/management.py: resolving plans from config, scoring paths in R."""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from service.management import (
    Override, Plan, PlanR, distance_levels, open_r, plan_for, resolve, status_of, to_r, trail_levels, walk_r,
)
from service.tracker import check_signal
from shared.config import ManagementConfig, load_config

LEGACY = ManagementConfig()
# docs/strategies-review.md values, as config/config.yaml sets them.
TREND = ManagementConfig(partials_two_tp=[("tp1", 0.4), (2.5, 0.4)], partials_one_tp=[("tp", 0.7)],
                         one_tp_runner=True, lock_at_r=None, trail="ltf_swing")
SWEEP = ManagementConfig(partials_two_tp=[("tp1", 0.4)], partials_one_tp=[], lock_at_r=1.3, lock_stop_r=0.15,
                         lock_only_before_first_target=False, invalidation_bars=4)


def _first_exit(direction, entry, sl, tps, cfg=LEGACY):
    plan = resolve(direction, entry, sl, tps, cfg)
    return plan.exits[0].price if plan.exits else None


# --- the legacy rules (were service/sizing.py partial_tp / breakeven_trigger) --

def test_legacy_partial_is_tp1_between_entry_and_the_final_tp():
    assert _first_exit("LONG", 100.0, 95.0, [105.0, 110.0]) == 105.0
    assert _first_exit("SHORT", 57.06, 58.17, [55.93, 51.74]) == 55.93
    assert _first_exit("LONG", 100.0, 95.0, [110.0]) is None
    assert _first_exit("LONG", 100.0, 95.0, [112.0, 110.0]) is None   # TP1 beyond final
    assert _first_exit("LONG", 100.0, 95.0, [99.0, 110.0]) is None    # TP1 on the loss side


def test_legacy_single_far_tp_takes_half_at_3r():
    assert _first_exit("LONG", 100.0, 95.0, [120.0]) == pytest.approx(115.0)
    assert _first_exit("SHORT", 100.0, 105.0, [80.0]) == pytest.approx(85.0)
    assert _first_exit("LONG", 100.0, 95.0, [115.0]) is None  # exactly 3R: the TP itself


def test_legacy_lock_is_2r_when_the_first_target_is_beyond_it():
    def lock(direction, entry, sl, tps):
        return resolve(direction, entry, sl, tps, LEGACY).lock_trigger

    assert lock("LONG", 100.0, 95.0, [112.0]) == pytest.approx(110.0)
    assert lock("SHORT", 100.0, 105.0, [80.0]) == pytest.approx(90.0)
    assert lock("LONG", 100.0, 95.0, [110.0]) is None
    assert lock("LONG", 100.0, 95.0, [105.0, 120.0]) is None  # TP1 comes first
    assert lock("LONG", 100.0, 95.0, [112.0, 124.0]) == pytest.approx(110.0)
    assert lock("SHORT", 100.0, 105.0, [80.0, 70.0]) == pytest.approx(90.0)
    assert lock("LONG", 100.0, 100.0, [120.0]) is None


def _rec(**kw):
    base = dict(direction="LONG", entry=100.0, stop_loss=95.0, take_profits=[105.0, 110.0],
                tp1_hit_at=None, partials_hit=None, management=None)
    base.update(kw)
    return SimpleNamespace(**base)


def test_open_r_counts_partials_already_taken():
    assert open_r(_rec(), 103.0, LEGACY) == pytest.approx(0.6)
    assert open_r(_rec(tp1_hit_at=1), 103.0, LEGACY) == pytest.approx(0.5 + 0.3)
    assert open_r(_rec(take_profits=[110.0], tp1_hit_at=1), 103.0, LEGACY) == pytest.approx(0.6)  # no partial
    assert open_r(_rec(take_profits=[120.0], tp1_hit_at=1), 100.0, LEGACY) == pytest.approx(1.5)
    stored = resolve("LONG", 100.0, 95.0, [107.5, 115.0], TREND).to_json()  # TP1 1.5R, 2.5R, TP2 3R
    two = _rec(take_profits=[107.5, 115.0], management=stored, tp1_hit_at=1, partials_hit=2)
    assert open_r(two, 110.0, LEGACY) == pytest.approx(0.4 * 1.5 + 0.4 * 2.5 + 0.2 * 2.0)


# --- the review's plans -------------------------------------------------------

def test_trend_plan_with_two_tps_takes_40_40_and_trails_the_rest():
    plan = resolve("LONG", 100.0, 95.0, [107.5, 115.0], TREND)  # 1.5R, 3R
    assert [(e.label, e.price, e.fraction) for e in plan.exits] == [("TP1", 107.5, 0.4), ("2.5R", 112.5, 0.4)]
    assert plan.final == 115.0 and plan.trail and plan.lock_trigger is None


def test_trend_plan_with_one_tp_takes_70_there_and_the_rest_runs():
    plan = resolve("SHORT", 100.0, 105.0, [90.0], TREND)  # 2R
    assert [(e.label, e.price, e.fraction) for e in plan.exits] == [("TP", 90.0, 0.7)]
    assert plan.final is None and plan.trail


def test_sweep_plan_locks_0_15r_at_1_3r_and_carries_the_invalidation_level():
    plan = resolve("SHORT", 3016.0, 3064.0, [2934.4, 2895.0], SWEEP, invalidation_level=3050.0)
    assert [(e.label, e.fraction) for e in plan.exits] == [("TP1", 0.4)]
    assert plan.lock_trigger == pytest.approx(3016.0 - 1.3 * 48) and plan.lock_stop == pytest.approx(3016.0 - 0.15 * 48)
    assert (plan.invalidation_level, plan.invalidation_bars) == (3050.0, 4)
    assert resolve("SHORT", 3016.0, 3064.0, [2895.0], SWEEP).invalidation_level is None  # no level given


def test_plan_round_trips_through_json():
    plan = resolve("LONG", 100.0, 95.0, [107.5, 115.0], TREND)
    assert Plan.from_json(plan.to_json()) == plan
    assert plan_for(_rec(management=plan.to_json()), LEGACY) == plan


def test_fractions_above_one_are_rejected_by_config():
    with pytest.raises(ValueError):
        ManagementConfig(partials_two_tp=[("tp1", 0.6), (2.0, 0.6)])


# --- walk_r --------------------------------------------------------------------

def _walk(plan, bars, **kw):
    fav = np.array([b[0] for b in bars], float)
    adv = np.array([b[1] for b in bars], float)
    close = np.array([b[2] for b in bars], float)
    return walk_r(to_r(plan, "LONG", 100.0, 95.0), fav, adv, close, **kw)


def test_walk_takes_partials_then_trails_the_runner_to_its_stop():
    plan = resolve("LONG", 100.0, 95.0, [107.5, 120.0], TREND)  # TP1 1.5R, 2.5R, TP2 4R
    trail = np.array([np.nan, np.nan, 1.0, 1.0])
    # bar0: 1.6R (TP1); bar1: 2.6R (2.5R); bar2: trail level 1R known; bar3: falls to 0.8R -> runner out at 1R
    res = _walk(plan, [(1.6, -0.2, 1.4), (2.6, 1.2, 2.4), (2.7, 2.0, 2.2), (2.0, 0.8, 0.9)], trail=trail)
    assert res.event == "STOP" and res.at == 3
    assert res.r == pytest.approx(0.4 * 1.5 + 0.4 * 2.5 + 0.2 * 1.0)
    assert status_of(res.r) == "CLOSED_WIN"


def test_walk_stop_moved_inside_a_bar_waits_for_the_next_bar():
    plan = resolve("LONG", 100.0, 95.0, [107.5, 120.0], TREND)
    res = _walk(plan, [(1.6, -0.5, 0.0), (1.0, -0.1, 0.0)])
    assert res.event == "STOP" and res.r == pytest.approx(0.4 * 1.5)  # rest stopped at entry on bar1


def test_walk_lock_moves_the_stop_beyond_entry():
    plan = resolve("LONG", 100.0, 95.0, [108.5, 115.0], SWEEP)  # TP1 1.7R
    res = _walk(plan, [(1.35, -0.2, 1.2), (1.2, 0.1, 0.2)])
    assert res.lock_at == 0 and res.event == "STOP" and res.r == pytest.approx(0.15)


def test_walk_invalidation_closes_on_a_closed_bar_early_in_the_trade():
    plan = resolve("LONG", 100.0, 95.0, [108.5, 115.0], SWEEP, invalidation_level=97.0)  # -0.6R
    bars = [(0.3, -0.5, 0.1), (0.1, -0.8, -0.7), (0.0, -0.9, -0.8)]
    res = _walk(plan, bars, closed=np.array([True, False, True]))
    assert res.event == "INVALIDATED" and res.at == 2 and res.r == pytest.approx(-0.8)
    # after `invalidation_bars` bars the rule no longer applies
    late = _walk(plan, [(0.2, -0.1, 0.0)] * 4 + [(0.0, -0.8, -0.7)])
    assert late.event is None


def test_walk_one_tp_runner_keeps_30_percent_open_past_the_tp():
    plan = resolve("LONG", 100.0, 95.0, [110.0], TREND)  # 2R, 70%
    res = _walk(plan, [(2.1, 0.5, 2.0), (2.5, 1.5, 2.4)])
    assert res.event is None and res.banked == pytest.approx(1.4) and res.remaining == pytest.approx(0.3)


def test_trail_levels_use_swings_confirmed_by_then():
    low = np.array([5, 4, 3, 4, 5, 6, 5, 4.5, 5, 6], float)
    high = low + 1
    close_ts = np.arange(10) * 10 + 10
    bars = np.array([20, 50, 100])
    out = trail_levels("LONG", high, low, close_ts, bars, 2, entry=4.0, risk=1.0)
    assert math.isnan(out[0])          # swing at bar 2 confirmed when bar 4 closes (ts 50)
    assert out[1] == pytest.approx(-1.0) and out[2] == pytest.approx(0.5)  # later the 4.5 swing low


# --- through the tracker with a stored plan ----------------------------------

def test_tracker_scores_a_stored_sweep_plan_with_invalidation():

    plan = resolve("LONG", 100.0, 95.0, [108.5, 115.0], SWEEP, invalidation_level=97.0)
    record = SimpleNamespace(direction="LONG", entry=100.0, stop_loss=95.0, take_profits=[108.5, 115.0],
                             management=plan.to_json(), tp1_hit_at=None, be_hit_at=None)
    ts = pd.date_range("2026-12-19", periods=3, freq="15min", tz="UTC")
    candles = pd.DataFrame({"timestamp": ts, "open": [100, 99, 97], "high": [101, 99.5, 97.5],
                            "low": [98, 96.8, 96], "close": [99, 96.9, 96.5], "volume": 1.0})
    outcome = check_signal(record, candles, expire_after_bars=10, closed_until=ts[-1] + pd.Timedelta("15min"),
                           hit_tf_ms=900_000)
    assert outcome.status == "CLOSED_LOSS" and outcome.close_reason == "INVALIDATED"
    assert outcome.outcome_rr == pytest.approx((96.9 - 100) / 5)


# --- edits in the middle of a trade (service/real_tracker.py) ------------------

NO_EXITS = PlanR(exits=(), final=2.0, stop_to_entry=True, lock=None, trail=False, invalidation=None)


def test_override_moves_the_stop_from_its_bar_on():
    fav, adv, cl = [0.5, 0.6, 0.5], [0.0, 0.0, -0.2], [0.3, 0.4, 0.0]
    assert walk_r(NO_EXITS, fav, adv, cl).event is None
    res = walk_r(NO_EXITS, fav, adv, cl, overrides={2: Override(stop=0.1)})
    assert (res.event, res.at, res.r) == ("STOP", 2, pytest.approx(0.1))


def test_override_can_widen_the_stop():
    res = walk_r(NO_EXITS, [0.1, 0.1], [0.0, -1.2], [0.0, -1.1], overrides={1: Override(stop=-1.5)})
    assert res.event is None and res.stop == -1.5


def test_override_replaces_the_remaining_exits():
    plan = PlanR(exits=((1.0, 0.4), (2.5, 0.4)), final=3.0, stop_to_entry=True, lock=None, trail=False,
                 invalidation=None)
    res = walk_r(plan, [1.0, 2.0], [-0.5, 0.5], [0.9, 1.9], overrides={1: Override(exits=(), final=2.0)})
    assert (res.event, res.at) == ("TP", 1)
    assert res.r == pytest.approx(0.4 * 1.0 + 0.6 * 2.0)


def test_override_to_a_runner_has_no_final_target():
    res = walk_r(NO_EXITS, [0.5, 9.0], [0.0, 0.1], [0.4, 8.0], overrides={1: Override(exits=(), final=None)})
    assert res.event is None


def test_a_stop_only_override_keeps_the_targets():
    res = walk_r(NO_EXITS, [0.5, 2.0], [0.0, 0.2], [0.4, 1.9], overrides={1: Override(stop=0.0)})
    assert (res.event, res.r) == ("TP", 2.0)


def test_override_fractions_are_of_what_is_still_open():
    plan = PlanR(exits=((1.0, 0.4),), final=3.0, stop_to_entry=True, lock=None, trail=False, invalidation=None)
    res = walk_r(plan, [1.0, 1.5, 2.0], [-0.5, 0.5, 0.5], [0.9, 1.4, 1.9],
                 overrides={1: Override(exits=((1.5, 0.5),), final=2.0)})
    assert res.r == pytest.approx(0.4 * 1.0 + 0.3 * 1.5 + 0.3 * 2.0)


# --- trailing for a trader who moves the stop by hand ---------------------------

RUNNER = PlanR(exits=((1.0, 0.5),), final=None, stop_to_entry=True, lock=None, trail=True, invalidation=None)


def test_trail_step_ignores_small_moves():
    fav, adv, cl, trail = [1.0, 2, 2, 2], [0.5] * 4, [1.0, 2, 2, 2], [0.1, 0.2, 0.3, 0.45]
    assert walk_r(RUNNER, fav, adv, cl, trail=trail).stop == 0.45
    assert walk_r(RUNNER, fav, adv, cl, trail=trail, trail_step=0.25).stop == 0.3


def test_a_stop_loosened_by_hand_is_not_pulled_back_by_the_same_swing():
    fav, adv, cl, trail = [1.0, 2, 2, 2], [0.5, 1, 1, 1], [1.0, 2, 2, 2], [0.8, 0.8, 0.8, 0.9]
    loosened = {2: Override(stop=0.3)}
    assert walk_r(RUNNER, fav[:3], adv[:3], cl[:3], trail=trail[:3], overrides=loosened).stop == 0.3
    assert walk_r(RUNNER, fav, adv, cl, trail=trail, overrides=loosened).stop == 0.9  # a new swing counts


def test_the_walk_reports_what_each_exit_took():
    assert walk_r(RUNNER, [1.0], [0.0], [1.0]).taken == [(1.0, 0.5)]


@pytest.mark.parametrize("r, status", [
    (0.51, "CLOSED_WIN"), (0.5, "CLOSED_WIN"), (0.49, "CLOSED_BE"), (0.0, "CLOSED_BE"),
    (-0.01, "CLOSED_LOSS"), (-1.0, "CLOSED_LOSS"),
])
def test_a_profit_under_the_minimum_is_a_breakeven(r, status):
    assert status_of(r, min_win_r=0.5) == status
    assert status_of(0.01) == "CLOSED_WIN"  # no minimum: any profit


# --- at least 1R banked at TP1 (2026-12-26) ---------------------------------------

@pytest.mark.parametrize("tp1_r", [1.02, 1.1, 1.139, 1.36, 1.5, 1.7, 1.99, 2.0])
@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
def test_the_share_at_tp1_banks_at_least_1r(direction, tp1_r):
    from shared.config import load_config

    sign = 1 if direction == "LONG" else -1
    for method in ("trend-pullback", "liquidity-sweep"):
        cfg = load_config().resolve_method(method).management
        plan = resolve(direction, 100.0, 100.0 - sign * 5, [100.0 + sign * 5 * tp1_r, 100.0 + sign * 20], cfg)
        [e] = plan.exits
        assert e.label == "TP1" and 1 - 1e-9 <= e.fraction * tp1_r < 1.03  # a whole %, rounded up
        assert plan.final == 100.0 + sign * 20
        near = resolve(direction, 100.0, 100.0 - sign * 5, [100.0 + sign * 5, 100.0 + sign * 20], cfg)
        assert near.exits == () and near.final == 100.0 + sign * 5  # TP1 at 1R: all of it
        one = resolve(direction, 100.0, 100.0 - sign * 5, [100.0 + sign * 5 * tp1_r], cfg)
        assert one.exits == () and one.final == 100.0 + sign * 5 * tp1_r


# --- trailing by distance, no target (breakout-volume) -------------------------

BREAKOUT = load_config().resolve_method("breakout-volume").management
HOUR = 3_600_000


def test_breakout_runs_past_its_tp_with_the_stop_3_atr_behind():
    cfg = load_config()
    assert BREAKOUT.trail_r * cfg.breakout.sl_atr == pytest.approx(3.0)  # what the replay measured
    plan = resolve("SHORT", 100.0, 105.0, [90.0], BREAKOUT)
    assert (plan.exits, plan.final, plan.lock_trigger, plan.trail) == ((), None, None, False)
    assert plan.trail_distance == pytest.approx(7.5)
    assert Plan.from_json(plan.to_json()) == plan
    assert to_r(plan, "SHORT", 100.0, 105.0).trail_width == pytest.approx(1.5)
    old = {k: v for k, v in plan.to_json().items() if k != "trail_distance"}
    assert Plan.from_json(old).trail_distance is None  # stored before the field existed


def test_distance_levels_only_know_hours_that_closed():
    fav = [0.4, 2.0, 0.5, 1.0, 3.0, 1.0, 1.0, 1.0]  # two hours of 15-minute bars
    ends = [(i + 1) * HOUR // 4 for i in range(8)]
    got = distance_levels(fav, ends, HOUR, 1.5)
    assert np.isnan(got[:3]).all()
    assert list(got[3:]) == pytest.approx([0.5, 0.5, 0.5, 0.5, 1.5])


def test_walk_trails_from_the_entry_and_wins_through_its_stop():
    plan = to_r(resolve("LONG", 100.0, 95.0, [110.0], BREAKOUT), "LONG", 100.0, 95.0)
    trail = [np.nan, 0.5, 2.5, 2.5]
    res = walk_r(plan, [1.0, 2.0, 4.0, 3.0], [-0.5, 0.6, 1.9, 2.4], [0.9, 1.9, 3.8, 2.4], trail=trail)
    assert (res.event, res.at, res.r) == ("STOP", 3, pytest.approx(2.5))  # past 2R, no TP on the way
    # The level is in force from the next bar only, and the first stop holds until it is passed.
    assert walk_r(plan, [1.0], [-1.0], [0.0], trail=[0.5]).r == -1.0
    assert walk_r(plan, [0.2, 0.2], [-0.9, -0.9], [0, 0], trail=[-1.3, -1.3]).stop == -1.0


def test_an_edited_target_keeps_the_distance_trailing():
    plan = to_r(resolve("LONG", 100.0, 95.0, [110.0], BREAKOUT), "LONG", 100.0, 95.0)
    res = walk_r(plan, [1.0, 2.5, 2.4], [0.0, 0.6, 0.9], [0.9, 2.4, 1.0], trail=[np.nan, 1.0, 1.0],
                 overrides={1: Override(exits=(), final=5.0)})
    assert (res.event, res.r) == ("STOP", pytest.approx(1.0))


def test_tracker_scores_the_trailing_stop_on_15_minute_candles():
    record = _rec(management=resolve("LONG", 100.0, 95.0, [110.0], BREAKOUT).to_json())
    ts = pd.date_range("2026-12-27 10:00", periods=6, freq="15min", tz="UTC")
    candles = pd.DataFrame({"timestamp": ts, "open": 100.0, "high": [101, 104, 113, 112, 110, 107],
                            "low": [99, 100, 104, 108, 106, 105], "close": [100.5, 104, 112, 109, 107, 106], "volume": 1.0})
    got = check_signal(record, candles, expire_after_bars=48, hit_tf_ms=900_000, ltf_ms=HOUR,
                       closed_until=ts[-1] + pd.Timedelta("15min"), min_win_r=0.5)
    # Best of the first hour 113 - 7.5 = 105.5, reached by the last candle.
    assert (got.status, got.close_reason, got.closed_at) == ("CLOSED_WIN", "STOP", ts[5])
    assert got.outcome_rr == pytest.approx(1.1)


def test_a_high_from_before_the_signal_moves_no_stop():
    ts = pd.date_range("2026-12-27 10:00", periods=5, freq="15min", tz="UTC")
    candles = pd.DataFrame({"timestamp": ts, "open": 100.0, "high": [106, 101, 101, 101, 101],
                            "low": [99, 99, 99, 99, 97], "close": 100.0, "volume": 1.0})
    plan = resolve("LONG", 100.0, 95.0, [110.0], BREAKOUT).to_json()

    def score(created):
        return check_signal(_rec(management=plan, created_at=created), candles, expire_after_bars=48, hit_tf_ms=900_000,
                            ltf_ms=HOUR, closed_until=ts[-1] + pd.Timedelta("15min"))

    assert score(ts[0].to_pydatetime()).outcome_rr == pytest.approx(-0.3)   # 106 - 7.5 = 98.5
    assert score(pd.Timestamp("2026-12-27 10:04").to_pydatetime()) is None  # 106 may have come first; naive as SQLite


def test_trail_distance_needs_its_width():
    with pytest.raises(ValueError):
        ManagementConfig(trail="distance")


def test_a_stop_trailed_past_the_price_pays_the_price():
    """An hour that ran to +4R and closed at +1R puts the 1.5R trailing stop at
    +2.5R, where the price no longer is: the trade leaves at +1R."""
    path = walk_r(PlanR((), None, False, None, False, None, 1.5), np.array([4.0, 1.2]), np.array([-0.2, 0.8]), np.array([1.0, 1.1]),
                  trail=np.array([2.5, 2.5]))
    assert (path.event, path.at) == ("STOP", 1)
    assert path.r == pytest.approx(1.0) and path.stop == pytest.approx(1.0)
    # A level the price is still above is paid in full.
    path = walk_r(PlanR((), None, False, None, False, None, 1.5), np.array([4.0, 3.2]), np.array([-0.2, 2.0]), np.array([3.0, 2.1]),
                  trail=np.array([2.5, 2.5]))
    assert path.r == pytest.approx(2.5)


def test_stops_resting_before_the_price_came_back_fill_at_their_level():
    # The lock is placed when 1.3R is touched, whatever the bar closes at.
    lock = PlanR((), 3.0, False, (1.3, 0.15), False, None)
    path = walk_r(lock, np.array([1.4, 0.1]), np.array([-0.2, -0.5]), np.array([0.05, -0.4]))
    assert path.event == "STOP" and path.r == pytest.approx(0.15)
    # So is the stop the trader typed, touched within the minute that follows.
    path = walk_r(PlanR((), 3.0, False, None, False, None), np.array([1.0, 1.0]), np.array([0.2, 0.3]), np.array([0.4, 0.5]),
                  overrides={1: Override(stop=0.6)})
    assert path.event == "STOP" and path.r == pytest.approx(0.6)
