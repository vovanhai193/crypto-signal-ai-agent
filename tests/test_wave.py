"""wave-pullback on the trade it was written from (STRK, 2026-12-22, real
candles): 20h VN a morning star on low volume, 21h an engulfing candle bought at
58% on volume; then the same upside down, and each rule on its own. Its D1 ADX
was 35: under the rule of 2026-12-31 it is no signal, so CFG here allows 40."""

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
LIVE = CFG.model_copy(deep=True)
CFG.wave.max_d1_adx = 40
METHOD = CFG.resolve_method("wave-pullback")
STRATEGY = get_strategy("wave-pullback")
RAW = json.loads((Path(__file__).parent / "fixtures" / "strk_wave_2026_12_22.json").read_text())
SPAN = {"4h": timedelta(hours=4), "1h": timedelta(hours=1), "15m": timedelta(minutes=15), "1d": timedelta(days=1)}
STAR, ENGULFING = datetime(2026, 12, 22, 14, tzinfo=timezone.utc), datetime(2026, 12, 22, 15, tzinfo=timezone.utc)  # closes
SYMBOL = "STRK/USDT:USDT"


def _frame(timeframe, now, flip=False):
    df = pd.DataFrame(RAW[timeframe], columns=["timestamp", "open", "high", "low", "close", "volume", "taker_buy"][:len(RAW[timeframe][0])])
    if flip:   # the same market upside down
        if "taker_buy" in df:
            df["taker_buy"] = df["volume"] - df["taker_buy"]
        df[["open", "high", "low", "close"]] = 0.1 - df[["open", "low", "high", "close"]].to_numpy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df[df["timestamp"] + SPAN[timeframe] <= now].reset_index(drop=True)


def _facts(now, flip=False, cfg=CFG, **kw):
    kw.setdefault("load_m15", lambda since: _frame("15m", now, flip))
    kw.setdefault("load_d1", lambda: _frame("1d", now, flip))
    return W.wave_facts(_frame("4h", now, flip), _frame("1h", now, flip), cfg, **kw)


def test_the_engulfing_candle_of_strk_is_a_setup():
    f = _facts(ENGULFING)
    assert f["direction"] == "LONG" and all(f["checks"].values())
    assert list(f["checks"]) == ["structure", "ema_gap", "depth", "delta", "zone", "volume", "fast_ema", "d1_adx"]
    assert (f["wave"]["top"], f["wave"]["old_low"]) == (0.05634, 0.04365)
    assert f["wave"]["depth"] == pytest.approx(0.849, abs=0.001) and f["pullback_low"] == 0.04556
    assert set(f["zones"]) == {"order_block", "breaker"} and f["zone"] == {"count": 2, "enough": True}
    assert (f["zones"]["order_block"]["low"], f["zones"]["order_block"]["high"]) == (0.04463, 0.04599)
    assert f["reaction"]["pattern"] == "engulfing" and f["reaction"]["volume_ratio"] == pytest.approx(1.59, abs=0.01)
    assert f["reaction"]["delta"] == 0.58 and f["d1_adx"] == 35.2 and W.is_star(f)
    g = W.wave_geometry(f, CFG, "last_close")
    assert g["entry_reference"] == 0.04766 and g["stop_loss"] == pytest.approx(0.04766 - 3 * f["atr_h1"], abs=1e-7) and g["sl_atr"] == 3.0
    assert g["rr"] == 3.0 and g["candle_ts"] == int(ENGULFING.timestamp()) - 3600


def test_the_live_rule_keeps_it_out_for_its_d1_adx():
    f = _facts(ENGULFING, cfg=LIVE)
    assert [k for k, ok in f["checks"].items() if not ok] == ["d1_adx"] and not W.is_star(f)
    now = ENGULFING + timedelta(minutes=9)
    snap = W.build_snapshot(_Exchange(now, 0.0477), SYMBOL, LIVE, METHOD, now=now)
    failure = first_failure(snap, STRATEGY)
    assert failure[1].value == "d1_adx_high" and snap["labels"]["quality_tier"] == "standard"
    payload = shadow_payload(snap, STRATEGY, LIVE, METHOD, *failure)
    assert payload["skip_reason"] == "d1_adx_high" and "⚠️ ADX D1 35.2, quá 30" in payload["watch_note"]
    assert "Hỏng nếu giá phá đáy phản ứng 0.04556" in payload["watch_note"]


