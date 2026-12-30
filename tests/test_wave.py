"""wave-pullback on the trade it was written from (STRK, 2026-12-22, real
candles): 20h VN a morning star on low volume, 21h an engulfing candle on
volume; then the same upside down, and each rule on its own."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.prefilter import code_decision, first_failure, shadow_payload
from shared.config import load_config
from shared.schemas import ShadowSetupPayload
from toolkit import scorecard
from toolkit import wave as W
from toolkit.strategies import get_strategy

CFG = load_config()
METHOD = CFG.resolve_method("wave-pullback")
STRATEGY = get_strategy("wave-pullback")
RAW = json.loads((Path(__file__).parent / "fixtures" / "strk_wave_2026_12_22.json").read_text())
SPAN = {"4h": timedelta(hours=4), "1h": timedelta(hours=1), "15m": timedelta(minutes=15)}
STAR, ENGULFING = datetime(2026, 12, 22, 14, tzinfo=timezone.utc), datetime(2026, 12, 22, 15, tzinfo=timezone.utc)  # closes
SYMBOL = "STRK/USDT:USDT"


def _frame(timeframe, now, flip=False):
    df = pd.DataFrame(RAW[timeframe], columns=["timestamp", "open", "high", "low", "close", "volume"])
    if flip:   # the same market upside down
        df[["open", "high", "low", "close"]] = 0.1 - df[["open", "low", "high", "close"]].to_numpy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df[df["timestamp"] + SPAN[timeframe] <= now].reset_index(drop=True)


def _facts(now, flip=False, cfg=CFG, **kw):
    kw.setdefault("load_m15", lambda since: _frame("15m", now, flip))
    return W.wave_facts(_frame("4h", now, flip), _frame("1h", now, flip), cfg, **kw)


def test_the_engulfing_candle_of_strk_is_a_setup_at_a_very_strong_zone():
    f = _facts(ENGULFING)
    assert f["direction"] == "LONG" and all(f["checks"].values())
    assert (f["wave"]["start"], f["wave"]["top"], f["wave"]["old_low"]) == (0.03745, 0.05634, 0.04365)
    assert f["wave"]["depth"] == pytest.approx(0.849, abs=0.001) and f["pullback_low"] == 0.04556
    assert set(f["zones"]) == {"order_block", "breaker", "poc"}
    assert (f["zones"]["order_block"]["low"], f["zones"]["order_block"]["high"]) == (0.04463, 0.04599)
    assert f["zones"]["poc"]["level"] == pytest.approx(0.0459, abs=0.0001)
    assert f["reaction"]["pattern"] == "engulfing" and f["reaction"]["volume_ratio"] == pytest.approx(1.59, abs=0.01)
    assert (f["zone"]["score"], f["zone"]["grade"]) == (8.0, "very_strong")
    g = W.wave_geometry(f, CFG, "last_close")
    assert g["entry_reference"] == 0.04766 and g["stop_loss"] == pytest.approx(0.04492, abs=0.00002)
    assert g["rr"] == 3.0 and g["sl_in_range"] and g["candle_ts"] == int(ENGULFING.timestamp()) - 3600


def test_the_morning_star_before_it_is_only_a_note_to_watch():
    f = _facts(STAR)
    assert f["reaction"]["pattern"] == "morning_star"
    assert {k for k, ok in f["checks"].items() if not ok} == {"volume", "fast_ema"}
    snap = _snapshot(f)
    assert first_failure(snap, STRATEGY)[1].value == "low_volume"
    payload = shadow_payload(snap, STRATEGY, CFG, METHOD, *first_failure(snap, STRATEGY))
    note = ShadowSetupPayload(**payload).watch_note
    assert "Sao mai, nhưng volume 0.9× còn thấp (cần 1.4×)" in note and "Giá chưa về trên EMA34 H4" in note
    assert "Vùng RẤT MẠNH" in note and "Hỏng nếu giá phá đáy phản ứng 0.04556" in note


def test_the_mirror_image_is_the_same_short():
    long, short = _facts(ENGULFING), _facts(ENGULFING, flip=True)
    assert short["direction"] == "SHORT" and short["checks"] == long["checks"]
    assert set(short["zones"]) == set(long["zones"]) and short["zone"] == long["zone"]
    assert short["pullback_low"] == pytest.approx(0.1 - 0.04556)
    g = W.wave_geometry(short, CFG, "last_close")
    assert g["stop_loss"] > g["entry_reference"] > g["take_profits"][0]
    assert _facts(STAR, flip=True)["reaction"]["pattern"] == "evening_star"
    assert "đáy cũ" not in scorecard.wave_pullback(short, 1.4).split("Hồi")[1]


def _snapshot(f):
    return {"symbol": SYMBOL, "wave_pullback": f, "geometry": W.wave_geometry(f, CFG, "last_close"),
            "watch_note": scorecard.wave_watch(f, CFG.wave.min_volume)}


def _with(**wave):
    cfg = CFG.model_copy(deep=True)
    for k, v in wave.items():
        setattr(cfg.wave, k, v)
    return cfg


def test_an_old_high_and_a_fib_level_only_count_together():
    # The Fibo runs from the last H4 low (0.04365) to the top (0.05634): the old
    # high reached, 0.04643, sits at 0.78 of it, outside 0.5-0.618, so it is no zone.
    assert "fib_high" not in _facts(ENGULFING)["zones"]
    f = _facts(ENGULFING, cfg=_with(fib_zone=(0.76, 0.8)))
    assert f["zones"]["fib_high"] == {"level": 0.04643, "fib": 0.781} and f["zone"]["score"] == 10.0
    assert "• Đỉnh cũ 0.04643 ở Fibo 0.78" in scorecard.wave_pullback(f, 1.4)
    assert "fib_high" not in _facts(ENGULFING, cfg=_with(fib_zone=(0.85, 0.95)))["zones"]   # the level, no old high at it


def test_close_to_the_old_low_is_a_zone():
    assert "old_low" not in _facts(ENGULFING)["zones"]
    f = _facts(ENGULFING, cfg=_with(old_low_tol_atr=2.0))
    assert f["zones"]["old_low"] == {"level": 0.04365} and f["zone"]["score"] == 9.0
    assert "• Sát đáy cũ 0.04365" in scorecard.wave_pullback(f, 1.4)


def test_a_block_or_breaker_without_a_gap_is_no_zone():
    f = _facts(ENGULFING, cfg=_with(min_block_gap_atr=2.0))
    assert set(f["zones"]) == {"poc"}


def test_the_gap_of_a_breaker_is_the_one_of_the_move_through_it():
    # block at 1, falls to 3, back up through it at 5; the gap up at 2 belongs to the fall, not to the break
    h = np.array([10, 11, 10.5, 8, 9, 12, 13.0])
    l = np.array([9, 10, 9.5, 7, 7.9, 8.5, 11.5])
    atr = np.ones(7)
    assert W._gap_atr({"index": 1, "formed_index": 5, "kind": "breaker"}, h, l, atr) == pytest.approx(2.5)
    h[:3], l[5], l[6] = 5.0, 8.0, 8.9   # only a gap before the low is left
    assert W._gap_atr({"index": 1, "formed_index": 5, "kind": "breaker"}, h, l, atr) < 0.1


def test_without_m15_candles_the_other_zones_still_count():
    f = _facts(ENGULFING, load_m15=lambda since: None)
    assert "poc" not in f["zones"] and f["zone"]["enough"] and f["poc_measured"] is False
    assert "Không đo được PoC" in scorecard.wave_pullback(f, 1.4)


def test_a_pullback_through_the_old_low_ends_the_wave():
    h1 = _frame("1h", ENGULFING)
    h1.loc[len(h1) - 3, "low"] = 0.0436     # under 0.04365
    f = W.wave_facts(_frame("4h", ENGULFING), h1, CFG)
    assert f["checks"]["structure"] is False and W.wave_geometry(f, CFG, "x") is None


def _legs(second_close):
    """Low 10 -> high 20 -> low 16 -> top 20.5, whose best close is `second_close`; swings are +-3 bars."""
    l = np.array([14, 13, 12, 11, 12, 13, 10, 12, 14, 16, 17, 18, 17.5, 17, 16, 17, 18, 18.5, 19, 18, 17.5], float)
    h = l + 1.5
    h[3], h[11], h[18] = 16.0, 20.0, 20.5
    c = l + 0.75
    c[18] = second_close
    return h, l, c, np.ones(len(l))


def test_a_new_high_by_a_wick_only_is_a_range_not_a_new_leg():
    # STRK 7/9/2026: 0.03251 poked over 0.03214, no H4 close did; the leg still began at 0.02542, not at 0.02944.
    assert W.find_wave(*_legs(19.9), 0.7)["old_low"] == 6
    assert W.find_wave(*_legs(20.2), 0.7)["old_low"] == 14      # closed over it: a new leg from the higher low


def test_a_shallow_pullback_is_no_setup():
    f = _facts(ENGULFING, cfg=_with(min_depth=0.86))            # it was 0.849
    assert f["checks"]["depth"] is False and W.wave_geometry(f, CFG, "x") is None
    snap = {"wave_pullback": f, "geometry": None}
    assert first_failure(snap, STRATEGY)[1].value == "shallow_pullback"


def test_the_stop_is_under_the_reaction_not_the_whole_pullback():
    h1 = _frame("1h", ENGULFING)
    h1.loc[len(h1) - 8, "low"] = 0.0440                         # an older low of the same pullback
    f = W.wave_facts(_frame("4h", ENGULFING), h1, CFG, lambda since: _frame("15m", ENGULFING))
    assert (f["pullback_low"], f["reaction_low"]) == (0.0440, 0.04556)
    g = W.wave_geometry(f, CFG, "x")
    assert g["stop_loss"] == pytest.approx(0.04556 - 0.5 * f["atr_h1"], abs=1e-6)


def test_the_two_emas_must_be_apart():
    f = _facts(ENGULFING, cfg=_with(min_ema_gap_atr=1.1))   # it was 1.02
    assert f["checks"]["ema_gap"] is False and f["zone"] is None


def test_price_now_decides_the_fast_ema_check():
    f = _facts(ENGULFING, price=0.0468)     # the EMA34 of H4 was 0.04689
    assert f["checks"]["fast_ema"] is False and W.wave_geometry(f, CFG, "orderbook_mid")["entry_reference"] == 0.0468


def test_the_wave_starts_again_after_giving_most_of_it_back():
    l = np.array([10, 11, 12, 11.0, 13, 14.0])
    h = l + 1
    assert W.wave_start(h, l, np.full(6, 0.5), 5, 0.7) == 0
    l[3], h[3] = 10.5, 11.5                 # gave back 2.5 of 3
    assert W.wave_start(h, l, np.full(6, 0.5), 5, 0.7) == 3


def _h1(*last):
    """Quiet candles (ATR ~1 is passed by hand), then the ones given as (open, high, low, close, volume)."""
    rows = [(100, 100.6, 99.4, 100.0, 10)] * 60 + list(last)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.date_range("2026-01-01", periods=len(df), freq="1h", tz="UTC")
    return df


RED = (100, 100.1, 98.9, 99.0, 10)
CASES = {
    # two red candles and a small green one, all swallowed (the STRK 21h shape)
    "engulfing": [RED, (99, 99.1, 98.5, 98.6, 10), (98.6, 98.95, 98.5, 98.9, 10), (98.9, 100.4, 98.8, 100.3, 20)],
    "hammer": [RED, (99, 99.35, 97.5, 99.3, 20)],
    "dragonfly_doji": [RED, (99, 99.05, 97.5, 99.02, 20)],
    "piercing": [(100, 100.1, 98.4, 98.5, 10), (98.5, 99.7, 98.4, 99.6, 20)],
}
MIRROR = {"engulfing": "engulfing", "hammer": "shooting_star", "dragonfly_doji": "gravestone_doji", "piercing": "dark_cloud"}


@pytest.mark.parametrize("name", CASES)
def test_reaction_patterns(name):
    df = _h1(*CASES[name])
    up = W.reaction_candle(df, "LONG", 1.0, CFG)
    assert (up["pattern"], up["volume_ok"], up["volume_ratio"]) == (name, True, 2.0)
    flipped = df.copy()
    flipped[["open", "high", "low", "close"]] = 200 - df[["open", "low", "high", "close"]].to_numpy()
    assert W.reaction_candle(flipped, "SHORT", 1.0, CFG)["pattern"] == MIRROR[name]
    assert W.reaction_candle(df, "SHORT", 1.0, CFG)["pattern"] is None


def test_an_engulfing_candle_must_close_over_every_body():
    short = CASES["engulfing"][:-1] + [(98.9, 99.95, 98.8, 99.9, 20)]   # one body reaches 100
    assert W.reaction_candle(_h1(*short), "LONG", 1.0, CFG)["pattern"] != "engulfing"


def test_zone_points():
    def of(**kinds):
        z = W.zone_strength(kinds, CFG)
        return z["score"], z["grade"], z["enough"]

    weak, best = {"gap_atr": 0.2, "fresh": False}, {"gap_atr": 0.8, "fresh": True}
    assert of(poc={}) == (2.0, "weak", True) and of(old_low={}) == (1.0, "weak", True)
    assert of(order_block=best) == (4.0, "normal", True)
    assert of(order_block=weak, poc={}) == (4.0, "normal", True)
    assert of(order_block=best, poc={}) == (6.0, "strong", True)
    assert of(order_block=best, breaker={}, poc={}) == (8.0, "very_strong", True)
    assert of(order_block=best, breaker={}, poc={}, fib_high={})[0] == 10.0


class _Exchange:
    def __init__(self, now, price):
        self.now, self.price = now, price

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        ms = int(self.now.timestamp() * 1000)
        rows = [r for r in RAW[timeframe] if r[0] < ms and (since is None or r[0] >= since)]
        return rows[:limit] if since is not None else rows[-limit:]

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[self.price - 0.00001, 1]], "asks": [[self.price + 0.00001, 1]]}


def test_snapshot_contract_and_labels():
    now = ENGULFING + timedelta(minutes=9)
    snap = W.build_snapshot(_Exchange(now, 0.0477), SYMBOL, CFG, METHOD, now=now)
    json.dumps(snap)
    assert snap["context"] is None      # nothing of a past moment is made up
    assert snap["labels"] == {"zone_type": "order_block+breaker+poc", "setup_score": 8.0, "pattern": "engulfing"}
    assert first_failure(snap, STRATEGY) is None and code_decision(snap, STRATEGY, CFG)["decision"] == "SEND"
    text = snap["watch_note"]
    assert text.startswith("✅ Vùng RẤT MẠNH · 8/10 · 3 vùng trùng nhau\n• OB H4 0.04463–0.04599, FVG 1.3 ATR")
    assert "✅ Nến nhấn chìm, volume 1.6×" in text and len(text) < 800


def test_live_snapshot_enters_at_the_price_now(monkeypatch):
    now = ENGULFING + timedelta(minutes=9)
    monkeypatch.setattr("toolkit.binance_client.datetime", type("D", (datetime,), {"now": classmethod(lambda cls, tz=None: now)}))
    snap = W.build_snapshot(_Exchange(now, 0.0477), SYMBOL, CFG, METHOD)
    assert snap["geometry"]["entry_reference"] == 0.0477 and snap["geometry"]["entry_source"] == "orderbook_mid"
    # the exchange above answers for little of the context: those parts are missing, the setup is still there
    assert snap["context"]["d1"] is None and snap["context"]["funding"] is None and "\n\nBối cảnh\n➖ Volume 24h: không có dữ liệu\n➖ D1: không đủ dữ liệu" in snap["watch_note"]


def test_screener_keeps_the_low_volume_setup_and_skips_a_broken_coin(monkeypatch):
    class Ex(_Exchange):
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if symbol == "BAD":
                raise ConnectionError("x")
            return super().fetch_ohlcv(symbol, timeframe, since, limit)

    now = STAR + timedelta(minutes=9)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: Ex(now, 0.0463))
    monkeypatch.setattr("toolkit.binance_client.fetch_top_symbols", lambda ex, u: ["BAD", SYMBOL])
    assert [(c.symbol, c.pattern, c.zone_score) for c in W.run_screener(CFG, METHOD, now=now)] == [(SYMBOL, "morning_star", 8.0)]
    monkeypatch.setattr("toolkit.binance_client.fetch_top_symbols", lambda ex, u: ["BAD"])
    with pytest.raises(ConnectionError):
        W.run_screener(CFG, METHOD, now=now)


def test_the_screener_puts_full_setups_before_stronger_notes(monkeypatch):
    found = {"NOTE": (8.0, False), "WEAK": (2.0, True), "GOOD": (6.0, True)}

    def read(exchange, symbol, *_):
        score, full = found[symbol]
        checks = dict.fromkeys(("structure", "ema_gap", "depth", "pattern", "zone", "fast_ema"), True) | {"volume": full}
        return {"direction": "LONG", "reaction": {"pattern": "hammer"}, "zone": {"score": score}, "checks": checks}, None

    monkeypatch.setattr(W, "_read", read)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: None)
    monkeypatch.setattr("toolkit.binance_client.fetch_top_symbols", lambda ex, u: list(found))
    assert [c.symbol for c in W.run_screener(CFG, METHOD)] == ["GOOD", "WEAK", "NOTE"]


def test_one_weak_zone_is_sent_and_says_so():
    f = _facts(ENGULFING, cfg=_with(min_block_gap_atr=2.0))
    assert set(f["zones"]) == {"poc"} and all(f["checks"].values())
    assert scorecard.wave_pullback(f, 1.4).startswith("⚠️ Vùng YẾU · 2/10 · 1 vùng\n• PoC")


def test_a_stop_out_of_range_sends_no_note():
    f = _facts(STAR)
    snap = _snapshot(f)
    snap["geometry"]["sl_in_range"] = False
    assert shadow_payload(snap, STRATEGY, CFG, METHOD, *first_failure(snap, STRATEGY))["watch_note"] is None


def test_config_needs_points_for_every_zone():
    from shared.config import WaveConfig

    with pytest.raises(ValueError, match="zone_points"):
        WaveConfig(zone_points={"poc": 2})
    assert (METHOD.mode, METHOD.shadow_watch, METHOD.expire_after_bars) == ("live", True, 240)


def test_the_picture_points_at_the_zones_touched():
    from toolkit import chart

    snap = _snapshot(_facts(ENGULFING))
    notes = STRATEGY.chart_notes(snap)
    assert [(z["text"], z["low"], z["high"]) for z in notes["zones"]] == [("OB H4", 0.04463, 0.04599), ("BB H4", 0.04233, 0.04615)]
    assert [x["text"] for x in notes["levels"]] == ["Đáy cũ H4 0.04365", "PoC 0.0458739"]
    assert notes["marks"][0]["high"] is False
    assert chart.wave_notes({"wave_pullback": None}) is None
    json.dumps(notes)


def test_scanner_message_of_the_engulfing_candle():
    from service.telegram import format_signal_message
    from shared.schemas import SignalPayload

    f = _facts(ENGULFING)
    g = W.wave_geometry(f, CFG, "last_close")
    text = format_signal_message(SignalPayload(
        symbol=SYMBOL, direction="LONG", entry=g["entry_reference"], stop_loss=g["stop_loss"], take_profits=g["take_profits"],
        rr=g["rr"], confidence=0.5, reasons=["x"], method=METHOD.name, htf="4h", ltf="1h", candle_ts=g["candle_ts"],
        scorecard=scorecard.wave_pullback(f, 1.4)), CFG.risk.risk_per_trade_usd, signal_id=1)
    assert "SCANNER" in text and "STRK LONG" in text and "0.04766" in text and "Vùng RẤT MẠNH · 8/10" in text
    assert "TP " in text and "SL " in text
