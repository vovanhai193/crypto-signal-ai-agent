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


READ = {"timeframes": [{"timeframe": t, "note": "n"} for t in ("1d", "4h", "1h", "15m")], "decision": "LONG", "lean": "LONG", "regime": "range",
        "resistance": 100.8, "support": 99.2,
        "entry_low": 99.5, "entry_high": 100.0, "stop_loss": 98.0, "take_profits": [104.0],
        "observations": [obs(), obs("for_short")]}
NONE = {"timeframes": READ["timeframes"], "decision": "NONE", "lean": "SHORT", "regime": "range", "would_act_if": "H1 đóng trên 101",
        "resistance": 100.8, "support": 99.2, "entry_low": 100.5, "entry_high": 101.0, "stop_loss": 102.0, "take_profits": [97.0], "observations": READ["observations"]}
def factors(**effects):
    """The five factors, helping unless said otherwise."""
    return [{**{k: v for k, v in obs().items() if k != "side"}, "factor": name, "effect": effects.get(name, "good")}
            for name in ("path", "trend", "reaction", "stop", "btc")]


REVIEW = {"verdict": "CONFIRM", "comparison": "c", "factors": factors(), "main_risk": "none", "tp1_chance": 45, "sl_chance": 40,
          "wrong_if": "w", "wrong_price": 100.0, "wait_for": ""}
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
    {"decision": "NONE", "would_act_if": " "}, {"decision": "NONE", "would_act_if": "x", "stop_loss": None},
    {"decision": "NONE", "would_act_if": "x", "stop_loss": 103.0},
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
    assert R.check_review(REVIEW, short, TRADE, FRAMES).soft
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
    assert R.check_review(caution, READ, TRADE, FRAMES).hard
    assert not R.check_review({**caution, "wait_for": "H1 đóng trên 101"}, READ, TRADE, FRAMES)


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
    aside = R.compare(TRADE, NONE, 100)
    assert "chưa vào lệnh" in aside and "ngược hướng với phía bạn nghiêng về" in aside
    same_side = R.compare({"direction": "SHORT", "entry": 100.0, "stop_loss": 102.0, "take_profits": [96.0]}, NONE, 100)
    assert "cùng hướng với phía bạn nghiêng về" in same_side and "thấp hơn vùng vào của bạn 0.50% (0.25R)" in same_side


def test_a_coin_that_ran_since_the_daily_close_is_not_a_misread():
    ran = {"1d": frame().assign(close=60.0), "4h": frame(), "1h": frame(), "15m": frame(), "btc_1h": frame().assign(close=9.0)}
    assert not R.check_read(READ, ran)


def test_tiny_prices_are_written_out():
    trade = {"direction": "LONG", "entry": 0.00001234, "stop_loss": 0.0000119, "take_profits": [0.0000132]}
    text = R.compare(trade, NONE, 0.0000123)
    assert "0.0000132 = " in text and "0.0000123," in text and "e-" not in text
    problems = R.check_read(read(observations=[*READ["observations"], obs(price=0.0000123)]), FRAMES)
    assert "0.0000123" in problems.soft[0]


def test_the_nearest_levels_must_be_on_their_side_and_on_the_chart():
    for change in ({"resistance": 99.5}, {"support": 100.5}, {"resistance": 150.0}, {"support": 50.0}, {"resistance": None}):
        problems = R.check_read(read(**change), FRAMES)
        name = next(iter(change))
        assert problems.soft and not problems.hard and name in problems.soft[0]
        assert R.repair_read(read(**change), FRAMES)[name] is None
    assert R.repair_read(READ, FRAMES)["resistance"] == 100.8
    top = {k: df.assign(close=101.0) for k, df in FRAMES.items()}  # nothing above the price: may be left out
    assert not any("resistance" in p for p in R.check_read(read(resistance=None), top).soft)


def test_the_odds_a_trade_needs():
    assert R.breakeven_pct(TRADE) == pytest.approx(100 / 3)  # TP1 at 2R
    short = {"direction": "SHORT", "entry": 100.0, "stop_loss": 101.0, "take_profits": [98.3]}
    assert R.breakeven_pct(short) == pytest.approx(100 / 2.7)


def test_confirming_below_breakeven_is_sent_back_but_never_overruled():
    low = {**REVIEW, "tp1_chance": 25, "factors": factors(path="bad", trend="bad")}
    problems = R.check_review(low, READ, TRADE, FRAMES)
    assert problems.soft and not problems.hard and "33%" in problems.soft[0]
    assert R.repair_review(low, READ, "LONG", FRAMES)["verdict"] == "CONFIRM"
    assert not R.check_review({**low, "verdict": "REJECT"}, READ, TRADE, FRAMES)
    for odd in (0, 0.45, 100):
        assert R.check_review({**REVIEW, "tp1_chance": odd}, READ, TRADE, FRAMES).hard


