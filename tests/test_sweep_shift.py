"""sweep-shift on a trade the trader's spec lists (BTC, real candles): a high
swept on 2026-10-21 08:00 UTC, the H1 close under the last low on 2026-10-22
17:00; then the same market upside down, and each rule on its own."""

import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import respx
from pydantic import ValidationError

import scripts.local_run as lr
from scripts.prefilter import code_decision, first_failure
from service.management import PlanR, distance_levels, resolve, to_r, walk_r
from service.store import OpenSignalInfo
from service.validate import validate_signal
from shared.config import SweepShiftConfig, load_config
from shared.schemas import Direction, SignalPayload
from tests.test_method_modes import AUTH, client, store  # noqa: F401
from toolkit import sweep_shift as S
from toolkit.chart import render, shift_notes
from toolkit.strategies import get_strategy

CFG = load_config()
METHOD, STRATEGY = CFG.resolve_method("sweep-shift"), get_strategy("sweep-shift")
RAW = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "btc_sweep_shift_2026_10_22.json.gz").read_bytes()))
CLOSE = datetime(2026, 10, 22, 17, tzinfo=timezone.utc)  # the CHoCH candle closes
NOW = CLOSE + timedelta(minutes=5)
SYMBOL = "BTC/USDT:USDT"


class _Exchange:
    """The candles there were at `now`; upside down with `flip`; an order book only when given a price."""

    def __init__(self, flip=False, price=None, now=NOW):
        self.flip, self.price, self.now = flip, price, int(now.timestamp() * 1000)

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        rows = [r for r in RAW[timeframe] if since <= r[0] <= self.now][:limit]
        return [[t, 200000 - o, 200000 - lo, 200000 - h, 200000 - c, v] for t, o, h, lo, c, v in rows] if self.flip else rows

    def fetch_order_book(self, symbol, limit=None):
        if self.price is None:
            raise RuntimeError("no book")
        return {"bids": [[self.price - 1, 1]], "asks": [[self.price + 1, 1]]}


def snap(now=NOW, cfg=CFG, **kw):
    return S.build_snapshot(_Exchange(now=now, **kw), SYMBOL, cfg, METHOD, now=now)


def test_the_trade_of_the_spec():
    s = snap()
    f, g = s["sweep_shift"], s["geometry"]
    assert (g["direction"], g["entry_reference"], g["rr"]) == ("SHORT", 81244.4, 3.0)
    assert g["stop_loss"] == pytest.approx(85012.7, abs=0.06)
    assert g["take_profits"] == [pytest.approx(81244.4 - 3 * (85012.7 - 81244.4), abs=0.3)]
    assert datetime.fromtimestamp(f["sweep_ts"], timezone.utc) == datetime(2026, 10, 21, 8, tzinfo=timezone.utc)
    assert g["candle_ts"] == int(CLOSE.timestamp()) - 3600 and f["bars_ago"] == 32
    assert f["mode"]["label"] == "trend" and all(f["checks"].values())
    assert s["labels"] == {"zone_type": "pool_day"}
    assert first_failure(s, STRATEGY) is None and code_decision(s, STRATEGY, CFG)["decision"] == "SEND"


def test_upside_down_it_is_the_same_long():
    a, b = snap(), snap(flip=True)
    f, g = b["sweep_shift"], b["geometry"]
    assert g["direction"] == "LONG" and f["pools"] == a["sweep_shift"]["pools"] and f["bars_ago"] == 32
    assert f["mode"]["label"] == "trend" and f["mode"]["gap_atr"] == -a["sweep_shift"]["mode"]["gap_atr"]
    assert g["stop_loss"] == pytest.approx(200000 - a["geometry"]["stop_loss"], abs=0.01)
    assert g["entry_reference"] == pytest.approx(200000 - 81244.4) and g["take_profits"][0] > g["entry_reference"] > g["stop_loss"]


def test_only_the_candle_that_closes_beyond_the_swing_is_a_signal():
    before, after = snap(now=NOW - timedelta(hours=1)), snap(now=NOW + timedelta(hours=1))
    assert before["geometry"] is None and after["geometry"] is None
    # a run a few minutes before the close does not see the candle still running
    assert snap(now=CLOSE - timedelta(minutes=1))["geometry"] is None


