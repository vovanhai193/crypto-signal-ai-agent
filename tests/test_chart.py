"""The picture sent with a signal (toolkit/chart.py) and how it travels."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pandas as pd
import pytest
import respx

from service.app import app, get_chart_drawer
from service.telegram import CAPTION_MAX, send_signal, visible_length
from shared.schemas import ShadowSetupPayload, SignalPayload
from tests.test_app import AUTH, GOOD, client  # noqa: F401 (fixture)
from toolkit import chart
from toolkit.strategies import STRATEGIES

START = datetime(2026, 12, 20, tzinfo=timezone.utc)
PNG = b"\x89PNG\r\n\x1a\n"
PHOTO, TEXT = (f"https://api.telegram.org/bottg-token/{m}" for m in ("sendPhoto", "sendMessage"))


def sent(message_id):
    return httpx.Response(200, json={"ok": True, "result": {"message_id": message_id}})


def ts(hours):
    return int((START + timedelta(hours=hours)).timestamp())


def sweep_snapshot(**review):
    return {
        "review": {"direction": "SHORT", "sweep": {"pool": 110.0, "kind": "swing", "number": 2, "extreme": 112.0},
                   "choch_level": 106.0, "nearest_obstacle": {"level": 101.0}, **review},
        "sweep_geometry": {"entry_reference": 105.0, "take_profits": [95.0, 60.0]},
        "trigger_15m": {"choch": {"confirm_bar_ts": ts(20) * 1000}},
        "setup_1h": {"sweeps": [
            {"pool_level": 110.0, "sweep_index": 1, "direction": "SHORT", "bar_ts": ts(15) * 1000},
            {"pool_level": 110.0, "sweep_index": 2, "direction": "SHORT", "bar_ts": ts(18) * 1000}]},
    }


def trend_snapshot():
    zones = [{"type": "order_block", "low": 98.0, "high": 99.0, "timeframe": "4h", "kind": "breaker", "at_reaction": True},
             {"type": "order_block", "low": 90.0, "high": 91.0, "timeframe": "1h", "at_reaction": False},
             {"type": "ema50", "low": 99.5, "high": 99.5, "at_reaction": True}]
    return {"setup_geometry": {"direction": "LONG", "entry_reference": 100.0, "setup_zone": {"zones": zones},
                               "targets": [{"level": 103.0}, {"level": 102.0}, {"level": 120.0}],
                               "tp_plan": {"take_profits": [110.0]}}}


# --- what it points at ------------------------------------------------------------

def test_sweep_points_at_the_pool_the_break_and_the_sweep_it_was_sent_for():
    notes = chart.sweep_notes(sweep_snapshot())
    assert [(x["text"], x["price"]) for x in notes["levels"]] == [
        ("Đỉnh H4 110", 110.0), ("CHoCH 106", 106.0), ("Hỗ trợ H4 101", 101.0)]
    assert notes["marks"] == [{"ts": ts(18), "seconds": 3600, "text": "Quét lần 2", "high": True}]
    beyond = chart.sweep_notes(sweep_snapshot(nearest_obstacle={"level": 60.0}))
    assert len(beyond["levels"]) == 2  # not between entry and TP1: that is a target, not an obstacle


def test_trend_points_at_the_zones_it_reacted_at_and_the_nearest_obstacle():
    notes = chart.trend_notes(trend_snapshot())
    assert notes["zones"] == [{"low": 98.0, "high": 99.0, "text": "Breaker H4"}] and notes["ema"] == 50
    assert [x["text"] for x in notes["levels"]] == ["Cản H4 102"]


def test_trend_points_at_the_poc_from_where_its_impulse_began():
    snapshot = {**trend_snapshot(), "review": {"poc": {"level": 98.7654321, "impulse_ts": ts(5), "at_poc": True}}}
    assert chart.trend_notes(snapshot)["levels"][-1] == {
        "price": 98.7654, "text": "PoC 98.7654", "poc": True, "from_ts": ts(5)}
    for review in (None, {"poc": None}):  # not measured: the picture goes without it
        assert not any(x.get("poc") for x in chart.trend_notes({**trend_snapshot(), "review": review})["levels"])


def test_no_setup_no_notes():
    assert chart.trend_notes({"setup_geometry": None}) is None
    assert chart.sweep_notes({"review": None, "sweep_geometry": None}) is None
    assert STRATEGIES["breakout-volume"].chart_notes({}) is None


def test_the_agent_side_stamps_notes_and_survives_a_bad_snapshot():
    from types import SimpleNamespace

    from scripts.local_run import _chart_notes

    logs, method = [], SimpleNamespace(name="trend-pullback")
    assert _chart_notes(None, method, trend_snapshot(), logs.append)["ema"] == 50 and logs == []
    assert _chart_notes(None, method, {"setup_geometry": {**trend_snapshot()["setup_geometry"], "entry_reference": None}}, logs.append) is None
    assert "CẢNH BÁO" in logs[0]


# --- the drawing --------------------------------------------------------------------

class Exchange:
    def __init__(self, step):
        self.step = step

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        end = ts(24) // self.step
        return [[k * self.step * 1000, 100 + k % 5, 103 + k % 5, 97 + k % 5, 101 + k % 5, 10.0 + k % 7]
                for k in range(end - limit + 1, end + 1)]


@pytest.mark.parametrize("direction, ltf, stop, tps, snapshot, notes", [
    ("SHORT", "15m", 113.0, [95.0, 20.0], sweep_snapshot(), chart.sweep_notes),
    ("LONG", "1h", 95.0, [110.0], trend_snapshot(), chart.trend_notes),
    ("LONG", "1h", 95.0, [110.0, 900.0], trend_snapshot(), chart.trend_notes),
    ("LONG", "1h", 95.0, [110.0], {**trend_snapshot(), "review": {"poc": {"level": 98.7, "impulse_ts": ts(5)}}},
     chart.trend_notes),
])
def test_draws_a_png_a_phone_can_show(direction, ltf, stop, tps, snapshot, notes):
    now, step = START + timedelta(hours=24), 900 if ltf == "15m" else 3600
    signal = SignalPayload(**{**GOOD, "direction": direction, "entry": 105.0 if direction == "SHORT" else 100.0, "ltf": ltf,
                              "stop_loss": stop, "take_profits": tps, "candle_ts": ts(24) - step},
                           chart=json.loads(json.dumps(notes(snapshot))))
    png = chart.signal_chart(Exchange(step), signal, 7, now=now)
    assert png.startswith(PNG) and 10_000 < len(png) < 1_000_000


def test_a_trade_without_a_target_shows_where_its_stop_moves(monkeypatch):
    from matplotlib.axes import Axes

    said, real = [], Axes.text
    monkeypatch.setattr(Axes, "text", lambda self, x, y, s, **kw: said.append(s) or real(self, x, y, s, **kw))
    signal = SignalPayload(**{**GOOD, "entry": 100.0, "ltf": "1h", "stop_loss": 95.0, "take_profits": [115.0], "candle_ts": ts(24) - 3600},
                           chart=json.loads(json.dumps(chart.trend_notes(trend_snapshot()))))
    assert chart.signal_chart(Exchange(3600), signal, 7, now=START + timedelta(hours=24), stop_moves_at=107.5).startswith(PNG)
    assert "Dời SL  +1.50R" in said and not any(s.startswith(("TP", "Mốc")) for s in said)


def test_marks_and_levels_off_the_picture_are_left_out():
    bars = pd.DataFrame([[START + timedelta(hours=k), 100, 103, 97, 101, 5.0] for k in range(40)],
                        columns=["timestamp", "open", "high", "low", "close", "volume"])
    signal = SignalPayload(**{**GOOD, "entry": 100.0, "stop_loss": 95.0, "take_profits": [110.0]}, chart={
        "levels": [{"price": 5000.0, "text": "x"}], "marks": [{"ts": ts(-500), "seconds": 3600, "text": "y", "high": True}]})
    assert chart.render(signal, None, bars, None).startswith(PNG)


def test_names_of_zones_side_by_side_do_not_cover_each_other(monkeypatch):
    from matplotlib.axes import Axes

    drawn, real = {}, Axes.text
    monkeypatch.setattr(Axes, "text", lambda self, x, y, s, *a, **k: drawn.update({s: y}) or real(self, x, y, s, *a, **k))
    snapshot = trend_snapshot()
    snapshot["setup_geometry"]["setup_zone"]["zones"].append(
        {"type": "prior_high", "low": 98.05, "high": 98.05, "at_reaction": True})
    signal = SignalPayload(**{**GOOD, "entry": 100.0, "ltf": "1h", "stop_loss": 95.0, "take_profits": [110.0],
                              "candle_ts": ts(23)}, chart=chart.trend_notes(snapshot))
    chart.signal_chart(Exchange(3600), signal, 7, now=START + timedelta(hours=24))
    heights = sorted(drawn[name] for name in ("Breaker H4", "Đỉnh sóng trước"))
    assert heights[1] - heights[0] > 0.4  # 0.05 apart in price: one on top of the other before


def test_side_labels_never_overlap():
    out = chart._spread([10.0, 10.1, 10.2, 50.0], 2.0)
    assert out[3] == 50.0 and all(b - a >= 2.0 - 1e-9 for a, b in zip(out, out[1:]))


# --- how it is sent -------------------------------------------------------------------

def test_length_is_counted_as_telegram_does():
    assert visible_length("<b>a</b> &lt; 📈") == 6  # tags free, an entity is one, an emoji is two


@respx.mock
def test_one_message_with_the_text_under_the_picture():
    photo, text = respx.post(PHOTO).mock(return_value=sent(9)), respx.post(TEXT)
    keys = {"inline_keyboard": [[{"text": "x", "url": "https://x"}]]}
    assert send_signal("<b>hi</b>", PNG, "tg-token", "c", httpx.Client(), keys) == 9
    body = photo.calls.last.request.content
    assert PNG in body and b"<b>hi</b>" in body and b"inline_keyboard" in body and not text.called


@respx.mock
def test_a_text_too_long_for_a_caption_goes_first_and_whole():
    photo, text = respx.post(PHOTO).mock(return_value=sent(9)), respx.post(TEXT).mock(return_value=sent(8))
    assert send_signal("a" * CAPTION_MAX, PNG, "tg-token", "c", httpx.Client()) == 9 and not text.called
    assert send_signal("a" * (CAPTION_MAX + 1), PNG, "tg-token", "c", httpx.Client()) == 8  # the one with the buttons
    assert json.loads(text.calls.last.request.content)["text"] == "a" * (CAPTION_MAX + 1)
    assert b'"message_id": 8' in photo.calls.last.request.content and b"caption" not in photo.calls.last.request.content


@respx.mock
@pytest.mark.parametrize("answer", [httpx.Response(400, json={"ok": False}), httpx.ConnectError("down")])
def test_a_refused_picture_does_not_cost_the_signal(answer):
    respx.post(PHOTO).mock(side_effect=[answer])
    text = respx.post(TEXT).mock(return_value=sent(8))
    assert send_signal("hi", PNG, "tg-token", "c", httpx.Client()) == 8 and text.call_count == 1


@respx.mock
def test_a_picture_that_may_have_arrived_is_not_doubled():
    respx.post(PHOTO).mock(side_effect=httpx.ReadTimeout("slow"))
    text = respx.post(TEXT)
    assert send_signal("hi", PNG, "tg-token", "c", httpx.Client()) is None and not text.called


# --- through POST /signals ---------------------------------------------------------------

@respx.mock
def test_the_signal_carries_its_picture(client):  # noqa: F811
    app.dependency_overrides[get_chart_drawer] = lambda: (lambda payload, signal_id: PNG)
    photo = respx.post(PHOTO).mock(return_value=sent(9))
    r = client.post("/signals", json={**GOOD, "chart": {"levels": []}}, headers=AUTH)
    assert r.status_code == 201 and r.json()["notified"] is True and photo.call_count == 1
    assert "Mở BTC trên Binance" in json.loads(  # no owner is set here: the link is the only button
        photo.calls.last.request.content.split(b'name="reply_markup"\r\n\r\n')[1].split(b"\r\n")[0])["inline_keyboard"][0][0]["text"]


@respx.mock
@pytest.mark.parametrize("notes", [None, {"levels": []}])
def test_without_a_picture_the_text_goes_out(client, notes):  # noqa: F811
    def broken(payload, signal_id):
        raise RuntimeError("no candles")

    app.dependency_overrides[get_chart_drawer] = lambda: broken
    photo, text = respx.post(PHOTO), respx.post(TEXT).mock(return_value=sent(8))
    r = client.post("/signals", json={**GOOD, "chart": notes}, headers=AUTH)
    assert r.json()["notified"] is True and text.call_count == 1 and not photo.called


def test_a_rejected_signal_still_becomes_a_shadow():
    ShadowSetupPayload.from_signal(SignalPayload(**GOOD, chart={"levels": []}), "rejected_by_service")
