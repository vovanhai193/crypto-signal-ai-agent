import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.deps import get_funding_fetcher
from service.real_store import RealTradeStore
from service.store import SignalStore
from shared.schemas import Direction, SignalPayload

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    for k, v in dict(SIGNAL_API_TOKEN="test-token", TELEGRAM_BOT_TOKEN="tg-token", TELEGRAM_CHAT_ID="chat1").items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TELEGRAM_OWNER_ID", raising=False)
    store = SignalStore(f"sqlite:///{tmp_path}/t.db")
    price = {"now": 101.0}

    def fetch(symbol):
        if price["now"] is None:
            raise RuntimeError("exchange down")
        return price["now"]

    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: fetch
    funding = {"points": []}  # None: it cannot be read

    def fetch_funding(symbol, start, end):
        if funding["points"] is None:
            raise RuntimeError("funding down")
        return funding["points"]

    app.dependency_overrides[get_funding_fetcher] = lambda: fetch_funding
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    sig = store.save(SignalPayload(
        symbol="SOL/USDT:USDT", direction=Direction.LONG, entry=100, stop_loss=98, take_profits=[104, 108], rr=4,
        confidence=0.6, reasons=["x"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000))
    with TestClient(app, headers=AUTH) as c:
        c.store, c.real, c.price, c.sid, c.funding = store, RealTradeStore(store.engine), price, sig.id, funding
        yield c
    app.dependency_overrides.clear()


def enter(c, **edit):
    return c.post(f"/signals/{c.sid}/real", json={"action": "enter", **edit})


def dump(record):
    return {col.name: getattr(record, col.name) for col in record.__table__.columns}


def test_enter_creates_a_trade_and_leaves_the_signal_alone(env):
    before = dump(env.store.get(env.sid))
    r = enter(env, stop_loss=97)
    assert r.status_code == 201
    body = r.json()
    assert (body["trade"]["status"], body["trade"]["signal_id"], body["trade"]["stop_loss"]) == ("PENDING", env.sid, 97)
    assert "CHỜ KHỚP" in body["message"]["text"] and body["message"]["reply_markup"]
    env.patch(f"/real-trades/{body['trade']['id']}", json={"entry": 99.5, "take_profits": [109]})
    assert dump(env.store.get(env.sid)) == before


def test_a_double_tap_makes_one_trade(env):
    first, second = enter(env), enter(env)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["trade"]["id"] == second.json()["trade"]["id"] and len(env.real.list()) == 1


def test_numbers_sent_to_a_signal_already_entered_edit_the_trade(env):
    enter(env)
    r = enter(env, stop_loss=97)
    assert r.status_code == 200 and r.json()["trade"]["stop_loss"] == 97 and len(env.real.list()) == 1


def test_skip_once_then_enter_after_all(env):
    skip = lambda: env.post(f"/signals/{env.sid}/real", json={"action": "skip"})  # noqa: E731
    assert (skip().status_code, skip().status_code) == (201, 200)
    assert enter(env).status_code == 201
    assert [t.status for t in env.real.list()] == ["SKIPPED", "PENDING"]
    assert skip().status_code == 409  # the trade is running


def test_entering_a_closed_signal(env):
    env.store.close_signal(env.sid, "CLOSED_WIN", 2.0, env.store.get(env.sid).created_at)
    r = enter(env)
    assert r.status_code == 409 and r.json()["errors"] == ["signal_closed"] and r.json()["message"]


def test_fill_defaults_to_the_entry_and_a_repeat_keeps_the_price(env):
    tid = enter(env).json()["trade"]["id"]
    t = env.post(f"/real-trades/{tid}/fill", json={}).json()["trade"]
    assert (t["status"], t["fill_price"], t["fill_source"]) == ("OPEN", 100, "user")
    env.post(f"/real-trades/{tid}/fill", json={"price": 100.4})
    t = env.post(f"/real-trades/{tid}/fill").json()["trade"]
    assert t["fill_price"] == 100.4


def test_close_defaults_to_the_live_price_and_can_be_corrected(env):
    tid = enter(env, fill_price=100).json()["trade"]["id"]
    env.price["now"] = 103.0
    t = env.post(f"/real-trades/{tid}/close").json()["trade"]
    assert (t["status"], t["exit_price"], t["close_reason"], t["gross_r"]) == ("CLOSED", 103, "USER", 1.5)
    env.price["now"] = 50.0
    assert env.post(f"/real-trades/{tid}/close").json()["trade"]["exit_price"] == 103  # a repeated tap
    t = env.post(f"/real-trades/{tid}/close", json={"price": 104}).json()["trade"]
    assert t["gross_r"] == 2.0


def test_unfill_and_cancel_can_be_repeated(env):
    tid = enter(env, fill_price=100).json()["trade"]["id"]
    for _ in range(2):
        r = env.post(f"/real-trades/{tid}/unfill")
        assert (r.status_code, r.json()["trade"]["status"]) == (200, "PENDING")
    for _ in range(2):
        r = env.post(f"/real-trades/{tid}/cancel")
        assert (r.status_code, r.json()["trade"]["status"]) == (200, "CANCELLED")
    assert env.post(f"/real-trades/{tid}/close").status_code == 409


def test_reopening_while_another_trade_runs(env):
    tid = enter(env).json()["trade"]["id"]
    env.post(f"/real-trades/{tid}/cancel")
    enter(env)
    r = env.post(f"/real-trades/{tid}/fill")
    assert r.status_code == 409 and r.json()["errors"] == ["active_trade_exists"] and r.json()["message"]


def test_no_price_writes_nothing(env):
    env.price["now"] = None
    r = enter(env)
    assert r.status_code == 503 and r.json()["errors"] == ["live_price_unavailable"] and r.json()["message"]
    assert env.real.list() == []


def test_bad_numbers(env):
    r = enter(env, stop_loss=100.5)
    assert r.status_code == 422 and r.json()["errors"] == ["invalid_sl_side"] and "SL" in r.json()["message"]
    assert enter(env, stop_loss=-1).status_code == 422
    assert enter(env, stoploss=97).status_code == 422
    assert env.real.list() == []


def test_unknown_ids(env):
    assert env.post("/signals/999/real", json={"action": "enter"}).status_code == 404
    assert env.patch("/real-trades/999", json={"entry": 1}).status_code == 404
    assert env.get("/real-trades/999/edit-prompt").status_code == 404


def test_every_route_needs_the_token(env):
    routes = [(m, path) for path, methods in app.openapi()["paths"].items() for m in methods
              if "real" in path or "telegram-messages" in path or "edit-prompt" in path]
    assert len(routes) >= 11
    for method, path in routes:
        for name in ("{signal_id}", "{trade_id}", "{message_id}"):
            path = path.replace(name, "1")
        r = env.request(method, path, headers={"Authorization": "Bearer wrong"})
        assert r.status_code == 401, (method, path)


def test_an_edit_that_races_the_tracker_is_tried_again(env, monkeypatch):
    tid = enter(env).json()["trade"]["id"]
    original, raced = RealTradeStore.update, []

    def update(self, trade_id, version, **values):
        if not raced:
            raced.append(1)
            original(self, trade_id, version, take_profits=[105.0])  # someone else was faster
        return original(self, trade_id, version, **values)

    monkeypatch.setattr(RealTradeStore, "update", update)
    assert env.patch(f"/real-trades/{tid}", json={"stop_loss": 97}).status_code == 200
    t = env.real.get(tid)
    assert (t.stop_loss, t.take_profits) == (97, [105.0])


def test_a_row_that_never_settles_is_reported(env, monkeypatch):
    tid = enter(env).json()["trade"]["id"]
    monkeypatch.setattr(RealTradeStore, "update", lambda *a, **k: None)
    r = env.patch(f"/real-trades/{tid}", json={"stop_loss": 97})
    assert r.status_code == 409 and r.json()["errors"] == ["busy"]


def test_list_filters_by_status(env):
    enter(env)
    assert len(env.get("/real-trades").json()) == 1
    assert env.get("/real-trades", params={"status": "OPEN"}).json() == []


def test_prompts_and_message_links(env):
    assert "entry 100 sl 98 tp 104,108 risk 20" in env.get(f"/signals/{env.sid}/edit-prompt").json()["message"]["text"]
    tid = enter(env).json()["trade"]["id"]
    assert env.get(f"/real-trades/{tid}/edit-prompt").json()["message"]["reply_markup"] == {"remove_keyboard": True}
    assert env.post("/telegram-messages", json={"message_id": 70, "real_trade_id": tid}).status_code == 201
    assert env.get("/telegram-messages/70").json() == {"signal_id": None, "real_trade_id": tid}
    assert env.get("/telegram-messages/71").status_code == 404


SIGNAL = dict(symbol="BTC/USDT:USDT", direction="LONG", entry=101.0, stop_loss=98.0, take_profits=[107.0], rr=2.0,
              confidence=0.7, reasons=["t"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000)


@respx.mock
@pytest.mark.parametrize("owner, enabled, buttons", [("42", True, True), (None, True, False), ("42", False, False)])
def test_signals_carry_buttons_only_when_someone_can_press_them(env, monkeypatch, owner, enabled, buttons):
    import service.app as service_app

    if owner:
        monkeypatch.setenv("TELEGRAM_OWNER_ID", owner)
    monkeypatch.setattr(service_app.cfg.real, "enabled", enabled)
    route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 5}}))
    r = env.post("/signals", json=SIGNAL)
    assert r.status_code == 201
    body = json.loads(route.calls[0].request.content)
    rows = body["reply_markup"]["inline_keyboard"]
    assert len(rows) == (2 if buttons else 1) and "binance.com" in rows[-1][0]["url"]  # the link needs no bot
    if buttons:
        assert rows[0][0]["callback_data"] == f"s:{r.json()['id']}:enter"