def test_out_of_the_mode_there_is_no_trade():
    strict = CFG.model_copy(deep=True)
    strict.sweep_shift.trend_max_adx = 1
    strict.sweep_shift.sideway_max_adx = 1
    s = snap(cfg=strict)
    assert (s["sweep_shift"], s["geometry"], s["labels"], s["context"], s["scorecard"]) == (None,) * 5
    assert STRATEGY.computed_setup(s, CFG) is None and shift_notes(s) is None


def _trend(gap, strength):
    return S.Trend(np.array([0]), np.array([float(gap)]), np.array([0]), np.array([float(strength)]))


@pytest.mark.parametrize("side, coin, btc, label", [
    (1, (0.31, 30), (1.4, 30), "trend"), (1, (0.3, 30), (0, 20), None), (1, (0.31, 30.1), (0, 20), None),
    (1, (0.31, 30), (0, 30.1), None), (1, (0.31, 30), (1.41, 20), None),
    (-1, (-0.31, 25), (-1.4, 20), "trend"), (-1, (-0.31, 25), (-1.5, 20), None), (-1, (0.5, 25), (0, 20), None),
    (-1, (0.99, 21.9), (5, 60), "sideway"), (-1, (1.0, 21.9), (0, 20), None), (1, (0.1, 22), (0, 20), None),
    (1, (0.5, 21), (0, 20), "trend"),            # both hold: TREND
    (1, (float("nan"), 10), (0, 20), None), (1, (0.5, float("nan")), (0, 20), None), (1, (0.5, 25), (float("nan"), 20), None)])
def test_the_mode(side, coin, btc, label):
    m = S.mode_at(_trend(*coin), _trend(*btc), side, 0, CFG.sweep_shift)
    assert (m and m["label"]) == label


def _swept(low, close, pools, first=0):
    return S._swept(np.array(low, float), np.array(close, float), np.arange(len(low)), pools, first)


def test_a_wick_sweeps_again_and_a_close_ends_the_pool():
    pool = [(10.0, 0, 99, "pool_day")]
    assert sorted(_swept([9, 11, 9.5, 9, 9], [10, 12, 11, 9.9, 11], pool)) == [0, 2]   # a close at the level is still a sweep
    assert sorted(_swept([9, 9, 9], [11, 11, 11], [(10.0, 1, 2, "pool_day")])) == [1]  # only while it lives
    assert _swept([10, 10], [11, 11], pool) == {}                                      # touched, not passed
    assert sorted(_swept([9, 9, 9], [9, 11, 11], pool, first=1)) == []                 # it died before the window


def test_the_pools_and_how_long_they_live():
    day = pd.DataFrame({"timestamp": pd.date_range("2026-01-05", periods=21, tz="UTC"), "low": 100.0 + np.arange(21) % 7, "high": 200.0})  # a Monday
    day.loc[10, "low"] = 50.0
    h4 = pd.DataFrame({"timestamp": pd.date_range("2026-01-05", periods=30, freq="4h", tz="UTC"), "low": 100.0, "high": 200.0})
    h4.loc[12, "low"] = 90.0
    at = lambda t: int(pd.Timestamp(t, tz="UTC").timestamp() * 1000)  # noqa: E731
    got = S._pools(h4, day, 1, CFG.sweep_shift)
    assert (50.0, at("2026-01-16"), at("2026-01-17"), "pool_day") in got
    assert [p for p in got if p[3] == "pool_week"][:2] == [(100.0, at("2026-01-12"), at("2026-01-19"), "pool_week"),
                                                           (50.0, at("2026-01-19"), at("2026-01-26"), "pool_week")]
    assert (50.0, at("2026-01-19"), at("2026-03-17"), "pool_d1") in got      # known once 3 more days closed
    assert [p for p in got if p[3] == "pool_swing"] == [(90.0, at("2026-01-08"), at("2026-01-17") + 4 * S.H1, "pool_swing")]