def test_a_strong_d1_and_another_miss_stay_silent():
    cfg = LIVE.model_copy(deep=True)
    cfg.wave.min_volume = 1.6      # the candle has 1.59x
    now = ENGULFING + timedelta(minutes=9)
    snap = W.build_snapshot(_Exchange(now, 0.0477), SYMBOL, cfg, METHOD, now=now)
    failure = first_failure(snap, STRATEGY)
    assert failure[1].value == "low_volume" and shadow_payload(snap, STRATEGY, cfg, METHOD, *failure)["watch_note"] is None


@pytest.mark.parametrize("limit, passes", [(35.25, True), (35.24, False)])
def test_the_adx_limit(limit, passes):      # 35.2426...
    assert _facts(ENGULFING, cfg=_with(max_d1_adx=limit))["checks"]["d1_adx"] is passes


def test_no_d1_adx_is_never_a_pass():
    for load in (None, lambda: None, lambda: _frame("1d", ENGULFING).iloc[:0], lambda: _frame("1d", ENGULFING).tail(20)):
        with pytest.raises(ValueError, match="ADX D1"):
            _facts(ENGULFING, load_d1=load)
    assert "d1_adx" not in _facts(ENGULFING, cfg=_with(max_d1_adx=None), load_d1=None)["checks"]


def test_d1_is_only_asked_for_a_setup():
    def never():
        raise AssertionError("asked")

    assert _facts(ENGULFING, cfg=_with(min_delta=0.59), load_d1=never)["checks"]["delta"] is False


def test_the_delta_must_reach_its_share():
    h1 = _frame("1h", ENGULFING)
    last = len(h1) - 1
    for share, passes in ((0.55, True), (0.549, False)):
        h1.loc[last, "taker_buy"] = share * h1.loc[last, "volume"]
        f = W.wave_facts(_frame("4h", ENGULFING), h1, CFG, load_d1=lambda: _frame("1d", ENGULFING))
        assert f["checks"]["delta"] is passes and (W.wave_geometry(f, CFG, "x") is not None) is passes
    assert first_failure({"wave_pullback": f}, STRATEGY)[1].value == "no_confirmation"


def test_a_pattern_is_not_needed_and_makes_the_star():
    h1 = _frame("1h", ENGULFING)
    h1.loc[len(h1) - 1, "open"] = h1["close"].iloc[-1] - 0.0001       # a tiny body: no pattern left
    h1.loc[len(h1) - 1, "high"] = h1["close"].iloc[-1] + 0.001
    f = W.wave_facts(_frame("4h", ENGULFING), h1, CFG, load_d1=lambda: _frame("1d", ENGULFING))
    assert f["reaction"]["pattern"] is None and all(f["checks"].values()) and not W.is_star(f)
    assert W.wave_geometry(f, CFG, "x") and scorecard.wave_pullback(f, CFG.wave).endswith("➖ Chưa đạt ⭐: không có nến đảo chiều")


def test_the_morning_star_before_it_is_only_a_note_to_watch():
    f = _facts(STAR, cfg=_with(min_delta=0.53))      # bought at 53%
    assert f["reaction"]["pattern"] == "morning_star"
    assert {k for k, ok in f["checks"].items() if not ok} == {"volume", "fast_ema"}
    snap = _snapshot(f)
    assert first_failure(snap, STRATEGY)[1].value == "low_volume"
    payload = shadow_payload(snap, STRATEGY, CFG, METHOD, *first_failure(snap, STRATEGY))
    note = ShadowSetupPayload(**payload).watch_note
    assert "Mua chủ động 53%, nhưng volume 0.9× còn thấp (cần 1.4×)" in note and "Giá chưa về trên EMA34 H4" in note
    assert "Chạm 2 vùng trùng nhau" in note and "Hỏng nếu giá phá đáy phản ứng 0.04556" in note
    assert _facts(STAR)["checks"]["delta"] is False


