"""scripts/trade_review.py — the two-pass loop against a scripted fake LLM."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from scripts import trade_review as TR
from shared.config import load_config

from shared.review_rubric import KEYS

# 2 on every criterion except entry_price 1 and volume_profile without data.
SCORES = {k: {"score": 2, "note": f"n {k}"} for k in KEYS} | {
    "entry_price": {"score": 1, "note": "giữa vùng"}, "volume_profile": {"score": -1, "note": ""}}
ANALYSIS = {
    "timeframes": [{"tf": t, "bias": "bullish", "note": "n"} for t in ("1d", "4h", "1h", "15m")],
    "trade_type": "pullback", "criteria": SCORES, "thesis_for": "f", "thesis_against": "a",
}
CRITIQUE = {
    "adjustments": [{"key": "sl_sweep", "score": 0, "note": "đáy bằng nhau 97.9 ngay dưới SL",
                     "evidence": "equal_levels_1h low 97.9 x3"}],
    "conclusion": "Vùng tốt nhưng SL dễ bị quét.", "wait_condition": "nến H1 đóng trên 100",
    "counter_scenario": "c", "scanner_points": [], "analyst_disagreements": "không có",
}
SIGNAL = {"id": 7, "symbol": "ETH/USDT:USDT", "direction": "LONG", "entry": 100.0, "stop_loss": 98.0,
          "take_profits": [104.0], "method": "trend-pullback", "htf": "4h", "ltf": "1h", "confidence": 0.7,
          "reasons": ["LÝ_DO_BÍ_MẬT chạm OB H4"], "quality_tier": "standard", "created_at": "2026-12-19T10:00:00+00:00"}


def _call(name, args, i=0):
    raw = args if isinstance(args, str) else json.dumps(args)
    fn = SimpleNamespace(name=name, arguments=raw)
    return SimpleNamespace(id=f"c{i}", function=fn, model_dump=lambda: {"id": f"c{i}", "type": "function",
                                                                        "function": {"name": name, "arguments": raw}})


def _msg(content=None, calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=calls))],
                           model="fake/model", usage=None)


class FakeLLM:
    """Replies in order; records every request."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return self.replies.pop(0)


@pytest.fixture
def cfg():
    return load_config()


@pytest.fixture(autouse=True)
def _stub_tools(monkeypatch):
    monkeypatch.setattr(TR, "make_review_tool_fns", lambda ctx: {"get_key_levels": lambda: {"above": [], "below": []}})


def test_two_passes_produce_a_review(cfg):
    llm = FakeLLM([
        _msg(calls=[_call("get_key_levels", {})]),
        _msg(calls=[_call("submit_analysis", ANALYSIS)]),
        _msg(calls=[_call("submit_review", CRITIQUE)]),
    ])
    out = TR.review_signal(SIGNAL, cfg, llm, exchange=None, out=lambda *_: None)
    # 12 known: 10×2 + entry_price 1 + sl_sweep 0 (critic) = 21/24 = 87.5% -> CONFIRM, capped by sl_sweep = 0
    assert out["score"] == {"points": 21, "max_points": 24, "pct": 87.5, "unknown": 1, "verdict": "CAUTION",
                            "capped_by": ["sl_sweep"], "rejected_by": []}
    assert out["verdict"] == "CAUTION"
    assert out["criteria"]["sl_sweep"] == {"score": 0, "note": "đáy bằng nhau 97.9 ngay dưới SL", "by": "critic"}
    assert out["criteria"]["volume_profile"]["score"] is None and out["criteria"]["htf_trend"]["by"] == "analyst"
    assert out["analyst_model"] == out["critic_model"] == "fake/model"
    # pass models come from config
    assert llm.requests[0]["model"] == cfg.reviewer.analyst_model
    assert llm.requests[2]["model"] == cfg.reviewer.critic_model


def test_analyst_is_blind_and_critic_sees_everything(cfg):
    llm = FakeLLM([_msg(calls=[_call("submit_analysis", ANALYSIS)]),
                   _msg(calls=[_call("submit_review", CRITIQUE)])])
    TR.review_signal(SIGNAL, cfg, llm, exchange=None, out=lambda *_: None)
    analyst_user = llm.requests[0]["messages"][1]["content"]
    critic_text = json.dumps(llm.requests[1]["messages"], ensure_ascii=False)
    for secret in ("LÝ_DO_BÍ_MẬT", "trend-pullback", "0.7", "standard"):
        assert secret not in analyst_user
    assert "ETH/USDT:USDT" in analyst_user and "LONG" in analyst_user
    assert "LÝ_DO_BÍ_MẬT" in critic_text and "trend-pullback" in critic_text
    assert "thesis_against" in critic_text and "n htf_trend" in critic_text  # the analyst's scores are passed on


