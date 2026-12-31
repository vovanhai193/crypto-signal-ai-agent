"""/scan: the view kept of each coin, its wording, the routes and the agent side."""

import copy
import re
import time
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
from service.scan_messages import METHODS, coin_message, needs_price, next_run, scan_message, stage
from service.store import SignalStore
from shared.config import load_config
from shared.schemas import Direction, SignalPayload
from tests.test_strategies import STRATEGIES
from toolkit.scan import find_symbol, shift_view, sweep_view, trend_view

CFG = load_config()
TREND, SWEEP, WAVE, SHIFT = METHODS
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


WAVE_CHECKS = ("structure", "ema_gap", "depth", "delta", "zone", "volume", "fast_ema", "d1_adx")


def wave(symbol="BTC", *missing, **changes):
    return dict(symbol=f"{symbol}/USDT:USDT", direction="LONG", listed=True, candle_ts=OPEN_TS, price=100.0,
                checks={c: c not in missing for c in WAVE_CHECKS}, gap=0.8, min_gap=0.3, old_low=90.0, depth=0.45, min_depth=0.382,
                deep_level=97.5, delta=0.48, min_delta=0.55, volume=0.9, min_volume=1.4, zones=["poc"], ema_fast=99.0,
                d1_adx=22.0, max_d1_adx=30.0) | changes


def shift(*missing, **changes):
    return dict(symbol="BTC/USDT:USDT", direction="SHORT", candle_ts=OPEN_TS, price=100.0, checks={"mode": True, "stop": "stop" not in missing},
                kind="pool_day", pool=105.0, choch_level=99.0, mode="sideway") | changes


def run_of(*coins, at=NOW - timedelta(minutes=2)):
    return SimpleNamespace(ran_at=at, coins=list(coins))


def waiting(symbol, *sides, **changes):
    """A coin as the two sweep screeners store it: LONG waits above, SHORT below."""
    ts = int(NOW.timestamp())
    return {"symbol": f"{symbol}/USDT:USDT", "direction": None, "waiting": [
        {"direction": d, "kind": "pool_swing", "pool": 5.46, "level": 101.0 if d == "LONG" else 99.0, "mode": "trend",
         "sweep_ts": ts - 18 * 3600, "until_ts": ts + 12600, "price": 100.0} | changes for d in sides]}


def text(message):
    return re.sub(r"<[^>]+>", "", message["text"])


def say(trend=run_of(), sweeps=run_of(), waves=run_of(), shifts=run_of(), prices=None, fates=None, now=NOW,
        weekdays_only=True, full=False, next_runs=None):
    return scan_message({TREND: trend, SWEEP: sweeps, WAVE: waves, SHIFT: shifts}, prices or {}, fates or {}, now,
                        weekdays_only, next_runs, full)


SENT = (True, "tín hiệu #9")


def test_every_method_has_its_group_and_a_coin_is_one_line():
    m = say(run_of(view("NEAR", "confirmation"), view("DASH", "confirmation", volume=0.7, pattern="pinbar", beyond_ema50=False),
                   view("PUMP", "pullback_depth", "confirmation", deep_level=95.0), view("ETH", "setup_zone")),
            run_of(sweep(), waiting("ARB", "LONG")), run_of(wave("BTC", "delta", delta=0.548, volume=1.9)),
            run_of(waiting("AVAX", "SHORT")),
            prices={"AVAX/USDT:USDT": 100.0, "PUMP/USDT:USDT": 100.0}, fates={(SWEEP, "BCH/USDT:USDT"): SENT})
    assert text(m) == (
        "🔎 SCAN · nến H1 21:00, nến kế 22:00\n\n"
        "✅ ĐÃ GỬI\n🔴 BCH · tín hiệu #9 · liquidity-sweep\n\n"
        "🕯 CHỜ NẾN ĐẢO CHIỀU · trend-pullback\nCần nến H1 đảo chiều, volume ≥ 1.4×\n"
        "🟢 DASH · pinbar · volume 0.7× · chưa đóng trên EMA50 · hỏng dưới 392.123\n🟢 NEAR · volume 1.3× · hỏng dưới 392.123\n\n"
        "🌊 CHỜ M15 ĐẢO CHIỀU · liquidity-sweep\nĐã quét, cần nến M15 đóng qua đỉnh/đáy gần nhất\n"
        "🟢 ARB · quét đáy H4 5.46 · còn 3 giờ 30 phút\n\n"
        "💪 CHỜ LỰC MUA/BÁN · wave-pullback\nCần ≥ 55% cùng chiều, volume ≥ 1.4×\n🟢 BTC · mua 54% · volume 1.9×\n\n"
        "🎯 CHỜ PHÁ MỐC · sweep-shift\nĐã quét, cần nến H1 đóng qua mốc\n🔴 AVAX · dưới 99 (−1.0%)\n\n"
        "↩️ CHỜ HỒI THÊM · trend-pullback\n🟢 PUMP · về 95 (−5.0%)\n\n"
        "Chưa phải tín hiệu, đa số sẽ không thành lệnh.")
    (buttons,) = m["reply_markup"]["inline_keyboard"]
    assert [b["callback_data"] for b in buttons] == ["scan:full", "scan:short"]


