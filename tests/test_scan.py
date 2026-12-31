"""/scan: the view kept of each coin, its wording, the routes and the agent side."""

import copy
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

import scripts.local_run as local_run
from service.app import app
from service.deps import get_price_fetcher, get_store
from service.scan_api import get_coin_scanner
from service.scan_messages import coin_message, next_run, scan_message, stage
from service.store import SignalStore
from shared.config import load_config
from shared.schemas import Direction, SignalPayload
from tests.test_strategies import STRATEGIES
from toolkit.scan import find_symbol, trend_view

CFG = load_config()
CLOSE = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)  # a Wednesday, 21:00 in Vietnam
OPEN_TS = int(CLOSE.timestamp()) - 3600
NOW = CLOSE + timedelta(minutes=5)
CHECKS = ("trend_strength", "pullback_age", "setup_zone", "pullback_depth", "confirmation", "near_zone", "volatility",
          "not_crowded", "clear_of_d1_zone")


def view(symbol="XMR", *missing, **changes):
    return dict(symbol=f"{symbol}/USDT:USDT", direction="LONG", candle_ts=OPEN_TS, price=394.94,
                checks={c: c not in missing for c in CHECKS}, gap=0.925, min_gap=0.7, stretch=0.7, max_stretch=2.2,
                bars=15, min_bars=3, leg_window=30, zones=["đỉnh sóng trước"], zone=[396.53, 396.53], to_zone=0.27, max_to_zone=1.0,
                depth=0.418, min_depth=0.382, deep_level=398.2281, pattern=None, volume=1.295, min_volume=1.4,
                beyond_ema50=True, ema50=392.123456, to_ema50=0.8, max_to_ema50=4.0, atr_pct=1.505, atr_band=[0.8, 2.8],
                funding=0.0001, d1_blocked=False) | changes


def sweep(*missing, **changes):
    return dict(symbol="BCH/USDT:USDT", direction="SHORT", candle_ts=OPEN_TS, price=500.0,
                checks={c: c not in missing for c in ("no_close_back", "sweep_volume", "internal_fvg", "confidence", "weekday")},
                pool=510.0, kind="day", extreme=512.5, choch_level=505.0, turned=True, fresh=True, volume=1.2,
                min_volume=1.7, confidence=0.55, min_confidence=0.4) | changes


def run_of(*coins, method="trend-pullback", at=NOW - timedelta(minutes=2)):
    return SimpleNamespace(method=method, ran_at=at, coins=list(coins))


def text(message):
    return re.sub(r"<[^>]+>", "", message["text"])


def say(trend, sweeps=run_of(), prices=None, fates=None, now=NOW, weekdays_only=True, waves=run_of()):
    return scan_message(trend, sweeps, prices or {}, fates or {}, now, weekdays_only, wave=waves)


def test_coins_are_grouped_by_what_they_wait_for():
    deep = view("PUMP", "pullback_depth", "confirmation", price=0.0030845, deep_level=0.003022336,
                zones=["OB 4h", "EMA50"], zone=[0.002979, 0.003096])
    m = say(run_of(view("ETH", "setup_zone", "confirmation", "near_zone"), deep, view("XMR", "confirmation")),
            prices={"XMR/USDT:USDT": 394.94, "PUMP/USDT:USDT": 0.0030845})
    assert text(m) == (
        "🔎 SCAN · nến H1 đóng lúc 21:00, nến kế 22:00\n\n"
        "🕯 CHỜ NẾN XÁC NHẬN\nXMR LONG · giá 394.94\nĐã hồi về đỉnh sóng trước (396.53)\n"
        "Chờ: nến H1 đảo chiều, volume ≥ 1.4×\n(nến vừa rồi: chưa có mẫu nến, volume 1.3×)\n"
        "Hỏng nếu: H1 đóng dưới EMA50 (392.123)\n\n"
        "↩️ CHỜ GIÁ HỒI THÊM\nPUMP LONG · giá 0.0030845\nChờ: giá về 0.00302234 (−2.0%), rồi có nến H1 xác nhận\n"
        "Vùng đỡ: OB 4h (0.002979–0.003096) + EMA50\n\n"
        "💤 CÒN XA\nETH LONG: chưa về vùng vào\n\n"
        "🌊 QUÉT THANH KHOẢN\nChưa có cú quét mới nào vừa đảo chiều.\n\n"
        "🌀 HỒI TRONG SÓNG H4\nChưa có coin nào trong sóng H4 rõ.\n\n"
        "Đây chưa phải tín hiệu, đa số sẽ không thành lệnh.")
    assert [b["callback_data"] for b in m["reply_markup"]["inline_keyboard"][0]] == ["c:XMR:scan", "c:PUMP:scan", "c:ETH:scan"]