def test_the_mirror_image_is_the_same_short():
    long, short = _facts(ENGULFING), _facts(ENGULFING, flip=True)
    assert short["direction"] == "SHORT" and short["checks"] == long["checks"]
    assert set(short["zones"]) == set(long["zones"]) and short["zone"] == long["zone"]
    assert short["pullback_low"] == pytest.approx(0.1 - 0.04556)
    g = W.wave_geometry(short, CFG, "last_close")
    assert g["stop_loss"] > g["entry_reference"] > g["take_profits"][0] and g["sl_atr"] == 3.0
    assert _facts(STAR, flip=True)["reaction"]["pattern"] == "evening_star"
    assert short["reaction"]["delta"] == 0.58 and "Bán chủ động 58%" in scorecard.wave_pullback(short, CFG.wave)
    assert "đáy cũ" not in scorecard.wave_pullback(short, CFG.wave).split("Hồi")[1]


def _snapshot(f):
    return {"symbol": SYMBOL, "wave_pullback": f, "geometry": W.wave_geometry(f, CFG, "last_close"),
            "watch_note": scorecard.wave_watch(f, CFG.wave)}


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
    assert f["zones"]["fib_high"] == {"level": 0.04643, "fib": 0.781}
    assert "• Đỉnh cũ 0.04643 ở Fibo 0.78" in scorecard.wave_pullback(f, CFG.wave)
    assert "fib_high" not in _facts(ENGULFING, cfg=_with(fib_zone=(0.85, 0.95)))["zones"]   # the level, no old high at it


def test_close_to_the_old_low_is_a_zone():
    assert "old_low" not in _facts(ENGULFING)["zones"]
    f = _facts(ENGULFING, cfg=_with(old_low_tol_atr=2.0))
    assert f["zones"]["old_low"] == {"level": 0.04365}
    assert "• Sát đáy cũ 0.04365" in scorecard.wave_pullback(f, CFG.wave)


def test_a_block_or_breaker_without_a_gap_is_no_zone():
    f = _facts(ENGULFING, cfg=_with(min_block_gap_atr=2.0))
    assert f["zones"] == {} and f["checks"]["zone"] is False and W.wave_geometry(f, CFG, "x") is None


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
    assert "Không đo được PoC" in scorecard.wave_pullback(f, CFG.wave)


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
    return h, l, c


def test_a_new_high_by_a_wick_only_is_a_range_not_a_new_leg():
    # STRK 7/9/2026: 0.03251 poked over 0.03214, no H4 close did; the leg still began at 0.02542, not at 0.02944.
    assert W.find_wave(*_legs(19.9), 0.382)["old_low"] == 6
    assert W.find_wave(*_legs(20.2), 0.382)["old_low"] == 14      # closed over it: a new leg from the higher low
    assert W.find_wave(*_legs(20.2), 0.45)["old_low"] == 6         # but that pullback gave back only 4 of the 10


def _btc(until, side="SHORT"):
    """The wave of real BTC H4 candles closed by `until`: (old low, top) as the prices they are."""
    raw = json.loads((Path(__file__).parent / "fixtures" / "btc_4h_2026_10_28.json").read_text())
    df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df[df["timestamp"] + SPAN["4h"] <= until].tail(400).reset_index(drop=True)
    _, h, l, c = W.long_space(df, side)
    wave, sign = W.find_wave(h, l, c, CFG.wave.leg_depth), 1 if side == "LONG" else -1
    return sign * l[wave["old_low"]], sign * h[wave["top"]]


def test_the_wave_the_trader_drew_on_btc():
    # 25/10/2026 13h VN: it falls from 84,875 of 21/10, not from the bounce at 82,035.
    assert _btc(datetime(2026, 10, 25, 6, tzinfo=timezone.utc)) == (84875.2, 79178.6)
    assert _btc(datetime(2026, 10, 28, 13, tzinfo=timezone.utc)) == (84875.2, 79178.6)
    assert _btc(datetime(2026, 10, 2, 4, tzinfo=timezone.utc), "LONG") == (75975.0, 87247.3)