def test_the_short_list_is_cut_and_the_full_one_is_not():
    many = [wave(f"C{i}", "delta", delta=0.40 + i / 100, volume=2.0) for i in range(8)]
    far = view("ETH", "setup_zone")
    t = text(say(run_of(far), waves=run_of(*many, wave("Z", "ema_gap"))))
    assert t.index("C7 ") < t.index("C3 ") and "C2 " not in t and "+3 coin" in t and "CÒN XA" not in t  # the closest first
    m = say(run_of(far, view("NEW", "pullback_age", bars=None)), waves=run_of(*many, wave("Z", "ema_gap")), full=True)
    t = text(m)
    assert "C0 " in t and "+3" not in t and "ETH · chưa về vùng vào" in t and "NEW · chưa có nhịp hồi mới" in t
    assert "1 coin chưa có sóng H4 rõ" in t and m["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "scan:short"
    both = text(say(shifts=run_of(*(waiting(f"D{i}", "LONG", "SHORT") for i in range(4)))))
    assert "+3 setup" in both


def test_a_full_list_always_fits_in_one_telegram_message():
    coins = [view(f"LONGNAME{i}", "confirmation") for i in range(100)]
    t = text(say(run_of(*coins), run_of(*(waiting(f"S{i}", "LONG", "SHORT") for i in range(50))), full=True))
    assert len(t) <= 3900 and "+" in t


def test_the_distance_to_a_level_and_a_level_already_passed():
    deep = view("ONDO", "pullback_depth", "confirmation", direction="SHORT", deep_level=100.0)
    key = deep["symbol"]
    assert "về 100 (+2.0%)" in text(say(run_of(deep), prices={key: 98.0}))
    assert "đã về 100, chờ nến H1" in text(say(run_of(deep), prices={key: 101.0}))
    assert "🔴 ONDO · về 100\n" in text(say(run_of(deep)))  # no price: no distance
    shifts = run_of(waiting("AAA", "LONG"), waiting("BBB", "LONG"))
    t = text(say(shifts=shifts, prices={"AAA/USDT:USDT": 100.0, "BBB/USDT:USDT": 101.5}))
    assert t.index("BBB · trên 101, giá đã qua, chờ nến đóng") < t.index("AAA · trên 101 (+1.0%)")


def test_only_what_needs_a_price_is_asked():
    runs = {TREND: run_of(view("A", "confirmation"), view("B", "pullback_depth")), WAVE: run_of(wave("C", "depth")),
            SWEEP: run_of(waiting("D", "LONG")), SHIFT: run_of(waiting("E", "LONG"), {"symbol": "F", "direction": None, "waiting": []})}
    assert {s[0] for s in needs_price(runs)} == {"B", "C", "E"}
    assert needs_price({TREND: None}) == set()


def test_what_was_not_sent_says_why():
    t = text(say(run_of(view("X")), run_of(sweep("sweep_volume", "internal_fvg")), run_of(wave("ADA", "d1_adx")),
                 run_of(shift("stop")), fates={(TREND, "X/USDT:USDT"): (False, "đã đủ số tín hiệu trong tuần")}))
    block = t.split("🚫 KHÔNG GỬI\n")[1].split("\n\n")[0].split("\n")
    assert block == ["🟢 X · đã đủ số tín hiệu trong tuần · trend-pullback",
                     "🔴 BCH · volume cú quét nhỏ, CHoCH không để lại FVG · liquidity-sweep",
                     "🟢 ADA · ADX D1 quá cao · wave-pullback", "🔴 BTC · SL quá xa hoặc giá đã qua mức SL · sweep-shift"]
    assert "ĐÃ GỬI" not in t


def test_a_wait_that_ended_or_has_just_turned_is_not_listed():
    over = waiting("OLD", "LONG", until_ts=int(NOW.timestamp()))
    turned = sweep() | {"waiting": waiting("BCH", "SHORT", "LONG")["waiting"]}
    t = text(say(sweeps=run_of(over, turned), fates={(SWEEP, "BCH/USDT:USDT"): SENT}))
    assert "OLD" not in t and "🔴 BCH · tín hiệu" in t and "🟢 BCH · quét đáy" in t and "🔴 BCH · quét" not in t


@pytest.mark.parametrize("missing, group", [
    ((), "READY"), (("confirmation",), "CANDLE"), (("pullback_depth",), "DEEPER"),
    (("pullback_depth", "confirmation", "pullback_age"), "FAR"), (("confirmation", "volatility"), "FAR")])
def test_stage(missing, group):
    assert stage(TREND, view("X", *missing)) == group


@pytest.mark.parametrize("missing, group", [((), "READY"), (("volume", "d1_adx"), "HELD"), (("delta", "volume"), "CANDLE"),
                                            (("zone",), "CANDLE"), (("depth", "delta"), "DEEPER"), (("ema_gap", "depth"), "FAR")])
def test_stage_of_the_wave_method(missing, group):
    assert stage(WAVE, wave("X", *missing)) == group


def test_old_missing_and_unread_scans_say_so():
    t = text(say(run_of(view("XMR", "confirmation"), at=NOW - timedelta(hours=3)), None, shifts=None,
                 next_runs={SHIFT: NOW + timedelta(minutes=5)}))
    assert "⚠️ trend-pullback: lượt quét gần nhất lúc 18:05 23/12, đã cũ" in t and "nến kế" not in t
    assert "⚠️ liquidity-sweep: chưa có dữ liệu\n" in t and "⚠️ sweep-shift: chưa có dữ liệu, lượt quét kế tiếp lúc 21:10" in t
    t = text(say(run_of({"symbol": "A/USDT:USDT", "direction": None}), shifts=run_of({"symbol": "B", "direction": None, "waiting": []})))
    assert "⚠️ 1 coin không đọc được" in t and "Chưa có coin nào đang chờ." in t  # B was read: it waits for nothing
    assert "liquidity-sweep: lượt quét" in text(say(sweeps=run_of(at=NOW - timedelta(minutes=31))))
    assert "⚠️" not in text(say())


def test_the_weekend():
    sat = datetime(2026, 12, 26, 14, 5, tzinfo=timezone.utc)
    fresh_runs = dict(trend=run_of(at=sat), sweeps=run_of(at=sat), waves=run_of(at=sat), shifts=run_of(at=sat), now=sat)
    assert "⚠️ liquidity-sweep: cuối tuần không gửi tín hiệu" in text(say(**fresh_runs))
    assert "cuối tuần" not in text(say(**fresh_runs, weekdays_only=False)) + text(say())


# ------------------------------------------------------------------ one coin

FLAT = {"symbol": "XMR/USDT:USDT", "direction": None}


def one(in_scan=True, active=(), fates=None, now=NOW, **views):
    names = {"trend": TREND, "sweeps": SWEEP, "waves": WAVE, "shifts": SHIFT}
    return coin_message("XMR/USDT:USDT", {names[k]: v for k, v in views.items()}, fates or {}, in_scan, list(active), now, True)


def test_one_coin_says_first_what_each_method_waits_for():
    m = one(trend=view("XMR", "confirmation", d1_blocked=True), sweeps=waiting("XMR", "LONG"),
            waves=wave("XMR", "delta", direction="SHORT"), shifts=waiting("XMR", "SHORT", level=390.0),
            active=[SimpleNamespace(id=82, direction="LONG", method=WAVE)])
    assert text(m) == (
        "🔎 SCAN XMR · 21:05\nGiá 394.94\n\n📡 Đang có tín hiệu #82 LONG mở · wave-pullback\n\n"
        "🕯 trend-pullback · 🟢 LONG\nChờ: nến H1 đảo chiều, volume ≥ 1.4× (vừa rồi chưa có mẫu nến, 1.3×)\n"
        "✅ Đã hồi về đỉnh sóng trước 396.53\n⚠️ Đang ở vùng cản D1, D1 ngược chiều\n❌ Hỏng nếu H1 đóng dưới EMA50 392.123\n\n"
        "🌊 liquidity-sweep · 🟢 LONG\nChờ: nến M15 đóng qua đỉnh gần nhất\n✅ Đã quét đáy H4 5.46\n"
        "⏳ Còn 3 giờ 30 phút, quá hạn thì bỏ\n❌ Hỏng nếu H1 đóng dưới 5.46\n\n"
        "💪 wave-pullback · 🔴 SHORT\nChờ: nến H1 có bán chủ động ≥ 55%, volume ≥ 1.4× (vừa rồi 48%, 0.9×)\n"
        "✅ Đã hồi 45% sóng H4\n❌ Hỏng nếu vượt đỉnh cũ 90\n\n"
        "🎯 sweep-shift · 🔴 SHORT\nChờ: H1 đóng dưới 390 (−1.3%)\n✅ Đã quét đỉnh H4 5.46, 17 giờ trước\n✅ Chế độ TREND\n"
        "⏳ Còn 3 giờ 30 phút, quá hạn thì bỏ\n\nChưa phải tín hiệu.")
    rows = m["reply_markup"]["inline_keyboard"]
    assert rows[0][0]["callback_data"] == "c:XMR:scan" and "binance.com" in rows[1][0]["url"]


def test_a_method_with_nothing_is_one_line():
    t = text(one(trend=FLAT, sweeps=FLAT | {"waiting": []}, waves=FLAT | {"listed": False}))
    assert t.endswith("💤 Chưa có gì\ntrend-pullback: H4 chưa có xu hướng rõ\nliquidity-sweep: chưa quét đỉnh/đáy nào\n"
                      "wave-pullback: không theo dõi coin này\nsweep-shift: không đọc được dữ liệu lúc này\n\nChưa phải tín hiệu.")
    for views, said in (({"trend": view("XMR", "trend_strength")}, "xu hướng H4 yếu"), ({"trend": view("XMR", "volatility")}, "biến động"),
                        ({"sweeps": sweep(fresh=False)}, "đã đảo chiều từ trước"), ({"sweeps": sweep(turned=False, fresh=False)}, "không đảo chiều"),
                        ({"waves": FLAT}, "chưa đủ dữ liệu"), ({"waves": wave("XMR", "structure", depth=None)}, "chưa có sóng H4 đang hồi"),
                        ({"waves": wave("XMR", "ema_gap")}, "xu hướng H4 yếu"), ({"shifts": FLAT | {"listed": False}}, "không theo dõi"),
                        ({"shifts": FLAT | {"waiting": []}}, "chưa có cú quét đúng chế độ")):
        assert said in text(one(**views)).split("💤 Chưa có gì")[1], said


def test_one_coin_that_was_sent_or_held():
    fates = {(m, "XMR/USDT:USDT"): SENT for m in METHODS}
    mine = {"symbol": "XMR/USDT:USDT"}
    t = text(one(trend=view("XMR"), sweeps=sweep() | mine, waves=wave("XMR"), shifts=shift() | mine, fates=fates))
    assert t.count("Đã gửi tín hiệu #9") == 4 and "Chưa có gì" not in t and "✅ H1 đã đóng qua mốc 99" in t
    t = text(one(sweeps=sweep("sweep_volume"), waves=wave("XMR", "volume")))
    assert "Không gửi: volume cú quét nhỏ" in t and "Không gửi: volume thấp" in t


def test_one_coin_warnings():
    t = text(one(trend=view("XMR", "pullback_depth", deep_level=390.0, to_ema50=5.2, zone=None), in_scan=False,
                 waves=wave("XMR", "depth", depth=0.29), now=NOW + timedelta(days=3), sweeps=sweep()
                 | {"symbol": "XMR/USDT:USDT"}, fates={(SWEEP, "XMR/USDT:USDT"): SENT}))
    for part in ("Chờ: giá về 390 (−1.3%), rồi có nến H1", "scanner chỉ xét khi ≤ 4", "không nằm trong lượt quét gần nhất",
                 "⬜ Mới hồi 29% sóng H4, cần 38.2%", "⚠️ Cuối tuần không gửi tín hiệu"):
        assert part in t, part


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
    assert env.get("/scan").json()["message"]["text"].count("chưa có dữ liệu, lượt quét kế tiếp lúc ") == 4
    assert post(env, fresh("OLD", "confirmation")).status_code == 201
    post(env, fresh("XMR", "confirmation"))
    t = env.get("/scan").json()["message"]["text"]
    assert "XMR" in t and "OLD" not in t and "đã cũ" not in t
    post(env, waiting("AVAX", "LONG", level=404.0, until_ts=int(time.time()) + 3600), {"symbol": "B/USDT:USDT", "direction": None, "waiting": []}, method=SHIFT)
    assert "(+1.0%)" in env.get("/scan").json()["message"]["text"]
    post(env, fresh("FAR", "setup_zone"))
    assert "FAR" not in env.get("/scan").text and "FAR" in env.get("/scan?full=true").text
    post(env, fresh("XMR", "confirmation"))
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
    assert f"tín hiệu #{s.id} · trend-pullback" in env.get("/scan").json()["message"]["text"]  # from an earlier candle, still open


def test_one_coin_route(env):
    assert (env.get("/scan?coin=zzz").status_code, env.get("/scan?coin=zzz").json()["errors"]) == (404, ["unknown_coin"])
    env.state.one = {"symbol": "XMR/USDT:USDT", "views": {}}
    assert env.get("/scan?coin=xmr").status_code == 503
    env.state.one = RuntimeError("down")
    assert env.get("/scan?coin=xmr").status_code == 503
    env.state.one = {"symbol": "XMR/USDT:USDT", "views": {"trend-pullback": fresh("XMR", "confirmation")}}
    t = env.get("/scan?coin=xmr").json()["message"]["text"]
    assert "Chờ: nến H1 đảo chiều" in t and "không nằm trong lượt quét" not in t  # nothing stored yet: nothing to say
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


# ------------------------------------------------------------------ the sweeps that wait

def test_the_views_of_a_coin_that_only_waits():
    waits = waiting("A", "LONG")["waiting"]
    assert sweep_view({"symbol": "A", "waiting": waits}, CFG) == {"symbol": "A", "direction": None, "waiting": waits}
    assert shift_view({"symbol": "A", "sweep_shift": None, "waiting": []}, CFG) == {"symbol": "A", "direction": None, "waiting": []}


@respx.mock
def test_a_coin_with_a_setup_keeps_the_other_side_it_waits_for(monkeypatch):
    import json

    from tests.test_local_run import _patch_run_basics

    route = respx.post(url__regex=".*/scans").respond(201)
    _patch_run_basics(monkeypatch, local_run, n_candidates=1, max_parallel=1)
    waits = waiting("C0", "LONG")["waiting"]

    def screener(cfg, method, seen):
        seen += [{"symbol": "C0/USDT:USDT", "sweep_shift": None, "waiting": waits}, {"symbol": "B/USDT:USDT", "sweep_shift": None, "waiting": []}]
        return [SimpleNamespace(symbol="C0/USDT:USDT")]

    monkeypatch.setattr("toolkit.sweep_shift.run_screener", screener)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    monkeypatch.setattr(local_run, "_dropped_by_code", lambda *a: True)
    monkeypatch.setattr(local_run, "_call_tool", lambda name, raw, fns: {"error": "x"})
    local_run.run(None, False, SHIFT)
    coins = {c["symbol"]: c for c in json.loads(route.calls[0].request.content)["coins"]}
    assert coins["C0/USDT:USDT"]["waiting"] == waits and coins["B/USDT:USDT"]["waiting"] == []
