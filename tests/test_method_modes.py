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


@pytest.fixture
def sweep_in_shadow(monkeypatch):
    """liquidity-sweep switched to mode: shadow on the service's config."""
    import service.app as service_app

    shadowed = service_app.cfg.model_copy(deep=True)
    shadowed.method.methods["liquidity-sweep"].mode = "shadow"
    monkeypatch.setattr(service_app, "cfg", shadowed)


def test_config_resolves_each_method():
    cfg = load_config()
    tp = cfg.resolve_method("trend-pullback")
    assert (tp.mode, tp.preset.ltf, tp.expire_after_bars) == ("live", "1h", 48)
    ls = cfg.resolve_method("liquidity-sweep")
    assert ls.expire_after_bars * 15 == 24 * 60
    assert (ls.mode, ls.preset.htf, ls.preset.mid, ls.preset.ltf) == ("live", "4h", "1h", "15m")
    assert (tp.cron, ls.cron) == ("2 * * * *", "1,16,31,46 * * * *")
    assert (tp.log_file, ls.log_file) == ("agent_run.log", "agent_liquidity-sweep.log")
    assert cfg.resolve_method() == tp
    bv = cfg.resolve_method("breakout-volume")
    assert (bv.mode, bv.preset.htf, bv.preset.ltf, bv.cron, bv.log_file) == (
        "shadow", "4h", "1h", "4 * * * *", "agent_breakout-volume.log")
    assert bv.expire_after_bars == 48  # with the trailing stop, docs/research/exit-grid.md
    assert [m.name for m in cfg.resolved_methods()] == [
        "trend-pullback", "liquidity-sweep", "breakout-volume", "daily-breakout", "wave-pullback"]
    with pytest.raises(ConfigError):
        cfg.resolve_method("nope")


def test_unknown_preset_for_a_method_is_a_config_error(tmp_path):
    raw = open("config/config.yaml").read().replace("timeframes: sweep", "timeframes: nope")
    path = tmp_path / "c.yaml"
    path.write_text(raw)
    with pytest.raises(ConfigError, match="nope"):
        load_config(path)


@respx.mock
def test_shadow_mode_signal_is_stored_as_shadow_and_not_sent(client, store, sweep_in_shadow):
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
def test_shadow_mode_takes_no_live_slot_and_does_not_block_other_methods(client, store, sweep_in_shadow):
    respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    assert client.post("/signals", json=SWEEP, headers=AUTH).status_code == 201
    live = client.post("/signals", json=PULLBACK, headers=AUTH)
    assert live.status_code == 201 and live.json()["accepted"] is True
    # a second sweep signal on the same coin/direction is one trade, not two
    again = client.post("/signals", json={**SWEEP, "candle_ts": SWEEP["candle_ts"] + 900}, headers=AUTH)
    assert again.json()["shadow"] == {"duplicate": True}
    assert len(store.list_open_shadows()) == 1


BREAKOUT = dict(
    symbol="1000PEPE/USDT:USDT", direction="LONG", entry=3000.0, stop_loss=2960.0,
    take_profits=[3080.0], rr=2.0, confidence=0.6, reasons=["lời của AI"], scorecard="điểm",
    watch_note="✅ Phá đỉnh sóng giảm 2990 <b>", method="breakout-volume", htf="4h", ltf="1h", candle_ts=1_700_000_000,
)


@pytest.fixture
def breakout_notes(monkeypatch):
    """The notes of breakout-volume are off in the config since 2026-12-31."""
    import service.app as service_app

    assert service_app.cfg.method.methods["breakout-volume"].shadow_watch is False
    loud = service_app.cfg.model_copy(deep=True)
    loud.method.methods["breakout-volume"].shadow_watch = True
    monkeypatch.setattr(service_app, "cfg", loud)


