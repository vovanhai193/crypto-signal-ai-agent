"""What the technical review of 2026-12-31 changed: each hole it found, closed."""

import gzip
import io
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from service.models import AgentRunRecord, ShadowSignalRecord, SignalRecord
from service.store import SignalStore
from shared.config import load_config
from shared.openrouter import out_of_credit
from shared.schemas import Direction, SignalPayload

NOW = datetime(2026, 12, 31, 12, 3, tzinfo=timezone.utc)
H1 = 3_600_000


def _status_error(status: int, text: str):
    from openai import APIStatusError

    return APIStatusError(text, response=httpx.Response(status, request=httpx.Request("POST", "http://x")), body=None)


def _payload(**change) -> SignalPayload:
    base = dict(symbol="BTC/USDT:USDT", direction="LONG", entry=100.0, stop_loss=98.0, take_profits=[104.0, 108.0], rr=4.0,
                confidence=0.6, reasons=["r"], method="trend-pullback", htf="4h", ltf="1h",
                candle_ts=int(NOW.replace(hour=11, minute=0).timestamp()))
    return SignalPayload(**(base | change))


# ---------------------------------------------------------------- money for the AI

@pytest.mark.parametrize("status,text,expected", [
    (402, "Insufficient credits", True), (403, "Key limit exceeded (monthly limit)", True),
    (403, "Your prompt was flagged by moderation", False), (500, "limit", False), (429, "rate limit", False)])
def test_what_counts_as_out_of_credit(status, text, expected):
    assert out_of_credit(_status_error(status, text)) is expected


@pytest.fixture
def scanner(monkeypatch):
    import scripts.local_run as L

    sent, read = [], []
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(L, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(L, "send_error_alert", lambda text, *a, **k: sent.append(text) or True)
    monkeypatch.setattr(L, "check_openrouter_usage", lambda key: {"limit": 10, "limit_remaining": 3.0})
    monkeypatch.setattr(L, "_resolve_symbols", lambda *a, **k: ([f"C{i}/USDT:USDT" for i in range(9)], 9))
    monkeypatch.setattr(L, "_make_tool_fns", lambda *a, **k: {})
    monkeypatch.setattr(L, "_call_tool", lambda *a, **k: {"error": "none"})
    monkeypatch.setattr(L, "_dropped_by_code", lambda *a, **k: False)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: None)

    def analyze(sym, *a, **k):
        read.append(sym)
        raise _status_error(402, "Insufficient credits")

    monkeypatch.setattr(L, "_analyze_symbol", analyze)
    return SimpleNamespace(L=L, sent=sent, read=read, set=monkeypatch.setattr)


def test_no_money_during_a_scan_stops_it_and_is_told_once_a_day(scanner, capsys):
    scanner.L.run(None, True, "wave-pullback")  # one coin at a time
    assert scanner.read == ["C0/USDT:USDT"]
    assert len(scanner.sent) == 1 and scanner.sent[0].startswith("Đã hết tiền AI")
    assert "LỖI hết tiền OpenRouter" in capsys.readouterr().out  # the monitor counts LỖI lines
    scanner.L.run(None, True, "wave-pullback")
    assert len(scanner.sent) == 1


@pytest.mark.parametrize("left,runs", [(0.0, False), (-0.01, False), (None, True), (0.5, True)])
def test_a_used_up_key_stops_the_scan_before_the_market_is_read(scanner, left, runs):
    scanner.set(scanner.L, "check_openrouter_usage", lambda key: {"limit": 10, "limit_remaining": left})
    asked = []
    scanner.set(scanner.L, "_resolve_symbols", lambda *a, **k: asked.append(1) or ([], 0))
    scanner.L.run(None, True, "trend-pullback")
    assert bool(asked) is runs and bool(scanner.sent) is not runs


def test_the_reviewer_stops_too():
    from service.chart_review import _refused

    assert _refused(_status_error(403, "Key limit exceeded")) and not _refused(_status_error(500, "x"))


# ---------------------------------------------------------------- numbers come from code

FOUND = {"symbol": "BTC/USDT:USDT", "setup": {
    "direction": "SHORT", "entry": 100.0, "stop_loss": 102.0, "take_profits": [97.0, 92.0], "candle_ts": 1_798_700_000,
    "invalidation_level": 101.0, "confidence": 0.5, "sl_in_range": True}}


