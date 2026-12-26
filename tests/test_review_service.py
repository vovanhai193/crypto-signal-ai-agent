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


def ev(text, price=100.0):
    return {"timeframe": "1h", "bars": [-1], "price": price, "text": text}


READ = {"timeframes": [{"timeframe": "4h", "note": "tăng"}], "decision": "LONG", "lean": "LONG", "regime": "trend_up",
        "resistance": 50400.0, "support": 48900.0,
        "entry_low": 49000.0, "entry_high": 49500.0, "stop_loss": 48000.0, "take_profits": [52000.0, 53000.0],
        "observations": [dict(ev("a"), side="for_long"), dict(ev("b"), side="for_short")]}
ASIDE = {"timeframes": [], "decision": "NONE", "lean": "SHORT", "regime": "turning", "observations": [],
         "resistance": None, "support": 48900.0, "entry_low": 50500.0, "entry_high": 51000.0, "stop_loss": 52000.0, "take_profits": [47000.0],
         "would_act_if": "H1 đóng dưới 49000."}
OPINION = {"verdict": "CAUTION", "comparison": "Cùng hướng <nhưng> entry đang đuổi giá.",
           "strengths": [ev("H4 tăng, nhịp hồi khối lượng giảm dần.")], "risks": [ev("Nến H1 râu trên dài & khối lượng cao")],
           "main_risk": "chasing", "tp1_chance": 45, "wrong_if": "Nếu nến H1 đóng dưới 48900.", "wait_for": "Chờ nến H1 đóng trên 50500"}
REVIEW = {"version": 3, "breakeven_pct": 40.0, "barrier_r": 0.4, "verdict": "CAUTION", "relation": "same", "lean_relation": "same", "read": READ, "review": OPINION,
          "model": "a/m", "cost_usd": 0.005, "resubmits": 0}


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
    assert rec.review_verdict == "CAUTION" and rec.review["version"] == 3
    assert rec.review["read"]["entry_low"] == 49000.0 and rec.review["model"] == "a/m"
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


def test_a_verdict_without_the_answers_behind_it_is_refused(ctx):
    client, _ = ctx
    sid = _signal(client)
    assert client.post(f"/signals/{sid}/review", json={"verdict": "CONFIRM"}, headers=AUTH).status_code == 422


class _Rec:
    id, symbol, direction, entry = 61, "SOL/USDT:USDT", "LONG", 50000.0


def message(**change):
    return format_review_message(_Rec(), ReviewPayload(**{**REVIEW, **change}))


def test_the_message():
    assert message().splitlines() == [
        "🧐 <b>REVIEW #61</b> · SOL LONG",
        "<b>⚠️ THẬN TRỌNG</b>: chờ thêm rồi hãy vào",
        "",
        "Tự đọc chart: thị trường đang tăng, chọn LONG",
        "• a",
        "Lệnh của AI: chờ mua 49000–49500, SL 48000, TP 52000, 53000",
        "So với lệnh: Cùng hướng &lt;nhưng&gt; entry đang đuổi giá",
        "",
        "Khả năng chạm TP1: 45% (hoà vốn cần khoảng 40%)",
        "Cản gần nhất: 50400, cách entry 0.4R",
        "",
        "✅ H4 tăng, nhịp hồi khối lượng giảm dần",
        "⚠️ Nến H1 râu trên dài &amp; khối lượng cao",
        "",
        "Chờ: nến H1 đóng trên 50500",
        "Dấu hiệu xấu: nến H1 đóng dưới 48900",
        "",
        "<i>Ý kiến tham khảo của AI, bạn quyết định.</i>",
    ]


def test_the_message_of_a_reviewer_who_would_stand_aside():
    lines = message(verdict="REJECT", read=ASIDE, review=dict(OPINION, verdict="REJECT", wait_for="")).splitlines()
    assert lines[1] == "<b>⛔ PHẢN ĐỐI</b>: nên bỏ qua lệnh này"
    assert lines[3:6] == ["Tự đọc chart: thị trường đang chuyển hướng, chưa vào lệnh, nghiêng SHORT",
                          "Nếu vào SHORT: chờ bán 50500–51000, SL 52000, TP 47000",
                          "Điều kiện để vào: H1 đóng dưới 49000"]
    assert not any(l.startswith("Chờ:") for l in lines)


def test_empty_parts_leave_no_blank_blocks():
    text = message(verdict="CONFIRM", review=dict(OPINION, verdict="CONFIRM", strengths=[], risks=[], wait_for="", wrong_if=""))
    assert "<b>✅ ỦNG HỘ</b>: có thể vào" in text and "\n\n\n" not in text and "Dấu hiệu xấu" not in text


def test_an_entry_inside_the_own_zone_is_not_something_to_wait_for():
    assert "Lệnh của AI: mua 49000–51000" in message(read=dict(READ, entry_high=51000.0))
    short = dict(READ, decision="SHORT", lean="SHORT", entry_low=50500.0, entry_high=50500.0, stop_loss=52000.0,
                 take_profits=[47000.0])
    assert "Lệnh của AI: chờ bán 50500, SL 52000, TP 47000" in message(read=short)