@respx.mock
def test_shadow_watch_sends_one_note_without_levels_or_agent_text(client, store, breakout_notes):
    import json

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    r = client.post("/signals", json=BREAKOUT, headers=AUTH)
    assert r.status_code == 201 and r.json()["mode"] == "shadow" and r.json()["notified"] is True
    body = json.loads(telegram.calls[0].request.content)
    assert body["text"] == ("👀 <b>THEO DÕI · 1000PEPE LONG</b> · breakout-volume\nĐang chạy thử, chưa phải tín hiệu vào lệnh\n\n"
                            "Giá <code>3000</code>\n✅ Phá đỉnh sóng giảm 2990 &lt;b&gt;")
    # a look at the shadow and the coin's page on Binance: no enter/skip buttons
    assert body["reply_markup"] == {"inline_keyboard": [[{"text": "👻 View Shadow", "callback_data": "w:1:show"}], [{
        "text": "🔗 Mở 1000PEPE trên Binance", "url": "https://www.binance.com/en/futures/1000PEPEUSDT"}]]}
    assert store.list_open() == [] and len(store.list_open_shadows()) == 1
    # the same trade found again an hour later: no second shadow, no second note
    again = client.post("/signals", json={**BREAKOUT, "candle_ts": BREAKOUT["candle_ts"] + 3600}, headers=AUTH)
    assert again.json()["notified"] is False and telegram.call_count == 1


@respx.mock
def test_shadow_watch_is_silent_when_rejected_off_or_telegram_fails(client, store, monkeypatch, breakout_notes):
    import service.app as service_app

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(400, json={"ok": False})
    assert client.post("/signals", json={**BREAKOUT, "stop_loss": 3010.0}, headers=AUTH).status_code == 422
    assert not telegram.called
    failed = client.post("/signals", json=BREAKOUT, headers=AUTH)
    assert failed.status_code == 201 and failed.json()["notified"] is False
    assert telegram.called and len(store.list_open_shadows()) == 1  # the shadow stays
    calls = telegram.call_count
    quiet = service_app.cfg.model_copy(deep=True)
    quiet.method.methods["breakout-volume"].shadow_watch = False
    monkeypatch.setattr(service_app, "cfg", quiet)
    assert client.post("/signals", json={**BREAKOUT, "symbol": "ETH/USDT:USDT"}, headers=AUTH).status_code == 201
    assert telegram.call_count == calls


def test_shadow_mode_still_runs_the_guardrail(client, store, sweep_in_shadow):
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
def test_both_strategies_live_on_the_same_candle(client, store):
    # trend-pullback and liquidity-sweep agree on ETH SHORT at the same
    # timestamp (an M15 candle on the hour = an H1 one): two signals, two
    # Telegram messages, neither a duplicate of the other.
    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(
        200, json={"ok": True, "result": {"message_id": 1}})
    a = client.post("/signals", json=PULLBACK, headers=AUTH)
    b = client.post("/signals", json=SWEEP, headers=AUTH)
    assert (a.status_code, b.status_code) == (201, 201), (a.json(), b.json())
    assert a.json()["accepted"] and b.json()["accepted"]
    assert sorted(r.method for r in store.list_open()) == ["liquidity-sweep", "trend-pullback"]
    assert telegram.call_count == 2
    # a repeat of one method is still a repeat
    again = client.post("/signals", json={**SWEEP, "candle_ts": SWEEP["candle_ts"] + 900}, headers=AUTH)
    assert again.status_code == 422 and "duplicate_recent_signal" in again.json()["errors"]


@respx.mock
def test_a_methods_own_cap(client, store, monkeypatch):
    import service.app as service_app
    monkeypatch.setattr(service_app.cfg.desk, "enabled", False)  # it would hold these back first
    respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    cap = load_config().resolve_method("liquidity-sweep").max_active
    for i in range(cap):
        r = client.post("/signals", json={**SWEEP, "symbol": f"C{i}/USDT:USDT"}, headers=AUTH)
        assert r.status_code == 201, r.json()
    full = client.post("/signals", json={**SWEEP, "symbol": "Z/USDT:USDT"}, headers=AUTH)
    assert full.status_code == 422 and full.json()["errors"] == ["max_active_method_exceeded"]
    other = client.post("/signals", json={**PULLBACK, "symbol": "Z/USDT:USDT"}, headers=AUTH)
    assert other.status_code == 201  # trend-pullback still has room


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
def test_daily_breakout_is_stored_as_a_shadow_with_one_note(client, store):
    import json

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    daily = dict(symbol="ETH/USDT:USDT", direction="SHORT", entry=3000.0, stop_loss=3045.0, take_profits=[2554.5], rr=9.9,
                 confidence=0.5, reasons=["lời của AI"], method="daily-breakout", htf="1d", ltf="1d",
                 candle_ts=1_699_920_000, watch_note="✅ Nến ngày đóng giảm 0.45 lần biên độ hôm trước")
    r = client.post("/signals", json=daily, headers=AUTH)
    assert r.status_code == 201 and (r.json()["mode"], r.json()["notified"]) == ("shadow", True)
    text = json.loads(telegram.calls[0].request.content)["text"]
    assert "THEO DÕI · ETH SHORT" in text and "3045" not in text and "2554" not in text and "lời của AI" not in text
    (shadow,) = store.list_open_shadows()
    assert (shadow.skip_reason, shadow.ltf, store.list_open()) == ("method_shadow_mode", "1d", [])


