"""Several methods in parallel (config method.methods): the service checks a
signal's method and timeframes, and a method in `mode: shadow` never reaches
Telegram or the live caps — its signals are stored as shadow setups."""

import pytest
import respx
from fastapi.testclient import TestClient

from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.store import SignalStore
from shared.config import ConfigError, load_config

AUTH = {"Authorization": "Bearer test-token"}

SWEEP = dict(
    symbol="ETH/USDT:USDT", direction="SHORT", entry=3000.0, stop_loss=3030.0,
    take_profits=[2950.0], rr=50 / 30, confidence=0.6, reasons=["test"],
    method="liquidity-sweep", htf="4h", ltf="15m", candle_ts=1_700_000_000,
)
PULLBACK = dict(
    symbol="ETH/USDT:USDT", direction="SHORT", entry=3000.0, stop_loss=3030.0,
    take_profits=[2950.0], rr=50 / 30, confidence=0.6, reasons=["test"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
)


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    seen = []
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 3000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: seen.append(timeframe) or 20.0)
    with TestClient(app) as c:
        c.atr_timeframes = seen
        yield c
    app.dependency_overrides.clear()


def test_config_resolves_each_method():
    cfg = load_config()
    tp = cfg.resolve_method("trend-pullback")
    assert (tp.mode, tp.preset.ltf, tp.expire_after_bars) == ("live", "1h", cfg.signals.expire_after_bars)
    ls = cfg.resolve_method("liquidity-sweep")
    assert (ls.mode, ls.preset.htf, ls.preset.mid, ls.preset.ltf) == ("shadow", "4h", "1h", "15m")
    assert cfg.resolve_method() == tp
    with pytest.raises(ConfigError):
        cfg.resolve_method("nope")


def test_unknown_preset_for_a_method_is_a_config_error(tmp_path):
    raw = open("config/config.yaml").read().replace("timeframes: sweep", "timeframes: nope")
    path = tmp_path / "c.yaml"
    path.write_text(raw)
    with pytest.raises(ConfigError, match="nope"):
        load_config(path)


@respx.mock
def test_shadow_mode_signal_is_stored_as_shadow_and_not_sent(client, store):
    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True})
    r = client.post("/signals", json=SWEEP, headers=AUTH)
    assert r.status_code == 201, r.json()
    assert r.json()["mode"] == "shadow" and r.json()["notified"] is False
    assert not telegram.called
    assert store.list_open() == []
    [shadow] = store.list_open_shadows()
    assert shadow.skip_reason == "method_shadow_mode" and shadow.method == "liquidity-sweep"
    assert client.atr_timeframes == ["15m"]  # drift judged in the method's own LTF ATR
    [run] = store.list_agent_runs()
    assert run.outcome == "SHADOW"


@respx.mock
def test_shadow_mode_takes_no_live_slot_and_does_not_block_other_methods(client, store):
    respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    assert client.post("/signals", json=SWEEP, headers=AUTH).status_code == 201
    live = client.post("/signals", json=PULLBACK, headers=AUTH)
    assert live.status_code == 201 and live.json()["accepted"] is True
    # a second sweep signal on the same coin/direction is one trade, not two
    again = client.post("/signals", json={**SWEEP, "candle_ts": SWEEP["candle_ts"] + 900}, headers=AUTH)
    assert again.json()["shadow"] == {"duplicate": True}
    assert len(store.list_open_shadows()) == 1


def test_shadow_mode_still_runs_the_guardrail(client, store):
    bad = {**SWEEP, "stop_loss": 2990.0}  # SL on the wrong side
    r = client.post("/signals", json=bad, headers=AUTH)
    assert r.status_code == 422 and "invalid_sl_side" in r.json()["errors"]
    assert store.list_open() == []


@pytest.mark.parametrize("change,error", [
    ({"method": "made-up"}, "unknown_method"),
    ({"ltf": "1h"}, "timeframe_mismatch"),
    ({"method": "trend-pullback", "ltf": "15m"}, "timeframe_mismatch"),
])
def test_method_and_timeframes_are_checked(client, store, change, error):
    r = client.post("/signals", json={**SWEEP, **change}, headers=AUTH)
    assert r.status_code == 422 and r.json()["errors"] == [error]
    assert store.list_open() == [] and store.list_open_shadows() == []


def test_candle_ts_in_milliseconds_is_rejected_by_the_schema():
    import pytest
    from pydantic import ValidationError

    from shared.schemas import ShadowSetupPayload, SignalPayload

    base = dict(symbol="BTC/USDT:USDT", direction="LONG", entry=100.0, stop_loss=99.0,
                take_profits=[103.0], reasons=["x"], method="trend-pullback", htf="4h", ltf="1h")
    with pytest.raises(ValidationError):
        SignalPayload(**base, rr=3.0, confidence=0.6, candle_ts=1_766_131_200_000)
    with pytest.raises(ValidationError):
        ShadowSetupPayload(**base, skip_reason="other", candle_ts=1_766_131_200_000)
    assert SignalPayload(**base, rr=3.0, confidence=0.6, candle_ts=1_766_131_200).candle_ts == 1_766_131_200


@respx.mock
def test_sweep_on_the_same_candle_as_a_live_pullback_is_not_a_duplicate(client, store):
    # Same symbol/direction/candle_ts as a live trend-pullback signal (an M15
    # candle on the hour equals an H1 one): still scored as its own shadow.
    respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    assert client.post("/signals", json=PULLBACK, headers=AUTH).status_code == 201
    r = client.post("/signals", json=SWEEP, headers=AUTH)
    assert r.status_code == 201, r.json()
    assert r.json()["mode"] == "shadow"