def test_switched_off_no_trade_can_start(env, monkeypatch):
    import service.app as service_app

    monkeypatch.setattr(service_app.cfg.real, "enabled", False)
    assert enter(env).status_code == 409 and env.real.list() == []


def test_stats_of_real_trades_are_apart(env):
    enter(env, fill_price=100)
    s = env.get("/stats", params={"source": "real"}).json()
    assert s["trades"]["filled"] == 1 and s["choice"]["entered"]["count"] == 1
    assert env.get("/stats", params={"source": "real", "method": "breakout-volume"}).json()["trades"]["total"] == 0
    assert "choice" not in env.get("/stats").json()


def test_the_agent_has_no_way_to_read_real_trades():
    from scripts.local_run import TOOL_SCHEMAS

    text = json.dumps(TOOL_SCHEMAS)
    assert "real-trades" not in text and "source" not in text and "real_" not in text


def test_overview_and_one_trade_change_nothing(env):
    assert "Không có lệnh real" in env.get("/real-trades/overview").json()["message"]["text"]
    enter(env, fill_price=100)
    [before] = map(dump, env.real.list())
    m = env.get("/real-trades/overview").json()["message"]
    assert "1 đang mở" in m["text"] and "+0.50R" in m["text"] and f"r:{before['id']}:show" in json.dumps(m)
    one = env.get(f"/real-trades/{before['id']}/message").json()
    assert "ĐANG MỞ" in one["message"]["text"] and "+0.50R" in one["message"]["text"] and one["trade"]["id"] == before["id"]
    env.price["now"] = None
    down = env.get("/real-trades/overview")
    assert down.status_code == 200 and "chưa lấy được" in down.json()["message"]["text"]
    assert "chưa lấy được" in env.get(f"/real-trades/{before['id']}/message").json()["message"]["text"]
    assert list(map(dump, env.real.list())) == [before] and env.get("/real-trades/99/message").status_code == 404
    env.post(f"/real-trades/{before['id']}/close", json={"price": 103})
    assert "THẮNG" in env.get(f"/real-trades/{before['id']}/message").json()["message"]["text"]


