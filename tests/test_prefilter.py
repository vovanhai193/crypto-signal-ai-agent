"""scripts/prefilter.py: a coin that fails a mandatory condition is dropped by
code, without asking the model."""

import copy

import pytest

import scripts.local_run as local_run
from scripts.prefilter import code_decision, comparison, first_failure, shadow_payload
from shared.config import load_config
from shared.schemas import ShadowSetupPayload, SkipReason
from toolkit.strategies import STRATEGIES, get_strategy

CFG = load_config()
TREND, SWEEP, BREAK = (CFG.resolve_method(m) for m in ("trend-pullback", "liquidity-sweep", "breakout-volume"))

TREND_SNAP = {
    "symbol": "ENA/USDT:USDT",
    "timeframes": {"ltf": {"last_close": 100.0, "ema_slow": 98.0, "last_closed_ts": 1_700_000_000}},
    "setup_geometry": {"direction": "LONG", "entry_reference": 100.0, "stop_loss": 96.0, "sl_distance_atr": 2.0,
                       "tp_plan": {"take_profits": [106.0, 110.0], "rr": 2.5}, "setup_zone": {"zone_type": "ema50"}},
    "review": {"checks": {k: True for k in ("trend_strength", "pullback_age", "setup_zone", "pullback_depth", "confirmation",
                                            "near_zone", "volatility", "not_crowded", "clear_of_d1_zone")},
               "high_q": {"passed": False}, "ob_fib": {"in_zone": True}},
}
M15 = 900_000
SWEEP_SNAP = {
    "symbol": "TAO/USDT:USDT",
    "trigger_15m": {"last_closed_ts": 1_700_000_000_000, "choch": {
        "confirmed": True, "confirm_bar_ts": 1_700_000_000_000 - M15, "closed_back_beyond_pool": False}},
    "sweep_geometry": {"direction": "SHORT", "entry_reference": 100.0, "stop_loss": 103.0, "sl_distance_atr": 1.5,
                       "valid_geometry": True, "take_profits": [94.9], "targets": [{"level": 92.0}, {"level": 95.0}],
                       "candle_ts": 1_700_000_000},
    "review": {"checks": {k: True for k in ("no_close_back", "sweep_volume", "internal_fvg", "confidence", "weekday")},
               "confidence": {"score": 0.55}, "invalidation_level": 102.0, "pool_kind": "day",
               "high_q": {"passed": False}},
}


def snap(base, *failed, **changes):
    s = copy.deepcopy(base)
    for name in failed:
        s["review"]["checks"][name] = False
    for path, value in changes.items():
        *keys, last = path.split("__")
        node = s
        for k in keys:
            node = node[k]
        node[last] = value
    return s


def failure(snapshot, method=TREND):
    return first_failure(snapshot, get_strategy(method.name))


def test_the_first_failed_condition_in_the_skills_order_names_the_reason():
    assert failure(snap(TREND_SNAP)) is None
    assert failure(snap(TREND_SNAP, "volatility", "confirmation")) == ("confirmation", SkipReason.NO_CONFIRMATION)
    assert failure(snap(SWEEP_SNAP, "weekday", "sweep_volume"), SWEEP) == ("sweep_volume", SkipReason.WEAK_SWEEP)
    assert failure(snap(SWEEP_SNAP, "weekday", "internal_fvg"), SWEEP) == ("internal_fvg", SkipReason.NO_INTERNAL_FVG)


def test_what_code_cannot_judge_goes_to_the_model():
    assert failure({"error": "timeout"}) is None
    assert failure(snap(TREND_SNAP, review=None)) is None
    assert failure(snap(TREND_SNAP, "brand_new_check", "confirmation")) is None
    assert failure(snap(TREND_SNAP, review__checks__confirmation=None)) is None
    assert failure({"breakout": {"checks": {"volume": False}}}, BREAK) is None


@pytest.mark.parametrize("name", ["trend-pullback", "liquidity-sweep"])
def test_the_table_is_the_one_the_skill_teaches(name):
    skill = open(f".claude/skills/{name}/SKILL.md").read()
    for check, reason in STRATEGIES[name].skip_reasons:
        assert f"`{SkipReason(reason).value}`" in skill and check in skill