def _live(price, cfg=CFG, flip=False):
    """As `snap`, with the entry at the price of now."""
    f = S.shift_facts(*_frames(flip), cfg, price)
    return f, S.shift_geometry(f, cfg, "orderbook_mid")


def _frames(flip=False):
    ex = _Exchange(flip)
    h4, d1 = S._big(ex, SYMBOL, NOW)
    return h4, S._candles(ex, SYMBOL, "1h", 65, NOW), d1, S.read_btc(ex, CFG, NOW)


def test_the_stop_stays_where_it_belongs_when_the_price_moved_on():
    _, at_close = _live(None)
    _, later = _live(81100.0)
    assert later["entry_reference"] == 81100.0 and later["stop_loss"] == at_close["stop_loss"]


def test_the_limits_of_the_stop():
    level = _live(None)[1]["stop_loss"]
    f, g = _live(level - 1)               # a hair from the stop: pushed out to 0.4 ATR
    assert f["checks"]["stop"] and g["sl_atr"] == 0.4 and g["stop_loss"] > level
    for price in (level + 1, level + 50):     # already past it: no trade
        f, g = _live(price)
        assert f["checks"]["stop"] is False and g is None
    near = CFG.model_copy(deep=True)
    near.sweep_shift.max_sl_atr = 5
    f, g = _live(None, near)
    assert f["sl_atr"] > 5 and g is None
    s = {"symbol": SYMBOL, "sweep_shift": f, "geometry": g}
    assert first_failure(s, STRATEGY)[1].value == "sl_out_of_range" and code_decision(s, STRATEGY, near) == {"decision": "NO_SETUP"}


def test_a_coin_too_new_is_an_error_never_a_pass():
    h4, h1, d1, btc = _frames()
    with pytest.raises(ValueError, match="không đủ nến"):
        S.shift_facts(h4.tail(100), h1, d1, btc, CFG)
    with pytest.raises(ValueError, match="không đủ nến"):
        S.shift_facts(h4, h1, d1.tail(20), btc, CFG)


def test_the_screener_puts_trend_first_and_survives_one_bad_coin(monkeypatch, capsys):
    from toolkit import binance_client

    monkeypatch.setattr(binance_client, "make_exchange", _Exchange)
    cfg = CFG.model_copy(deep=True)
    cfg.sweep_shift.symbols = ["BAD", "A", "B", "C"]

    def read(exchange, symbol, btc, cfg, now, price=None, waiting=None):
        if symbol == "BAD":
            raise RuntimeError("boom")
        return {"A": {"direction": "LONG", "mode": {"label": "sideway"}, "checks": {"stop": True}},
                "B": {"direction": "SHORT", "mode": {"label": "trend"}, "checks": {"stop": True}}, "C": None}[symbol]

    monkeypatch.setattr(S, "_read", read)
    monkeypatch.setattr(S, "read_btc", lambda *a: None)
    assert [c.symbol for c in STRATEGY.screen(cfg, METHOD)] == ["B", "A"]
    assert "LỖI khi đọc nến của BAD" in capsys.readouterr().out
    seen = []
    assert len(STRATEGY.screen(cfg, METHOD, seen)) == 2 and [s["symbol"] for s in seen] == ["A", "B", "C"]
    cfg.sweep_shift.symbols = ["BAD"]
    with pytest.raises(RuntimeError):
        S.run_screener(cfg, METHOD)


@pytest.mark.parametrize("flip", [False, True])
def test_a_sweep_waits_until_its_choch_and_scan_can_read_it(flip):
    side, sign = ("LONG", -1) if flip else ("SHORT", 1)

    def waits(hours):
        now, waiting = NOW - timedelta(hours=hours), []
        s = S.build_snapshot(_Exchange(now=now, flip=flip), SYMBOL, CFG, METHOD, now=now, waiting=waiting)
        assert "waiting" not in s                      # the agent never reads it
        return s["sweep_shift"], {w["direction"]: w for w in waiting}

    done, after = waits(0)
    for hours in (1, 10, 30):
        facts, waiting = waits(hours)
        w = waiting[side]
        assert facts is None and sign * (w["level"] - done["choch_level"]) >= 0   # the nearest level of those that wait
        assert sign * (w["price"] - w["level"]) >= 0 and w["until_ts"] > (NOW - timedelta(hours=hours)).timestamp()
        assert w["until_ts"] - w["sweep_ts"] == 49 * 3600 and w["kind"].startswith("pool_")
    assert side not in after or sign * (after[side]["level"] - done["close"]) <= 0   # what was broken waits no more


