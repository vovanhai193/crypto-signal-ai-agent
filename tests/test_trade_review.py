"""scripts/trade_review.py — what the reviewer cron does with each signal. The
review itself: tests/test_chart_review.py."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from scripts import trade_review as TR
from shared.config import ReviewerConfig, load_config
from shared.submission import validate_submission

SIGNAL = {"id": 7, "symbol": "ETH/USDT:USDT", "direction": "LONG", "entry": 100.0, "stop_loss": 98.0,
          "take_profits": [104.0], "method": "trend-pullback", "created_at": "2026-12-19T10:00:00+00:00"}
DONE = {"version": 3, "verdict": "CONFIRM"}


def outcomes(monkeypatch, *results):
    """review_signal answers with these in turn; returns the list of calls."""
    calls, queue = [], list(results)

    def fake(signal, *args, **kwargs):
        calls.append(signal["id"])
        result = queue.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(TR, "review_signal", fake)
    return calls


def attempt():
    return TR.review_or_failed(SIGNAL, None, None, None, lambda *_: None)


def test_a_passing_hiccup_is_tried_once_more(monkeypatch):
    calls = outcomes(monkeypatch, TimeoutError("slow"), DONE)
    assert attempt() == DONE and len(calls) == 2


def test_a_lasting_failure_is_stored_so_it_is_not_paid_for_again(monkeypatch):
    outcomes(monkeypatch, TimeoutError("slow"), TimeoutError("slow"))
    assert attempt() == {"version": 3, "verdict": "FAILED", "error": "TimeoutError: slow"}


def test_models_that_could_not_answer_are_not_asked_again(monkeypatch):
    calls = outcomes(monkeypatch, TR.ReviewFailed("no"))
    assert attempt()["verdict"] == "FAILED" and len(calls) == 1


def test_an_exhausted_account_is_not_a_failed_review(monkeypatch):
    calls = outcomes(monkeypatch, TR.StopRun("402"))
    with pytest.raises(TR.StopRun):
        attempt()
    assert len(calls) == 1


def test_pending_filters_reviewed_closed_and_old():
    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    fresh = (now - timedelta(minutes=10)).isoformat()
    old = (now - timedelta(minutes=200)).isoformat()
    sigs = [
        {"id": 1, "created_at": fresh, "review_verdict": None, "status": "ACTIVE"},
        {"id": 2, "created_at": fresh, "review_verdict": "CONFIRM", "status": "ACTIVE"},
        {"id": 3, "created_at": old, "review_verdict": None, "status": "ACTIVE"},
        {"id": 4, "created_at": "garbage", "review_verdict": None},
        {"id": 5, "created_at": (now - timedelta(minutes=5)).replace(tzinfo=None).isoformat()},
        {"id": 6, "created_at": fresh, "review_verdict": None, "status": "CLOSED_LOSS"},
    ]
    assert [s["id"] for s in TR.pending(sigs, 90, now)] == [1, 5]


@pytest.fixture
def cron(monkeypatch):
    """main() against a service with signals 1 and 2; returns what was posted."""
    posted = []
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(TR, "pending", lambda signals, *a: signals)
    monkeypatch.setattr(TR, "_post_review", lambda base, token, signal_id, payload: posted.append((signal_id, payload)))

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [dict(SIGNAL, id=1), dict(SIGNAL, id=2)]

    monkeypatch.setattr(TR.httpx, "get", lambda *a, **k: Resp())
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: None)
    return posted


def test_every_waiting_signal_is_reviewed_and_posted(cron, monkeypatch):
    outcomes(monkeypatch, DONE, TR.ReviewFailed("no"))
    assert TR.main([]) == 0
    assert [(i, p["verdict"]) for i, p in cron] == [(1, "CONFIRM"), (2, "FAILED")]


def test_dry_run_posts_nothing(cron, monkeypatch):
    outcomes(monkeypatch, DONE, DONE)
    assert TR.main(["--dry-run"]) == 0 and cron == []


def test_the_run_stops_and_posts_nothing_when_the_account_is_refused(cron, monkeypatch):
    calls = outcomes(monkeypatch, TR.StopRun("429"))
    assert TR.main([]) == 1 and cron == [] and calls == [1]


def test_a_trade_typed_by_hand_is_never_posted(cron, monkeypatch, capsys):
    outcomes(monkeypatch, DONE)
    monkeypatch.setitem(SIGNAL, "id", None)
    monkeypatch.setattr(TR, "review_signal", lambda signal, *a, **k: {**DONE, "seen": signal})
    assert TR.main(["--trade", "ETH/USDT:USDT", "long", "100", "98", "104,106"]) == 0
    assert cron == [] and '"take_profits": [\n   104.0' in capsys.readouterr().out


def test_config():
    rc = load_config().reviewer
    assert rc.model and rc.fallback_models[0] != rc.model
    with pytest.raises(ValueError):
        ReviewerConfig(candles={"5m": 100})
    with pytest.raises(ValueError):
        ReviewerConfig(candles={})


SCHEMA = {"function": {"parameters": {"type": "object", "required": ["items", "note", "wait"], "properties": {
    "items": {"type": "array", "minItems": 2, "items": {"type": "object", "required": ["side"], "properties": {
        "side": {"type": "string", "enum": ["a", "b"]}}}},
    "note": {"type": "string"}, "wait": {"type": "string"}}}}}
GOOD = {"items": [{"side": "a"}, {"side": "b"}], "note": "n", "wait": "w"}


def test_submission_repairs_seen_in_practice():
    assert validate_submission(dict(GOOD, items='[{"side": "a"}, {"side": "b"}]'), SCHEMA) == (GOOD, [])
    tagged = {"items": GOOD["items"], "note": "n\n<wait>w</wait>"}
    assert validate_submission(tagged, SCHEMA) == (GOOD, [])
    assert validate_submission(dict(GOOD, note="n <wait>khác</wait>"), SCHEMA)[0]["wait"] == "w"


@pytest.mark.parametrize("change, word", [
    ({"items": [{"side": "a"}]}, "ít nhất 2"), ({"items": [{"side": "a"}, {"side": "x"}]}, "items[1].side"),
    ({"items": "[{broken"}, "items"), ({"note": 3}, "note"),
])
def test_submission_problems_are_named(change, word):
    cleaned, problems = validate_submission(dict(GOOD, **change), SCHEMA)
    assert cleaned is None and word in problems[0]