def test_incomplete_submission_is_sent_back(cfg):
    missing = dict(ANALYSIS, criteria={k: v for k, v in SCORES.items() if k != "momentum"})
    bad_score = dict(ANALYSIS, criteria=SCORES | {"reaction": {"score": 3, "note": "x"}})
    llm = FakeLLM([_msg(calls=[_call("submit_analysis", missing)]),
                   _msg(calls=[_call("submit_analysis", bad_score)]),
                   _msg(calls=[_call("submit_analysis", ANALYSIS)])])
    result, _ = TR.run_pass(llm, {"model": "m"}, "sys", "user", {}, TR.ANALYST_SUBMIT_SCHEMA, 5, lambda *_: None)
    assert result == ANALYSIS
    errors = [m["content"] for m in llm.requests[2]["messages"] if m["role"] == "tool"]
    assert any("criteria.momentum (thiếu)" in e for e in errors) and any("criteria.reaction.score" in e for e in errors)


def test_text_without_submit_is_nudged_then_fails(cfg):
    llm = FakeLLM([_msg("đang nghĩ"), _msg("vẫn nghĩ"), _msg("hết")])
    result, _ = TR.run_pass(llm, {"model": "m"}, "sys", "user", {}, TR.ANALYST_SUBMIT_SCHEMA, 10, lambda *_: None)
    assert result is None
    assert len(llm.requests) == TR.MAX_SUBMIT_NUDGES + 1


def test_failed_analyst_raises(cfg):
    llm = FakeLLM([_msg("a"), _msg("b"), _msg("c")])
    with pytest.raises(TR.ReviewFailed):
        TR.review_signal(SIGNAL, cfg, llm, exchange=None, out=lambda *_: None)


def test_retry_then_failed_payload(cfg, monkeypatch):
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise TimeoutError("slow")

    monkeypatch.setattr(TR, "review_signal", boom)
    out = TR._review_with_retry(SIGNAL, cfg, None, None, lambda *_: None)
    assert out == {"verdict": "FAILED", "error": "TimeoutError: slow"}
    assert len(calls) == 2


def test_pending_filters_reviewed_closed_and_old():
    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    fresh = (now - timedelta(minutes=10)).isoformat()
    old = (now - timedelta(minutes=200)).isoformat()
    sigs = [
        {"id": 1, "created_at": fresh, "review_verdict": None, "status": "ACTIVE"},
        {"id": 2, "created_at": fresh, "review_verdict": "CONFIRM", "status": "ACTIVE"},
        {"id": 3, "created_at": old, "review_verdict": None, "status": "ACTIVE"},
        {"id": 4, "created_at": "garbage", "review_verdict": None},
        {"id": 5, "created_at": (now - timedelta(minutes=5)).replace(tzinfo=None).isoformat()},
    ]
    assert [s["id"] for s in TR.pending(sigs, 90, now)] == [1, 5]


def test_fallback_models_go_to_openrouter():
    assert TR._model_kwargs("a", []) == {"model": "a"}
    assert TR._model_kwargs("a", ["b"])["extra_body"] == {"models": ["a", "b"]}
    assert TR._model_kwargs("a", [], 8000, "low")["extra_body"] == {"reasoning": {"effort": "low"}}


def test_review_passes_cap_reasoning_from_config(cfg):
    llm = FakeLLM([_msg(calls=[_call("submit_analysis", ANALYSIS)]), _msg(calls=[_call("submit_review", CRITIQUE)])])
    TR.review_signal(SIGNAL, cfg, llm, exchange=None, out=lambda *_: None)
    for request in llm.requests:
        assert request["extra_body"]["reasoning"] == {"effort": cfg.reviewer.reasoning_effort}
        assert request["max_tokens"] == cfg.reviewer.max_output_tokens


def test_stringified_json_array_is_decoded():
    args = dict(ANALYSIS, timeframes=json.dumps(ANALYSIS["timeframes"]))
    cleaned, problems = TR.validate_submission(args, TR.ANALYST_SUBMIT_SCHEMA)
    assert problems == [] and cleaned["timeframes"] == ANALYSIS["timeframes"]


def test_broken_nested_items_are_reported():
    # Seen live: a model sent timeframes as a string with a malformed item.
    broken = '[{"tf":"1d","bias":"bearish","note":"x"},{"4h","bias":"bullish"}]'
    _, problems = TR.validate_submission(dict(ANALYSIS, timeframes=broken), TR.ANALYST_SUBMIT_SCHEMA)
    assert problems and "timeframes" in problems[0]
    items = [{"tf": "1d", "bias": "up", "note": "x"}] + ANALYSIS["timeframes"][1:]
    _, problems = TR.validate_submission(dict(ANALYSIS, timeframes=items), TR.ANALYST_SUBMIT_SCHEMA)
    assert any("timeframes[0].bias" in p for p in problems)
    _, problems = TR.validate_submission(dict(ANALYSIS, trade_type="scalp"), TR.ANALYST_SUBMIT_SCHEMA)
    assert any("trade_type" in p for p in problems)
    _, problems = TR.validate_submission(dict(ANALYSIS, timeframes=ANALYSIS["timeframes"][:2]),
                                         TR.ANALYST_SUBMIT_SCHEMA)
    assert any("ít nhất 4" in p for p in problems)