def test_a_short_mirrors_and_a_level_already_reached_is_said():
    v = view("ONDO", "pullback_depth", "confirmation", direction="SHORT", deep_level=100.0, zone=None)
    assert "Chờ: giá về 100 (+2.0%)" in text(say(run_of(v), prices={v["symbol"]: 98.0}))
    assert "Giá đã tới mức cần hồi 100" in text(say(run_of(v), prices={v["symbol"]: 101.0}))
    assert "Chờ: giá về 100, rồi" in text(say(run_of(v)))  # no price: no distance
    assert "H1 đóng trên EMA50" in text(say(run_of(view("X", "confirmation", direction="SHORT"))))


@pytest.mark.parametrize("missing, group", [
    ((), "READY"), (("confirmation",), "CANDLE"), (("pullback_depth",), "DEEPER"),
    (("pullback_depth", "confirmation", "pullback_age"), "FAR"), (("confirmation", "volatility"), "FAR")])
def test_stage(missing, group):
    assert stage(view("X", *missing)) == group


def test_old_missing_and_unread_scans_say_so():
    t = text(say(run_of(view("XMR", "confirmation"), at=NOW - timedelta(hours=3)), None))
    assert "đã cũ" in t and "nến kế" not in t and "QUÉT THANH KHOẢN\nChưa có dữ liệu." in t
    assert "HỒI TRONG XU HƯỚNG\nChưa có dữ liệu." in text(say(None))
    t = text(say(run_of({"symbol": "A/USDT:USDT", "direction": None})))
    assert "1 coin không đọc được" in t and "Chưa có coin nào đang hồi" in t
    assert "đã cũ" in text(say(run_of(), run_of(at=NOW - timedelta(minutes=31))))
    assert say(run_of())["reply_markup"] is None


def test_sweeps_and_the_weekend():
    sat = datetime(2026, 12, 26, 14, 5, tzinfo=timezone.utc)
    t = text(say(run_of(), run_of(sweep("sweep_volume")), prices={"BCH/USDT:USDT": 499.0}))
    assert "BCH SHORT · giá 499\nĐã quét đỉnh ngày trước 510\nKhông gửi: volume cú quét nhỏ" in t and "Cuối tuần" not in t
    assert "Đã gửi tín hiệu #9" in text(say(run_of(), run_of(sweep()), fates={
        ("liquidity-sweep", "BCH/USDT:USDT"): "Đã gửi tín hiệu #9"}))
    assert "Cuối tuần không gửi" in text(say(run_of(), run_of(at=sat), now=sat))
    assert "Cuối tuần" not in text(say(run_of(), run_of(at=sat), now=sat, weekdays_only=False))


def one(trend=None, sweeps=None, in_scan=True, active=(), fates=None):
    views = {k: v for k, v in (("trend-pullback", trend), ("liquidity-sweep", sweeps)) if v}
    return text(coin_message("XMR/USDT:USDT", views, fates or {}, in_scan, list(active), NOW))