def test_room_to_the_first_level_in_the_way():
    trade = {"direction": "LONG", "entry": 100.0, "stop_loss": 98.0, "take_profits": [104.0]}
    assert R.barrier_r(trade, READ) == pytest.approx(0.4)
    assert R.barrier_r({**trade, "direction": "SHORT", "stop_loss": 102.0}, READ) == pytest.approx(0.4)
    assert R.barrier_r({**trade, "entry": 101.0}, READ) == 0 and R.barrier_r(trade, read(resistance=None)) is None
    assert "100.8, cách entry 0.40R" in R.compare(trade, READ, 100)


SWEEP = {"direction": "SHORT", "entry": 100.0, "stop_loss": 102.0, "take_profits": [96.6, 94.0], "zone_type": "pool_day+off_d1",
         "invalidation_level": 101.0, "management": {
             "exits": [{"price": 96.6, "fraction": 0.59, "label": "TP1"}], "final": 94.0, "stop_to_entry_after_exit": True,
             "lock_trigger": 97.4, "lock_stop": 99.7, "trail": False, "invalidation_level": 101.0, "invalidation_bars": 4}}


def test_the_plan_of_a_sweep():
    assert R.plan_text(SWEEP, "M15", 24).splitlines() == [
        "- Lệnh dựa trên: đỉnh ngày trước 101 vừa bị quét, giá đã đóng lại",
        "- Thoát sớm nếu nến M15 đóng lại trên 101 trong 4 nến đầu",
        "- Chạm 1.3R thì dời SL về mức khoá +0.15R",
        "- Chốt 59% ở 1.7R (96.6), rồi SL về entry",
        "- Phần còn lại tới 3.0R",
        "- Giữ tối đa 24 giờ",
    ]


def test_the_plan_of_a_pullback_and_of_a_bare_trade():
    trend = {**TRADE, "zone_type": "prior_high+ema50", "management": {
        "exits": [{"price": 105.0, "fraction": 0.5, "label": "TP1"}], "final": 107.0, "stop_to_entry_after_exit": True, "trail": True}}
    text = R.plan_text(trend, "H1", 24)
    assert "giá hồi về đỉnh sóng trước, EMA50 H1" in text and "3.0R, SL kéo theo swing H1" in text
    assert "Đóng hết ở 2.0R" in R.plan_text({**TRADE, "management": {"exits": [], "final": 105.0}}, "H1", 24)
    assert R.plan_text(TRADE, "", None) == ""
    runner = R.plan_text({**TRADE, "management": {"exits": [], "final": None, "trail_distance": 3.0}}, "H1", 48)
    assert runner.splitlines() == ["- Không đặt TP (3.0R chỉ là mốc tham khảo): SL luôn dời theo, cách giá tốt nhất 1.5R",
                                   "- Giữ tối đa 48 giờ"]


# --- the factors behind the chance -----------------------------------------------------

def judged(chance=45, frames=FRAMES, drop=(), **effects):
    return R.check_review({**REVIEW, "tp1_chance": chance, "verdict": "REJECT",
                           "factors": [f for f in factors(**effects) if f["factor"] not in drop]}, READ, TRADE, frames)


def test_the_chance_must_follow_the_factors():  # 33% by the distances alone
    bad = dict(path="bad", trend="bad", reaction="bad", stop="bad")
    assert not judged(20, **bad) and not judged(45)
    assert "mức xuất phát là 33%" in judged(45, **bad).soft[0] and judged(20).soft
    split = dict(path="bad", trend="bad", btc="neutral")
    assert not judged(20, **split) and not judged(45, **split)


def test_every_factor_is_judged_once_and_on_evidence():
    assert "đúng một dòng" in judged(drop=("path",)).hard[0]
    twice = {**REVIEW, "factors": [*factors(), factors()[0]]}
    assert R.check_review(twice, READ, TRADE, FRAMES).hard
    without_btc = {k: v for k, v in FRAMES.items() if not k.startswith("btc_")}
    assert not judged(drop=("btc",), frames=without_btc)          # BTC itself has no BTC table
    bare = [{"factor": f["factor"], "effect": f["effect"], "text": "t"} if f["factor"] in ("trend", "btc") else f
            for f in factors(btc="neutral")]
    answer = {**REVIEW, "factors": bare[::-1]}
    problems = R.check_review(answer, READ, TRADE, FRAMES)
    assert not problems.hard and [p.split(":")[0] for p in problems.soft] == ["factors.trend"]
    assert [f["factor"] for f in R.repair_review(answer, READ, "LONG", FRAMES)["factors"]] == ["path", "reaction", "stop", "btc"]


def test_both_chances_can_be_true_at_once():
    assert not judged(60) and "không được quá 100" in judged(61).hard[0]
    assert R.check_review({**REVIEW, "sl_chance": 0}, READ, TRADE, FRAMES).hard


def test_the_reviewer_is_given_where_to_start_from():
    assert "Mức xuất phát của tp1_chance: 33%" in R.compare(TRADE, READ, 100.8)