def test_the_choch_swing_must_be_known_before_the_sweep():
    with pytest.raises(ValidationError, match="choch_min_bars_ago"):
        SweepShiftConfig(h1_swing=6, choch_min_bars_ago=6)


def test_the_config_is_the_spec():
    m, p = METHOD, CFG.sweep_shift
    assert (m.mode, m.preset.htf, m.preset.ltf, m.expire_after_bars, m.max_active, m.cron) == ("live", "4h", "1h", 480, 6, "5 * * * *")
    assert len(p.symbols) == len(set(p.symbols)) == 18 and m.max_candidates_per_run >= 18
    assert p == SweepShiftConfig(symbols=p.symbols)   # the defaults are the spec's numbers


def test_the_stop_follows_the_price_as_in_the_spec():
    """Entry 100, stop 95: +1.5R locks 102.5, +5R trails to 110, back there = +2R."""
    plan = to_r(resolve("LONG", 100, 95, [115], METHOD.management), "LONG", 100, 95)
    assert plan == PlanR(exits=(), final=None, stop_to_entry=plan.stop_to_entry, lock=(1.5, 0.5), trail=False, invalidation=None, trail_width=3.0)
    fav, low, close = np.array([1.5, 1.6, 5.0, 5.0]), np.array([0.0, 0.6, 1.5, 1.9]), np.array([1.4, 1.5, 4.9, 2.0])
    trail = distance_levels(fav, (np.arange(4) + 1) * 3_600_000, 3_600_000, 3.0)
    got = walk_r(plan, fav, low, close, trail=trail)
    assert (got.r, got.event, got.at, got.lock_at) == (2.0, "STOP", 3, 0)
    assert walk_r(plan, fav[:2], np.array([0.0, 0.5]), close[:2], trail=trail[:2]).r == 0.5


# ---------------------------------------------------------------- through the service

def _payload(s, **kw):
    g = s["geometry"]
    return dict(symbol=SYMBOL, direction=g["direction"], entry=g["entry_reference"], stop_loss=g["stop_loss"], take_profits=g["take_profits"],
                rr=g["rr"], confidence=0.5, reasons=["⚠️ SL khá xa"], method="sweep-shift", htf="4h", ltf="1h", candle_ts=g["candle_ts"],
                scorecard=s["scorecard"], chart=shift_notes(s), **{k: v for k, v in lr._labels(s).items() if v is not None}, **kw)


def test_what_is_stored_and_said():
    s = snap()
    mode = lr._labels(s)["context"]["mode"]
    assert mode["label"] == "trend" and {"pool_level", "sweep_ts", "choch_level", "d1_adx", "btc_d1_adx"} <= set(mode)
    lines = s["scorecard"].split("\n")
    assert lines[0].startswith("✅ TREND: H4 đang giảm, ADX D1 ") and "(BTC " in lines[0]
    assert lines[1].startswith("✅ Quét đỉnh ngày trước ") and lines[1].endswith(", 32 giờ trước")
    assert lines[2].startswith("✅ H1 đóng dưới đáy gần nhất ")
    assert "✅ Quét đáy ngày trước" in snap(flip=True)["scorecard"]