def test_one_coin_shows_every_condition_with_its_number():
    t = one(view("XMR", "confirmation", "pullback_depth", depth=0.294), sweep("sweep_volume"), in_scan=False,
            active=[SimpleNamespace(id=82, direction="LONG")])
    for part in ("SCAN XMR · 21:05\nGiá 394.94", "Đang có tín hiệu #82 LONG mở", "đạt 7/9 điều kiện",
                 "✅ Đã hồi 15 nến H1", "⬜ Hồi nông: 29% sóng đẩy (cần 38.2%, tức về 398.228)",
                 "⬜ Chưa có nến xác nhận: chưa có mẫu nến, volume 1.3× (cần mẫu nến, ≥ 1.4×, đóng trên EMA50)",
                 "(funding 0.010%)", "không nằm trong lượt quét gần nhất", "⬜ Volume cú quét 1.2× (cần 1.7×)"):
        assert part in t, part
    assert len([x for x in t.split("🌊")[0].splitlines() if x[:1] in ("✅", "⬜", "⚠")]) == 9


def test_one_coin_edge_cases():
    flat = {"symbol": "XMR/USDT:USDT", "direction": None, "candle_ts": OPEN_TS,
            "h4": {"last_close": 100.0, "ema_fast": 101.0, "ema_slow": 99.0}}
    t = one(flat, {"symbol": "XMR/USDT:USDT", "direction": None})
    assert "H4 chưa có xu hướng rõ" in t and "chưa quét đỉnh/đáy nào" in t
    assert "Không đọc được dữ liệu lúc này" in one(flat)
    assert "Giá đã quay lại dưới EMA50 H1" in one(view("XMR", "near_zone"))
    assert "Giá đã rời vùng vào: cách 1.8 ATR" in one(view("XMR", "near_zone", to_zone=1.8))
    assert "Chưa có vùng để đo" in one(view("XMR", "near_zone", "setup_zone", zone=None, zones=[], to_zone=None))
    assert "chỉ xét khi ≤ 4" in one(view("XMR", "confirmation", to_ema50=5.2))
    assert "⚠️ Đang ở vùng cản D1" in one(view("XMR", "confirmation", d1_blocked=True))
    assert "chạy xa EMA20 2.9 ATR" in one(view("XMR", "trend_strength", stretch=2.9))
    assert "Xu hướng H4 yếu" in one(view("XMR", "trend_strength", gap=0.2))
    assert "M15 chưa đảo chiều" in one(flat, sweep(turned=False, fresh=False))
    assert "≈ 0.78% (cần 0.8–2.8%)" in one(view("XMR", "volatility", atr_pct=0.78))
    assert "nhưng đã cũ" in one(flat, sweep(fresh=False))
    assert "KEPT" in one(view("XMR"), fates={("trend-pullback", "XMR/USDT:USDT"): "KEPT"})


@pytest.mark.parametrize("direction, extreme", [("LONG", "đỉnh cao nhất"), ("SHORT", "đáy thấp nhất")])
def test_no_pullback_to_measure_is_one_line(direction, extreme):
    """PUMP 2026-12-27: the last candle was the 30-bar high, said as "Mới hồi 0 nến"."""
    t = one(view("XMR", "pullback_age", "pullback_depth", "setup_zone", "near_zone", direction=direction, bars=None,
                 depth=None, deep_level=None, zone=None, zones=[], to_zone=None))
    assert f"⬜ Chưa có nhịp hồi mới: nến vừa rồi là {extreme} 30 nến H1" in t
    assert "Mới hồi" not in t and "Hồi nông" not in t and "đạt 5/9" in t


@pytest.mark.parametrize("typed, found", [
    ("sol", "SOL"), ("SOLUSDT", "SOL"), ("sol/usdt:usdt", "SOL"), ("pepe", "1000PEPE"), ("nope", None), ("/", None)])
def test_find_symbol(typed, found):
    markets = {"SOL/USDT:USDT": {}, "1000PEPE/USDT:USDT": {}}
    assert find_symbol(typed, markets) == (found and f"{found}/USDT:USDT")