@pytest.mark.parametrize("status", [429, 402])
def test_account_level_refusal_stops_without_failed(cfg, monkeypatch, status):
    import httpx
    from openai import APIStatusError, RateLimitError

    resp = httpx.Response(status, request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"))
    cls = RateLimitError if status == 429 else APIStatusError
    calls = []

    def refuse(*a, **k):
        calls.append(1)
        raise cls("quota", response=resp, body=None)

    monkeypatch.setattr(TR, "review_signal", refuse)
    with pytest.raises(TR.StopRun):
        TR._review_with_retry(SIGNAL, cfg, None, None, lambda *_: None)
    assert len(calls) == 1  # no retry, no FAILED payload


def test_cron_run_stops_and_posts_nothing_on_quota(cfg, monkeypatch):
    posted = []
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(TR, "load_config", lambda: cfg)
    monkeypatch.setattr(TR, "pending", lambda signals, *a: signals)
    monkeypatch.setattr(TR, "_post_review", lambda *a: posted.append(a))
    monkeypatch.setattr(TR, "_review_with_retry", lambda *a: (_ for _ in ()).throw(TR.StopRun("429")))

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [dict(SIGNAL, id=1), dict(SIGNAL, id=2)]

    monkeypatch.setattr(TR.httpx, "get", lambda *a, **k: Resp())
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: None)
    assert TR.main([]) == 1
    assert posted == []


def test_fields_written_as_tags_inside_a_string_are_recovered():
    # Seen live with claude-haiku-5.5: trailing fields as <tag>value</tag> text in another field.
    args = {k: v for k, v in CRITIQUE.items() if k not in ("analyst_disagreements", "wait_condition")}
    args["counter_scenario"] = ("ngược\n<wait_condition>nến 1h > 1574</wait_condition>\n"
                                "<analyst_disagreements>không có</analyst_disagreements>\n")
    cleaned, problems = TR.validate_submission(args, TR.CRITIC_SUBMIT_SCHEMA)
    assert problems == []
    assert cleaned["counter_scenario"] == "ngược"
    assert cleaned["wait_condition"] == "nến 1h > 1574" and cleaned["analyst_disagreements"] == "không có"


def test_tag_salvage_never_overrides_a_real_field():
    args = dict(ANALYSIS, thesis_for="x <thesis_against>khác</thesis_against>")
    cleaned, _ = TR.validate_submission(args, TR.ANALYST_SUBMIT_SCHEMA)
    assert cleaned["thesis_against"] == "a"


def _raise_flow(cfg, critic_turns):
    analysis = dict(ANALYSIS, criteria=dict(SCORES, entry_zone={"score": 1, "note": "vùng tạm"}))
    llm = FakeLLM([_msg(calls=[_call("submit_analysis", analysis)]), *critic_turns])
    return llm, TR.review_signal(SIGNAL, cfg, llm, exchange=None, out=lambda *_: None)


RAISE = {"key": "entry_zone", "score": 2, "note": "OB H4 mạnh", "evidence": "scanner nói chạm OB H4"}


def test_critic_raise_without_tool_data_is_sent_back_then_dropped(cfg):
    critique = dict(CRITIQUE, adjustments=[RAISE])
    llm, out = _raise_flow(cfg, [_msg(calls=[_call("submit_review", critique, 1)]),
                                 _msg(calls=[_call("submit_review", critique, 2)])])
    # first submission answered with an error naming the criterion, second taken as is
    sent_back = [m for m in llm.requests[-1]["messages"] if m["role"] == "tool"]
    assert "entry_zone" in sent_back[-1]["content"]
    item = out["criteria"]["entry_zone"]
    assert item["score"] == 1 and item["by"] == "analyst" and item["critic_raise_dropped"]["score"] == 2


def test_critic_raise_citing_a_number_it_fetched_counts(cfg, monkeypatch):
    monkeypatch.setattr(TR, "make_review_tool_fns",
                        lambda ctx: {"get_entry_setup": lambda: {"zones": [{"low": 99.12, "high": 99.87}]}})
    good = dict(RAISE, evidence="get_entry_setup: OB H4 99.12–99.87, entry nằm trong vùng")
    _, out = _raise_flow(cfg, [_msg(calls=[_call("get_entry_setup", {}, 1)]),
                               _msg(calls=[_call("submit_review", dict(CRITIQUE, adjustments=[good]), 2)])])
    assert out["criteria"]["entry_zone"]["score"] == 2 and out["criteria"]["entry_zone"]["by"] == "critic"


def test_lowering_needs_no_tool_data(cfg):
    lower = {"key": "momentum", "score": 0, "note": "đuối", "evidence": "nhìn yếu"}
    _, out = _raise_flow(cfg, [_msg(calls=[_call("submit_review", dict(CRITIQUE, adjustments=[lower]), 1)])])
    assert out["criteria"]["momentum"]["score"] == 0
