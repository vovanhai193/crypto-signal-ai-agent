"""The "View Shadow" button of a THEO DÕI note, and what it shows."""

import json
import re
from datetime import datetime, timedelta, timezone

import pytest
import respx

from service import app as service_app
from service.deps import cfg, get_price_fetcher
from service.shadow_view import shadow_message
from tests.test_method_modes import AUTH, WAVE, client, store, wave_in_shadow  # noqa: F401

NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


def plain(message):
    return re.sub(r"<[^>]+>", "", message["text"])


@pytest.fixture
def telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "1")
    with respx.mock(assert_all_called=False) as mock:
        yield mock.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})


def buttons(telegram, i=0):
    rows = json.loads(telegram.calls[i].request.content)["reply_markup"]["inline_keyboard"]
    return [b.get("callback_data") or b["url"] for row in rows for b in row]


def _adx(client, **over):
    return client.post("/shadow-setups", json={**WAVE, "skip_reason": "d1_adx_high", **over}, headers=AUTH)


def test_the_note_has_the_button_and_the_button_shows_the_trade(client, store, telegram):  # noqa: F811
    shadow_id = _adx(client).json()["id"]
    data = buttons(telegram)
    assert data[0] == f"w:{shadow_id}:show" and data[1].startswith("https://www.binance.com/")
    service_app.app.dependency_overrides[get_price_fetcher] = lambda: lambda symbol: 3020.0
    r = client.get(f"/shadow-setups/{shadow_id}/message", headers=AUTH)
    text = plain(r.json()["message"])
    assert r.status_code == 200 and text.startswith(f"👻 LỆNH SHADOW #{shadow_id} · wave-pullback\n🟢 STRK LONG")
    assert "Entry 3000" in text and "SL 2960" in text and "Mốc 3120" in text and "không chốt ở đây" in text and "TP" not in text
    assert "chỉ sai ADX D1" in text and "Giá hiện tại 3020" in text and "+0.50R" in text
    assert telegram.call_count == 1                      # looking sends nothing by itself


def test_a_method_in_shadow_mode_has_the_button_too(client, store, telegram, wave_in_shadow):  # noqa: F811
    r = client.post("/signals", json={**WAVE, "rr": 3.0}, headers=AUTH)
    assert buttons(telegram)[0] == f"w:{store.list_open_shadows()[0].id}:show" and r.json()["notified"]


def test_no_button_when_nobody_reads_the_presses(client, store, telegram, monkeypatch):  # noqa: F811
    monkeypatch.delenv("TELEGRAM_OWNER_ID")
    _adx(client)
    assert len(buttons(telegram)) == 1


def test_an_unknown_shadow_and_a_missing_token(client):  # noqa: F811
    r = client.get("/shadow-setups/999/message", headers=AUTH)
    assert r.status_code == 404 and r.json()["message"]
    assert client.get("/shadow-setups/999/message").status_code == 401


def test_a_price_that_cannot_be_read_costs_only_its_line(client, store, telegram):  # noqa: F811
    def broken(symbol):
        raise ConnectionError("x")

    shadow_id = _adx(client).json()["id"]
    service_app.app.dependency_overrides[get_price_fetcher] = lambda: broken
    text = plain(client.get(f"/shadow-setups/{shadow_id}/message", headers=AUTH).json()["message"])
    assert "Entry 3000" in text and "Chưa lấy được giá" in text


@pytest.fixture
def shadow(client, store, telegram):  # noqa: F811
    _adx(client)
    record = store.list_open_shadows()[0]
    record.created_at = NOW - timedelta(hours=5)
    return record


def show(record, price=3000.0):
    return plain(shadow_message(record, price, 240, NOW))


def test_the_furthest_point_is_never_behind_the_price_shown(shadow):
    shadow.mfe_r = 0.2
    assert "Đi xa nhất +0.50R" in show(shadow, 3020.0) and "Đi xa nhất +0.20R" in show(shadow, 2990.0)
    shadow.mfe_r = None
    assert "Đi xa nhất" not in show(shadow, 2990.0)


def test_the_stop_that_has_moved_is_shown(shadow):
    assert "SL 2960" in show(shadow) and "SL đầu" not in show(shadow)
    shadow.mfe_r, shadow.be_hit_at = 2.0, NOW             # 1R = 40
    text = show(shadow, 3060.0)
    assert "SL đang ở 3020" in text and "+0.50R" in text and "SL đầu 2960" in text
    shadow.mfe_r = 5.0                                    # 3R behind the best price
    assert "SL đang ở khoảng 3080" in show(shadow, 3180.0)
    assert "Giá đã qua SL" in show(shadow, 3070.0) and "Giá đã qua SL" not in show(shadow, 3180.0)


def test_the_stop_of_a_short_moves_down(shadow):
    shadow.direction, shadow.stop_loss, shadow.take_profits = "SHORT", 3040.0, [2880.0]
    shadow.management = {**shadow.management, "lock_trigger": 2940.0, "lock_stop": 2980.0}
    shadow.mfe_r, shadow.be_hit_at = 5.0, NOW
    text = show(shadow, 2820.0)
    assert "🔴 STRK SHORT" in text and "SL đang ở khoảng 2920" in text and "+4.50R" in text and "Giá đã qua SL" not in text


@pytest.mark.parametrize("status, r, reason, words", [
    ("CLOSED_WIN", 4.2, "STOP", "🏆 THẮNG +4.20R"), ("CLOSED_LOSS", -1.0, "STOP", "❌ THUA −1.00R"),
    ("CLOSED_BE", 0.5, "STOP", "🤝 HOÀ +0.50R"), ("CLOSED_BE", 0.1, "EXPIRED", "Hết giờ giữ")])
def test_a_closed_shadow_says_how_it_ended(shadow, status, r, reason, words):
    shadow.status, shadow.outcome_rr, shadow.close_reason, shadow.closed_at, shadow.mfe_r = status, r, reason, NOW, 5.0
    text = show(shadow, None)
    assert words in text and "giữ 5h00'" in text and "Giá hiện tại" not in text and "SL đang" not in text and "Chưa lấy" not in text