WAVE = dict(symbol="STRK/USDT:USDT", direction="LONG", entry=3000.0, stop_loss=2960.0, take_profits=[3120.0],
            confidence=0.5, reasons=["lời của AI"], method="wave-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
            zone_type="order_block+poc", setup_score=6, pattern="engulfing", watch_note="✅ Vùng MẠNH · 6/10")


@pytest.fixture
def wave_in_shadow(monkeypatch):
    import service.app as service_app

    shadowed = service_app.cfg.model_copy(deep=True)
    shadowed.method.methods["wave-pullback"].mode = "shadow"
    monkeypatch.setattr(service_app, "cfg", shadowed)


@respx.mock
def test_a_low_volume_setup_sends_a_note_and_does_not_hide_the_real_one(client, store, wave_in_shadow):
    """STRK 2026-12-22: the morning star at 20h, then the engulfing candle at 21h."""
    import json

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    star = {**WAVE, "skip_reason": "low_volume", "pattern": "morning_star", "candle_ts": WAVE["candle_ts"] - 3600}
    first = client.post("/shadow-setups", json=star, headers=AUTH)
    assert first.status_code == 201 and first.json()["notified"] is True
    text = json.loads(telegram.calls[0].request.content)["text"]
    assert "THEO DÕI · STRK LONG" in text and "Vùng MẠNH" in text and "2960" not in text and "lời của AI" not in text
    # the next low-volume candle on the coin is the same idea: no second shadow, no second note
    again = client.post("/shadow-setups", json={**star, "candle_ts": WAVE["candle_ts"]}, headers=AUTH)
    assert again.json() == {"duplicate": True} and telegram.call_count == 1
    real = client.post("/signals", json={**WAVE, "rr": 3.0}, headers=AUTH)
    assert real.status_code == 201 and real.json()["notified"] is True and telegram.call_count == 2
    assert [(s.skip_reason, s.pattern, s.setup_score) for s in store.list_open_shadows()] == [
        ("low_volume", "morning_star", 6), ("method_shadow_mode", "engulfing", 6)]
    repeat = client.post("/signals", json={**WAVE, "rr": 3.0, "candle_ts": WAVE["candle_ts"] + 3600}, headers=AUTH)
    assert repeat.json()["shadow"] == {"duplicate": True} and telegram.call_count == 2


@respx.mock
def test_a_live_methods_shadow_never_sends_a_note(client, store):
    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True})
    r = client.post("/shadow-setups", json={**WAVE, "method": "trend-pullback", "skip_reason": "no_confirmation"}, headers=AUTH)
    assert r.status_code == 201 and "notified" not in r.json() and not telegram.called


@respx.mock
def test_a_stronger_zone_is_sent_while_a_weaker_shadow_is_open(client, store, wave_in_shadow):
    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})

    def signal(score, hours):
        return client.post("/signals", json={**WAVE, "rr": 3.0, "setup_score": score, "candle_ts": WAVE["candle_ts"] + hours * 3600},
                           headers=AUTH).json()["notified"]

    def note(score, hours):
        return client.post("/shadow-setups", json={**WAVE, "skip_reason": "low_volume", "setup_score": score,
                                                   "candle_ts": WAVE["candle_ts"] + hours * 3600}, headers=AUTH).status_code

    assert [signal(2, 0), signal(2, 1), signal(8, 2), signal(6, 3)] == [True, False, True, False]
    assert note(9, 4) == 200
    assert telegram.call_count == 2