def shadow(snapshot, method, reason=SkipReason.NO_CONFIRMATION):
    payload = shadow_payload(snapshot, get_strategy(method.name), CFG, method, "confirmation", reason)
    return payload and ShadowSetupPayload.model_validate(payload)


def test_the_dropped_setup_is_scored_with_the_snapshots_own_numbers():
    s = shadow(snap(TREND_SNAP, "confirmation"), TREND)
    assert (s.symbol, s.direction.value, s.entry, s.stop_loss, s.take_profits) == ("ENA/USDT:USDT", "LONG", 100.0, 96.0, [106.0, 110.0])
    assert (s.method, s.htf, s.ltf, s.candle_ts, s.model) == ("trend-pullback", "4h", "1h", 1_700_000_000, None)
    assert (s.skip_reason, s.quality_tier) == (SkipReason.NO_CONFIRMATION, "standard")
    s = shadow(snap(SWEEP_SNAP, "sweep_volume"), SWEEP, SkipReason.WEAK_SWEEP)
    assert (s.entry, s.stop_loss, s.take_profits, s.confidence) == (100.0, 103.0, [94.9], 0.55)
    assert (s.htf, s.ltf, s.invalidation_level) == ("4h", "15m", 102.0)


def test_without_a_target_a_sweep_uses_the_nearest_pool():
    assert shadow(snap(SWEEP_SNAP, sweep_geometry__take_profits=None), SWEEP).take_profits == [95.0]


def test_a_level_price_already_crossed_would_end_the_shadow_at_once():
    assert shadow(snap(SWEEP_SNAP, review__invalidation_level=99.0), SWEEP).invalidation_level is None


@pytest.mark.parametrize("snapshot,method", [
    (snap(TREND_SNAP, setup_geometry__tp_plan=None), TREND),
    (snap(TREND_SNAP, setup_geometry__stop_loss=None), TREND),
    (snap(TREND_SNAP, timeframes__ltf__ema_slow=101.0), TREND),
    (snap(SWEEP_SNAP, sweep_geometry__valid_geometry=False), SWEEP),
    (snap(SWEEP_SNAP, trigger_15m__choch__confirmed=False), SWEEP),
    (snap(SWEEP_SNAP, trigger_15m__choch__confirm_bar_ts=1_700_000_000_000 - 2 * M15), SWEEP),
    (snap(SWEEP_SNAP, sweep_geometry__take_profits=None, sweep_geometry__targets=[]), SWEEP),
])
def test_no_concrete_setup_leaves_no_shadow(snapshot, method):
    assert shadow(snapshot, method) is None


BREAK_SNAP = {"symbol": "X", "breakout": {"checks": {"volume": True}}, "geometry": {
    "direction": "LONG", "entry_reference": 10.0, "stop_loss": 9.0, "take_profits": [12.0], "sl_distance_atr": 2.0,
    "candle_ts": 1_700_000_000}}


def test_what_code_alone_would_do_with_a_coin_that_passes():
    def decide(s, m):
        return code_decision(s, get_strategy(m.name), CFG)["decision"]
    assert decide(snap(TREND_SNAP), TREND) == decide(snap(SWEEP_SNAP), SWEEP) == decide(BREAK_SNAP, BREAK) == "SEND"
    assert decide(snap(TREND_SNAP, setup_geometry__sl_distance_atr=3.6), TREND) == "sl_out_of_range"
    assert decide(snap(SWEEP_SNAP, sweep_geometry__sl_distance_atr=0.4), SWEEP) == "sl_out_of_range"
    assert decide(snap(TREND_SNAP, setup_geometry__tp_plan=None), TREND) == "NO_SETUP"
    assert decide(BREAK_SNAP | {"breakout": {"checks": {"volume": False}}}, BREAK) == "NO_SETUP"
    assert decide(BREAK_SNAP | {"breakout": None, "geometry": None}, BREAK) == "NO_SETUP"


