"""scripts/chart_review.py — the two questions, against a scripted fake LLM."""

import json
from types import SimpleNamespace

import httpx
import openai
import pytest

from scripts import chart_review as C
from shared.config import load_config
from tests.test_review_rules import NONE, READ, REVIEW, frame, obs

SIGNAL = {"id": 7, "symbol": "ETH/USDT:USDT", "direction": "LONG", "entry": 100.0, "stop_loss": 98.0,
          "take_profits": [104.0], "method": "trend-pullback", "htf": "4h", "ltf": "1h", "confidence": 0.7,
          "reasons": ["LÝ_DO_BÍ_MẬT"], "quality_tier": "high_q", "created_at": "2026-12-19T10:00:00+00:00"}


def reply(name=None, args=None, content=None, cost=0.001):
    calls = None
    if name:
        raw = args if isinstance(args, str) else json.dumps(args)
        calls = [SimpleNamespace(id="c", function=SimpleNamespace(name=name, arguments=raw), model_dump=lambda: {
            "id": "c", "type": "function", "function": {"name": name, "arguments": raw}})]
    usage = SimpleNamespace(model_dump=lambda: {"cost": cost, "completion_tokens": 10})
    return SimpleNamespace(model="fake/model", usage=usage, choices=[
        SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=content, tool_calls=calls))])


class LLM:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs, default=str)))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def fetched(monkeypatch):
    seen = []

    def fake(exchange, symbol, timeframe, bars, at):
        seen.append((symbol, timeframe, bars, at.isoformat()))
        df = frame(bars)
        return df.assign(open=100.0, volume=1.0)

    monkeypatch.setattr(C, "closed_candles", fake)
    return seen


def go(llm, signal=SIGNAL):
    return C.review_signal(signal, load_config(), llm, exchange=None, out=lambda *_: None)


def test_a_review(fetched):
    llm = LLM(reply("submit_read", READ), reply("submit_review", REVIEW))
    out = go(llm)
    assert out["verdict"] == "CONFIRM" and out["version"] == 3 and out["relation"] == "same"
    assert out["read"]["decision"] == "LONG" and out["model"] == "fake/model"
    assert out["cost_usd"] == pytest.approx(0.002)
    assert {at for *_, at in fetched} == {"2026-12-19T10:00:00+00:00"}
    assert {(s, t) for s, t, *_ in fetched} >= {("ETH/USDT:USDT", "15m"), ("BTC/USDT:USDT", "4h")}


def test_the_first_question_is_blind_and_the_second_hides_the_scanner(fetched):
    llm = LLM(reply("submit_read", READ), reply("submit_review", REVIEW))
    go(llm)
    first, second = (json.dumps(r, ensure_ascii=False) for r in llm.requests)
    for word in ("ETH", "submit_review", "scanner", "tín hiệu", "trend-pullback", "LÝ_DO_BÍ_MẬT"):
        assert word not in first, word
    assert "ETH" in second and "submit_review" in second and "100" in second
    for word in ("LÝ_DO_BÍ_MẬT", "0.7\"", "high_q", "trend-pullback"):
        assert word not in second, word


def test_the_plan_is_shown_only_with_the_trade(fetched):
    plan = {"exits": [], "final": 104.0, "stop_to_entry_after_exit": True, "trail": True}
    llm = LLM(reply("submit_read", READ), reply("submit_review", REVIEW))
    out = go(llm, {**SIGNAL, "management": plan, "zone_type": "ema50"})
    first, second = llm.requests[0]["messages"], llm.requests[1]["messages"][-1]["content"]
    assert "EMA50" not in json.dumps(first) and "Giữ tối đa" not in json.dumps(first, ensure_ascii=False)
    assert "giá hồi về EMA50 H1" in second and "Đóng hết ở 2.0R" in second and "Giữ tối đa 24 giờ" in second
    assert out["breakeven_pct"] == 33.3 and out["barrier_r"] == 0.4