@respx.mock
def test_live_wave_pullback_sends_entry_stop_and_target(client, store):
    import json

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    text = lambda i: json.loads(telegram.calls[i].request.content)["text"]
    low_volume = {**WAVE, "skip_reason": "low_volume", "setup_score": 4}
    assert client.post("/shadow-setups", json=low_volume, headers=AUTH).json()["notified"] is True
    assert "Chưa đủ điều kiện vào lệnh" in text(0) and "2960" not in text(0) and "3120" not in text(0)

    signal = {**WAVE, "rr": 3.0, "quality_tier": "high_q", "scorecard": "✅ Chạm 2 vùng trùng nhau", "context_lines": "✅ D1 tăng <b>",
              "context": {"d1": {"label": "with"}, "btc": None}, "candle_ts": WAVE["candle_ts"] + 3600}
    r = client.post("/signals", json=signal, headers=AUTH)
    assert r.status_code == 201 and r.json()["accepted"] and r.json()["notified"], r.json()
    assert "SCANNER" in text(1) and "Chạm 2 vùng" in text(1) and "⭐" in text(1)
    assert all(level in text(1) for level in ("Entry", "3000", "SL", "2960", "Mốc", "3120", "không chốt ở đây"))
    assert "TP" not in text(1)
    (opened,) = store.list_open()
    assert (opened.pattern, opened.setup_score) == ("engulfing", 6)
    assert opened.context == {"d1": {"label": "with"}, "btc": None}
    assert "<b>Bối cảnh</b>\n✅ D1 tăng &lt;b&gt;" in text(1)
    by = client.get("/stats", params={"method": "wave-pullback"}, headers=AUTH).json()["by_context"]
    assert by["d1"]["with"]["total"] == 1 and by["btc"] == {}
    assert (opened.management["final"], opened.management["exits"], opened.management["trail_distance"]) == (None, [], 120.0)
    # with the signal open, a low-volume candle on the coin says nothing
    later = client.post("/shadow-setups", json={**low_volume, "setup_score": 5, "candle_ts": WAVE["candle_ts"] + 7200}, headers=AUTH)
    assert later.json() == {"duplicate": True} and telegram.call_count == 2


@respx.mock
def test_a_second_wave_signal_waits_until_the_first_is_closed(client, store):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from service.models import SignalRecord

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})

    def send(hours, **over):
        return client.post("/signals", json={**WAVE, "rr": 3.0, "setup_score": None, "candle_ts": WAVE["candle_ts"] + hours * 3600, **over}, headers=AUTH)

    assert send(0).json()["notified"] is True
    first = store.list_open()[0]
    with store.engine.begin() as db:     # past dedupe_hours
        db.execute(update(SignalRecord).values(created_at=datetime.now(timezone.utc) - timedelta(hours=30)))
    assert send(30).json()["held_back"] == "repeat_not_better" and telegram.call_count == 1
    store.close_signal(first.id, "CLOSED_BE", 0.5, datetime.now(timezone.utc))
    assert send(31).json()["notified"] is True and telegram.call_count == 2


@respx.mock
def test_a_setup_that_only_misses_the_d1_adx_sends_one_note(client, store):
    import json

    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})

    def shadow(reason, hours, **over):
        return client.post("/shadow-setups", json={**WAVE, "setup_score": None, "skip_reason": reason,
                                                   "candle_ts": WAVE["candle_ts"] + hours * 3600, **over}, headers=AUTH)

    # a weaker shadow left open (up to 10 days) must not hide it
    assert shadow("low_volume", 0).json()["notified"] is True
    assert shadow("d1_adx_high", 1).json()["notified"] is True and telegram.call_count == 2
    text = json.loads(telegram.calls[1].request.content)["text"]
    assert "Chưa đủ điều kiện vào lệnh: chỉ sai ADX D1" in text and "2960" not in text and "3120" not in text
    assert [s.skip_reason for s in store.list_open_shadows()] == ["low_volume", "d1_adx_high"]
    # told once: neither the next candle nor a weaker one says it again
    assert shadow("d1_adx_high", 2).json() == shadow("below_fast_ema", 3).json() == {"duplicate": True}
    assert shadow("d1_adx_high", 0, symbol="BTC/USDT:USDT").json()["notified"] is True
    assert shadow("low_volume", 1, symbol="BTC/USDT:USDT").json() == {"duplicate": True} and telegram.call_count == 3
    # an open signal silences the notes too
    assert client.post("/signals", json={**WAVE, "symbol": "SOL/USDT:USDT", "rr": 3.0}, headers=AUTH).status_code == 201
    assert shadow("d1_adx_high", 4, symbol="SOL/USDT:USDT").json() == {"duplicate": True} and telegram.call_count == 4