# ------------------------------------------------------------------ the routes

@pytest.fixture
def env(tmp_path, monkeypatch):
    for k in ("SIGNAL_API_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.setenv(k, "t")
    store, state = SignalStore(f"sqlite:///{tmp_path}/t.db"), SimpleNamespace(price=400.0, one=None)

    def fetch(symbol):
        if state.price is None:
            raise RuntimeError("down")
        return state.price

    def read(coin):
        if isinstance(state.one, Exception):
            raise state.one
        return state.one

    app.dependency_overrides |= {get_store: lambda: store, get_price_fetcher: lambda: fetch, get_coin_scanner: lambda: read}
    with TestClient(app, headers={"Authorization": "Bearer t"}) as c:
        c.store, c.state = store, state
        yield c
    app.dependency_overrides.clear()


def post(c, *coins, method="trend-pullback"):
    return c.post("/scans", json={"method": method, "found": len(coins), "coins": list(coins)})


def fresh(*args, **kw):
    return view(*args, candle_ts=int(datetime.now(timezone.utc).timestamp()) // 3600 * 3600 - 3600, **kw)


def test_the_newest_stored_scan_is_what_scan_shows(env):
    assert env.get("/scan").json()["message"]["text"].count("Chưa có dữ liệu. Lượt quét kế tiếp lúc ") == 3
    assert post(env, fresh("OLD", "confirmation")).status_code == 201
    post(env, fresh("XMR", "confirmation"))
    t = env.get("/scan").json()["message"]["text"]
    assert "XMR" in t and "OLD" not in t and "400" in t and "đã cũ" not in t
    env.state.price = None
    assert "XMR" in env.get("/scan").json()["message"]["text"]
    assert TestClient(app).get("/scan").status_code == 401


def test_a_ready_coin_says_what_became_of_it(env):
    v = fresh("XMR")
    post(env, v)
    assert "scanner chưa gửi" in env.get("/scan").json()["message"]["text"]
    s = env.store.save(SignalPayload(
        symbol=v["symbol"], direction=Direction.LONG, entry=100, stop_loss=98, take_profits=[104], rr=2, confidence=0.6,
        reasons=["x"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=v["candle_ts"] - 7200))
    assert f"Đã gửi tín hiệu #{s.id}" in env.get("/scan").json()["message"]["text"]  # from an earlier candle, still open


def test_one_coin_route(env):
    assert (env.get("/scan?coin=zzz").status_code, env.get("/scan?coin=zzz").json()["errors"]) == (404, ["unknown_coin"])
    env.state.one = {"symbol": "XMR/USDT:USDT", "views": {}}
    assert env.get("/scan?coin=xmr").status_code == 503
    env.state.one = RuntimeError("down")
    assert env.get("/scan?coin=xmr").status_code == 503
    env.state.one = {"symbol": "XMR/USDT:USDT", "views": {"trend-pullback": fresh("XMR", "confirmation")}}
    t = env.get("/scan?coin=xmr").json()["message"]["text"]
    assert "đạt 8/9" in t and "không nằm trong lượt quét" not in t  # nothing stored yet: nothing to say
    post(env, fresh("SOL", "confirmation"))
    assert "không nằm trong lượt quét" in env.get("/scan?coin=xmr").json()["message"]["text"]
    post(env, fresh("XMR", "confirmation"))
    assert "không nằm trong lượt quét" not in env.get("/scan?coin=xmr").json()["message"]["text"]


def test_old_scans_are_dropped(env, monkeypatch):
    post(env, view())
    monkeypatch.setattr("service.store._SCANS_KEPT", timedelta(0))
    post(env, view("NEW"))
    assert [c["symbol"] for c in env.store.latest_scan("trend-pullback").coins] == ["NEW/USDT:USDT"]


# ------------------------------------------------------------------ the agent side

def run_agent(monkeypatch, dry_run, symbol=None, coins=2):
    from tests.test_local_run import _patch_run_basics

    _patch_run_basics(monkeypatch, local_run, n_candidates=coins, max_parallel=2)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    monkeypatch.setattr(local_run, "_dropped_by_code", lambda *a: True)
    monkeypatch.setattr(local_run, "_call_tool", lambda name, raw, fns: {"error": "x"})
    monkeypatch.setattr("toolkit.scan.trend_view", lambda snap, cfg: {"symbol": "?", "direction": "LONG"})
    local_run.run(symbol, dry_run)


@respx.mock
@pytest.mark.parametrize("answer", [201, 500])
def test_a_full_scan_is_stored_and_a_failure_costs_nothing(monkeypatch, answer):
    route = respx.post(url__regex=".*/scans").mock(return_value=httpx.Response(answer))
    run_agent(monkeypatch, dry_run=False)
    run_agent(monkeypatch, dry_run=False, coins=0)
    import json
    sent = [json.loads(c.request.content) for c in route.calls]
    assert [(s["method"], s["found"], len(s["coins"])) for s in sent] == [("trend-pullback", 2, 2), ("trend-pullback", 0, 0)]


@respx.mock
def test_dry_and_single_coin_runs_store_nothing(monkeypatch):
    route = respx.post(url__regex=".*/scans")
    run_agent(monkeypatch, dry_run=True)
    run_agent(monkeypatch, dry_run=False, symbol="A/USDT:USDT")
    assert not route.called


def test_an_unreadable_snapshot_is_kept_as_unread():
    got = local_run._scan_view(STRATEGIES["trend-pullback"], {"error": "timeout"}, "A/USDT:USDT", CFG)
    assert got == {"symbol": "A/USDT:USDT", "direction": None}


def test_no_trend_view():
    snap = {"symbol": "A", "setup_geometry": None, "review": None, "timeframes": {
        "htf": {"last_close": 1, "ema_fast": 2, "ema_slow": 3}, "ltf": {"last_closed_ts": 5}}}
    assert trend_view(copy.deepcopy(snap), CFG)["direction"] is None


@pytest.mark.parametrize("cron, at", [("2 * * * *", "15:02"), ("1,16,31,46 * * * *", "14:16"), ("5 * * * *", "15:05"),
                                      ("*/5 * * * *", None), ("2 3 * * *", None), (None, None)])
def test_next_run(cron, at):
    got = next_run(cron, NOW)  # 14:05 UTC
    assert (got and got.strftime("%H:%M")) == at


# ------------------------------------------------------------------ wave-pullback

WAVE_CHECKS = ("structure", "ema_gap", "depth", "delta", "zone", "volume", "fast_ema", "d1_adx")


def wave(symbol="BTC", *missing, **changes):
    return dict(symbol=f"{symbol}/USDT:USDT", direction="LONG", listed=True, candle_ts=OPEN_TS, price=100.0,
                checks={c: c not in missing for c in WAVE_CHECKS}, gap=0.8, min_gap=0.3, old_low=90.0, depth=0.45, min_depth=0.382,
                deep_level=97.5, delta=0.48, min_delta=0.55, volume=0.9, min_volume=1.4, zones=["poc"], ema_fast=99.0,
                d1_adx=22.0, max_d1_adx=30.0) | changes


def test_wave_coins_are_grouped_by_what_they_wait_for():
    late = wave("ADA", "d1_adx", d1_adx=41.0)
    waiting = wave("BTC", direction="SHORT")
    waiting["checks"] = {"structure": True, "ema_gap": True, "depth": True, "delta": False}  # the rest is not read yet
    shallow = wave("ETH", "depth", "delta")
    m = say(run_of(), waves=run_of(wave("SOL"), late, waiting, shallow, wave("XRP", "structure"), {"symbol": "Z/USDT:USDT", "direction": None}),
            prices={"ETH/USDT:USDT": 100.0}, fates={("wave-pullback", "SOL/USDT:USDT"): "Đã gửi tín hiệu #9"})
    block = text(m).split("🌀 ")[1]
    assert "SOL LONG" in block and "Đã gửi tín hiệu #9" in block and "Không gửi: ADX D1 quá cao" in block
    assert "• BTC SHORT: hồi 45%, nến vừa rồi bán 48%, volume 0.9×" in block
    assert "bán 48%, volume 0.9×, nhưng chưa chạm vùng nào" in text(say(run_of(), waves=run_of(wave("BTC", "zone", direction="SHORT"))))
    assert "• ETH LONG: tới 97.5 (−2.5%)" in block
    assert "1 coin khác chưa có sóng H4 rõ." in block and "1 coin không đọc được" in block
    assert [b["text"] for row in m["reply_markup"]["inline_keyboard"] for b in row] == ["SOL", "ADA", "BTC", "ETH"]


def test_one_coin_of_the_wave_method():
    def detail(v, fates=None):
        return text(coin_message("BTC/USDT:USDT", {"wave-pullback": v}, fates or {}, True, [], NOW)).split("🌀 ")[1]

    assert "không theo dõi coin này" in detail({"symbol": "Z", "direction": None, "listed": False})
    assert "Chưa thấy sóng H4" in detail(wave("BTC", "structure", depth=None, delta=None))
    got = detail(wave("BTC", "delta"))
    assert "✅ Sóng H4 còn sống, chưa phá đáy cũ 90" in got and "⬜ Nến H1 vừa rồi: mua chủ động 48% (cần 55%)" in got
    assert "Đã gửi" in detail(wave(), {("wave-pullback", "BTC/USDT:USDT"): "Đã gửi tín hiệu #9"})


def test_the_wave_view_of_real_facts_and_of_none():
    from toolkit.scan import wave_view

    facts = {"direction": "LONG", "candle_ts": 5, "price": 100.0, "ema_gap_atr": 0.8, "ema_fast": 99.0, "zones": {}, "zone": None,
             "d1_adx": None, "wave": {"top": 110.0, "old_low": 90.0, "depth": 0.2}, "reaction": {"delta": 0.5, "volume_ratio": 1.0},
             "checks": {"structure": True, "ema_gap": True, "depth": False, "delta": False}}
    got = wave_view({"symbol": "BTC/USDT:USDT", "wave_pullback": facts}, CFG)
    assert got["listed"] and got["deep_level"] == pytest.approx(110 - 0.382 * 20) and got["zones"] is None
    assert wave_view({"symbol": "NOPE/USDT:USDT", "wave_pullback": None}, CFG) == {
        "symbol": "NOPE/USDT:USDT", "direction": None, "listed": False}


@respx.mock
def test_the_wave_scan_stores_the_coins_it_dropped_too(monkeypatch):
    import json

    from tests.test_local_run import _patch_run_basics

    route = respx.post(url__regex=".*/scans").respond(201)
    _patch_run_basics(monkeypatch, local_run, n_candidates=0, max_parallel=1)

    def screener(cfg, method, seen):
        seen += [{"symbol": "A/USDT:USDT", "wave_pullback": None}, {"symbol": "B/USDT:USDT", "wave_pullback": None}]
        return []

    monkeypatch.setattr("toolkit.wave.run_screener", screener)
    local_run.run(None, False, "wave-pullback")
    sent = json.loads(route.calls[0].request.content)
    assert (sent["method"], sent["found"], [c["symbol"] for c in sent["coins"]]) == (
        "wave-pullback", 0, ["A/USDT:USDT", "B/USDT:USDT"])


def test_wave_scan_through_the_routes(env):
    ts = int(datetime.now(timezone.utc).timestamp()) // 3600 * 3600 - 3600
    post(env, wave("BTC", candle_ts=ts), method="wave-pullback")
    assert "scanner chưa gửi" in env.get("/scan").json()["message"]["text"]
