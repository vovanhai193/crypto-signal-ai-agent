import json

import httpx
import respx
import pytest
from fastapi.testclient import TestClient

from service.app import app, get_atr_fetcher, get_store, get_price_fetcher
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
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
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


@respx.mock
def test_accepted_signal_creates_agent_run_record(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    response = client.post("/signals", json=GOOD, headers=AUTH)
    record_id = response.json()["id"]

    store = app.dependency_overrides[get_store]()
    runs = store.list_agent_runs()
    assert len(runs) == 1
    assert runs[0].outcome == "ACCEPTED"
    assert runs[0].signal_id == record_id


def test_rejected_signal_creates_agent_run_record_with_errors(client):
    bad = dict(GOOD, take_profits=[50100.0], rr=0.2)
    client.post("/signals", json=bad, headers=AUTH)

    store = app.dependency_overrides[get_store]()
    runs = store.list_agent_runs()
    assert len(runs) == 1
    assert runs[0].outcome == "REJECTED"
    assert "rr_below_min" in runs[0].errors


@respx.mock
def test_duplicate_signal_does_not_create_a_second_agent_run(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    client.post("/signals", json=GOOD, headers=AUTH)
    client.post("/signals", json=GOOD, headers=AUTH)  # trùng candle_ts -> 200 duplicate

    store = app.dependency_overrides[get_store]()
    assert len(store.list_agent_runs()) == 1


def test_empty_signal_api_token_is_rejected_at_startup(tmp_path, monkeypatch):
    # Critical finding from final review: an empty SIGNAL_API_TOKEN made
    # `Authorization: Bearer ` (empty) authenticate successfully. The service
    # must refuse to even construct its dependency check with an empty/unset
    # token rather than silently accept it as a valid secret.
    monkeypatch.setenv("SIGNAL_API_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    from service.app import require_api_token

    with pytest.raises(RuntimeError, match="SIGNAL_API_TOKEN"):
        require_api_token(authorization="Bearer ")


def test_get_signals_requires_auth(client):
    # Regression (final review, Important #7): GET /signals had no auth at
    # all, leaking entry/SL/TP and whether a symbol already has an open
    # signal — exactly the disclosure POST's auth check is meant to prevent.
    response = client.get("/signals")
    assert response.status_code == 401


def test_get_signals_with_valid_auth_succeeds(client):
    response = client.get("/signals", headers=AUTH)
    assert response.status_code == 200


@respx.mock
def test_get_signals_includes_suggested_volume(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    client.post("/signals", json=GOOD, headers=AUTH)
    response = client.get("/signals", headers=AUTH)
    [signal] = response.json()
    # GOOD: entry=50000.0, stop_loss=49000.0 -> risk=1000; config/config.yaml
    # thật có risk_per_trade_usd=20 -> volume kỳ vọng 0.02, notional kỳ vọng
    # 0.02 * 50000 = 1000 USDT.
    assert signal["suggested_volume"] == pytest.approx(0.02)
    assert signal["suggested_volume_usdt"] == pytest.approx(1000.0)


def test_missing_auth_short_circuits_before_body_is_parsed(client):
    # Regression (final review, Important #3): auth must be resolved before
    # the body is validated, so an unauthenticated caller never sees the
    # pydantic schema (field names/types) for a malformed body.
    response = client.post("/signals", json={"not": "a valid signal payload"})
    assert response.status_code == 401


@respx.mock
def test_price_fetcher_failure_returns_503_not_500(client):
    # Regression (final review, Important #6): an unguarded live-price fetch
    # (exchange timeout, delisted symbol, zero/NaN price) must not turn an
    # otherwise-ordinary rejection into an unhandled 500.
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: (_ for _ in ()).throw(RuntimeError("boom")))
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 503
    assert "live_price_unavailable" in response.json()["errors"]


@respx.mock
def test_accepted_response_reports_telegram_notification_status(client):
    # Minor-adjacent but directly observable from the Critical/Important fix:
    # a failed Telegram push must not be silently swallowed from the caller.
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(404, json={"ok": False})
    )
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["notified"] is False


def test_create_agent_run_requires_auth(client):
    response = client.post(
        "/agent-runs", json={"symbol": "BTC/USDT:USDT", "method": "trend-pullback", "summary": "x"}
    )
    assert response.status_code == 401


def test_create_agent_run_persists_no_setup_outcome(client):
    response = client.post(
        "/agent-runs",
        json={"symbol": "BTC/USDT:USDT", "method": "trend-pullback", "summary": "HTF không có xu hướng rõ"},
        headers=AUTH,
    )
    assert response.status_code == 201
    store = app.dependency_overrides[get_store]()
    [run] = store.list_agent_runs()
    assert run.outcome == "NO_SETUP"
    assert run.summary == "HTF không có xu hướng rõ"


@respx.mock
def test_accepted_signal_still_notifies_when_journal_write_fails(client):
    # Final review, Important #1: record_agent_run sat unguarded between
    # store.save and send_telegram_message. A transient journal failure
    # (e.g. sqlite "database is locked" from a concurrent tracker.py write)
    # must not turn an already-saved, trackable signal into one the user is
    # never told about — especially since a retry hits the duplicate branch
    # and the notification is then lost for good, not just delayed.
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    store = app.dependency_overrides[get_store]()
    store.record_agent_run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database is locked"))

    response = client.post("/signals", json=GOOD, headers=AUTH)

    assert response.status_code == 201
    assert response.json()["accepted"] is True
    assert tg_route.called


def test_rejected_signal_still_returns_422_when_journal_write_fails(client):
    # Same guard as above, for the REJECTED call site (service/app.py:104):
    # a broken journal must not turn a clean 422 + real error codes into an
    # opaque 500 that hides the actual guardrail violation from the agent.
    store = app.dependency_overrides[get_store]()
    store.record_agent_run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database is locked"))

    bad = dict(GOOD, take_profits=[50100.0], rr=0.2)
    response = client.post("/signals", json=bad, headers=AUTH)

    assert response.status_code == 422
    assert "rr_below_min" in response.json()["errors"]


@respx.mock
def test_telegram_notification_failure_sends_a_separate_error_alert(client):
    # User request: alert when something about the Telegram bot goes wrong.
    # The main signal push fails (e.g. the bot is misconfigured) — the
    # caller already sees notified=False, but nothing proactively surfaced
    # that fact before. A short fallback alert, via the same bot/chat but
    # with no HTML parse_mode, must now be attempted as a second call.
    route = respx.post("https://api.telegram.org/bottg-token/sendMessage")
    route.side_effect = [
        httpx.Response(404, json={"ok": False}),  # main signal push fails
        httpx.Response(200, json={"ok": True}),  # fallback alert succeeds
    ]
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["notified"] is False
    assert route.call_count == 2
    alert_body = json.loads(route.calls[1].request.content)
    assert "parse_mode" not in alert_body  # plain-text fallback, not HTML


def test_unhandled_exception_returns_500_json_instead_of_crashing():
    # A global error handler: any exception the route code itself doesn't
    # catch (a bug, a DB hiccup inside store.list_open_info) must come back
    # as a clean 500 JSON body, not an unhandled traceback / connection drop.
    store = SignalStore("sqlite:///:memory:")
    store.list_open_info = lambda: (_ for _ in ()).throw(RuntimeError("db hiccup"))
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.post("/signals", json=GOOD, headers=AUTH)
    app.dependency_overrides.clear()
    assert response.status_code == 500
    assert response.json() == {"error": "internal_error"}


@respx.mock
def test_unhandled_exception_sends_a_telegram_alert(monkeypatch):
    # The whole point of "bắn noti khi có lỗi" — an unexpected crash should
    # not just sit in a log file nobody is watching.
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    alert_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    store = SignalStore("sqlite:///:memory:")
    store.list_open_info = lambda: (_ for _ in ()).throw(RuntimeError("db hiccup"))
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/signals", json=GOOD, headers=AUTH)
    app.dependency_overrides.clear()
    assert alert_route.called


@respx.mock
def test_unhandled_exception_handler_does_not_crash_when_alert_itself_fails(monkeypatch):
    # The alert-on-crash path must not become a second unhandled exception —
    # that would defeat the whole point of a global handler.
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        side_effect=httpx.ConnectError("down")
    )
    store = SignalStore("sqlite:///:memory:")
    store.list_open_info = lambda: (_ for _ in ()).throw(RuntimeError("db hiccup"))
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.post("/signals", json=GOOD, headers=AUTH)
    app.dependency_overrides.clear()
    assert response.status_code == 500
    assert response.json() == {"error": "internal_error"}


def test_get_stats_requires_auth(client):
    response = client.get("/stats")
    assert response.status_code == 401


def test_get_stats_with_valid_auth_succeeds(client):
    response = client.get("/stats", headers=AUTH)
    assert response.status_code == 200
    assert "win_rate" in response.json()


@respx.mock
def test_get_stats_filters_by_method_symbol_direction(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    # Hai signal khác nhau đúng 1 field (symbol) để xác nhận filter là AND,
    # không phải OR — lọc theo symbol của GOOD phải loại signal kia.
    other_symbol = dict(GOOD, symbol="ETH/USDT:USDT", candle_ts=GOOD["candle_ts"] + 1)
    client.post("/signals", json=GOOD, headers=AUTH)
    client.post("/signals", json=other_symbol, headers=AUTH)

    response = client.get(
        "/stats", params={"symbol": GOOD["symbol"], "direction": GOOD["direction"], "method": GOOD["method"]},
        headers=AUTH,
    )
    assert response.json()["active"] == 1  # chỉ signal khớp cả 3 filter


def test_get_stats_without_filters_returns_full_stats_shape(client):
    # Không truyền filter nào -> tương đương store.list_all() đầy đủ (hành vi
    # cũ), và response có field recent_outcomes mới.
    response = client.get("/stats", headers=AUTH)
    assert response.status_code == 200
    assert "recent_outcomes" in response.json()


def test_get_stats_filter_matching_nothing_returns_valid_empty_stats(client):
    # Trọng tâm review: symbol lạ/gõ sai không được crash — phải trả 200
    # với stats rỗng hợp lệ, giống compute_stats([]).
    response = client.get("/stats", params={"symbol": "DOES-NOT-EXIST"}, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["closed"] == 0
    assert response.json()["recent_outcomes"] == []


def test_get_agent_runs_requires_auth(client):
    response = client.get("/agent-runs")
    assert response.status_code == 401


def test_get_agent_runs_filters_by_symbol_and_method(client):
    store = app.dependency_overrides[get_store]()
    store.record_agent_run("BTC/USDT:USDT", "trend-pullback", "REJECTED", errors=["rr_below_min"])
    store.record_agent_run("ETH/USDT:USDT", "trend-pullback", "NO_SETUP", summary="sideway")

    response = client.get(
        "/agent-runs", params={"symbol": "BTC/USDT:USDT", "method": "trend-pullback"}, headers=AUTH
    )
    assert response.status_code == 200
    [run] = response.json()
    assert run["outcome"] == "REJECTED"
    assert run["errors"] == ["rr_below_min"]


def test_get_agent_runs_without_filters_returns_all_within_limit(client):
    store = app.dependency_overrides[get_store]()
    for i in range(3):
        store.record_agent_run("BTC/USDT:USDT", "trend-pullback", "NO_SETUP", summary=f"run {i}")

    response = client.get("/agent-runs", params={"limit": 2}, headers=AUTH)
    assert response.status_code == 200
    runs = response.json()
    assert len(runs) == 2
    assert runs[0]["summary"] == "run 2"  # gần nhất trước


def test_atr_fetcher_failure_returns_503_and_no_signal(client):
    # ATR is fetched server-side (never trusted from the payload); without
    # it the drift guardrail can't run, so fail closed like live price does.
    def boom(symbol, timeframe=None):
        raise RuntimeError("binance down")

    app.dependency_overrides[get_atr_fetcher] = lambda: boom
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 503
    assert response.json()["errors"] == ["live_atr_unavailable"]
    assert client.get("/signals", headers=AUTH).json() == []


def test_drift_is_judged_against_server_side_atr(client):
    # Live price 50100 vs entry 50000: 0.2% — fine by the pct cap, but with
    # a server-side ATR of 100 that is 1 ATR of drift -> rejected.
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50100.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 100.0)
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 422
    assert "price_drift_exceeded" in response.json()["errors"]


def test_concurrent_signals_cannot_exceed_max_active_total(client, monkeypatch, tmp_path):
    # The agent now emits from parallel threads: count-then-save must be
    # atomic, or two requests that both read "one slot left" both get in.
    import threading
    import time

    import service.app as app_module

    monkeypatch.setattr(app_module.cfg.signals, "max_active_total", 1)
    store = SignalStore(f"sqlite:///{tmp_path}/race.db")
    real_list = store.list_open_info

    def slow_list():
        result = real_list()
        time.sleep(0.2)  # widen the count -> save window
        return result

    store.list_open_info = slow_list
    app.dependency_overrides[get_store] = lambda: store

    results = []

    def post(symbol):
        results.append(client.post("/signals", json={**GOOD, "symbol": symbol}, headers=AUTH).status_code)

    with respx.mock:
        respx.post(url__regex=r"https://api\.telegram\.org/.*").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        threads = [threading.Thread(target=post, args=(s,)) for s in ("A/USDT:USDT", "B/USDT:USDT")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert sorted(results) == [201, 422]
    assert len(store.list_open()) == 1



@respx.mock
def test_accepted_signal_stores_the_telegram_message_id(tmp_path, monkeypatch):
    from service.store import SignalStore

    store = SignalStore(f"sqlite:///{tmp_path}/mid.db")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 991}})
    )
    try:
        with TestClient(app) as c:
            r = c.post("/signals", json=GOOD, headers={"Authorization": "Bearer test-token"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 201 and r.json()["notified"] is True
    [rec] = store.list_all()
    assert rec.telegram_notified is True and rec.telegram_message_id == 991


@respx.mock
def test_accepted_signal_stores_the_method_management_plan(client):
    from service.app import get_store as _gs
    from service.management import Plan

    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})
    )
    body = dict(GOOD, take_profits=[51500.0, 53000.0], rr=3.0, quality_tier="high_q")
    assert client.post("/signals", json=body, headers=AUTH).status_code == 201
    store = app.dependency_overrides[_gs]()
    [record] = store.list_open()
    plan = Plan.from_json(record.management)
    # config.yaml, trend-pullback: 40% at TP1, 40% at 2.5R, the rest to TP2 with trailing
    assert [(e.price, e.fraction) for e in plan.exits] == [(51500.0, 0.4), (52500.0, 0.4)]
    assert plan.final == 53000.0 and plan.trail and record.quality_tier == "high_q"
    listed = client.get("/signals", headers=AUTH).json()[0]
    assert listed["quality_tier"] == "high_q" and listed["management"]["exits"][1]["label"] == "2.5R"