def test_a_swing_low_is_not_known_before_three_more_candles_closed():
    h, l, c = _legs(20.2)
    assert 14 in W._swings(l[:18], high=False) and 14 not in W._swings(l[:17], high=False)


def test_a_shallow_pullback_is_no_setup():
    f = _facts(ENGULFING, cfg=_with(min_depth=0.86))            # it was 0.849
    assert f["checks"]["depth"] is False and W.wave_geometry(f, CFG, "x") is None
    snap = {"wave_pullback": f, "geometry": None}
    assert first_failure(snap, STRATEGY)[1].value == "shallow_pullback"


def test_the_stop_is_three_atr_away_whatever_the_low_of_the_pullback():
    h1 = _frame("1h", ENGULFING)
    h1.loc[len(h1) - 8, "low"] = 0.0440                         # an older low of the same pullback
    f = W.wave_facts(_frame("4h", ENGULFING), h1, CFG, load_d1=lambda: _frame("1d", ENGULFING))
    assert (f["pullback_low"], f["reaction_low"]) == (0.0440, 0.04556)
    g = W.wave_geometry(f, CFG, "x")
    assert g["stop_loss"] == pytest.approx(g["entry_reference"] - 3 * f["atr_h1"], abs=1e-6)


def test_the_two_emas_must_be_apart():
    f = _facts(ENGULFING, cfg=_with(min_ema_gap_atr=1.1))   # it was 1.02
    assert f["checks"]["ema_gap"] is False and f["zone"] is None


def test_price_now_decides_the_fast_ema_check():
    f = _facts(ENGULFING, price=0.0468)     # the EMA34 of H4 was 0.04689
    assert f["checks"]["fast_ema"] is False and W.wave_geometry(f, CFG, "orderbook_mid")["entry_reference"] == 0.0468


def _h1(*last):
    """Quiet candles (ATR ~1 is passed by hand), then the ones given as (open, high, low, close, volume)."""
    rows = [(100, 100.6, 99.4, 100.0, 10)] * 60 + list(last)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"])
    df["taker_buy"] = df["volume"] * 0.6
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
    short = W.reaction_candle(flipped, "SHORT", 1.0, CFG)
    assert short["pattern"] == MIRROR[name] and (short["delta"], short["delta_ok"]) == (0.4, False) and up["delta"] == 0.6
    assert W.reaction_candle(df, "SHORT", 1.0, CFG)["pattern"] is None


def test_an_engulfing_candle_must_close_over_every_body():
    short = CASES["engulfing"][:-1] + [(98.9, 99.95, 98.8, 99.9, 20)]   # one body reaches 100
    assert W.reaction_candle(_h1(*short), "LONG", 1.0, CFG)["pattern"] != "engulfing"


class _Exchange:
    def __init__(self, now, price):
        self.now, self.price = now, price

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        ms = int(self.now.timestamp() * 1000)
        rows = [r for r in RAW[timeframe] if r[0] < ms and (since is None or r[0] >= since)]
        return rows[:limit] if since is not None else rows[-limit:]

    def market(self, symbol):
        return {"id": symbol}

    def fapiPublicGetKlines(self, params):
        """As Binance answers: strings, the close time at 6, the taker-buy volume at 9, the running candle last."""
        rows = [[r[0], *map(str, r[1:6]), 0, "0", 0, str(r[6]), "0", "0"]
                for r in self.fetch_ohlcv(params["symbol"], params["interval"], limit=params["limit"])]
        return rows

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[self.price - 0.00001, 1]], "asks": [[self.price + 0.00001, 1]]}


