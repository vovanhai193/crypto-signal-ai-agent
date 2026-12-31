"""service/repeat.py: a second signal on an open coin + direction is sent only
when it is better than every open one."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from pydantic import ValidationError

from service.repeat import compare_repeat
from service.store import SignalStore
from shared.config import MethodSettings, load_config
from shared.schemas import Direction, SignalPayload
from tests.test_desk import AUTH, client, signal, store  # noqa: F401 (fixtures)

NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)


def trade(score=None, zone="ema50", conf=0.6, hours=20, symbol="A", direction="LONG", method="m"):
    return SimpleNamespace(symbol=symbol, direction=direction, method=method, setup_score=score, zone_type=zone,
                           confidence=conf, created_at=NOW - timedelta(hours=hours))


def new(**kw):
    t = trade(**kw)
    t.direction = Direction(t.direction)
    return t


def better(opens, by="zones", **kw):
    r = compare_repeat(new(**kw), opens, by)
    return r and r.better


def test_only_a_higher_score_is_better():
    assert better([trade(1)], score=2) is True
    assert better([trade(2)], score=2) is False
    assert better([trade(3)], score=2) is False


def test_it_must_beat_every_open_one():
    r = compare_repeat(new(score=2), [trade(1, hours=14), trade(3, hours=30)], "zones")
    assert (r.better, r.best, [o.setup_score for o in r.opens]) == (False, 3, [3, 1])
    assert better([trade(1), trade(3)], score=4) is True


def test_other_coins_directions_and_methods_are_not_repeats():
    others = [trade(5, symbol="B"), trade(5, direction="SHORT"), trade(5, method="other")]
    assert compare_repeat(new(score=1), others, "zones") is None
    assert compare_repeat(new(score=1), [trade(5)], None) is None


def test_trades_from_before_the_score_are_compared_by_their_zone_label():
    assert better([trade(None, zone="ema50")], score=3, zone="order_block+ema50") is True
    # score 2 = one zone + the Fibonacci point: not two zones
    assert better([trade(None, zone="ema50")], score=2, zone="ema50") is False
    assert better([trade(None, zone=None)], score=3) is False
    assert better([trade(1)], score=None, zone=None) is False
    # one of two open trades unknown: cannot be said to beat both
    assert better([trade(None, zone=None), trade(None, zone="ema50")], score=3, zone="order_block+ema50") is False


def test_confidence_uses_the_code_score_and_falls_back_to_the_stored_one():
    assert better([trade(0.5)], by="confidence", score=0.65) is True
    assert better([trade(None, conf=0.7)], by="confidence", score=0.65) is False
    assert better([trade(0.3)], by="confidence", score=0.1 + 0.2) is False


def test_a_method_that_never_repeats():
    r = compare_repeat(new(score=8), [trade(4)], "never")
    assert not r.better and len(r.opens) == 1
    assert compare_repeat(new(score=8), [], "never") is None


def test_config():
    cfg = load_config()
    assert {m.name: m.repeat_by for m in cfg.resolved_methods()} == {
        "trend-pullback": "zones", "liquidity-sweep": "confidence", "breakout-volume": None,
        "daily-breakout": None, "wave-pullback": "never", "sweep-shift": "never"}
    assert {m.name: m.dedupe_hours for m in cfg.resolved_methods()} == {
        "trend-pullback": 6, "liquidity-sweep": 12, "breakout-volume": 12, "daily-breakout": 12, "wave-pullback": 6, "sweep-shift": 6}
    with pytest.raises(ValidationError):
        MethodSettings(repeat_by="price")


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf")])
def test_a_senseless_score_is_refused(bad):
    with pytest.raises(ValidationError):
        SignalPayload(**signal("A"), setup_score=bad)


# --- through POST /signals ---

def post(client, coin="A", n=0, **kw):
    return client.post("/signals", json=signal(coin, candle_ts=1_700_000_000 + 3600 * n, **kw), headers=AUTH)


def age(store, hours):
    with store.engine.begin() as conn:
        conn.execute(sa.text("UPDATE signals SET created_at = :t"),
                     {"t": (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S.%f")})


def test_a_better_repeat_is_sent_with_the_note(client, store):
    assert post(client, setup_score=1).status_code == 201
    age(store, 13)
    r = post(client, n=13, setup_score=3)
    assert r.json()["notified"] is True and len(store.list_open()) == 2
    text = json.loads(client.telegram.calls.last.request.content)["text"]
    assert "\n\n🔁 Lệnh thứ 2 trên A: #1 SHORT đang mở\nTốt hơn lệnh trước: 3 vùng trùng nhau, lệnh trước 1\n\nEntry" in text
    assert "tin cậy" not in text  # ranked by zones: its own grade is not shown


def test_a_repeat_that_is_not_better_is_a_silent_shadow_scored_once(client, store):
    post(client, setup_score=2)
    age(store, 13)
    sent = client.telegram.call_count
    r = post(client, n=13, setup_score=2)
    assert r.status_code == 201
    assert r.json() == {"accepted": True, "mode": "shadow", "held_back": "repeat_not_better", "shadow": {"id": 1},
                        "notified": False}
    assert post(client, n=14, setup_score=1).json()["shadow"] == {"duplicate": True}
    assert client.telegram.call_count == sent and len(store.list_open()) == 1
    [shadow] = store.list_open_shadows()
    assert (shadow.skip_reason, shadow.setup_score) == ("repeat_not_better", 2)
    # a better one an hour later still goes out
    assert post(client, n=15, setup_score=3).json()["notified"] is True


def test_a_better_repeat_in_the_first_hours_is_refused_but_scored_once(client, store):
    post(client, setup_score=1)
    age(store, 5.9)
    sent = client.telegram.call_count
    for n in (5, 6):
        r = post(client, n=n, setup_score=4)
        assert r.status_code == 422 and r.json() == {"accepted": False, "errors": ["duplicate_recent_signal"]}
    [shadow] = store.list_open_shadows()
    assert (shadow.skip_reason, shadow.errors) == ("repeat_too_soon", ["duplicate_recent_signal"])
    assert client.telegram.call_count == sent and len(store.list_open()) == 1
    assert [r.outcome for r in store.list_agent_runs()].count("REJECTED") == 2


def test_in_the_first_hours_one_that_is_not_better_or_wrong_otherwise_is_not_scored_as_too_soon(client, store):
    post(client, setup_score=2)
    post(client, n=1, setup_score=2)
    bad = post(client, n=2, setup_score=4, entry=2900.0, stop_loss=2930.0, take_profits=[2850.0])
    assert "price_drift_exceeded" in bad.json()["errors"]
    assert store.list_open_shadows() == []


def test_trend_pullback_opens_up_after_six_hours_and_sweep_after_twelve(client, store):
    post(client, setup_score=1)
    age(store, 6.1)
    assert post(client, n=6, setup_score=2).json()["notified"] is True
    sweep = dict(method="liquidity-sweep", htf="4h", ltf="15m")
    post(client, "B", setup_score=0.4, **sweep)
    age(store, 6.1)
    assert post(client, "B", n=6, setup_score=0.9, **sweep).json()["errors"] == ["duplicate_recent_signal"]
    age(store, 12.1)
    assert post(client, "B", n=12, setup_score=0.9, **sweep).json()["notified"] is True


def test_once_the_first_trade_closed_nothing_is_compared(client, store):
    post(client, setup_score=4)
    age(store, 13)
    with store.engine.begin() as conn:
        conn.execute(sa.text("UPDATE signals SET status = 'CLOSED_WIN'"))
    assert post(client, n=13, setup_score=1).json()["notified"] is True


def test_the_other_method_is_not_compared(client, store):
    post(client, setup_score=4)
    age(store, 13)
    r = post(client, n=13, method="liquidity-sweep", htf="4h", ltf="15m", setup_score=0.45)
    assert r.json().get("held_back") is None


def test_the_desk_still_holds_back_a_better_repeat(client, store):
    post(client, setup_score=1)
    age(store, 13)
    for coin in "BC":
        post(client, coin)
    assert post(client, n=13, setup_score=3).json()["held_back"] == "desk_same_time"


def test_the_message_shows_the_open_result_and_confidence():
    from service.telegram import _repeat_lines
    from service.repeat import Repeat
    o = SimpleNamespace(id=10, direction="LONG", entry=100.0, stop_loss=98.0, take_profits=[104.0], last_price=102.4,
                        management=None, invalidation_level=None, partials_hit=0, tp1_hit_at=None, method="m")
    text = _repeat_lines("SOL", "LONG", Repeat(True, "confidence", [o], 0.65, 0.5))
    assert text == ("\n🔁 Lệnh thứ 2 trên SOL: #10 LONG đang mở (+1.20R)\n"
                    "Tốt hơn lệnh trước: tin cậy 65%, lệnh trước 50%\n")


def test_an_old_database_gets_the_column(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    first = SignalStore(url)
    first.save(SignalPayload(**signal("A")))
    with first.engine.begin() as conn:
        for table in ("signals", "shadow_signals"):
            conn.execute(sa.text(f"ALTER TABLE {table} DROP COLUMN setup_score"))
            conn.execute(sa.text("PRAGMA user_version = 0"))  # as a database of then
    [old] = SignalStore(url).list_open()
    assert old.setup_score is None


def test_the_agent_cannot_claim_the_reason():
    from scripts.agent_tools import TOOL_SCHEMAS
    tool = next(t for t in TOOL_SCHEMAS if t["function"]["name"] == "record_shadow_setup")
    assert not [r for r in tool["function"]["parameters"]["properties"]["skip_reason"]["enum"] if r.startswith("repeat")]


def test_local_run_reads_the_score_from_each_snapshot():
    from scripts.local_run import _setup_score
    assert _setup_score({"setup_geometry": {"setup_zone": {"confluence": 3}}, "review": {"checks": {}}}) == 3
    assert _setup_score({"review": {"confidence": {"score": 0.55}}}) == 0.55
    assert _setup_score({"setup_geometry": None}) is None and _setup_score({"breakout": {}}) is None
