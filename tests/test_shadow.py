"""Shadow setups: setups the agent computed but chose not to send (or the
service rejected), tracked like real signals so the rules that dropped them
can be judged on outcomes. They must never reach Telegram, the live
signal list, the caps/dedupe, or the live stats the agent reads."""

from datetime import datetime, timezone

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from scripts.agent_tools import TOOL_SCHEMAS, record_shadow_setup_tool
from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.store import SignalStore
from shared.schemas import ShadowSetupPayload, SignalPayload

pytestmark = pytest.mark.usefixtures("sent_as_a_candle_opens")

AUTH = {"Authorization": "Bearer test-token"}

SHADOW = dict(
    symbol="ZEC/USDT:USDT", direction="SHORT", entry=715.61, stop_loss=730.05,
    take_profits=[712.52], confidence=None, reasons=["RR 0.21 < min_rr"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_797_242_400,
    skip_reason="rr_below_min",
)

LIVE = dict(
    symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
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
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# --- store -------------------------------------------------------------------

def test_shadow_is_isolated_from_every_live_signal_read(store):
    store.save_shadow(ShadowSetupPayload(**SHADOW), rr=0.21)
    assert store.list_open() == []
    assert store.list_open_info() == []
    assert store.list_all() == []
    [shadow] = store.list_open_shadows()
    assert shadow.skip_reason == "rr_below_min" and shadow.status == "ACTIVE"
    assert shadow.created_at.tzinfo is not None


def test_close_shadow_updates_status(store):
    shadow = store.save_shadow(ShadowSetupPayload(**SHADOW), rr=0.21)
    store.close_shadow(shadow.id, "CLOSED_WIN", 0.21, datetime(2026, 12, 15, tzinfo=timezone.utc))
    assert store.list_open_shadows() == []
    [closed] = store.list_all_shadows()
    assert closed.status == "CLOSED_WIN" and closed.outcome_rr == 0.21


# --- POST /shadow-setups -----------------------------------------------------

def test_post_shadow_accepts_d1_zone_and_stats_group_it(client, store):
    response = client.post("/shadow-setups", json={**SHADOW, "skip_reason": "d1_zone"}, headers=AUTH)
    assert response.status_code == 201
    [shadow] = store.list_all_shadows()
    store.close_shadow(shadow.id, "CLOSED_LOSS", -1.0, datetime(2026, 12, 15, tzinfo=timezone.utc))
    stats = client.get("/stats", params={"source": "shadow"}, headers=AUTH).json()
    assert stats["by_skip_reason"]["d1_zone"]["losses"] == 1


def test_post_shadow_requires_auth(client):
    assert client.post("/shadow-setups", json=SHADOW).status_code == 401


@respx.mock
def test_post_shadow_records_without_telegram_or_live_signal(client, store):
    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    response = client.post("/shadow-setups", json=SHADOW, headers=AUTH)
    assert response.status_code == 201
    assert not telegram.called
    assert client.get("/signals", headers=AUTH).json() == []
    [shadow] = store.list_all_shadows()
    # RR is recomputed from geometry, never taken from the agent.
    assert shadow.rr == pytest.approx((715.61 - 712.52) / (730.05 - 715.61))


def test_post_shadow_with_wrong_sl_side_is_rejected(client, store):
    bad = {**SHADOW, "stop_loss": 709.8}  # SHORT with SL below entry
    response = client.post("/shadow-setups", json=bad, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["errors"] == ["invalid_sl_side"]
    assert store.list_all_shadows() == []


def test_repeated_shadow_while_one_is_active_is_not_double_counted(client, store):
    # ZEC was dropped 6 hours in a row for the same reason: that is one
    # trade, not six — counting each would inflate the sample.
    client.post("/shadow-setups", json=SHADOW, headers=AUTH)
    again = client.post("/shadow-setups", json={**SHADOW, "candle_ts": SHADOW["candle_ts"] + 3600}, headers=AUTH)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert len(store.list_all_shadows()) == 1


def test_shadow_skipped_when_a_live_signal_is_already_active(client, store):
    client.post("/signals", json=LIVE, headers=AUTH)
    shadow = {**SHADOW, "symbol": "BTC/USDT:USDT", "direction": "LONG",
              "entry": 50000.0, "stop_loss": 49000.0, "take_profits": [50500.0]}
    response = client.post("/shadow-setups", json=shadow, headers=AUTH)
    assert response.json().get("duplicate") is True
    assert store.list_all_shadows() == []


# --- service-rejected signals become shadows ---------------------------------

def test_service_rejected_signal_is_kept_as_shadow_with_errors(client, store):
    low_rr = {**LIVE, "take_profits": [50500.0], "rr": 0.5}
    response = client.post("/signals", json=low_rr, headers=AUTH)
    assert response.status_code == 422
    [shadow] = store.list_all_shadows()
    assert shadow.skip_reason == "rejected_by_service"
    assert "rr_below_min" in shadow.errors
    assert store.list_all() == []


def test_service_rejected_signal_with_broken_geometry_is_not_kept(client, store):
    client.post("/signals", json={**LIVE, "stop_loss": 51000.0}, headers=AUTH)
    assert store.list_all_shadows() == []


# --- GET /stats --------------------------------------------------------------

def test_stats_default_is_live_only_and_shadow_is_opt_in(client, store):
    shadow = store.save_shadow(ShadowSetupPayload(**SHADOW), rr=0.21)
    store.close_shadow(shadow.id, "CLOSED_LOSS", -1.0, datetime(2026, 12, 15, tzinfo=timezone.utc))

    live = client.get("/stats", headers=AUTH).json()
    assert live["total_signals"] == 0  # what the agent reads via get_setup_history

    shadow_stats = client.get("/stats", params={"source": "shadow"}, headers=AUTH).json()
    assert shadow_stats["total_signals"] == 1 and shadow_stats["losses"] == 1
    assert shadow_stats["by_skip_reason"]["rr_below_min"]["losses"] == 1


def test_stats_rejects_unknown_source(client):
    assert client.get("/stats", params={"source": "bogus"}, headers=AUTH).status_code == 422


# --- tracker -----------------------------------------------------------------

def test_shadow_tracker_closes_shadow_on_tp_touch(store):
    from service.tracker import run_shadow_tracker
    from shared.config import load_config
    from toolkit.binance_client import timeframe_to_ms

    cfg = load_config("config/config.yaml")
    tf = cfg.signals.tracker_timeframe
    tf_ms = timeframe_to_ms(tf)
    ltf_ms = timeframe_to_ms(cfg.timeframes.presets[cfg.timeframes.active].ltf)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    candle_ts = (now_ms // ltf_ms) * ltf_ms // 1000 - ltf_ms // 1000
    shadow = store.save_shadow(ShadowSetupPayload(**{**SHADOW, "candle_ts": candle_ts}), rr=0.21)
    [stored] = store.list_open_shadows()
    created_floor_ms = (int(stored.created_at.timestamp() * 1000) // tf_ms) * tf_ms

    class Exchange:
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if timeframe == tf:  # SHORT: low reaches TP 712.52, high stays under SL
                return [[created_floor_ms, 715.0, 716.0, 712.0, 712.4, 10.0]]
            return []

    assert run_shadow_tracker(cfg, store, Exchange()) == [shadow.id]
    [closed] = store.list_all_shadows()
    assert (closed.status, closed.close_reason) == ("CLOSED_BE", "TP")  # 0.21R: under signals.min_win_r


# --- agent tool --------------------------------------------------------------

def test_record_shadow_tool_is_exposed_with_skip_reason_enum():
    [schema] = [t for t in TOOL_SCHEMAS if t["function"]["name"] == "record_shadow_setup"]
    props = schema["function"]["parameters"]["properties"]
    assert "rr_below_min" in props["skip_reason"]["enum"]
    assert "pullback_not_reached" not in props["skip_reason"]["enum"]
    offered = set(props["skip_reason"]["enum"])
    assert {"pullback_too_young", "no_setup_zone", "shallow_pullback", "no_confirmation", "far_from_zone"} <= offered
    # replaced on 2026-12-20: still valid for stored rows, not offered to the agent
    assert not {"no_order_block_touch", "no_ltf_reaction", "weak_reaction"} & offered
    assert "rr" not in props  # service recomputes it


def test_record_shadow_tool_dry_run_does_not_post():
    with respx.mock:
        route = respx.post("https://signals.example.com/shadow-setups")
        result = record_shadow_setup_tool(SHADOW, "https://signals.example.com", "tok", dry_run=True)
        assert not route.called
        assert result["dry_run"] is True


@respx.mock
def test_record_shadow_tool_posts_when_not_dry_run():
    route = respx.post("https://signals.example.com/shadow-setups").mock(
        return_value=httpx.Response(201, json={"id": 1})
    )
    result = record_shadow_setup_tool(SHADOW, "https://signals.example.com", "tok", dry_run=False)
    assert route.called and result == {"status_code": 201, "body": {"id": 1}}


def test_record_shadow_tool_rejects_bad_schema_without_raising():
    result = record_shadow_setup_tool({"symbol": "X"}, "https://signals.example.com", "tok", dry_run=True)
    assert "error" in result


def test_shadow_payload_accepts_signal_payload_fields_for_rejections():
    # The service builds a shadow straight from a rejected SignalPayload.
    signal = SignalPayload(**LIVE)
    shadow = ShadowSetupPayload.from_signal(signal, skip_reason="rejected_by_service")
    assert shadow.entry == signal.entry and shadow.confidence == 0.7


# --- review fixes ------------------------------------------------------------

def test_drift_rejected_shadow_is_reanchored_to_the_live_price(client, store):
    # Agent's entry was unreachable when sent (that's why it was rejected);
    # scoring the shadow at it would credit fills that could never happen.
    # The honest counterfactual is "entered at market, now".
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50400.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    response = client.post("/signals", json=LIVE, headers=AUTH)  # 0.4 ATR drift
    assert "price_drift_exceeded" in response.json()["errors"]
    [shadow] = store.list_all_shadows()
    assert shadow.entry == 50400.0
    assert shadow.rr == pytest.approx((51500.0 - 50400.0) / (50400.0 - 49000.0))


def test_drift_rejected_shadow_dropped_when_live_price_is_past_tp(client, store):
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 51600.0)
    client.post("/signals", json=LIVE, headers=AUTH)
    assert store.list_all_shadows() == []


def test_shadow_stats_break_down_service_rejections_by_guardrail_error(client, store):
    client.post("/signals", json={**LIVE, "take_profits": [50500.0], "rr": 0.5}, headers=AUTH)
    stats = client.get("/stats", params={"source": "shadow"}, headers=AUTH).json()
    assert stats["by_service_error"]["rr_below_min"]["total_signals"] == 1


def test_fib_label_is_stored_on_signals_and_shadows_and_carried_into_a_rejected_shadow(store):
    signal = store.save(SignalPayload(**LIVE, fib_zone=True))
    assert store.list_open()[0].fib_zone is True and signal.fib_zone is True
    store.save_shadow(ShadowSetupPayload(**SHADOW, fib_zone=False), rr=0.21)
    assert store.list_open_shadows()[0].fib_zone is False
    rejected = ShadowSetupPayload.from_signal(SignalPayload(**LIVE, fib_zone=True), "rejected_by_service")
    assert rejected.fib_zone is True
    assert ShadowSetupPayload(**SHADOW).fib_zone is None  # other methods / no block: unlabelled


def test_poc_label_is_stored_on_signals_and_shadows_and_carried_into_a_rejected_shadow(store):
    signal = store.save(SignalPayload(**LIVE, poc_zone=True))
    assert store.list_open()[0].poc_zone is True and signal.poc_zone is True
    store.save_shadow(ShadowSetupPayload(**SHADOW, poc_zone=False), rr=0.21)
    assert store.list_open_shadows()[0].poc_zone is False
    rejected = ShadowSetupPayload.from_signal(SignalPayload(**LIVE, poc_zone=True), "rejected_by_service")
    assert rejected.poc_zone is True
    assert ShadowSetupPayload(**SHADOW).poc_zone is None  # other methods / no PoC: unlabelled


def test_an_old_database_gets_the_poc_column(tmp_path):
    import sqlite3

    from service.store import SignalStore

    db = tmp_path / "old.db"
    SignalStore(f"sqlite:///{db}").save(SignalPayload(**LIVE))
    conn = sqlite3.connect(db)
    for table in ("signals", "shadow_signals"):
        conn.execute(f"ALTER TABLE {table} DROP COLUMN poc_zone")
        conn.execute("PRAGMA user_version = 0")  # as a database of then
    conn.commit()
    conn.close()
    assert SignalStore(f"sqlite:///{db}").list_open()[0].poc_zone is None


def test_pattern_is_stored_and_added_to_an_old_db(store, tmp_path):
    import sqlite3

    assert store.save(SignalPayload(**LIVE, pattern="hammer")).pattern == "hammer"
    assert store.list_open()[0].context is None
    store.save_shadow(ShadowSetupPayload(**SHADOW, pattern="piercing", context={"oi": {"label": "flat"}}), rr=0.21)
    assert store.list_open_shadows()[0].pattern == "piercing"
    assert store.list_open_shadows()[0].context == {"oi": {"label": "flat"}}
    db = tmp_path / "old.db"
    SignalStore(f"sqlite:///{db}").save(SignalPayload(**LIVE))
    conn = sqlite3.connect(db)
    for table in ("signals", "shadow_signals"):
        conn.execute(f"ALTER TABLE {table} DROP COLUMN pattern")
        conn.execute(f"ALTER TABLE {table} DROP COLUMN context")
        conn.execute("PRAGMA user_version = 0")  # as a database of then
    conn.commit()
    conn.close()
    assert SignalStore(f"sqlite:///{db}").list_open()[0].pattern is None


def test_zone_type_is_stored_on_signals_and_shadows(store):
    signal = store.save(SignalPayload(**LIVE, zone_type="order_block+ema50"))
    assert signal.zone_type == "order_block+ema50" and store.list_open()[0].zone_type == "order_block+ema50"
    store.save_shadow(ShadowSetupPayload(**SHADOW, zone_type="prior_high"), rr=0.21)
    assert store.list_open_shadows()[0].zone_type == "prior_high"
    rejected = ShadowSetupPayload.from_signal(SignalPayload(**LIVE, zone_type="ema50"), "rejected_by_service")
    assert rejected.zone_type == "ema50"