def _numbers(args, found=FOUND, sending=True):
    from scripts.local_run import _with_code_numbers

    text, refusal = _with_code_numbers(json.dumps(args), found, sending)
    return json.loads(text), refusal


def test_the_model_cannot_mistype_a_level():
    typed = {"symbol": "BTC/USDT:USDT", "direction": "SHORT", "entry": 1000, "stop_loss": 1.02, "take_profits": [9.7],
             "rr": 9, "candle_ts": 5, "confidence": 0.7, "reasons": ["mine"]}
    args, refusal = _numbers(typed)
    assert refusal is None
    assert (args["entry"], args["stop_loss"], args["take_profits"]) == (100.0, 102.0, [97.0, 92.0])
    assert args["rr"] == 4.0 and args["candle_ts"] == 1_798_700_000 and args["invalidation_level"] == 101.0
    assert args["confidence"] == 0.7 and args["reasons"] == ["mine"]  # its judgement stays its own
    shadow, _ = _numbers(typed, sending=False)
    assert shadow["entry"] == 100.0 and shadow["rr"] == 9


@pytest.mark.parametrize("change,setup", [({"symbol": "ETH/USDT:USDT"}, True), ({"direction": "LONG"}, True), ({}, False)])
def test_a_signal_that_is_not_the_snapshots_is_refused(change, setup):
    typed = {"symbol": "BTC/USDT:USDT", "direction": "SHORT", "entry": 1.0} | change
    found = FOUND if setup else FOUND | {"setup": None}
    args, refusal = _numbers(typed, found)
    assert refusal and args == typed
    assert _numbers(typed, found, sending=False) == (typed, None)  # a shadow is kept as the model wrote it


def test_without_a_readable_setup_the_service_judges_the_models_numbers():
    from scripts.local_run import _code_setup

    said = []
    cfg = load_config()
    assert _code_setup(cfg, cfg.resolve_method("trend-pullback"), {"symbol": "X"}, said.append) is None and said
    assert _numbers({"entry": 1.0}, None) == ({"entry": 1.0}, None)