@respx.mock
def test_the_signal_through_the_service(client, store):  # noqa: F811
    telegram = respx.post(url__regex=r"https://api\.telegram\.org/.*").respond(200, json={"ok": True, "result": {"message_id": 1}})
    s = snap()
    scale = 3000 / s["geometry"]["entry_reference"]      # the price the service's fake market gives
    body = _payload(s)
    body |= {"entry": 3000.0, "stop_loss": body["stop_loss"] * scale, "take_profits": [body["take_profits"][0] * scale],
             "candle_ts": 1_700_000_000, "chart": None}
    r = client.post("/signals", json=body, headers=AUTH)
    assert r.status_code == 201 and r.json()["notified"], r.json()
    text = json.loads(telegram.calls[0].request.content)["text"]
    assert "SCANNER</b> #1 · sweep-shift" in text and "🔴 <b>BTC SHORT</b>" in text and "✅ TREND" in text
    assert "TP: không đặt, SL dời theo giá" in text and "Mốc" not in text and "tin cậy" not in text
    assert "<b>Dời SL</b>\n• Giá chạm" in text and "(+1.5R) → SL về" in text and "(+3.5R) → SL bám sau giá thấp nhất 3R" in text
    (opened,) = store.list_open()
    plan = opened.management
    assert (plan["final"], plan["exits"], plan["invalidation_level"]) == (None, [], None)
    risk = opened.stop_loss - 3000
    assert plan["lock_trigger"] == pytest.approx(3000 - 1.5 * risk) and plan["lock_stop"] == pytest.approx(3000 - 0.5 * risk)
    assert plan["trail_distance"] == pytest.approx(3 * risk) and opened.zone_type == "pool_day"
    by = client.get("/stats", params={"method": "sweep-shift"}, headers=AUTH).json()
    assert by["by_context"]["mode"]["trend"]["total"] == 1 and by["by_zone_type"]["pool_day"]["total"] == 1
    # The other side of the same coin is another trade; the same side again is not sent.
    long = body | {"direction": "LONG", "stop_loss": 3000 - risk, "take_profits": [3000 + 3 * risk], "candle_ts": body["candle_ts"] + 3600}
    assert client.post("/signals", json=long, headers=AUTH).json().get("notified") is True
    again = client.post("/signals", json=body | {"candle_ts": body["candle_ts"] + 7200}, headers=AUTH)
    assert again.status_code == 422 and len(store.list_open()) == 2


def test_the_reviewer_is_told_what_the_trade_stands_on():
    from shared.review import _premise

    assert "đỉnh gần nhất trên D1 vừa bị quét" in _premise({"direction": "SHORT", "zone_type": "pool_d1"}, "H1")
    assert "đỉnh ngày trước vừa bị quét" in _premise({"direction": "SHORT", "zone_type": "pool_day+pool_d1"}, "H1")


def test_the_picture_is_drawn():
    s = snap()
    notes = shift_notes(s)
    assert [x["text"].split()[0] for x in notes["levels"]] == ["Đỉnh", "CHoCH"] and notes["marks"][0]["high"] is True
    bars = S._candles(_Exchange(), SYMBOL, "1h", 4, NOW)
    assert render(SignalPayload(**_payload(s)), 1, bars, None)[:4] == b"\x89PNG"


# ---------------------------------------------------------------- beside the other methods

def test_every_method_keeps_its_place_when_all_the_others_are_full():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    live = [m for m in CFG.resolved_methods() if m.mode == "live"]
    assert sum(m.max_active for m in live) == CFG.signals.max_active_total == 46
    for mine in live:
        opened = [OpenSignalInfo(symbol=f"{m.name}{i}", direction=Direction.LONG, opened_at=now, method=m.name)
                  for m in live for i in range(m.max_active - (m is mine) - 2 * (m is not mine))]
        # the same coin held by every other method, sweep-shift on both sides
        opened += [OpenSignalInfo(symbol="X", direction=side, opened_at=now, method=m.name) for m in live if m is not mine
                   for side in ([Direction.LONG, Direction.SHORT] if m.name == "sweep-shift" else [Direction.LONG])]
        p = SignalPayload(symbol="X", direction="LONG", entry=100, stop_loss=95, take_profits=[115], rr=3, confidence=0.5, reasons=["t"],
                          method=mine.name, htf=mine.preset.htf, ltf=mine.preset.ltf, candle_ts=1_700_000_000)
        r = validate_signal(p, CFG.risk, CFG.signals, live_price=100, open_signals=opened, ltf_atr=1, now=now, method_max_active=mine.max_active)
        assert r.accepted, (mine.name, r.errors)
