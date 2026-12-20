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
from shared.review_rubric import KEYS

ANALYST = {"timeframes": [{"tf": "1d", "bias": "bullish", "note": "x"}, {"tf": "4h", "bias": "bullish", "note": "x"},
                          {"tf": "1h", "bias": "neutral", "note": "x"}, {"tf": "15m", "bias": "bearish", "note": "x"}],
           "trade_type": "pullback", "thesis_for": "f", "thesis_against": "a"}
CRITERIA = {k: {"score": 2, "note": f"tốt {k}", "by": "analyst"} for k in KEYS} | {
    "reaction": {"score": 1, "note": "pinbar, volume chỉ 1.1× <tb>", "by": "analyst"},
    "sl_sweep": {"score": 0, "note": "đáy bằng nhau 48950 ngay trên SL", "by": "critic"},
    "volume_profile": {"score": None, "note": "", "by": "analyst"}}
SCORE = {"points": 23, "max_points": 26, "pct": 88.5, "unknown": 1, "verdict": "CAUTION", "capped_by": ["sl_sweep"]}
CRITIC = {"adjustments": [], "conclusion": "Vùng tốt <nhưng> SL dễ bị quét.", "wait_condition": "nến 1h đóng dưới 49500",
          "counter_scenario": "BTC yếu", "scanner_points": [], "analyst_disagreements": "không có"}
