import httpx
import respx
import pytest
from fastapi.testclient import TestClient

from service.app import app, get_store, get_live_price
from service.store import SignalStore

GOOD = dict(
    symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    store = SignalStore(f"sqlite:///{tmp_path}/test.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_live_price] = lambda symbol: 50000.0
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


AUTH = {"Authorization": "Bearer test-token"}


def test_health():
    with TestClient(app) as c:
        assert c.get("/health").json() == {"status": "ok"}


@respx.mock
def test_good_signal_accepted_and_telegram_called(client):
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["accepted"] is True
    assert tg_route.called


@respx.mock
def test_bad_rr_rejected_and_telegram_not_called(client):
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    bad = dict(GOOD, take_profits=[50100.0], rr=0.2)
    response = client.post("/signals", json=bad, headers=AUTH)
    assert response.status_code == 422
    assert "rr_below_min" in response.json()["errors"]
    assert not tg_route.called


def test_missing_auth_rejected_before_any_logic(client):
    response = client.post("/signals", json=GOOD)
    assert response.status_code == 401


def test_wrong_auth_rejected(client):
    response = client.post("/signals", json=GOOD, headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401


@respx.mock
def test_retried_identical_signal_does_not_double_fire(client):
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    first = client.post("/signals", json=GOOD, headers=AUTH)
    second = client.post("/signals", json=GOOD, headers=AUTH)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json().get("duplicate") is True
    assert tg_route.call_count == 1