def test_a_confirm_against_its_own_odds_is_asked_about_once(fetched):
    low = {**REVIEW, "tp1_chance": 20}
    llm = LLM(reply("submit_read", READ), reply("submit_review", low), reply("submit_review", {**low, "verdict": "REJECT"}))
    out = go(llm)
    assert out["verdict"] == "REJECT" and out["resubmits"] == 1
    assert "33%" in llm.requests[2]["messages"][-1]["content"]


def test_btc_itself_gets_no_btc_table(fetched):
    go(LLM(reply("submit_read", READ), reply("submit_review", REVIEW)), {**SIGNAL, "symbol": "BTC/USDT:USDT"})
    assert len(fetched) == 4


def test_a_wrong_candle_is_sent_back_once_then_dropped(fetched):
    bad = {**READ, "observations": [*READ["observations"], obs(price=500)]}
    llm = LLM(reply("submit_read", bad), reply("submit_read", bad), reply("submit_review", REVIEW))
    out = go(llm)
    assert len(out["read"]["observations"]) == 2 and out["resubmits"] == 1
    assert "500" in json.dumps(llm.requests[1]["messages"][-1])


def test_a_contradiction_that_stays_becomes_caution(fetched):
    short = {**READ, "decision": "SHORT", "lean": "SHORT", "stop_loss": 102.0, "take_profits": [95.0]}
    out = go(LLM(reply("submit_read", short), reply("submit_review", REVIEW), reply("submit_review", REVIEW)))
    assert out["verdict"] == "CAUTION" and out["relation"] == "opposite"


def test_no_trade_is_a_normal_answer(fetched):
    out = go(LLM(reply("submit_read", NONE), reply("submit_review", {**REVIEW, "wait_for": None})))
    assert out["relation"] == "none" and out["lean_relation"] == "opposite" and out["verdict"] == "CONFIRM" and out["review"]["wait_for"] == ""


def test_a_model_that_cannot_submit_is_replaced_once(fetched):
    llm = LLM(reply(content="..."), reply("submit_read", "{bad"), reply("submit_read", READ), reply("submit_review", REVIEW))
    go(llm)
    assert llm.requests[0]["model"] != llm.requests[2]["model"]
    assert len(llm.requests[2]["messages"]) == 2  # a fresh conversation
    with pytest.raises(C.ReviewFailed):
        go(LLM(*[reply(content="...")] * 4))


def test_an_exhausted_account_stops_the_run(fetched):
    response = httpx.Response(402, request=httpx.Request("POST", "http://x"))
    with pytest.raises(C.StopRun):
        go(LLM(*[openai.APIStatusError("no credit", response=response, body=None)] * 2))


def rate_limited():
    response = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("busy", response=response, body=None)


def test_a_rate_limit_on_one_model_is_answered_by_the_other(fetched):
    out = go(LLM(rate_limited(), reply("submit_read", READ), reply("submit_review", REVIEW)))
    assert out["verdict"] == "CONFIRM"
    with pytest.raises(C.StopRun):
        go(LLM(rate_limited(), rate_limited()))


def test_an_answer_already_paid_for_is_not_asked_for_again_every_run(fetched):
    """One model answered badly, the other was refused: FAILED, not a stop."""
    with pytest.raises(C.ReviewFailed):
        go(LLM(reply(content="..."), reply(content="..."), rate_limited()))


def test_tiny_prices_reach_the_model_written_out(fetched):
    tiny = {**SIGNAL, "entry": 0.00001234, "stop_loss": 0.0000119, "take_profits": [0.0000132]}
    text = C.trade_text(tiny, READ | {"decision": "NONE"}, 0.0000123, load_config())
    assert "Entry 0.00001234 · SL 0.0000119 · TP 0.0000132" in text and "e-" not in text
    frames = {"15m": frame(atr=0.00000012).assign(open=0.00001, high=0.0000101, low=0.0000099, close=0.00001, volume=1.0)}
    assert "e-" not in C.chart_text(frames)