def test_in_a_conversation_the_refusal_goes_back_to_the_model(monkeypatch):
    """The whole loop: wrong side first (refused, nothing posted), then the right one with code's numbers."""
    import scripts.local_run as L

    monkeypatch.setattr(L, "_code_setup", lambda *a, **k: FOUND)
    posted, asked = [], []

    def call(name, args):
        return SimpleNamespace(id=name, function=SimpleNamespace(name=name, arguments=json.dumps(args)),
                               model_dump=lambda: {"id": name})

    turns = iter([
        [call("get_market_snapshot", {"symbol": "BTC/USDT:USDT"})],
        [call("emit_signal", {"symbol": "BTC/USDT:USDT", "direction": "LONG", "entry": 7})],
        [call("emit_signal", {"symbol": "BTC/USDT:USDT", "direction": "SHORT", "entry": 7})], None])

    def create(messages, **kw):
        asked.append(list(messages))
        tools = next(turns)
        return SimpleNamespace(model="m", usage=None, choices=[SimpleNamespace(message=SimpleNamespace(
            content=None if tools else "KẾT LUẬN: đã gửi", tool_calls=tools))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    tools = {"get_market_snapshot": lambda symbol: {"symbol": symbol},
             "emit_signal": lambda **kw: posted.append(kw) or {"accepted": True, "status_code": 201}}
    cfg = load_config()
    L._analyze_symbol("BTC/USDT:USDT", True, cfg, client, tools, "http://x", "t", out=lambda line: None,
                      method=cfg.resolve_method("trend-pullback"))
    assert "Không gửi" in asked[2][-1]["content"]
    assert len(posted) == 1 and posted[0]["entry"] == 100.0 and posted[0]["direction"] == "SHORT"


# ---------------------------------------------------------------- the service's own checks

def _errors(payload, now=NOW, ltf_ms=H1, age=2.0):
    from service.validate import validate_signal

    cfg = load_config()
    risk = cfg.risk.model_copy(update={"max_candle_age_bars": age})
    return validate_signal(payload, risk, cfg.signals, 100.0, [], now, ltf_atr=1.0, ltf_ms=ltf_ms).errors


def test_a_signal_on_an_old_or_forming_candle_is_refused():
    candle = _payload().candle_ts  # 11:00, closed at 12:00; now 12:03
    assert _errors(_payload()) == []
    assert _errors(_payload(), NOW + timedelta(minutes=117)) == []
    assert _errors(_payload(), NOW + timedelta(minutes=118)) == ["stale_candle"]
    assert _errors(_payload(candle_ts=candle + 3600)) == ["stale_candle"]  # still forming
    assert _errors(_payload(candle_ts=1)) == ["stale_candle"]
    assert _errors(_payload(candle_ts=1), age=None) == [] == _errors(_payload(candle_ts=1), ltf_ms=None)


def test_a_signal_sent_seconds_after_the_close_is_accepted():
    assert _errors(_payload(), NOW.replace(minute=0) - timedelta(seconds=3)) == []  # our clock a little behind


def test_targets_must_lie_further_and_further_out():
    assert _errors(_payload(take_profits=[108.0, 104.0], rr=2.0)) == ["take_profits_not_in_order"]
    assert _errors(_payload(take_profits=[104.0, 104.0], rr=2.0)) == ["take_profits_not_in_order"]
    assert _errors(_payload(direction="SHORT", stop_loss=102.0, take_profits=[96.0, 92.0])) == []


def test_every_methods_own_candle_passes_the_age_limit():
    """The slowest real case: the agent answers minutes after the close."""
    from toolkit.binance_client import timeframe_to_ms

    cfg = load_config()
    for m in cfg.resolved_methods():
        ms = timeframe_to_ms(m.preset.ltf)
        close = NOW.replace(hour=0, minute=0)
        payload = _payload(ltf=m.preset.ltf, candle_ts=int(close.timestamp() - ms / 1000))
        assert "stale_candle" not in _errors(payload, close + timedelta(minutes=20), ms, cfg.risk.max_candle_age_bars), m.name


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import service.app as A
    from service.deps import cfg

    monkeypatch.setenv("SIGNAL_API_TOKEN", "secret")
    store = SignalStore(f"sqlite:///{tmp_path}/a.db")
    A.app.dependency_overrides = {A.get_store: lambda: store, A.get_price_fetcher: lambda: (lambda s: 100.0),
                                  A.get_atr_fetcher: lambda: (lambda s, tf: 1.0)}
    monkeypatch.setattr(cfg.risk, "max_candle_age_bars", 2)
    c = TestClient(A.app)
    c.store = store
    yield c
    A.app.dependency_overrides = {}


@pytest.mark.parametrize("change,method", [({"candle_ts": 1_700_000_000}, "trend-pullback"),
                                           ({"candle_ts": 1_700_000_000, "method": "breakout-volume"}, "breakout-volume")])
def test_a_stale_signal_leaves_no_shadow_only_the_journal(client, change, method):
    r = client.post("/signals", json=_payload(**change).model_dump(mode="json"), headers={"Authorization": "Bearer secret"})
    assert r.status_code == 422 and "stale_candle" in r.json()["errors"]
    assert client.store.list_all() == [] and client.store.list_all_shadows() == []
    assert [x.outcome for x in client.store.list_agent_runs(method=method)] == ["REJECTED"]


def test_the_token_and_the_closed_doc_pages(client):
    for header in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Bearer sécret".encode()}):
        assert client.get("/signals", headers=header).status_code == 401
    assert client.get("/signals", headers={"Authorization": "Bearer secret"}).status_code == 200
    assert [client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


def test_one_store_for_the_whole_process(monkeypatch, tmp_path):
    from service.deps import get_store

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/one.db")
    assert get_store() is get_store()


# ---------------------------------------------------------------- secrets and the log

def test_a_failed_alert_does_not_write_the_bot_token(monkeypatch):
    import sys

    from loguru import logger

    from service.telegram import send_error_alert
    from shared.logs import keep_secrets_out

    out = io.StringIO()
    monkeypatch.setattr(sys, "stderr", out)
    keep_secrets_out()
    try:
        class Down:
            def post(self, *a, **k):
                raise httpx.ConnectError("no route")

        token = "1234567890" + ":AAFAKE"
        assert send_error_alert("x", token, "1", client=Down()) is False
    finally:
        monkeypatch.undo()
        logger.remove()
        keep_secrets_out()
    assert "no route" in out.getvalue() and "AAFAKE" not in out.getvalue()


# ---------------------------------------------------------------- database

def _version(path) -> int:
    with sqlite3.connect(path) as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def test_a_known_database_is_not_migrated_again(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    SignalStore(f"sqlite:///{path}")
    assert _version(path) > 0
    monkeypatch.setattr(SignalStore, "_ensure_columns", lambda self: pytest.fail("migrated again"))
    SignalStore(f"sqlite:///{path}")


def test_the_live_database_gets_the_indexes_and_keeps_its_rows(tmp_path):
    path = tmp_path / "s.db"
    store = SignalStore(f"sqlite:///{path}")
    store.save(_payload())
    with sqlite3.connect(path) as db:  # as it was before: no version, no such indexes
        for name in ("ix_agent_runs_method_symbol", "ix_agent_runs_ran_at", "ix_shadow_signals_status"):
            db.execute(f"DROP INDEX {name}")
        db.execute("PRAGMA user_version = 0")
    store = SignalStore(f"sqlite:///{path}")
    with sqlite3.connect(path) as db:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        plans = [db.execute("EXPLAIN QUERY PLAN " + q).fetchall()[0][3] for q in (
            "SELECT * FROM agent_runs WHERE method='m' AND symbol='s' ORDER BY ran_at DESC, id DESC LIMIT 20",
            "SELECT * FROM shadow_signals WHERE status='ACTIVE'")]
    assert {"ix_agent_runs_method_symbol", "ix_agent_runs_ran_at", "ix_shadow_signals_status"} <= names
    assert all("USING INDEX" in p for p in plans) and len(store.list_all()) == 1


def test_stores_opened_together_on_an_old_database_all_work(tmp_path):
    url = f"sqlite:///{tmp_path}/s.db"
    SignalStore(url)
    with sqlite3.connect(tmp_path / "s.db") as db:
        db.execute("PRAGMA user_version = 0")
        db.execute("ALTER TABLE signals DROP COLUMN context")
    failed = []

    def opened():
        try:
            SignalStore(url).list_open()
        except Exception as exc:  # noqa: BLE001
            failed.append(exc)

    threads = [threading.Thread(target=opened) for _ in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert failed == []


def test_old_agent_runs_are_dropped(tmp_path):
    from sqlalchemy.orm import Session

    store = SignalStore(f"sqlite:///{tmp_path}/s.db")
    with Session(store.engine) as session:
        for days in (91, 89):
            session.add(AgentRunRecord(symbol="A", method="m", outcome="NO_SETUP", summary=str(days),
                                       ran_at=datetime.now(timezone.utc) - timedelta(days=days)))
        session.commit()
    store.record_agent_run("A", "m", "NO_SETUP", summary="new")
    assert [r.summary for r in store.list_agent_runs()] == ["new", "89"]


def test_filters_now_done_by_the_database_find_the_same_rows(tmp_path):
    from sqlalchemy.orm import Session

    store = SignalStore(f"sqlite:///{tmp_path}/s.db")
    at = datetime(2026, 12, 28, tzinfo=timezone.utc)
    with Session(store.engine) as session:
        for i, moved in enumerate((-1, 0, 1)):
            p = _payload(candle_ts=1_700_000_000 + i).model_dump(mode="json")
            session.add(SignalRecord(**{k: p[k] for k in ("symbol", "direction", "entry", "stop_loss", "take_profits", "rr", "confidence",
                                                          "reasons", "method", "htf", "ltf", "candle_ts")},
                                     created_at=at + timedelta(seconds=moved)))
        p = _payload().model_dump(mode="json")
        session.add(ShadowSignalRecord(**{k: p[k] for k in ("symbol", "direction", "entry", "stop_loss", "take_profits", "rr", "reasons",
                                                            "method", "htf", "ltf", "candle_ts")}, skip_reason="other"))
        session.commit()
    vietnam = at.astimezone(timezone(timedelta(hours=7)))
    assert len(store.list_created_since(at)) == 2 and all(r.created_at.tzinfo for r in store.list_created_since(at))
    from service.desk import week_start
    assert week_start(vietnam).tzinfo is timezone.utc  # what the Desk asks with: SQLite compares UTC text
    has = store.has_active_shadow
    assert has("BTC/USDT:USDT", Direction.LONG) and has("BTC/USDT:USDT", Direction.LONG, "trend-pullback")
    assert not has("BTC/USDT:USDT", Direction.SHORT) and not has("BTC/USDT:USDT", Direction.LONG, "other")


def test_the_daily_copy_opens_and_only_old_copies_go(tmp_path):
    from service.backup import backup

    path = tmp_path / "signals.db"
    SignalStore(f"sqlite:///{path}").save(_payload())  # WAL, not checkpointed
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "signals.before-something.db").write_text("the trader's own")
    for day in range(1, 17):
        made = backup(path, folder, datetime(2027, 1, day, tzinfo=timezone.utc))
    copy = tmp_path / "copy.db"
    copy.write_bytes(gzip.decompress(made.read_bytes()))
    with sqlite3.connect(copy) as db:
        assert db.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 1
    kept = sorted(f.name for f in folder.iterdir())
    assert len(kept) == 15 and "signals.before-something.db" in kept and "signals-20270102.db.gz" not in kept


def test_a_failed_copy_is_said_and_leaves_the_old_ones(tmp_path, monkeypatch, capsys):
    from scripts.monitor import evaluate_backup_log
    from service import backup as B

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/none.db")
    assert B.main() == 1
    now = datetime.now(timezone.utc)
    line = capsys.readouterr().out
    assert " failed: " in line and evaluate_backup_log(line, now).level == "warn"
    good = f"{now:%Y-%m-%dT%H:%M:%S}Z backup ok: x, 1.0 MB\n"
    assert evaluate_backup_log(good, now).level == "ok"
    assert evaluate_backup_log(good, now + timedelta(hours=27)).level == "warn" == evaluate_backup_log("", now).level


# ---------------------------------------------------------------- trackers

class Minutes:
    """1-minute candles of a price that only rises, 1000 a call as Binance."""

    def __init__(self, start_ms: int):
        self.start, self.calls = start_ms, []

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        from toolkit.binance_client import timeframe_to_ms

        step = timeframe_to_ms(timeframe)
        self.calls.append((timeframe, since))
        first = max(0, -(-(since - self.start) // step))
        return [[self.start + i * step, 100 + i, 101 + i, 99 + i, 100 + i, 1.0] for i in range(first, first + min(limit, 1000))]


def test_a_long_trade_asks_only_for_the_new_candles(tmp_path):
    from service.real_tracker import _Run

    filled = datetime(2026, 12, 20, tzinfo=timezone.utc)
    exchange = Minutes(int(filled.timestamp() * 1000))
    trade = SimpleNamespace(id=4, symbol="X", filled_at=filled)

    def read(minutes_later, trade=trade):
        exchange.calls.clear()
        run = _Run(load_config(), None, None, exchange, None, filled + timedelta(minutes=minutes_later, seconds=30))
        return run.minutes(trade)

    first = read(5000)
    assert len(first) == 5000 and len(exchange.calls) >= 5
    second = read(5001)
    assert len(second) == 5001 and len(exchange.calls) <= 2
    pd.testing.assert_frame_equal(second.iloc[:5000], first)
    assert second["timestamp"].is_monotonic_increasing and second["timestamp"].is_unique
    # A corrected fill time is another file; a damaged file is read anew.
    assert len(read(5001, SimpleNamespace(id=4, symbol="X", filled_at=filled + timedelta(minutes=1)))) == 5000
    from service import real_tracker
    for file in real_tracker.CANDLES.glob("*.pkl"):
        file.write_bytes(b"broken")
    assert len(read(5002)) == 5002


def test_a_short_trade_leaves_no_file(tmp_path):
    from service import real_tracker

    filled = datetime(2026, 12, 20, tzinfo=timezone.utc)
    run = real_tracker._Run(load_config(), None, None, Minutes(int(filled.timestamp() * 1000)), None, filled + timedelta(minutes=300))
    assert len(run.minutes(SimpleNamespace(id=1, symbol="X", filled_at=filled))) in (299, 300)
    assert not real_tracker.CANDLES.exists()


def test_the_tracker_reads_past_1000_candles(tmp_path, monkeypatch):
    """Held longer than one answer of Binance: the newest candles must be there."""
    import service.tracker as T

    created = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(minutes=1500 * 5)
    record = SignalRecord(id=1, symbol="X", direction="LONG", entry=100.0, stop_loss=50.0, take_profits=[1e9], rr=1.0,
                          confidence=0.5, reasons=["r"], method="wave-pullback", htf="4h", ltf="1h",
                          candle_ts=int(created.timestamp()) - 3600, status="ACTIVE", created_at=created, management=None)
    cfg = load_config()
    cfg.signals.tracker_timeframe = "5m"
    seen = T._evaluate(record, cfg, Minutes(int(created.timestamp() * 1000)))
    newest = (datetime.now(timezone.utc) - created) // timedelta(minutes=5)
    assert newest >= 1500 and seen.last_price == pytest.approx(100 + newest, abs=1)


def test_a_trade_never_closes_before_it_was_sent(tmp_path):
    from service.tracker import Outcome, _closed_at

    sent = datetime(2026, 12, 30, 13, 32, 37)  # as SQLite returns it
    outcome = Outcome("CLOSED_LOSS", -1.0, pd.Timestamp("2026-12-30 13:30", tz="UTC"), None, "STOP")
    assert _closed_at(SimpleNamespace(created_at=sent), outcome) == sent.replace(tzinfo=timezone.utc)
    later = Outcome("CLOSED_LOSS", -1.0, pd.Timestamp("2026-12-30 14:00", tz="UTC"), None, "STOP")
    assert _closed_at(SimpleNamespace(created_at=sent), later).hour == 14


# ---------------------------------------------------------------- structure

def test_layers_import_downwards_only():
    """shared <- toolkit <- service <- scripts, bot: nothing imports from above."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    above = {"shared": {"toolkit", "service", "scripts", "bot"}, "toolkit": {"service", "scripts", "bot"},
             "service": {"scripts", "bot"}, "bot": {"scripts", "toolkit"}}
    wrong, private = [], []
    for layer in ("shared", "toolkit", "service", "bot", "scripts"):
        for file in (root / layer).glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text())):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in (*above, "scripts"):
                    if node.module.split(".")[0] in above.get(layer, ()):
                        wrong.append((file.name, node.module))
                    private += [(file.name, a.name) for a in node.names if a.name.startswith("_")]
    assert wrong == [] and private == []


def test_no_strategy_is_named_in_the_scan_code():
    from toolkit.strategies import STRATEGIES

    cfg = load_config()
    wave = STRATEGIES["wave-pullback"]
    assert wave.reads(cfg.wave.symbols[0], cfg) and not wave.reads("NOPE/USDT:USDT", cfg)
    assert STRATEGIES["trend-pullback"].reads("NOPE/USDT:USDT", cfg)


def test_a_deploy_continues_with_the_script_it_just_pulled(tmp_path):
    """bash keeps running the old file after a pull: the new steps would be skipped (2026-12-31)."""
    import subprocess
    from pathlib import Path

    script = (Path(__file__).resolve().parent.parent / "deploy/provision.sh").read_text()
    start = script.index('if [ -z "${PROVISION_FRESH:-}" ]')
    block = script[start:script.index("\nfi\n", start) + 4]
    assert script.index("pull --ff-only") < start < script.index("docker compose build")
    (tmp_path / "deploy").mkdir()
    head = f'set -euo pipefail\nlog() {{ :; }}\nAPP_DIR="{tmp_path}"\nDEPLOY_USER="${{DEPLOY_USER:-me}}"\n'
    (tmp_path / "deploy/provision.sh").write_text(head + block + 'echo "new $DEPLOY_USER"\n')
    old = tmp_path / "old.sh"
    old.write_text(head + block + "echo old\n")
    env = {"PATH": "/usr/bin:/bin"}
    assert subprocess.run(["bash", str(old)], env=env, capture_output=True, text=True, check=True).stdout == "new me\n"