def _track(env):
    """One tracker run right now; what it sent."""
    from datetime import datetime, timezone

    from service.deps import cfg
    from service.real_tracker import run_real_tracker
    from tests.test_real_tracker import Exchange

    sent = []
    run_real_tracker(cfg, env.store, env.real, Exchange(), lambda m, to: sent.append(m["text"]) or len(sent),
                     now=datetime.now(timezone.utc))
    return sent


@pytest.mark.parametrize("typed", [None, {"price": 103}])
def test_closing_by_hand_gives_the_final_result_in_one_message(env, typed):
    tid = enter(env, fill_price=100).json()["trade"]["id"]
    env.price["now"] = 103.0
    body = env.post(f"/real-trades/{tid}/close", json=typed).json()
    t = body["trade"]
    assert t["net_r"] == pytest.approx(1.5 - t["fee_r"]) and t["fee_r"] > 0
    assert "đã trừ phí" in body["message"]["text"] and _track(env) == []
    again = env.post(f"/real-trades/{tid}/close", json={"price": 104}).json()  # corrected: priced again
    assert again["trade"]["net_r"] == pytest.approx(2.0 - again["trade"]["fee_r"])
    assert "đã trừ phí" in again["message"]["text"] and _track(env) == []


def test_a_close_without_funding_is_recorded_and_the_tracker_completes_it(env):
    tid = enter(env, fill_price=100).json()["trade"]["id"]
    env.funding["points"] = None
    body = env.post(f"/real-trades/{tid}/close").json()
    assert body["trade"]["status"] == "CLOSED" and body["trade"]["net_r"] is None
    assert "chưa trừ phí" in body["message"]["text"]
    [text] = _track(env)
    assert "đã trừ phí" in text and _track(env) == []


def test_finding_the_trade_an_edit_command_is_about(env):
    assert "Không có lệnh real" in env.get("/real-trades/find").json()["message"]["text"]
    tid = enter(env).json()["trade"]["id"]
    one = env.get("/real-trades/find?coin=sol").json()
    assert one["trade"]["id"] == tid and "SỬA LỆNH" in one["message"]["text"]
    choose = env.get("/real-trades/find").json()
    assert "trade" not in choose and "/sua sol tp 108" in choose["message"]["text"]
    assert choose["message"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"r:{tid}:edit"
    assert env.get("/real-trades/find?coin=btc").status_code == 404