def test_snapshot_contract_and_labels():
    now = ENGULFING + timedelta(minutes=9)
    snap = W.build_snapshot(_Exchange(now, 0.0477), SYMBOL, CFG, METHOD, now=now)
    json.dumps(snap)
    assert snap["context"] is None      # nothing of a past moment is made up
    assert snap["labels"] == {"zone_type": "order_block+breaker", "pattern": "engulfing", "quality_tier": "high_q"}
    assert first_failure(snap, STRATEGY) is None and code_decision(snap, STRATEGY, CFG)["decision"] == "SEND"
    text = snap["watch_note"]
    assert text.startswith("✅ Chạm 2 vùng trùng nhau\n• OB H4 0.04463–0.04599, FVG 1.3 ATR")
    assert "✅ Mua chủ động 58%, volume 1.6×\n✅ Nến nhấn chìm\n✅ ADX D1 35, xu hướng ngày chưa quá mạnh" in text and len(text) < 800
    assert "/10" not in text and "⭐" not in text


def test_live_snapshot_enters_at_the_price_now(monkeypatch):
    now = ENGULFING + timedelta(minutes=9)
    monkeypatch.setattr("toolkit.binance_client.datetime", type("D", (datetime,), {"now": classmethod(lambda cls, tz=None: now)}))
    snap = W.build_snapshot(_Exchange(now, 0.0477), SYMBOL, CFG, METHOD)
    assert snap["geometry"]["entry_reference"] == 0.0477 and snap["geometry"]["entry_source"] == "orderbook_mid"
    # the exchange above answers for little of the context: those parts are missing, the setup is still there
    assert snap["context"]["d1"] and snap["context"]["funding"] is None and "\n\nBối cảnh\n" in snap["watch_note"]


def test_screener_keeps_the_low_volume_setup_and_skips_a_broken_coin(monkeypatch):
    class Ex(_Exchange):
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            if symbol == "BAD":
                raise ConnectionError("x")
            return super().fetch_ohlcv(symbol, timeframe, since, limit)

    now = STAR + timedelta(minutes=9)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: Ex(now, 0.0463))
    found = W.run_screener(_with(min_delta=0.53, symbols=["BAD", SYMBOL]), METHOD, now=now)
    assert [(c.symbol, c.pattern, c.delta, c.full) for c in found] == [(SYMBOL, "morning_star", 0.534, False)]
    with pytest.raises(ConnectionError):
        W.run_screener(_with(symbols=["BAD"]), METHOD, now=now)


def test_the_screener_puts_full_setups_then_stars_then_delta_first(monkeypatch):
    found = {"NOTE": (0.8, False, "hammer"), "PLAIN": (0.7, True, None), "STAR": (0.56, True, "hammer"), "LOW": (0.6, True, None)}

    def read(exchange, symbol, *_):
        delta, full, pattern = found[symbol]
        checks = dict.fromkeys(("structure", "ema_gap", "depth", "delta", "zone", "fast_ema", "d1_adx"), True) | {"volume": full}
        return {"direction": "LONG", "reaction": {"pattern": pattern, "delta": delta}, "checks": checks}, None

    monkeypatch.setattr(W, "_read", read)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: None)
    assert [c.symbol for c in W.run_screener(_with(symbols=list(found)), METHOD)] == ["STAR", "PLAIN", "LOW", "NOTE"]


def test_the_thirty_coins_the_trader_chose():
    coins = [s.split("/")[0] for s in LIVE.wave.symbols]
    assert coins == ("BTC ETH BNB SOL HYPE ADA LINK LTC AVAX DOGE PUMP STRK NEAR SUI TAO ZEC JUP VVV LIT ENA "
                     "1000PEPE WLD XRP UNI ONDO ARB BCH PENGU XMR XAU").split()
    assert all(s.endswith("/USDT:USDT") for s in LIVE.wave.symbols)


def test_taker_candles_leave_out_the_running_one():
    from toolkit.binance_client import fetch_ohlcv_taker

    now = ENGULFING - timedelta(minutes=1)
    df = fetch_ohlcv_taker(_Exchange(now, 1.0), SYMBOL, "1h", 50, now=now)
    assert df["timestamp"].iloc[-1] == pd.Timestamp(ENGULFING - timedelta(hours=2))
    assert df["taker_buy"].iloc[-1] / df["volume"].iloc[-1] == pytest.approx(0.534, abs=0.001)


