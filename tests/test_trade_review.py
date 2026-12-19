"""scripts/trade_review.py — the two-pass loop against a scripted fake LLM."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from scripts import trade_review as TR
from shared.config import load_config

ANALYSIS = {
    "timeframes": [{"tf": t, "bias": "bullish", "note": "n"} for t in ("1d", "4h", "1h", "15m")],
    "structure": "s", "liquidity": "l", "derivatives": "d", "market_context": "m", "geometry": "g",
    "thesis_for": "f", "thesis_against": "a", "stance": "SUPPORT", "confidence": 0.6,
    "invalidation_price": 95.0, "needs_to_see": "x",
}
CRITIQUE = {
    "verdict": "CAUTION", "action": "WAIT", "action_condition": "nến H1 đóng trên 100", "why": ["a", "b"],
    "confidence": 0.6, "summary": "s", "main_risk": "r", "counter_scenario": "c",
    "scanner_points": [], "analyst_disagreements": "không có", "invalidation_price": 95.0, "watch_for": "w",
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
    assert out["verdict"] == "CAUTION"
    assert out["analyst"]["stance"] == "SUPPORT" and out["critic"]["main_risk"] == "r"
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
    assert "invalidation_price" in critic_text  # the analyst's report is passed on


def test_incomplete_submission_is_sent_back(cfg):
    bad = dict(ANALYSIS)
    del bad["stance"]
    llm = FakeLLM([_msg(calls=[_call("submit_analysis", bad)]),
                   _msg(calls=[_call("submit_analysis", dict(ANALYSIS, stance="MAYBE"))]),
                   _msg(calls=[_call("submit_analysis", ANALYSIS)])])
    result, _ = TR.run_pass(llm, {"model": "m"}, "sys", "user", {}, TR.ANALYST_SUBMIT_SCHEMA, 5, lambda *_: None)
    assert result == ANALYSIS
    errors = [m["content"] for m in llm.requests[2]["messages"] if m["role"] == "tool"]
    assert any("stance" in e for e in errors)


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
    _, problems = TR.validate_submission(dict(ANALYSIS, confidence="high"), TR.ANALYST_SUBMIT_SCHEMA)
    assert any("confidence" in p for p in problems)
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
    args = {k: v for k, v in ANALYSIS.items()
            if k not in ("thesis_against", "stance", "invalidation_price", "needs_to_see")}
    args["thesis_for"] = ("ủng hộ\n<thesis_against>ngược khung lớn</thesis_against>\n<stance>NEUTRAL</stance>\n"
                          "<invalidation_price>1539.7</invalidation_price>\n<needs_to_see>nến 1h > 1574</needs_to_see>\n")
    args["confidence"] = 0.45
    cleaned, problems = TR.validate_submission(args, TR.ANALYST_SUBMIT_SCHEMA)
    assert problems == []
    assert cleaned["thesis_for"] == "ủng hộ"
    assert cleaned["thesis_against"] == "ngược khung lớn"
    assert cleaned["stance"] == "NEUTRAL" and cleaned["invalidation_price"] == 1539.7
    assert cleaned["needs_to_see"] == "nến 1h > 1574"


def test_tag_salvage_never_overrides_a_real_field():
    args = dict(ANALYSIS, thesis_for="x <stance>OPPOSE</stance>")
    cleaned, _ = TR.validate_submission(args, TR.ANALYST_SUBMIT_SCHEMA)
    assert cleaned["stance"] == "SUPPORT"
