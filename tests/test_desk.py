"""The Desk (service/desk.py): valid signals held back because too many of one
direction came at the same moment, or the week is full."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import ValidationError

import service.app as service_app
from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.desk import blocked_by, week_start
from service.store import SignalStore
from shared.config import DeskConfig, load_config

NOW = datetime(2026, 12, 23, 1, 5, tzinfo=timezone.utc)  # Wednesday 8:05 in Vietnam
CFG = DeskConfig(enabled=True, max_same_direction=2, window_minutes=45, max_per_week=40)


def sig(minutes_ago=0.0, direction="LONG", symbol="A", method="m"):
    return SimpleNamespace(symbol=symbol, direction=direction, method=method, skip_reason="desk_same_time",
                           created_at=NOW - timedelta(minutes=minutes_ago))


def ask(signals=(), held=(), direction="LONG", cfg=CFG, symbol="NEW", method="m", dedupe=12):
    reason = blocked_by(symbol, direction, method, list(signals), list(held), cfg, dedupe, NOW)
    return reason and reason.value


def test_the_third_signal_of_a_direction_at_the_same_moment_is_held_back():
    assert ask([sig(1)]) is None
    assert ask([sig(1), sig(3, method="other")]) == "desk_same_time"


def test_the_other_direction_and_earlier_signals_do_not_count():
    assert ask([sig(1), sig(3)], direction="SHORT") is None
    assert ask([sig(1), sig(46)]) is None
    # one hourly run to the next, with a few seconds of jitter
    assert ask([sig(59), sig(59)]) is None


def test_a_setup_held_back_once_stays_held_back_while_it_would_be_a_repeat():
    assert ask(held=[sig(60, symbol="NEW")]) == "desk_same_time"
    assert ask(held=[sig(60, symbol="NEW", method="other")]) is None
    assert ask(held=[sig(60, symbol="NEW", direction="SHORT")]) is None
    assert ask(held=[sig(13 * 60, symbol="NEW")]) is None


def test_the_week_starts_on_monday_in_vietnam():
    assert week_start(NOW) == datetime(2026, 12, 20, 17, tzinfo=timezone.utc)
    this_week = (NOW - week_start(NOW)).total_seconds() / 60
    cfg = CFG.model_copy(update={"max_per_week": 3})
    assert ask([sig(this_week - 1), sig(300), sig(200)], cfg=cfg) == "desk_week_full"
    assert ask([sig(this_week + 1), sig(300), sig(200)], cfg=cfg) is None


def test_switched_off_it_holds_nothing_back():
    assert ask([sig(1)] * 50, cfg=CFG.model_copy(update={"enabled": False})) is None


def test_config():
    desk = load_config().desk
    assert (desk.enabled, desk.max_same_direction, desk.window_minutes, desk.max_per_week) == (True, 2, 45, 40)
    with pytest.raises(ValidationError):
        DeskConfig(max_same_direction=0)


AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")


@pytest.fixture
def client(store, monkeypatch):
    for key, value in (("SIGNAL_API_TOKEN", "test-token"), ("TELEGRAM_BOT_TOKEN", "tg"), ("TELEGRAM_CHAT_ID", "c")):
        monkeypatch.setenv(key, value)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 3000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 20.0)
    with TestClient(app) as c, respx.mock:
        c.telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(
            200, json={"ok": True, "result": {"message_id": 1}})
        yield c
    app.dependency_overrides.clear()


def signal(coin, candle_ts=1_700_000_000, **kw):
    return dict(symbol=f"{coin}/USDT:USDT", direction="SHORT", entry=3000.0, stop_loss=3030.0, take_profits=[2950.0],
                rr=50 / 30, confidence=0.6, reasons=["test"], method="trend-pullback", htf="4h", ltf="1h",
                candle_ts=candle_ts) | kw


def test_a_held_back_signal_is_scored_as_a_shadow_and_nobody_is_told(client, store):
    for coin in "AB":
        assert client.post("/signals", json=signal(coin), headers=AUTH).json()["notified"] is True
    sent = client.telegram.call_count
    r = client.post("/signals", json=signal("C"), headers=AUTH)
    assert r.status_code == 201
    assert r.json() == {"accepted": True, "mode": "shadow", "held_back": "desk_same_time",
                        "shadow": {"id": 1}, "notified": False}
    assert client.telegram.call_count == sent and len(store.list_open()) == 2
    [shadow] = store.list_open_shadows()
    assert (shadow.symbol, shadow.skip_reason) == ("C/USDT:USDT", "desk_same_time")
    assert [r.outcome for r in store.list_agent_runs()].count("SHADOW") == 1


def test_it_is_scored_even_when_an_earlier_candle_left_a_shadow_on_the_coin(client, store):
    """The hour before, the same coin was dropped for `no_confirmation`."""
    early = {k: v for k, v in signal("C", candle_ts=1_699_996_400).items() if k != "rr"}
    assert client.post("/shadow-setups", json=early | {"skip_reason": "no_confirmation"}, headers=AUTH).status_code == 201
    for coin in "ABC":
        client.post("/signals", json=signal(coin), headers=AUTH)
    assert [s.skip_reason for s in store.list_open_shadows()] == ["no_confirmation", "desk_same_time"]
    # found again by the next scan: still held back, not scored twice
    again = client.post("/signals", json=signal("C", candle_ts=1_700_003_600), headers=AUTH).json()
    assert again["held_back"] == "desk_same_time" and again["shadow"] == {"duplicate": True}


def test_an_invalid_signal_is_rejected_before_the_desk_sees_it(client, store):
    for coin in "AB":
        client.post("/signals", json=signal(coin), headers=AUTH)
    r = client.post("/signals", json=signal("C", stop_loss=2990.0), headers=AUTH)
    assert r.status_code == 422 and "invalid_sl_side" in r.json()["errors"]


def test_the_agent_cannot_claim_a_desk_reason():
    from scripts.agent_tools import TOOL_SCHEMAS
    tool = next(t for t in TOOL_SCHEMAS if t["function"]["name"] == "record_shadow_setup")
    assert not [r for r in tool["function"]["parameters"]["properties"]["skip_reason"]["enum"] if r.startswith("desk")]
