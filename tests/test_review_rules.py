"""shared/review.py — what the code checks in the reviewer's two answers."""

import copy

import pandas as pd
import pytest

from shared import review as R


def frame(n=20, low=99.0, high=101.0, atr=1.0):
    return pd.DataFrame({"low": [low] * n, "high": [high] * n, "close": [100.0] * n, "atr": [atr] * n})


FRAMES = {"1d": frame(), "4h": frame(), "1h": frame(), "15m": frame(), "btc_4h": frame(low=50000, high=51000, atr=300)}


def obs(side="for_long", price=100.5, bars=(-1,), timeframe="1h"):
    return {"timeframe": timeframe, "bars": list(bars), "price": price, "side": side, "text": "t"}


READ = {"timeframes": [{"timeframe": t, "note": "n"} for t in ("1d", "4h", "1h", "15m")], "decision": "LONG", "lean": "LONG", "conviction": 3,
        "entry_low": 99.5, "entry_high": 100.0, "stop_loss": 98.0, "take_profits": [104.0],
        "observations": [obs(), obs("for_short")]}
NONE = {"timeframes": READ["timeframes"], "decision": "NONE", "lean": "SHORT", "conviction": 2, "would_act_if": "H1 đóng trên 101",
        "entry_low": None, "entry_high": None, "stop_loss": None, "take_profits": None, "observations": READ["observations"]}
REVIEW = {"verdict": "CONFIRM", "comparison": "c", "strengths": [obs()], "risks": [obs()], "main_risk": "none",
          "wrong_if": "w", "wait_for": ""}
TRADE = {"direction": "LONG", "entry": 101.0, "stop_loss": 99.0, "take_profits": [105.0, 107.0]}


def read(**change):
    return {**copy.deepcopy(READ), **change}


def test_a_sound_read_has_no_problems():
    assert not R.check_read(READ, FRAMES) and not R.check_read(NONE, FRAMES)
    short = read(decision="SHORT", lean="SHORT", stop_loss=102.0, take_profits=[95.0])
    assert not R.check_read(short, FRAMES)


@pytest.mark.parametrize("change", [
    {"stop_loss": 99.7}, {"stop_loss": 103.0}, {"take_profits": [99.0]}, {"take_profits": []}, {"entry_low": None},
    {"entry_low": 100.5}, {"decision": "SHORT"}, {"entry_low": 9.95, "entry_high": 10.0, "stop_loss": 9.8},
    {"decision": "NONE", "would_act_if": " "},
])
def test_prices_that_make_no_trade_are_hard_problems(change):
    assert R.check_read(read(**change), FRAMES).hard


def test_both_sides_must_be_argued():
    assert R.check_read(read(observations=[obs(), obs()]), FRAMES).soft


@pytest.mark.parametrize("bad", [obs(price=103), obs(bars=(-21,)), obs(bars=(0,)), obs(bars=()), obs(timeframe="btc_1h"),
                                 obs(timeframe="btc_4h")])
def test_an_observation_must_point_at_a_real_candle(bad):
    problems = R.check_read(read(observations=[*READ["observations"], bad]), FRAMES)
    assert problems.soft and not problems.hard
    assert R.repair_read(read(observations=[*READ["observations"], bad]), FRAMES)["observations"] == READ["observations"]


def test_a_tenth_of_an_atr_is_forgiven():
    assert R.points_at_candle(obs(price=101.1), FRAMES) and not R.points_at_candle(obs(price=101.11), FRAMES)


def test_two_bars_mean_the_stretch_between_them():
    df = frame()
    df.loc[17, "high"] = 110.0  # bar -3
    assert R.points_at_candle(obs(price=109, bars=(-5, -1)), {"1h": df})


def test_confirming_the_opposite_of_ones_own_read_is_a_contradiction():
    short = read(decision="SHORT", lean="SHORT")
    assert R.check_review(REVIEW, short, "LONG", FRAMES).soft
    assert R.repair_review(REVIEW, short, "LONG", FRAMES)["verdict"] == "CAUTION"
    for own in (READ, NONE):
        assert R.repair_review(REVIEW, own, "LONG", FRAMES)["verdict"] == "CONFIRM"
    assert R.repair_review({**REVIEW, "verdict": "REJECT"}, short, "LONG", FRAMES)["verdict"] == "REJECT"


def test_the_lean_is_compared_even_when_standing_aside():
    assert R.lean_relation("LONG", NONE) == "opposite" and R.lean_relation("SHORT", NONE) == "same"


def test_a_decision_and_a_lean_must_agree():
    assert R.check_read(read(lean="SHORT"), FRAMES).hard


def test_caution_must_say_what_to_wait_for():
    caution = {**REVIEW, "verdict": "CAUTION"}
    assert R.check_review(caution, READ, "LONG", FRAMES).hard
    assert not R.check_review({**caution, "wait_for": "H1 đóng trên 101"}, READ, "LONG", FRAMES)


def test_relation():
    assert [R.relation("LONG", r) for r in (READ, read(decision="SHORT", lean="SHORT"), NONE)] == ["same", "opposite", "none"]


def test_the_comparison_is_computed_not_left_to_the_model():
    text = R.compare(TRADE, READ, 100.8)
    assert "cùng hướng" in text
    assert "cao hơn vùng vào của bạn 1.00%" in text and "0.50R" in text  # 101 against 100; 1R = 2
    assert "2.00R" in text and "3.00R" in text and "SL" in text
    inside = R.compare({**TRADE, "entry": 99.8, "stop_loss": 98.0}, READ, 99.8)
    assert "nằm trong vùng vào của bạn" in inside
    assert "ngược hướng" in R.compare(TRADE, read(decision="SHORT", lean="SHORT", stop_loss=102.0, take_profits=[95.0]), 100)
    assert "chưa vào lệnh" in R.compare(TRADE, NONE, 100)


def test_a_coin_that_ran_since_the_daily_close_is_not_a_misread():
    ran = {"1d": frame().assign(close=60.0), "4h": frame(), "1h": frame(), "15m": frame(), "btc_1h": frame().assign(close=9.0)}
    assert not R.check_read(READ, ran)


def test_tiny_prices_are_written_out():
    trade = {"direction": "LONG", "entry": 0.00001234, "stop_loss": 0.0000119, "take_profits": [0.0000132]}
    text = R.compare(trade, NONE, 0.0000123)
    assert "0.0000132 = " in text and "0.0000123," in text and "e-" not in text
    problems = R.check_read(read(observations=[*READ["observations"], obs(price=0.0000123)]), FRAMES)
    assert "0.0000123" in problems.soft[0]
