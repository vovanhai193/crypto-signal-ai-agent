"""Trade Reviewer on the service side: POST /signals/{id}/review, the Telegram
reply, stats and Sheet columns."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.stats import compute_stats
from service.store import SignalStore
from service.telegram import format_review_message
from shared.schemas import ReviewPayload

AUTH = {"Authorization": "Bearer test-token"}
TG = "https://api.telegram.org/bottg-token/sendMessage"
GOOD = dict(
    symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
)
ANALYST = {"timeframes": [{"tf": "1d", "bias": "bullish", "note": "x"}, {"tf": "4h", "bias": "bullish", "note": "x"},
                          {"tf": "1h", "bias": "neutral", "note": "x"}, {"tf": "15m", "bias": "bearish", "note": "x"}],
           "stance": "SUPPORT", "confidence": 0.6}
CRITIC = {"verdict": "CAUTION", "action": "WAIT", "action_condition": "nến 1h đóng dưới 49500",
          "why": ["Funding <cao>: phe short đông", "Kháng cự 49800 chỉ cách entry −0.4%"],
          "confidence": 0.55, "summary": "Cấu trúc <ổn> nhưng funding cao",
          "main_risk": "BTC yếu", "invalidation_price": 48800.0, "watch_for": "nến 1h đóng dưới 49500"}
REVIEW = {"verdict": "CAUTION", "analyst": ANALYST, "critic": CRITIC,
          "analyst_model": "a/m", "critic_model": "c/m"}


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    store = SignalStore(f"sqlite:///{tmp_path}/test.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    with TestClient(app) as c:
        yield c, store
    app.dependency_overrides.clear()


def _signal(client) -> int:
    with respx.mock:
        respx.post(TG).mock(return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 77}}))
        return client.post("/signals", json=GOOD, headers=AUTH).json()["id"]


def test_review_is_stored_and_sent_as_reply(ctx):
    client, store = ctx
    sid = _signal(client)
    with respx.mock:
        route = respx.post(TG).mock(return_value=httpx.Response(
            200, json={"ok": True, "result": {"message_id": 78, "reply_to_message": {}}}))
        r = client.post(f"/signals/{sid}/review", json=REVIEW, headers=AUTH)
    assert r.status_code == 200 and r.json() == {"stored": True, "notified": True}
    body = json.loads(route.calls[0].request.content)
    assert body["reply_parameters"]["message_id"] == 77
    assert "THẬN TRỌNG" in body["text"] and "&lt;cao&gt;" in body["text"]
    rec = store.get(sid)
    assert rec.review_verdict == "CAUTION" and rec.review["critic"]["main_risk"] == "BTC yếu"
    listed = client.get("/signals", headers=AUTH).json()
    assert listed[0]["review_verdict"] == "CAUTION"


def test_second_review_is_refused_without_telegram(ctx):
    client, _ = ctx
    sid = _signal(client)
    with respx.mock:
        route = respx.post(TG).mock(return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 1}}))
        assert client.post(f"/signals/{sid}/review", json=REVIEW, headers=AUTH).status_code == 200
        second = client.post(f"/signals/{sid}/review", json=dict(REVIEW, verdict="REJECT"), headers=AUTH)
    assert second.status_code == 409
    assert route.call_count == 1


def test_review_of_unknown_signal_is_404(ctx):
    client, _ = ctx
    assert client.post("/signals/999/review", json=REVIEW, headers=AUTH).status_code == 404


def test_failed_review_is_stored_not_sent(ctx):
    client, store = ctx
    sid = _signal(client)
    with respx.mock:
        route = respx.post(TG).mock(return_value=httpx.Response(200, json={"ok": True}))
        r = client.post(f"/signals/{sid}/review", json={"verdict": "FAILED", "error": "timeout"}, headers=AUTH)
    assert r.json() == {"stored": True, "notified": False}
    assert not route.called
    assert store.get(sid).review_verdict == "FAILED"


def test_review_requires_auth(ctx):
    client, _ = ctx
    assert client.post("/signals/1/review", json=REVIEW).status_code == 401


def test_unknown_verdict_is_rejected(ctx):
    client, _ = ctx
    sid = _signal(client)
    assert client.post(f"/signals/{sid}/review", json=dict(REVIEW, verdict="MAYBE"), headers=AUTH).status_code == 422


class _Rec:
    id, symbol, direction = 5, "ETH/USDT:USDT", "SHORT"


def test_message_leads_with_the_verdict_and_one_action():
    text = format_review_message(_Rec(), ReviewPayload(verdict="CAUTION", analyst=ANALYST, critic=CRITIC))
    assert text.splitlines()[:5] == [
        "🧐 <b>Review #5</b> · ETH SHORT",
        "<b>⚠️ THẬN TRỌNG</b> → Gợi ý: chưa vào, chờ nến 1h đóng dưới 49500",
        "", "<b>Vì sao</b>", "• Funding &lt;cao&gt;: phe short đông",
    ]
    # stored, not sent: the analyst's read, confidences, summary, risk, invalidation
    for hidden in ("Analyst", "tin cậy", "0.55", "Cấu trúc", "BTC yếu", "48800", "Mất hiệu lực"):
        assert hidden not in text
    skip = format_review_message(_Rec(), ReviewPayload(verdict="REJECT", critic=dict(CRITIC, action="SKIP")))
    assert "<b>⛔ PHẢN ĐỐI</b> → Gợi ý: bỏ qua lệnh này\n" in skip and "chờ" not in skip


def test_message_trims_and_escapes_llm_text():
    critic = dict(CRITIC, why=["<b>" + "x" * 1000, "b", "c", "d"], action_condition="<i>")
    text = format_review_message(_Rec(), ReviewPayload(verdict="REJECT", analyst=ANALYST, critic=critic))
    assert "<b>xxx" not in text and "&lt;b&gt;" in text and "chờ &lt;i&gt;" in text
    assert "…" in text
    assert "• d" not in text  # at most three reasons


def test_message_for_a_review_without_action_or_why_falls_back_to_the_summary():
    text = format_review_message(_Rec(), ReviewPayload(verdict="CONFIRM", critic={"summary": "ok",
                                                                                  "invalidation_price": 10.5}))
    assert "<b>✅ ỦNG HỘ</b>\n\nok\n" in text and "Gợi ý" not in text


def test_stats_group_by_review_verdict():
    class R:
        def __init__(self, status, verdict, rr):
            self.status, self.review_verdict, self.outcome_rr = status, verdict, rr
            self.method, self.model, self.quality_tier, self.fib_zone, self.close_reason = "m", None, None, None, None
            self.created_at = self.closed_at = None
            self.symbol, self.direction = "X", "LONG"

    recs = [R("CLOSED_WIN", "CONFIRM", 2.0), R("CLOSED_LOSS", "REJECT", -1.0), R("ACTIVE", None, None)]
    by = compute_stats(recs)["by_review_verdict"]
    assert by["CONFIRM"]["wins"] == 1 and by["REJECT"]["losses"] == 1 and by["unreviewed"]["total"] == 1


def test_reviewer_never_sees_shadows(ctx):
    """Reviews cost money: only live signals are reviewed. Every kind of shadow
    (agent-skipped, rejected by the service) lives in shadow_signals, which
    GET /signals — the reviewer's only input — never reads."""
    from datetime import datetime, timezone

    from scripts.trade_review import pending

    client, store = ctx
    with respx.mock:
        respx.post(TG).mock(return_value=httpx.Response(200, json={"ok": True}))
        rejected = client.post("/signals", json=dict(GOOD, take_profits=[50100.0], rr=0.1), headers=AUTH)
        skipped = client.post("/shadow-setups", headers=AUTH, json=dict(
            GOOD, symbol="ETH/USDT:USDT", candle_ts=1_700_003_600, skip_reason="low_confidence"))
    assert rejected.status_code == 422 and skipped.status_code == 201
    assert len(store.list_all_shadows()) == 2
    listed = client.get("/signals", headers=AUTH).json()
    assert listed == []
    assert pending(listed, 90, datetime.now(timezone.utc)) == []