REVIEW = {"verdict": "CAUTION", "analyst": ANALYST, "critic": CRITIC, "criteria": CRITERIA, "score": SCORE,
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
    assert "THẬN TRỌNG" in body["text"] and "&lt;nhưng&gt;" in body["text"]
    rec = store.get(sid)
    assert rec.review_verdict == "CAUTION" and rec.review["criteria"]["sl_sweep"]["by"] == "critic"
    assert rec.review["score"]["pct"] == 88.5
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


def test_message_is_the_scorecard_by_group():
    text = format_review_message(_Rec(), ReviewPayload(**REVIEW))
    lines = text.splitlines()
    assert lines[:3] == ["🧐 <b>Review #5</b> · ETH SHORT", "<b>⚠️ THẬN TRỌNG</b> · 23/26 điểm (88%)",
                         "→ Gợi ý: chưa vào, chờ nến 1h đóng dưới 49500"]
    assert lines[4] == "<b>Vùng vào lệnh</b>" and lines[5] == "✅ Vùng vào lệnh: tốt entry_zone"
    assert "➖ Phản ứng: pinbar, volume chỉ 1.1× &lt;tb&gt;" in lines
    assert "❌ Quét SL: đáy bằng nhau 48950 ngay trên SL" in lines
    assert "❔ Volume profile: thiếu dữ liệu" in lines
    titles = [l for l in lines if l.startswith("<b>") and l.endswith("</b>")]
    assert titles == ["<b>Vùng vào lệnh</b>", "<b>Stop loss</b>", "<b>Take profit</b>",
                      "<b>Xu hướng &amp; động lượng</b>", "<b>Thị trường</b>"]
    # Telegram's HTML mode refuses a bare "&": every label is escaped
    assert "✅ BTC &amp; thị trường: tốt btc_market" in lines and " & " not in text
    assert "<b>Kết luận:</b> Vùng tốt &lt;nhưng&gt; SL dễ bị quét." in lines
    assert sum(l[:2] in ("✅ ", "➖ ", "❌ ", "❔ ") for l in lines) == len(KEYS)


def test_message_action_follows_the_code_verdict():
    def action(verdict, wait):
        review = dict(REVIEW, verdict=verdict, critic=dict(CRITIC, wait_condition=wait))
        return format_review_message(_Rec(), ReviewPayload(**review)).splitlines()[2]

    assert action("CONFIRM", "x") == "→ Gợi ý: có thể vào"
    assert action("REJECT", "x") == "→ Gợi ý: bỏ qua lệnh này"
    assert action("CAUTION", "") == "→ Gợi ý: vào nhỏ hoặc chờ thêm xác nhận"
    assert action("CAUTION", "Chờ nến M15 đóng dưới 59.71") == "→ Gợi ý: chưa vào, chờ nến M15 đóng dưới 59.71"


def test_long_notes_are_cut_at_a_clause():
    note = ("Vùng cung H1 59.63–60.83 volume 2.6 lần, chưa bị vào lại lần nào; trùng mức 1d 59.95 có ba lần chạm "
            "trước đó, và cả mức 4h 60.82 với hai lần chạm")
    assert len(note) > 130
    criteria = dict(CRITERIA, entry_zone={"score": 2, "note": note, "by": "analyst"})
    line = next(l for l in format_review_message(_Rec(), ReviewPayload(**dict(REVIEW, criteria=criteria))).splitlines()
                if l.startswith("✅ Vùng vào lệnh"))
    assert line == ("✅ Vùng vào lệnh: Vùng cung H1 59.63–60.83 volume 2.6 lần, chưa bị vào lại lần nào; "
                    "trùng mức 1d 59.95 có ba lần chạm trước đó…")


def test_message_trims_and_escapes_llm_text():
    criteria = dict(CRITERIA, entry_zone={"score": 2, "note": "<b>" + "x" * 1000, "by": "analyst"})
    text = format_review_message(_Rec(), ReviewPayload(**dict(REVIEW, criteria=criteria)))
    assert "<b>xxx" not in text and "&lt;b&gt;" in text and "…" in text


def test_message_for_a_review_from_before_the_scorecard_still_renders():
    text = format_review_message(_Rec(), ReviewPayload(verdict="CONFIRM", critic={"summary": "ok"}))
    assert "<b>✅ ỦNG HỘ</b>" in text and "<b>Kết luận:</b> ok" in text and "điểm" not in text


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


def test_stats_by_review_criterion_score():
    from types import SimpleNamespace

    def rec(status, rr, sweep):
        crit = dict(CRITERIA, sl_sweep={"score": sweep, "note": "", "by": "critic"})
        return SimpleNamespace(status=status, outcome_rr=rr, review={"criteria": crit}, review_verdict="CAUTION",
                               method="m", model=None, quality_tier=None, fib_zone=None, close_reason=None,
                               symbol="X", closed_at=None)

    recs = [rec("CLOSED_LOSS", -1.0, 0), rec("CLOSED_LOSS", -1.0, 0), rec("CLOSED_WIN", 2.0, 2),
            SimpleNamespace(status="CLOSED_WIN", outcome_rr=1.0, review=None, review_verdict=None, method="m",
                            model=None, quality_tier=None, fib_zone=None, close_reason=None, symbol="X", closed_at=None)]
    by = compute_stats(recs)["by_review_criterion"]
    assert by["sl_sweep"]["0"]["losses"] == 2 and by["sl_sweep"]["0"]["win_rate"] == 0.0
    assert by["sl_sweep"]["2"]["overall_avg_rr"] == 2.0
    assert set(by["volume_profile"]) == {"none"} and by["volume_profile"]["none"]["total"] == 3  # unreviewed left out


def test_stats_by_review_criterion_skips_reviews_on_an_older_rubric():
    """A review scored before the 2026-12-20 merge (13 criteria, with entry_price /
    ltf_zone / ltf_trend) scored `reaction` etc. with another meaning: left out."""
    from types import SimpleNamespace

    def rec(criteria):
        return SimpleNamespace(status="CLOSED_WIN", outcome_rr=2.0, review={"criteria": criteria},
                               review_verdict="CONFIRM", method="m", model=None, quality_tier=None, fib_zone=None,
                               close_reason=None, symbol="X", closed_at=None)

    old = dict(CRITERIA, entry_price={"score": 2, "note": "", "by": "analyst"},
               ltf_zone={"score": 2, "note": "", "by": "analyst"}, ltf_trend={"score": 2, "note": "", "by": "analyst"})
    by = compute_stats([rec(CRITERIA), rec(old)])["by_review_criterion"]
    assert by["reaction"]["1"]["total"] == 1 and "entry_price" not in by
    # the verdict stats still count every reviewed signal
    assert compute_stats([rec(CRITERIA), rec(old)])["by_review_verdict"]["CONFIRM"]["total"] == 2


def test_rubric_is_current():
    from shared.review_rubric import is_current

    assert is_current({k: {} for k in KEYS})
    assert not is_current({k: {} for k in KEYS} | {"ltf_trend": {}})
    assert not is_current({k: {} for k in KEYS[:-1]}) and not is_current(None)


def test_sheet_has_a_review_criteria_tab():
    from service.sheets_sync import sync_to_sheet
    from tests.test_sheets_sync import _FakeClient, _FakeRecord, _FakeWorksheet

    rec = _FakeRecord()
    rec.review = {"criteria": CRITERIA}
    client = _FakeClient()
    client.opened.worksheets["Review Criteria"] = _FakeWorksheet()
    sync_to_sheet("s", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    rows = client.opened.worksheets["Review Criteria"].updated_rows
    assert rows[0] == ["criterion", "score", "total", "wins", "losses", "win_rate", "overall_avg_rr"]
    assert ["Quét SL (sl_sweep)", "0", 1, 1, 0, 1.0, 2.0] in rows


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