def test_the_plan_of_a_live_signal():
    """The real config: no target, +1.5R locks +0.5R, from +3.5R the stop stays 3R behind closed H1 candles."""
    from service.management import distance_levels, resolve, status_of, to_r, walk_r

    m = LIVE.resolve_method("wave-pullback")
    assert (m.mode, m.shadow_watch, m.expire_after_bars, m.repeat_by) == ("live", True, 240, "never")

    def walk(*best_and_worst, side="LONG"):
        entry, stop, tp = (100.0, 98.0, 106.0) if side == "LONG" else (100.0, 102.0, 94.0)
        plan = resolve(side, entry, stop, [tp], m.management)
        assert plan.no_target and plan.lock_label == "1.5R"
        fav, adv = ([x[i] for x in best_and_worst for _ in range(4)] for i in (0, 1))      # one H1 candle = 4 of M15
        ends = [900_000 * (i + 1) for i in range(len(fav))]
        in_r = to_r(plan, side, entry, stop)
        return walk_r(in_r, fav, adv, [(a + b) / 2 for a, b in zip(fav, adv)], trail=distance_levels(fav, ends, 3_600_000, in_r.trail_width))

    for side in ("LONG", "SHORT"):
        assert walk((1.4, -0.2), (0.3, -1.1), side=side).r == -1
        back = walk((1.5, 1.0), (1.4, 0.4), side=side)
        assert back.r == pytest.approx(0.5) and status_of(back.r, LIVE.signals.min_win_r) == "CLOSED_BE"
        assert walk((3.4, 1.0), (3.0, 0.45), side=side).r == pytest.approx(0.5)
        assert walk((4.0, 1.2), (3.0, 0.9), side=side).r == pytest.approx(1.0)
        assert walk((3.2, 1.5), (10.0, 8.0), (9.0, 6.5), side=side).r == pytest.approx(7.0)    # 3R is not a target


def test_the_picture_points_at_the_zones_touched():
    from toolkit import chart

    snap = _snapshot(_facts(ENGULFING))
    notes = STRATEGY.chart_notes(snap)
    assert [(z["text"], z["low"], z["high"]) for z in notes["zones"]] == [("OB H4", 0.04463, 0.04599), ("BB H4", 0.04233, 0.04615)]
    assert [x["text"] for x in notes["levels"]] == ["Đáy cũ H4 0.04365"]
    assert notes["marks"][0]["high"] is False
    assert chart.wave_notes({"wave_pullback": None}) is None
    json.dumps(notes)


def test_scanner_message_of_the_engulfing_candle():
    from service.management import resolve
    from service.format import price_text
    from service.telegram import format_signal_message
    from shared.schemas import SignalPayload

    f = _facts(ENGULFING)
    g = W.wave_geometry(f, CFG, "last_close")
    text = format_signal_message(SignalPayload(
        symbol=SYMBOL, direction="LONG", entry=g["entry_reference"], stop_loss=g["stop_loss"], take_profits=g["take_profits"],
        rr=g["rr"], confidence=0.5, reasons=["x"], method=METHOD.name, htf="4h", ltf="1h", candle_ts=g["candle_ts"],
        scorecard=scorecard.wave_pullback(f, CFG.wave)), CFG.risk.risk_per_trade_usd, signal_id=1,
        plan=resolve("LONG", g["entry_reference"], g["stop_loss"], g["take_profits"], METHOD.management))
    assert "SCANNER" in text and "STRK LONG" in text and "0.04766" in text and "Chạm 2 vùng" in text
    risk, entry = g["entry_reference"] - g["stop_loss"], g["entry_reference"]
    assert "TP: không đặt, SL dời theo giá" in text and "Mốc" not in text
    assert (f"• Giá chạm {price_text(entry + 1.5 * risk)} (+1.5R) → SL về {price_text(entry + 0.5 * risk)} (+0.5R)\n"
            f"• Giá qua {price_text(entry + 3.5 * risk)} (+3.5R) → SL bám sau giá cao nhất 3R ({price_text(3 * risk)})\n") in text
