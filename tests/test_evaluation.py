"""evaluation/ — the case set, the numbers, the run, the comparison. No model,
no network: the LLM is the scripted one of tests/test_chart_review.py."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import openai
import pandas as pd
import pytest

from evaluation import cases as K
from evaluation import compare as V
from evaluation import export_signals as X
from evaluation import freeze as F
from evaluation import graders as G
from evaluation import run as E
from scripts.chart_review import load_frames
from shared.config import load_config
from tests.test_chart_review import reply
from tests.test_review_rules import READ, REVIEW, obs
from toolkit.binance_client import _timeframe_to_ms

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)
SECRET = -1.23457  # a result no prompt may show


def signal(id=1, method="trend-pullback", age_h=100.0, status="CLOSED_LOSS", **change):
    return {"id": id, "symbol": "ETH/USDT:USDT", "direction": "LONG", "entry": 100.0, "stop_loss": 98.0, "take_profits": [104.0],
            "method": method, "htf": "4h", "ltf": "1h", "created_at": (NOW - timedelta(hours=age_h)).isoformat(), "zone_type": "ema50",
            "invalidation_level": None, "management": None, "status": status, "net_r": SECRET, "outcome_rr": SECRET, "mfe_r": 0.51234,
            "close_reason": "STOP", **change}


class Binance:
    """Candles around 100 for every coin; ETH has the later ones too."""

    def __init__(self, missing=()):
        self.missing, self.calls = missing, 0

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        self.calls += 1
        if symbol in self.missing:
            raise ValueError("no such coin")
        step = _timeframe_to_ms(timeframe)
        first = -(-since // step) * step
        return [[first + i * step, 100.0, 101.0, 99.0, 100.0, 5.0 + i % 3] for i in range(limit)]


@pytest.fixture
def dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(K, "CASES_DIR", tmp_path / "cases")
    monkeypatch.setattr(E, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(E, "RESULTS_DIR", tmp_path / "results")
    return tmp_path


@pytest.fixture
def two(dirs):
    signals = [signal(1), signal(2, age_h=120)]
    F.freeze(signals, "set", 2, Binance(), load_config(), NOW)
    return K.load_set("set")


# ---- the case set

def ids(chosen):
    return sorted(s["id"] for s in chosen)


def test_the_newest_of_each_method_whatever_their_result():
    trend = [signal(i, age_h=50 + i, net_r=i) for i in range(1, 11)]
    sweep = [signal(i, "liquidity-sweep", age_h=50 + i, net_r=-i) for i in range(11, 21)]
    assert ids(F.pick(trend + sweep, 6, NOW)) == [1, 2, 3, 11, 12, 13]


def test_one_method_fills_in_for_the_other_and_a_short_supply_is_taken_whole():
    trend, sweep = [signal(i, age_h=50 + i) for i in range(1, 11)], [signal(20, "liquidity-sweep")]
    assert ids(F.pick(trend + sweep, 6, NOW)) == [1, 2, 3, 4, 5, 20]
    assert len(F.pick(trend + sweep, 50, NOW)) == 11


def test_what_is_not_a_case():
    out = [signal(1, status="ACTIVE"), signal(2, "breakout-volume"), signal(3, age_h=47.9), signal(4, net_r=None), signal(5, mfe_r=None)]
    assert F.pick(out, 30, NOW) == []


def test_a_case_gives_back_what_the_live_reviewer_saw(dirs):
    cfg, s = load_config(), signal(1)
    F.freeze([s], "set", 1, Binance(), cfg, NOW)
    [case] = K.load_set("set")
    at = datetime.fromisoformat(s["created_at"])
    live, frozen = (load_frames(x, s["symbol"], cfg, at) for x in (Binance(), K.FrozenExchange(case.candles)))
    assert live.keys() == frozen.keys()
    for name in live:
        pd.testing.assert_frame_equal(live[name], frozen[name])


def test_no_candle_from_after_the_signal_is_stored(dirs):
    s = signal(1, age_h=100.3)
    [case] = F.freeze([s], "set", 1, Binance(), load_config(), NOW)
    at = datetime.fromisoformat(s["created_at"]).timestamp() * 1000
    for key, kept in case.candles.items():
        assert kept["rows"][-1][0] + _timeframe_to_ms(key.split("|")[1]) <= at


def test_the_result_is_kept_apart_from_the_signal(two):
    assert not {"net_r", "outcome_rr", "mfe_r", "status", "close_reason"} & two[0].signal.keys()
    assert two[0].outcome["net_r"] == SECRET


def test_candles_that_were_not_stored_are_an_error(two):
    exchange, key = K.FrozenExchange(two[0].candles), "ETH/USDT:USDT|1h"
    since = two[0].candles[key]["since"]
    assert len(exchange.fetch_ohlcv("ETH/USDT:USDT", "1h", since=since, limit=5)) == 5
    for args in (("ETH/USDT:USDT", "1h", since - 1), ("ETH/USDT:USDT", "5m", since), ("SOL/USDT:USDT", "1h", since)):
        with pytest.raises(LookupError):
            exchange.fetch_ohlcv(args[0], args[1], since=args[2], limit=5)


def test_a_set_is_never_written_over(two):
    before = K.set_hash("set")
    with pytest.raises(FileExistsError):
        F.freeze([signal(3)], "set", 1, Binance(), load_config(), NOW)
    assert K.set_hash("set") == before


def test_a_coin_without_candles_is_replaced(dirs):
    signals = [signal(1, symbol="GONE/USDT:USDT", age_h=50), signal(2, age_h=60), signal(3, age_h=70)]
    F.freeze(signals, "set", 2, Binance(missing=["GONE/USDT:USDT"]), load_config(), NOW)
    assert [c.id for c in K.load_set("set")] == [2, 3]


def test_no_network_leaves_no_set(dirs):
    signals = [signal(i, symbol="GONE/USDT:USDT") for i in range(1, 20)]
    with pytest.raises(RuntimeError):
        F.freeze(signals, "set", 10, Binance(missing=["GONE/USDT:USDT", "BTC/USDT:USDT"]), load_config(), NOW)
    assert not (dirs / "cases" / "set").exists()


def test_an_unknown_or_unsafe_set_is_refused(dirs):
    with pytest.raises(FileNotFoundError):
        K.load_set("nope")
    with pytest.raises(ValueError):
        K.load_set("../x")


def test_the_export_reads_the_real_table(tmp_path):
    """The script runs alone in the container: its column names are checked here."""
    from sqlalchemy.orm import Session

    from service.models import SignalRecord
    from service.store import SignalStore

    path = tmp_path / "s.db"
    store = SignalStore(f"sqlite:///{path}")
    with Session(store.engine) as db:
        plan = {"partials": [[104.0, 1.0]]}
        db.add(SignalRecord(symbol="ETH/USDT:USDT", direction="LONG", entry=100.0, stop_loss=98.0, take_profits=[104.0], rr=2.0, confidence=0.5,
                            reasons=[], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1, status="CLOSED_WIN", net_r=1.9, mfe_r=2.1,
                            management=plan, created_at=NOW - timedelta(hours=60)))
        db.commit()
    [s] = X.export(str(path))
    assert s["take_profits"] == [104.0] and s["management"] == plan and set(F.SHOWN + F.OUTCOME) == s.keys()
    assert F.pick([s], 1, NOW) == [s] and K.when(s["created_at"]) == NOW - timedelta(hours=60)


# ---- the numbers

def case(id, net_r=-1.0, mfe_r=0.0):
    return K.Case(id, signal(id), {"net_r": net_r, "mfe_r": mfe_r}, {})


def row(case_id, repeat=1, verdict="CONFIRM", decision="LONG", lean="LONG", chance=40, cost=0.005, seconds=10.0, sent_back=()):
    return {"case": case_id, "repeat": repeat, "kind": "ok", "cost": cost, "seconds": seconds, "sent_back": list(sent_back), "error": None,
            "review": {"verdict": verdict, "breakeven_pct": 33.3, "read": {"decision": decision, "lean": lean}, "review": {"tp1_chance": chance}}}


def bad(case_id, repeat=1, kind="answer", cost=0.005):
    return {"case": case_id, "repeat": repeat, "kind": kind, "cost": cost, "seconds": 5.0, "sent_back": [], "error": "x", "review": None}


def test_submitted_counts_bad_answers_but_not_calls_that_never_happened():
    m = G.measure([row(1), row(2), row(3), bad(4), bad(5, kind="call", cost=0.001)], [case(i) for i in range(1, 6)], 1)
    assert m["submitted"] == 0.75 and m["reviews"] == 4 and m["call_errors"] == 1
    assert m["cost_total"] == pytest.approx(0.021) and m["cost_per_review"] == pytest.approx(0.00525)


def test_sent_back_and_why():
    m = G.measure([row(1, sent_back=["giá 5 không nằm trong nến [-1] của bảng 1h"]), row(2), row(3), row(4)], [case(i) for i in range(1, 5)], 1)
    assert m["sent_back"] == 0.25 and m["sent_back_why"] == {"nêu sai nến": 1}


def test_stability_is_judged_on_cases_answered_every_time():
    rows = [row(1, 1), row(1, 2), row(2, 1), row(2, 2, "REJECT", lean="SHORT", chance=20), row(3, 1), bad(3, 2)]
    m = G.measure(rows, [case(1), case(2), case(3)], 2)
    assert (m["repeated_cases"], m["same_verdict"], m["same_lean"], m["tp1_spread"]) == (2, 0.5, 0.5, 10.0)


def test_one_answer_a_case_says_nothing_about_stability():
    assert G.measure([row(1)], [case(1)], 1)["same_verdict"] is None


def test_repeats_are_one_trade_not_several():
    rows = [row(1, 1, chance=30), row(1, 2, chance=50), row(2, 1, "REJECT", chance=20), row(2, 2, "REJECT", chance=20)]
    m = G.measure(rows, [case(1, net_r=2.0, mfe_r=2.0), case(2, net_r=-1.0, mfe_r=1.9)], 2)
    assert m["brier"] == pytest.approx(((0.4 - 1) ** 2 + 0.2 ** 2) / 2)
    assert m["brier_base"] == pytest.approx(((0.333 - 1) ** 2 + 0.333 ** 2) / 2)
    assert m["net_r"] == {"CONFIRM": (1, 2.0, None), "REJECT": (1, -1.0, None)}


def test_a_tie_is_no_majority():
    rows = [row(1, 1), row(1, 2, "REJECT"), row(2, 1), row(2, 2), row(2, 3, "REJECT")]
    assert G.majority(rows) == {1: None, 2: "CONFIRM"}


def many(verdicts, decisions=None):
    return [row(i, 1, v, d) for i, (v, d) in enumerate(zip(verdicts, decisions or ["LONG", "NONE"] * len(verdicts)), 1)]


def warned(rows, repeats=1, n=None):
    return G.warnings(G.measure(rows, [case(i) for i in {r["case"] for r in rows}], repeats))


def test_warnings_start_past_the_limits():
    spread = ["CONFIRM"] * 16 + ["REJECT"] * 4
    assert warned(many(spread)) == []                               # exactly 80%
    assert len(warned(many(["CONFIRM"] * 17 + ["REJECT"] * 3))) == 1  # 85%
    assert len(warned(many(spread, ["NONE"] * 20))) == 1
    fewer = many(["REJECT"] * 4 + ["CONFIRM"] * 14 + ["CAUTION"] * 2)
    assert warned([*fewer[:19], bad(20)]) == []                     # exactly 95%
    assert len(warned([*fewer[:18], bad(19), bad(20)])) == 1


def test_a_warning_for_answers_that_change():
    def again(changed):
        return [row(i, r, ("REJECT" if i % 2 else "CONFIRM") if r == 1 or i > changed else "CAUTION", ["LONG", "NONE"][i % 2])
                for i in range(1, 11) for r in (1, 2)]
    assert warned(again(3), 2) == [] and len(warned(again(4), 2)) == 1


def test_a_trial_of_a_few_cases_warns_of_nothing():
    assert warned(many(["CONFIRM"] * 9, ["NONE"] * 9)) == []


def test_a_model_that_never_answers_is_the_loudest_warning():
    [only] = warned([bad(i) for i in range(1, 31)])
    assert "0%" in only


def test_every_reason_of_one_answer_is_counted():
    text = "submit_read lần 1 chưa đạt: vùng vào quá xa giá hiện tại 5; giá 9 không nằm trong nến [-1] của bảng 1h; giá 8 không nằm trong nến [-2] của bảng 1h"
    assert G.measure([row(1, sent_back=[text])], [case(1)], 1)["sent_back_why"] == {"khác": 1, "nêu sai nến": 1}


def test_nothing_answered_still_makes_a_report():
    for rows in ([], [bad(1)], [bad(1, kind="call")]):
        assert "LABEL" in G.report({"label": "LABEL", "repeats": 1, "planned": 1}, rows, [case(1)])


# ---- the run

class Model:
    """Answers both questions for ever; `replies` go first."""

    def __init__(self, *replies, cost=0.002, verdict=lambda n: "CONFIRM"):
        self.replies, self.requests, self.cost, self.verdict, self.n = list(replies), [], cost, verdict, 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(json.dumps(kwargs, default=str, ensure_ascii=False))
        if self.replies:
            r = self.replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        name = kwargs["tools"][0]["function"]["name"]
        if name == "submit_read":
            return reply(name, READ, cost=self.cost)
        self.n += 1
        verdict = self.verdict(self.n)
        return reply(name, {**REVIEW, "verdict": verdict, "wait_for": "x"}, cost=self.cost)


def status_error(code, kind=openai.APIStatusError):
    request = httpx.Request("POST", "http://x")
    return kind("no", response=httpx.Response(code, request=request), body=None)


def go(two, llm, label="a", repeats=2, max_cost=1.0, **change):
    cfg = load_config()
    meta = {**E.describe(cfg, "set", "m", "low"), **change}
    return E.run(label, two, cfg, llm, meta, repeats, max_cost, parallel=1, out=lambda *_: None)


def test_every_case_is_asked_as_often_as_told(two):
    model = Model()
    rows = go(two, model)
    assert [(r["case"], r["repeat"], r["kind"]) for r in rows] == [(1, 1, "ok"), (2, 1, "ok"), (1, 2, "ok"), (2, 2, "ok")]
    assert rows[0]["cost"] == pytest.approx(0.004) and E.load_run("a")[1] == rows


def test_the_result_never_reaches_the_model(two):
    model = Model()
    go(two, model)
    assert model.requests and not any(str(abs(SECRET)) in r or "0.51234" in r or "STOP" in r for r in model.requests)


def test_a_run_that_died_carries_on(two):
    go(two, Model(), repeats=1)
    path = E.RUNS_DIR / "a" / "reviews.jsonl"
    path.write_text(path.read_text() + '{"case": 1, "rep')  # killed in the middle of a line
    model = Model()
    rows = go(two, model, repeats=2)
    assert len(rows) == 4 and len(model.requests) == 4  # two reviews, not four
    assert E.load_run("a")[1] == rows


def test_a_changed_prompt_or_set_needs_a_new_label(two):
    go(two, Model(), repeats=1)
    for change in ({"questions": "other"}, {"model": "other"}, {"set_hash": "other"}):
        with pytest.raises(SystemExit):
            go(two, Model(), **change)


def test_carrying_on_with_fewer_repeats_keeps_the_plan(two):
    go(two, Model(), repeats=2)
    go(two[:1], Model(), repeats=1)
    meta, rows = E.load_run("a")
    assert (meta["repeats"], meta["planned"]) == (2, 4) and G.measure(rows, two, meta["repeats"])["repeated_cases"] == 2


def test_two_at_a_time_ask_everything_once(two):
    cfg = load_config()
    rows = E.run("a", two, cfg, Model(), E.describe(cfg, "set", "m", "low"), 5, 1.0, 4, lambda *_: None)
    assert sorted((r["case"], r["repeat"]) for r in rows) == [(c, n) for c in (1, 2) for n in range(1, 6)]
    assert sorted(E.load_run("a")[1], key=str) == sorted(rows, key=str)


def test_the_ceiling_holds_across_restarts(two):
    # 0.4 a review: the second fits under 1.0, a third would not.
    assert len(go(two, Model(cost=0.2), max_cost=1.0)) == 2
    model = Model(cost=0.2)
    assert len(go(two, model, max_cost=1.0)) == 2 and not model.requests


def test_a_bad_answer_is_a_result_and_costs_what_it_cost(two):
    broken = [reply(content="?", cost=0.01), reply(content="?", cost=0.01)]
    rows = go(two, Model(*broken), repeats=1)
    assert [r["kind"] for r in rows] == ["answer", "ok"] and rows[0]["cost"] == pytest.approx(0.02)
    model = Model()
    go(two, model, repeats=1)
    assert not model.requests  # not asked again


def test_a_failed_call_is_asked_again_next_time(two):
    rows = go(two, Model(httpx.ConnectError("down")), repeats=1)
    assert [r["kind"] for r in rows] == ["call", "ok"]
    rows = go(two, Model(), repeats=1)
    assert [r["kind"] for r in rows] == ["call", "ok", "ok"]
    assert G.measure(rows, two, 1)["reviews"] == 2


def test_a_blocked_model_stops_the_run(two):
    model = Model(*[status_error(403)] * 20)
    go(two, model, repeats=5)
    assert len(model.requests) == E.CALL_ERRORS_IN_A_ROW


@pytest.mark.parametrize("exc", [status_error(402), status_error(429, openai.RateLimitError)])
def test_an_account_refused_stops_at_once(two, exc):
    model = Model(exc)
    go(two, model)
    assert len(model.requests) == 1


def test_an_unknown_price_stops_the_run(two):
    silent = reply("submit_read", READ)
    silent.usage = SimpleNamespace(model_dump=lambda: {"completion_tokens": 10})
    model = Model(silent)
    rows = go(two, model)
    assert len(rows) == 1 and len(model.requests) <= 2


def test_the_reason_for_sending_back_is_kept(two):
    wrong = {**READ, "observations": [*READ["observations"], obs(price=500)]}
    rows = go(two, Model(reply("submit_read", wrong)), repeats=1)
    assert G.measure(rows, two, 1)["sent_back_why"] == {"nêu sai nến": 1}


def test_a_label_is_only_a_name(two):
    for label in ("../a", "a/b", "", ".."):
        with pytest.raises(SystemExit):
            go(two, Model(), label=label)


def test_money_left_for_the_live_system():
    assert E.room_on_key({"limit_remaining": 2.6}, 0.6) is None
    assert E.room_on_key({"limit_remaining": None}, 0.6) is None  # no limit on the key
    assert "2.59" in E.room_on_key({"limit_remaining": 2.59}, 0.6)
    assert E.room_on_key({"error": "down"}, 0.6) and E.room_on_key({}, 0.6)


def test_what_is_asked_is_part_of_the_identity(monkeypatch):
    cfg = load_config()
    before = E.questions_hash(cfg)
    assert before == E.questions_hash(load_config())
    cfg.reviewer.candles["1h"] = 50
    assert E.questions_hash(cfg) != before


# ---- two runs

def test_comparing_lists_the_cases_that_changed(two):
    go(two, Model(), label="old")
    go(two, Model(verdict=lambda n: "REJECT" if n % 2 else "CONFIRM"), label="new")
    text = V.compare("old", "new")
    changed = text.split("## Đề đổi kết luận")[1]
    assert "#1 " in changed and "#2 " not in changed and "ỦNG HỘ" in changed and "PHẢN ĐỐI" in changed


def test_a_small_comparison_says_so(two):
    go(two, Model(), label="old")
    go(two, Model(), label="new")
    assert "chỉ là chạy thử" in V.compare("old", "new")


def test_only_shared_cases_are_compared(two):
    go(two, Model(), label="old")
    go(two[:1], Model(), label="new")
    assert "1 đề chung" in V.compare("old", "new")


def test_different_sets_are_not_compared(two):
    go(two, Model(), label="old")
    F.freeze([signal(9)], "other", 1, Binance(), load_config(), NOW)
    cfg = load_config()
    E.run("new", K.load_set("other"), cfg, Model(), E.describe(cfg, "other", "m", "low"), 1, 1.0, 1, lambda *_: None)
    with pytest.raises(SystemExit):
        V.compare("old", "new")