def test_the_comparison_sets_the_models_choice_beside_the_codes():
    code = {"decision": "SEND", "entry": 1.0}
    sent = {"entry": 1.0, "stop_loss": 0.9, "take_profits": [1.2], "confidence": 0.6, "reasons": ["x"]}
    assert comparison("A", "m", code, [("record_shadow_setup", {"skip_reason": "other"}), ("emit_signal", sent)]) == {
        "symbol": "A", "method": "m", "code": code,
        "ai": {"decision": "SEND", "entry": 1.0, "stop_loss": 0.9, "take_profits": [1.2], "confidence": 0.6}}
    assert comparison("A", "m", code, [("record_shadow_setup", {"skip_reason": "other"})])["ai"]["decision"] == "other"
    assert comparison("A", "m", code, [("get_market_snapshot", {})])["ai"]["decision"] == "NO_SETUP"


@pytest.fixture
def world(monkeypatch):
    """run() on one coin, with the snapshot of the test's choice."""
    for key in ("OPENROUTER_API_KEY", "SIGNAL_API_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.setenv(key, "x")
    w = type("World", (), {})()
    w.cfg, w.asked, w.shadows, w.no_setup, w.printed = CFG.model_copy(deep=True), [], [], [], []
    monkeypatch.setattr(local_run, "load_config", lambda: w.cfg)
    monkeypatch.setattr(local_run, "check_openrouter_usage", lambda key: {"error": "skip"})
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: object())
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    monkeypatch.setattr(local_run, "get_market_snapshot_tool", lambda symbol, **k: w.snapshot)
    monkeypatch.setattr(local_run, "record_shadow_setup_tool",
                        lambda payload, **k: w.shadows.append(payload) or {"status_code": 201, "body": {"id": 1}})
    monkeypatch.setattr(local_run, "log_no_setup_tool", lambda *a, **k: w.no_setup.append((a, k)) or {})
    monkeypatch.setattr(local_run, "emit_signal_tool", lambda payload, **k: {"status_code": 201})

    def analyze(symbol, dry_run, cfg, client, tool_fns, *a, **k):
        w.asked.append(symbol)
        tool_fns["emit_signal"](entry=100.0)
    monkeypatch.setattr(local_run, "_analyze_symbol", analyze)
    monkeypatch.setattr("builtins.print", lambda *a, **k: w.printed.append(" ".join(map(str, a))))
    w.run = lambda dry=False: local_run.run("ENA/USDT:USDT", dry)
    return w


def test_a_failing_coin_never_reaches_the_model(world):
    world.snapshot = snap(TREND_SNAP, "confirmation")
    world.run()
    [shadow] = world.shadows
    assert world.asked == [] and (shadow["skip_reason"], shadow["fib_zone"], shadow["zone_type"]) == ("no_confirmation", True, "ema50")
    [(args, kwargs)] = world.no_setup
    assert args[:2] == ("ENA/USDT:USDT", "trend-pullback") and "confirmation" in args[2] and kwargs["model"] is None


def test_a_passing_coin_is_analysed_and_compared(world):
    world.snapshot = snap(TREND_SNAP)
    world.run()
    assert world.asked == ["ENA/USDT:USDT"] and world.shadows == [] and world.no_setup == []
    assert '"code": {"decision": "SEND"' in "\n".join(world.printed)


def test_switched_off_or_without_facts_the_model_is_asked(world):
    world.snapshot = snap(TREND_SNAP, "confirmation")
    world.cfg.agent.prefilter = False
    world.run()
    world.cfg.agent.prefilter = True
    world.snapshot = {"error": "timeout"}
    world.run()
    assert len(world.asked) == 2 and world.shadows == []


def test_a_broken_comparison_never_costs_a_signal(world, monkeypatch):
    world.snapshot = snap(TREND_SNAP)
    monkeypatch.setattr(local_run, "code_decision", lambda *a: 1 / 0)
    world.run()
    assert world.asked == ["ENA/USDT:USDT"]