def test_long_text_is_trimmed_and_escaped():
    text = message(review=dict(OPINION, strengths=[ev("<b>" + "x" * 1000)]))
    assert "<b>xxx" not in text and "&lt;b&gt;" in text and "…" in text and len(text) < 900


def test_only_the_two_most_important_points_of_each_side_are_sent():
    text = message(review=dict(OPINION, strengths=[ev(f"s{i}") for i in range(6)], risks=[ev(f"r{i}") for i in range(6)]))
    assert [l for l in text.splitlines() if l[:1] in "✅⚠" and l] == ["✅ s0", "✅ s1", "⚠️ r0", "⚠️ r1"]


def _record(status="CLOSED_WIN", rr=2.0, review=REVIEW, verdict="CAUTION"):
    from types import SimpleNamespace

    return SimpleNamespace(status=status, outcome_rr=rr, review=review, review_verdict=verdict, method="m", model=None,
                           quality_tier=None, fib_zone=None, close_reason=None, symbol="X", closed_at=None,
                           entry=100.0, stop_loss=90.0, take_profits=[115.0], mfe_r=1.6 if rr > 0 else 0.4)


OLD = {"verdict": "CONFIRM", "criteria": {}, "analyst": {}}


def test_reviews_of_the_old_reviewer_are_kept_apart():
    by = compute_stats([_record(), _record(review=OLD, verdict="CONFIRM"), _record(review=None, verdict=None),
                        _record(review={"version": 3, "verdict": "FAILED"}, verdict="FAILED")])
    assert {k: v["total"] for k, v in by["by_review_verdict"].items()} == {
        "CAUTION": 1, "old": 1, "unreviewed": 1, "FAILED": 1}
    assert "by_review_criterion" not in by


def test_the_blind_read_is_judged_on_its_own():
    aside = dict(REVIEW, relation="none", lean_relation="opposite", read=ASIDE, review=dict(OPINION, main_risk="btc"))
    by = compute_stats([_record(), _record("CLOSED_LOSS", -1.0, aside), _record(review=OLD), _record(review=None, verdict=None)])
    assert {k: v["overall_avg_rr"] for k, v in by["by_review_read"].items()} == {"enter_same": 2.0, "aside_opposite": -1.0}
    assert {k: v["total"] for k, v in by["by_review_risk"].items()} == {"chasing": 1, "btc": 1}
    assert {k: v["total"] for k, v in by["by_review_regime"].items()} == {"trend_up": 1, "turning": 1}


def test_the_reviewers_odds_are_checked_against_what_happened():
    said = lambda pct: dict(REVIEW, review=dict(OPINION, tp1_chance=pct))
    odds = compute_stats([_record(review=said(45)), _record("CLOSED_LOSS", -1.0, said(41)), _record("ACTIVE", 0, said(48)),
                          _record("CLOSED_LOSS", -1.0, said(12)), _record(review=said(85)), _record(review=OLD),
                          _record(review=dict(REVIEW, version=2))])["review_odds"]
    assert odds == {"40-49%": {"total": 2, "predicted_pct": 43.0, "reached_pct": 50.0},
                    "70%+": {"total": 1, "predicted_pct": 85.0, "reached_pct": 100.0},
                    "<30%": {"total": 1, "predicted_pct": 12.0, "reached_pct": 0.0}}


def test_a_level_right_at_the_entry_or_none_at_all():
    assert "Cản gần nhất: 50400, ngay tại entry" in message(barrier_r=0.0)
    assert "gần nhất" not in message(barrier_r=None)


def test_sheet_has_a_review_read_tab():
    from service.sheets_sync import sync_to_sheet
    from tests.test_sheets_sync import _FakeClient, _FakeRecord, _FakeWorksheet

    rec = _FakeRecord()
    rec.review, rec.review_verdict, rec.mfe_r = REVIEW, "CAUTION", 99.0
    client = _FakeClient()
    client.opened.worksheets["Review Read"] = _FakeWorksheet()
    sync_to_sheet("s", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    rows = client.opened.worksheets["Review Read"].updated_rows
    assert rows[0] == ["Nhóm", "Giá trị", "total", "wins", "losses", "win_rate", "overall_avg_rr"]
    assert [r[:2] for r in rows[1:5]] == [["Kết luận", "CAUTION"], ["Tự đọc chart", "vào, cùng hướng lệnh"],
                                         ["Rủi ro chính", "chasing"], ["Kiểu thị trường", "đang tăng"]]
    assert rows[5] == [] and rows[6][0] == "Reviewer đoán chạm TP1" and rows[7] == ["40-49%", 1, 45.0, 100.0]
    assert rows[1][2:] == [1, 1, 0, 1.0, 2.0]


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


def test_the_message_gives_only_the_reasons_for_the_side_the_reviewer_took():
    said = [{"timeframe": "1h", "bars": [-1], "price": 1.0, "side": side, "text": text} for side, text in (
        ("for_long", "mua 1"), ("for_short", "bán 1"), ("for_short", "bán 2"), ("for_short", "bán 3"))]
    lines = message(read=dict(ASIDE, observations=said),
                    review=dict(OPINION, comparison="ngược với lean SHORT của tôi")).splitlines()
    assert [l for l in lines if l.startswith("•")] == ["• bán 1", "• bán 2"]
    assert "So với lệnh: ngược với hướng SHORT của tôi" in lines
