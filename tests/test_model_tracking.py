"""Which model produced each decision — prerequisite for comparing models.
The value is stamped by scripts/local_run.py from the API response (the
model that actually answered, fallback included), never by the LLM."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from service.app import app, get_atr_fetcher, get_price_fetcher, get_store
from service.store import SignalStore
from shared.schemas import SignalPayload

AUTH = {"Authorization": "Bearer test-token"}
GOOD = dict(
    symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    model="deepseek/deepseek-v4-flash",
)


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")


@pytest.fixture
def client(store, monkeypatch):
    import respx, httpx
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_price_fetcher] = lambda: (lambda symbol: 50000.0)
    app.dependency_overrides[get_atr_fetcher] = lambda: (lambda symbol, timeframe=None: 1000.0)
    with respx.mock:
        respx.post(url__regex=r"https://api\.telegram\.org/.*").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


def test_model_is_optional_on_every_payload():
    payload = {k: v for k, v in GOOD.items() if k != "model"}
    assert SignalPayload(**payload).model is None


def test_accepted_signal_and_its_agent_run_store_the_model(client, store):
    assert client.post("/signals", json=GOOD, headers=AUTH).status_code == 201
    [signal] = store.list_all()
    assert signal.model == "deepseek/deepseek-v4-flash"
    [run] = store.list_agent_runs()
    assert run.model == "deepseek/deepseek-v4-flash"
    assert client.get("/signals", headers=AUTH).json()[0]["model"] == "deepseek/deepseek-v4-flash"
    assert client.get("/agent-runs", headers=AUTH).json()[0]["model"] == "deepseek/deepseek-v4-flash"


def test_rejected_signal_shadow_and_run_keep_the_model(client, store):
    client.post("/signals", json={**GOOD, "take_profits": [50500.0], "rr": 0.5}, headers=AUTH)
    [shadow] = store.list_all_shadows()
    assert shadow.model == "deepseek/deepseek-v4-flash"
    [run] = store.list_agent_runs()
    assert run.outcome == "REJECTED" and run.model == "deepseek/deepseek-v4-flash"


def test_no_setup_run_stores_the_model(client, store):
    client.post("/agent-runs", json={"symbol": "X/USDT:USDT", "method": "m", "summary": "s",
                                     "model": "anthropic/claude-haiku-5.5"}, headers=AUTH)
    [run] = store.list_agent_runs()
    assert run.model == "anthropic/claude-haiku-5.5"


def test_stats_break_down_by_model(store):
    from datetime import datetime, timezone

    from service.stats import compute_stats

    a = store.save(SignalPayload(**GOOD))
    b = store.save(SignalPayload(**{**GOOD, "candle_ts": 1, "model": "anthropic/claude-haiku-5.5"}))
    store.close_signal(a.id, "CLOSED_WIN", 1.5, datetime(2026, 1, 2, tzinfo=timezone.utc))
    store.close_signal(b.id, "CLOSED_LOSS", -1.0, datetime(2026, 1, 2, tzinfo=timezone.utc))
    stats = compute_stats(store.list_all())
    assert stats["by_model"]["deepseek/deepseek-v4-flash"]["wins"] == 1
    assert stats["by_model"]["anthropic/claude-haiku-5.5"]["losses"] == 1


def test_existing_tables_get_the_model_column_added(tmp_path):
    # VPS already has signals/agent_runs/shadow_signals without `model`:
    # create_all never adds columns, so opening it must ALTER all three.
    db = tmp_path / "old.db"
    SignalStore(f"sqlite:///{db}")  # create current schema
    conn = sqlite3.connect(db)
    for table in ("signals", "agent_runs", "shadow_signals"):
        conn.execute(f"ALTER TABLE {table} DROP COLUMN model")
        conn.execute("PRAGMA user_version = 0")  # as a database of then
    conn.commit()
    conn.close()

    store = SignalStore(f"sqlite:///{db}")
    conn = sqlite3.connect(db)
    for table in ("signals", "agent_runs", "shadow_signals"):
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        assert "model" in cols, table
    store.record_agent_run("X", "m", "NO_SETUP", model="z")


# --- agent side --------------------------------------------------------------

def test_stamp_model_overrides_whatever_the_llm_sent():
    from scripts.local_run import _stamp_model

    stamped = json.loads(_stamp_model('{"symbol": "X", "model": "llm-made-this-up"}', "real/model"))
    assert stamped == {"symbol": "X", "model": "real/model"}
    # Malformed JSON passes through untouched so _call_tool reports it.
    assert _stamp_model("{not json", "real/model") == "{not json"


def test_completion_request_lists_fallback_models(monkeypatch):
    from scripts.local_run import _completion_kwargs
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    cfg.agent.model = "deepseek/deepseek-v4-flash"
    cfg.agent.fallback_models = ["anthropic/claude-haiku-5.5"]
    kwargs = _completion_kwargs(cfg)
    assert kwargs["model"] == "deepseek/deepseek-v4-flash"
    assert kwargs["extra_body"] == {"models": ["deepseek/deepseek-v4-flash", "anthropic/claude-haiku-5.5"]}

    cfg.agent.fallback_models = []
    assert "extra_body" not in _completion_kwargs(cfg)


def test_tool_schemas_do_not_let_the_llm_set_model():
    from scripts.agent_tools import TOOL_SCHEMAS

    for tool in TOOL_SCHEMAS:
        assert "model" not in tool["function"]["parameters"]["properties"]


def test_analyze_symbol_stamps_the_answering_model_on_shadow_and_no_setup(monkeypatch):
    # End to end through the loop: OpenRouter answered with a fallback model;
    # the shadow payload and the NO_SETUP report both carry THAT model, not
    # cfg.agent.model, and not whatever the LLM wrote into the arguments.
    from types import SimpleNamespace

    import scripts.local_run as lr
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    call = SimpleNamespace(
        id="c1",
        function=SimpleNamespace(name="record_shadow_setup", arguments=json.dumps({"symbol": "X", "model": "fake"})),
        model_dump=lambda: {"id": "c1", "type": "function",
                            "function": {"name": "record_shadow_setup", "arguments": "{}"}},
    )
    turns = iter([
        SimpleNamespace(model="anthropic/claude-haiku-5.5", usage=None,
                        choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[call]))]),
        SimpleNamespace(model="anthropic/claude-haiku-5.5", usage=None,
                        choices=[SimpleNamespace(message=SimpleNamespace(content="không có setup", tool_calls=None))]),
    ])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: next(turns))))
    shadow_args = []
    no_setup = []
    monkeypatch.setattr(lr, "log_no_setup_tool", lambda *a, **k: no_setup.append(k.get("model")) or {})
    tool_fns = {"record_shadow_setup": lambda **kw: shadow_args.append(kw) or {"status_code": 201, "body": {}}}

    lr._analyze_symbol("X", False, cfg, client, tool_fns, "http://x", "t", out=lambda *_: None)

    assert shadow_args == [{"symbol": "X", "model": "anthropic/claude-haiku-5.5", "watch_note": None, "fib_zone": None,
                           "poc_zone": None, "zone_type": None, "setup_score": None, "pattern": None, "context": None}]
    assert no_setup == ["anthropic/claude-haiku-5.5"]


def test_concurrent_stores_on_an_unmigrated_db_do_not_crash(tmp_path):
    # get_store() builds a SignalStore per request and the agent sends
    # requests in parallel: two migrations racing on the same missing column
    # must not surface "duplicate column name" as a 500.
    import threading

    db = tmp_path / "old.db"
    SignalStore(f"sqlite:///{db}")
    conn = sqlite3.connect(db)
    for table in ("signals", "agent_runs", "shadow_signals"):
        conn.execute(f"ALTER TABLE {table} DROP COLUMN model")
        conn.execute("PRAGMA user_version = 0")  # as a database of then
    conn.commit()
    conn.close()

    errors = []
    start = threading.Barrier(6)

    def open_store():
        try:
            start.wait()
            SignalStore(f"sqlite:///{db}")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=open_store) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_add_column_tolerates_a_column_added_concurrently(tmp_path):
    # Deterministic version of the race: the column already exists by the
    # time this ALTER runs.
    from sqlalchemy import create_engine

    from service.store import _add_column_if_missing

    engine = create_engine(f"sqlite:///{tmp_path}/x.db")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER, model VARCHAR)")
        _add_column_if_missing(conn, "t", "model", "VARCHAR")  # must not raise


def test_analyze_symbol_stamps_the_snapshot_scorecard_on_emit_signal(monkeypatch):
    # The Telegram score line comes from the latest snapshot, never from the
    # LLM: whatever it writes into `scorecard` is overwritten.
    from types import SimpleNamespace

    import scripts.local_run as lr
    from shared.config import load_config

    cfg = load_config("config/config.yaml")

    def call(i, name, args):
        return SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)),
                               model_dump=lambda: {"id": f"c{i}", "type": "function",
                                                   "function": {"name": name, "arguments": "{}"}})

    def turn(calls, content=None):
        return SimpleNamespace(model="m", usage=None,
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=calls))])

    turns = iter([
        turn([call(1, "get_market_snapshot", {"symbol": "X"})]),
        turn([call(2, "get_market_snapshot", {"symbol": "X"})]),
        turn([call(3, "emit_signal", {"symbol": "X", "scorecard": "OB 5.5/5.5 (made up)", "watch_note": "made up"})]),
        turn(None, "KẾT LUẬN: gửi"),
    ])
    snaps = iter([{"scorecard": "old"}, {"scorecard": "phá 1.3 ATR · volume 2.4×", "watch_note": "✅ Phá"}])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: next(turns))))
    emitted = []
    tool_fns = {
        "get_market_snapshot": lambda symbol: next(snaps),
        "emit_signal": lambda **kw: emitted.append(kw) or {"status_code": 201, "body": {}},
    }
    lr._analyze_symbol("X", False, cfg, client, tool_fns, "http://x", "t", out=lambda *_: None)

    assert emitted == [{"symbol": "X", "scorecard": "phá 1.3 ATR · volume 2.4×", "watch_note": "✅ Phá", "chart": None, "context_lines": None, "model": "m",
                        "fib_zone": None, "poc_zone": None, "zone_type": None, "setup_score": None, "pattern": None, "context": None}]


def test_analyze_symbol_stamps_the_snapshot_fib_label_on_emit_and_shadow():
    # fib_zone comes from the latest snapshot's review.ob_fib, never from the
    # LLM — on emit_signal and on record_shadow_setup alike.
    from types import SimpleNamespace

    import scripts.local_run as lr
    from shared.config import load_config

    cfg = load_config("config/config.yaml")

    def call(i, name, args):
        return SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)),
                               model_dump=lambda: {"id": f"c{i}", "type": "function",
                                                   "function": {"name": name, "arguments": "{}"}})

    def turn(calls, content=None):
        return SimpleNamespace(model="m", usage=None,
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=calls))])

    turns = iter([
        turn([call(1, "get_market_snapshot", {"symbol": "X"})]),
        turn([call(2, "emit_signal", {"symbol": "X", "fib_zone": False, "poc_zone": True, "zone_type": "ema50", "setup_score": 9, "pattern": "hammer"}),
              call(3, "record_shadow_setup", {"symbol": "X"})]),
        turn(None, "KẾT LUẬN: gửi"),
    ])
    snap = {"scorecard": "s", "review": {"ob_fib": {"in_zone": True, "ob_fib_near": 0.52, "ob_fib_far": 0.6},
                                        "poc": {"level": 1.0, "at_poc": False}},
            "setup_geometry": {"setup_zone": {"zone_type": "order_block+ema50", "confluence": 3}}}
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: next(turns))))
    emitted, shadows = [], []
    tool_fns = {
        "get_market_snapshot": lambda symbol: snap,
        "emit_signal": lambda **kw: emitted.append(kw) or {"status_code": 201, "body": {}},
        "record_shadow_setup": lambda **kw: shadows.append(kw) or {"status_code": 201, "body": {}},
    }
    lr._analyze_symbol("X", False, cfg, client, tool_fns, "http://x", "t", out=lambda *_: None)

    assert emitted[0]["fib_zone"] is True and shadows[0]["fib_zone"] is True
    assert emitted[0]["poc_zone"] is False and shadows[0]["poc_zone"] is False
    assert lr._poc_zone({"review": {"poc": None}}) is None and lr._poc_zone({}) is None
    # zone_type likewise: the snapshot's, not what the LLM wrote
    assert emitted[0]["zone_type"] == "order_block+ema50" and shadows[0]["zone_type"] == "order_block+ema50"
    assert emitted[0]["setup_score"] == 3 and shadows[0]["setup_score"] == 3
    assert emitted[0]["pattern"] is None    # this snapshot names none: not what the LLM wrote
    own = lr._labels({"labels": {"zone_type": "poc+old_low", "setup_score": 0.0, "pattern": "hammer"}})
    assert (own["zone_type"], own["setup_score"], own["pattern"]) == ("poc+old_low", 0.0, "hammer")   # wave-pullback
    assert "quality_tier" not in own
    assert lr._labels({"labels": {"quality_tier": "high_q"}})["quality_tier"] == "high_q"    # wave-pullback's ⭐ is code's
    assert lr._zone_type({"review": {"pool_kind": "day"}}) == "pool_day"  # liquidity-sweep: the swept pool
    for reached, label in ((True, "pool_day+at_d1"), (False, "pool_day+off_d1")):  # ...and where it is on D1
        assert lr._zone_type({"review": {"pool_kind": "day", "d1_level": {"reached": reached}}}) == label
    assert lr._zone_type({"review": {"pool_kind": "day", "d1_level": None}}) == "pool_day"
    assert lr._zone_type({"setup_geometry": None}) is None and lr._zone_type({}) is None
    assert lr._zone_type({"setup_geometry": {"setup_zone": None}}) is None
    assert lr._fib_zone({"review": None}) is None and lr._fib_zone({}) is None
    assert lr._fib_zone({"review": {"ob_fib": None}}) is None
