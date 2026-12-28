"""breakout-volume: facts on known candles, geometry, screener, snapshot
contract, and the invariants that keep the three methods from blocking
each other."""

import dataclasses
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from service.store import OpenSignalInfo
from service.validate import validate_signal
from shared.config import load_config
from shared.schemas import Direction, SignalPayload
from toolkit import breakout as B
from toolkit.strategies import get_strategy

CFG = load_config()
H1 = 3_600_000
T0 = 1_780_000_000_000


def _frame(n=120, base=100.0, last=None, last_volume=1000.0):
    """n flat-ish H1 bars around `base` (high base+1, low base-1, volume 1000),
    then one more bar `last` = (open, high, low, close)."""
    rows = []
    for i in range(n):
        c = base + (0.3 if i % 2 else -0.3)
        rows.append((T0 + i * H1, base, base + 1.0, base - 1.0, c, 1000.0))
    if last is not None:
        rows.append((T0 + n * H1, *last, last_volume))
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    return df.assign(timestamp=pd.to_datetime(df.ts, unit="ms", utc=True)).drop(columns="ts")


def test_long_breakout_facts():
    # range high 101, ATR ~2.x; close 106 = well beyond, volume 3x
    f = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG)
    assert f["direction"] == "LONG" and f["level"] == pytest.approx(101.0)
    assert f["rel_volume"] == pytest.approx(3.0)
    assert f["break_atr"] == pytest.approx((106.0 - 101.0) / f["atr"])
    assert f["checks"] == {"range_break": True, "volume": True, "candle": True, "volatility": True, "htf_trend": False}
    assert f["level_type"] == "sideway"
    assert f["bar_ts"] == T0 + 120 * H1


def test_short_breakout_is_mirrored():
    f = B.breakout_facts(_frame(last=(99.5, 100.0, 93.5, 94.0), last_volume=2500.0), CFG)
    assert f["direction"] == "SHORT" and f["level"] == pytest.approx(99.0)
    assert f["break_atr"] == pytest.approx((99.0 - 94.0) / f["atr"])
    assert [k for k, ok in f["checks"].items() if not ok] == ["htf_trend"]   # no H4 given


def test_close_inside_the_range_is_no_breakout():
    assert B.breakout_facts(_frame(last=(100.0, 103.0, 99.0, 100.8), last_volume=5000.0), CFG) is None


def test_small_break_and_low_volume_fail_their_checks():
    small = B.breakout_facts(_frame(last=(100.5, 101.6, 100.0, 101.4), last_volume=3000.0), CFG)
    assert small["direction"] == "LONG" and small["checks"]["range_break"] is False
    quiet = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=1500.0), CFG)
    assert quiet["checks"] == {"range_break": True, "volume": False, "candle": True, "volatility": True, "htf_trend": False}


def test_too_few_bars_gives_no_facts():
    assert B.breakout_facts(_frame(n=30, last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG) is None


def test_geometry_is_two_atr_stop_and_one_target_at_two_r():
    f = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG)
    g = B.breakout_geometry(f, 106.4, CFG, "orderbook_mid")
    assert g["stop_loss"] == pytest.approx(106.4 - 2 * f["atr"])
    assert g["take_profits"] == [pytest.approx(106.4 + 4 * f["atr"])] and g["rr"] == 2.0
    assert g["move_since_close_atr"] == pytest.approx(0.4 / f["atr"])
    assert g["back_inside_range"] is False
    assert g["candle_ts"] == f["bar_ts"] // 1000  # seconds, the breakout bar
    back = B.breakout_geometry(f, 100.9, CFG, "orderbook_mid")
    assert back["back_inside_range"] is True


def _trend(sign):
    """80 H4 bars trending up (1), down (-1), or up with a last close under both EMAs (0)."""
    c = 100.0 + (sign or 1) * np.arange(80) * 0.5
    if sign == 0:
        c[-1] = 100.0
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c})


def _no_h4():
    raise AssertionError("H4 must not be fetched for a coin whose H1 bar already fails")


@pytest.mark.parametrize("trend, passes", [(1, True), (0, False), (-1, False)])
def test_a_breakout_must_go_with_the_h4_trend(trend, passes):
    df = _frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0)
    assert B.breakout_facts(df, CFG, _trend(trend))["checks"]["htf_trend"] is passes
    assert (B.screen_symbol("X/USDT:USDT", df, CFG, lambda: _trend(trend)) is not None) is passes
    short = _frame(last=(99.5, 100.0, 93.5, 94.0), last_volume=2500.0)
    assert B.breakout_facts(short, CFG, _trend(trend))["checks"]["htf_trend"] is (trend == -1)


def test_the_breakout_candle_needs_a_big_body():
    ok = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG)
    assert ok["body_ratio"] == pytest.approx(5.5 / 6.5) and ok["body_atr"] == pytest.approx(5.5 / 2.0, rel=0.02)
    small = B.breakout_facts(_frame(last=(103.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG)   # body 2.5 = 1.25 ATR
    wicky = B.breakout_facts(_frame(last=(100.5, 114.0, 100.0, 106.0), last_volume=3000.0), CFG)   # body 39% of the bar
    assert small["checks"]["candle"] is False and wicky["checks"]["candle"] is False
    short = B.breakout_facts(_frame(last=(99.5, 100.0, 93.5, 94.0), last_volume=2500.0), CFG)
    assert short["checks"]["candle"] is True and short["close_position"] == pytest.approx(6.0 / 6.5)


def test_break_quality_counts_visits_and_contraction():
    n = 100
    high, low = np.full(n, 102.0), np.full(n, 98.0)
    high[-13:-1], low[-13:-1] = 100.5, 99.5              # the 12 bars before: range 1 instead of 4
    high[[-20, -19, -16]] = 103.0                         # two visits: bars 20+19 together, then 16
    o, c = np.full(n, 100.0), np.full(n, 100.0)
    high[-1], low[-1], c[-1] = 104.0, 100.0, 104.0
    q = B.break_quality(o, high, low, c, n - 1, 1.0, "LONG", 103.0, CFG.breakout)
    assert q["level_touches"] == 2 and q["squeeze_ratio"] == pytest.approx(0.25, rel=0.02)
    mirror = B.break_quality(200 - o, 200 - low, 200 - high, 200 - c, n - 1, 1.0, "SHORT", 97.0, CFG.breakout)
    assert mirror == pytest.approx(q)


def test_highs_far_above_the_level_are_not_touches():
    n = 100
    high, low, c = np.full(n, 97.0), np.full(n, 95.0), np.full(n, 96.0)
    high[-20], high[-10] = 106.0, 100.0              # the earlier, higher high and the level itself
    q = B.break_quality(c, high, low, c, n - 1, 1.0, "LONG", 100.0, CFG.breakout)
    assert q["level_touches"] == 1


def test_quality_facts_never_block():
    f = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG, _trend(1))
    assert f["squeezed"] is False and all(f["checks"].values())


def test_h4_filter_can_be_switched_off():
    off = CFG.model_copy(update={"breakout": CFG.breakout.model_copy(update={"require_htf_trend": False})})
    df = _frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0)
    assert B.breakout_facts(df, off, _trend(-1))["checks"]["htf_trend"] is True
    assert B.screen_symbol("X/USDT:USDT", df, off, _no_h4) is not None


def test_screener_keeps_only_full_breakouts():
    ok = B.screen_symbol("X/USDT:USDT", _frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG, lambda: _trend(1))
    assert ok is not None and ok.direction == "LONG"
    assert B.screen_symbol("X/USDT:USDT", _frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=1500.0), CFG, _no_h4) is None
    assert B.screen_symbol("X/USDT:USDT", _frame(), CFG, _no_h4) is None


class _Exchange:
    """ccxt stand-in: same bars for every timeframe, a book around 106.3."""

    def __init__(self, df):
        self.rows = [[int(t.timestamp() * 1000), o, h, lo, c, v] for t, o, h, lo, c, v in
                     df[["timestamp", "open", "high", "low", "close", "volume"]].itertuples(index=False)]

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        return self.rows[-limit:] if limit else self.rows

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[106.2, 1]], "asks": [[106.4, 1]]}

    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}


def test_snapshot_contract_is_plain_json():
    df = _frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0)
    after = df["timestamp"].iloc[-1].to_pydatetime() + timedelta(hours=1, minutes=4)
    method = CFG.resolve_method("breakout-volume")
    snap = get_strategy("breakout-volume").build_snapshot(_Exchange(df), "X/USDT:USDT", CFG, method)
    # live (now=None): bars after "now" are dropped by real wall time, so all count as closed
    assert snap["breakout"]["direction"] == "LONG"
    assert snap["geometry"]["entry_source"] == "orderbook_mid"
    assert snap["scorecard"].startswith("✅ Phá biên trên vùng đi ngang, vượt ") and "Volume " in snap["scorecard"]
    assert "watch_note" in snap
    assert snap["geometry"]["entry_reference"] == pytest.approx(106.3)
    assert snap["confidence"]["score"] == CFG.breakout.confidence
    text = json.dumps(snap)  # no numpy / datetime left
    assert '"range_break": true' in text
    past = get_strategy("breakout-volume").build_snapshot(_Exchange(df), "X/USDT:USDT", CFG, method, now=after)
    assert past["geometry"]["entry_source"] == "breakout_close"


def test_a_breakout_signal_passes_the_service_checks():
    f = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG)
    g = B.breakout_geometry(f, 106.3, CFG, "orderbook_mid")
    m = CFG.resolve_method("breakout-volume")
    p = SignalPayload(symbol="X/USDT:USDT", direction=g["direction"], entry=g["entry_reference"],
                      stop_loss=g["stop_loss"], take_profits=g["take_profits"], rr=g["rr"], confidence=0.6,
                      reasons=["t"], method=m.name, htf=m.preset.htf, ltf=m.preset.ltf, candle_ts=g["candle_ts"],
                      quality_tier="standard")
    r = validate_signal(p, CFG.risk, CFG.signals, live_price=106.3, open_signals=[], ltf_atr=f["atr"],
                        method_max_active=m.max_active, min_rr=m.min_rr, min_rr_tp2=m.min_rr_tp2)
    assert r.accepted, r.errors


# ---------------------------------------------------------------- methods side by side

def _live():
    return [m for m in CFG.resolved_methods() if m.mode == "live"]


def test_method_caps_fit_inside_the_shared_total():
    # Each method has its own cap and they add up to at most the shared total:
    # a method at its cap can never take another method's slots.
    caps = [m.max_active for m in _live()]
    assert all(c is not None for c in caps)
    assert sum(caps) <= CFG.signals.max_active_total


def test_every_method_can_hold_one_trade_per_coin():
    assert CFG.signals.max_active_per_symbol >= len(_live())


def test_each_method_has_its_own_cron_minute_and_log():
    methods = [m for m in CFG.resolved_methods() if m.cron]
    assert len({m.log_file for m in methods}) == len(methods)
    first_minutes = [m.cron.split()[0].split(",")[0] for m in methods]
    assert len(set(first_minutes)) == len(first_minutes)  # no two runs start on the same minute


def test_other_methods_at_their_caps_do_not_block_a_breakout():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    opened = []
    for m in _live():
        if m.name == "breakout-volume":
            continue
        opened += [OpenSignalInfo(symbol=f"{m.name}{i}/USDT:USDT", direction=Direction.LONG,
                                  opened_at=now - timedelta(hours=2), method=m.name) for i in range(m.max_active)]
    # ...and the same coin already held LONG by both other methods
    opened += [OpenSignalInfo(symbol="X/USDT:USDT", direction=Direction.LONG, opened_at=now - timedelta(hours=1),
                              method=name) for name in ("trend-pullback", "liquidity-sweep")]
    f = B.breakout_facts(_frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0), CFG)
    g = B.breakout_geometry(f, 106.3, CFG, "orderbook_mid")
    m = CFG.resolve_method("breakout-volume")
    p = SignalPayload(symbol="X/USDT:USDT", direction="LONG", entry=g["entry_reference"], stop_loss=g["stop_loss"],
                      take_profits=g["take_profits"], rr=g["rr"], confidence=0.6, reasons=["t"], method=m.name,
                      htf="4h", ltf="1h", candle_ts=g["candle_ts"])
    # the shared total counts the two same-coin trades too: keep them inside it
    signals = CFG.signals.model_copy(update={"max_active_total": len(opened) + m.max_active})
    r = validate_signal(p, CFG.risk, signals, live_price=106.3, open_signals=opened, ltf_atr=f["atr"], now=now,
                        method_max_active=m.max_active)
    assert r.accepted, r.errors


def _wave(swings, step=8, last=None, last_volume=3000.0):
    """H1 bars walking in straight lines through `swings`, then `last` = (open, high, low, close)."""
    closes = [100.0] * 60
    for a, b in zip([100.0] + swings, swings):
        closes += list(np.linspace(a, b, step + 1)[1:])
    rows = [(T0 + i * H1, c, c + 0.2, c - 0.2, c, 1000.0) for i, c in enumerate(closes)]
    if last is not None:
        rows.append((T0 + len(rows) * H1, *last, last_volume))
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    return df.assign(timestamp=pd.to_datetime(df.ts, unit="ms", utc=True)).drop(columns="ts")


FALLING = [110.0, 98.0, 104.0, 90.0, 96.0, 84.0, 86.0]   # highs 110 > 104 > 96, lows 98 > 90 > 84


def test_falling_wave_breaks_its_last_lower_high_not_the_55_bar_high():
    df = _wave(FALLING, last=(86.0, 98.4, 85.8, 98.2))
    f = B.breakout_facts(df, CFG)
    assert (f["direction"], f["level_type"]) == ("LONG", "wave")
    assert f["level"] == pytest.approx(96.2)
    assert f["break_atr"] == pytest.approx((98.2 - 96.2) / f["atr"])
    assert df["high"].iloc[-56:-1].max() > 98.2      # the old rule would have stayed silent


def test_rising_wave_short_is_mirrored():
    df = _wave([200.0 - x for x in FALLING], last=(114.0, 114.2, 101.6, 101.8))
    f = B.breakout_facts(df, CFG)
    assert (f["direction"], f["level_type"]) == ("SHORT", "wave") and f["level"] == pytest.approx(103.8)


def test_only_the_first_close_beyond_the_level_counts():
    df = _wave(FALLING, last=(86.0, 98.4, 85.8, 98.2))
    nxt = df.iloc[[-1]].assign(open=98.2, high=101.0, low=98.0, close=100.8,
                               timestamp=df["timestamp"].iloc[-1] + pd.Timedelta(hours=1))
    assert B.breakout_facts(pd.concat([df, nxt], ignore_index=True), CFG) is None


def test_a_swing_counts_only_once_its_right_side_closed():
    x = np.array([1, 2, 3, 4, 5, 9, 5, 4, 3, 2, 1, 1], float)
    assert B._last_two_pivots(x, 10, 5) == []     # bar 10 itself is the 5th on the right: not closed before it
    assert B._last_two_pivots(x, 11, 5) == [5]


def _after_wave(closes):
    """A falling wave (last lower high 96.2), then H1 bars at `closes`."""
    c = np.r_[_wave(FALLING)["close"].to_numpy(), closes]
    o = np.r_[c[0], c[:-1]]
    return np.maximum(o, c) + 0.2, np.minimum(o, c) - 0.2, c


def test_a_wave_level_that_already_broke_does_not_fire_again():
    h, l, c = _after_wave([98.0, 95.0, 98.5])      # broke 96.2, fell back, closes beyond it again
    p, t = CFG.breakout, len(c) - 1
    assert B.structure_break(h, l, c, t - 2, 2.0, p)["level_type"] == "wave"
    assert B.structure_break(h, l, c, t, 2.0, p) is None


def test_a_broken_wave_gives_way_to_the_sideways_range():
    drift = [90.0, 94.0, 96.5] + [98.0, 97.0] * 13   # drifts through 96.2, then goes flat for a day
    h, l, c = _after_wave(drift + [101.0])
    p = CFG.breakout.model_copy(update={"swing": 5})
    found = B.structure_break(h, l, c, len(c) - 1, 1.0, p)
    assert found["direction"] == "LONG" and found["level_type"] == "sideway"
    assert found["level"] == pytest.approx(98.2)


def test_a_second_strong_bar_out_of_a_plain_range_counts():
    df = _frame(last=(100.5, 103.2, 100.0, 103.0), last_volume=3000.0)
    h, l, c = (np.r_[df[k].to_numpy(), v] for k, v in (("high", 105.5), ("low", 102.8), ("close", 105.0)))
    p, t = CFG.breakout, len(c) - 1
    assert B.structure_break(h, l, c, t - 1, 2.0, p)["level_type"] == "sideway"
    again = B.structure_break(h, l, c, t, 2.0, p)
    assert again["level_type"] == "sideway" and again["level"] == pytest.approx(103.2)


def test_the_bar_after_a_wave_break_does_not_fire_as_a_range_break():
    h, l, c = _after_wave([98.0, 101.0])
    p, t = CFG.breakout.model_copy(update={"sideway_max_atr": 50.0}), len(c) - 1   # "flat" whatever the height
    assert B.structure_break(h, l, c, t - 1, 2.0, p)["level_type"] == "wave"
    assert c[t] > h[t - 24:t].max()                    # it does close beyond the last 24 bars
    assert B.structure_break(h, l, c, t, 2.0, p) is None


def test_tall_market_without_a_falling_wave_has_no_level():
    p = CFG.breakout
    up = np.linspace(100, 160, 80)
    assert B.structure_level(up + 0.2, up - 0.2, up, 79, 1.0, p) is None


def test_old_range_settings_are_rejected():
    from shared.config import BreakoutConfig
    with pytest.raises(ValueError):
        BreakoutConfig(range_bars=55)


def test_scorecards_are_plain_lines_per_method():
    from toolkit import scorecard
    trend = scorecard.trend_pullback({
        "trend_strength": {"htf_ema_gap_atr": 0.912}, "ob_score": {"score": 3.8},
        "confirmation": {"pattern": "engulfing", "volume_ratio": 1.83, "volume_ok": True,
                         "close_beyond_ema_slow": True, "ok": True},
        "filters": {"volatility": {"atr_pct_h1": 1.07},
                    "session": {"label": "prime", "prime_utc7": [14, 21], "thin_utc7": [0, 7]}},
        "high_q": {"confluence": True, "rr1": True, "volatility": True, "passed": False},
        "checks": {"trend_strength": False, "setup_zone": True, "pullback_depth": True, "confirmation": True,
                   "near_zone": True, "volatility": True},
    }, {"direction": "LONG", "params": {"min_pullback_fib": 0.382, "reaction_volume": 1.4},
        "setup_zone": {"zones": [{"type": "order_block", "timeframe": "1h", "kind": "order_block", "at_reaction": True},
                                 {"type": "ema50", "at_reaction": True}],
                       "fib_band": True, "entry_to_zone_atr": 0.4,
                       "pullback_fib": {"pullback_depth": 0.55}}})
    assert trend.splitlines() == [
        "⚠️ Xu hướng: H4 tăng yếu, không có dữ liệu D1",
        "✅ Vùng vào: OB H1 + EMA50 + Fibo 50–61.8%",
        "✅ Nhịp hồi: 55% sóng đẩy",
        "✅ Phản ứng: nến nhấn chìm, volume 1.8×, đóng trên EMA50",
        "Chưa đạt ⭐: xu hướng H4 yếu",
    ]
    sweep = scorecard.liquidity_sweep({
        "confidence": {"score": 0.62, "parts": {"displacement_fvg": 0.1}}, "pool_score": {"score": 2.5},
        "sweep_quality": {"rel_volume": 2.14, "wick_beyond_pool_atr": 0.41}, "choch_bars": 7,
        "direction": "LONG", "sweep": {"pool": 0.7191, "kind": "day", "number": 1, "extreme": 0.7156},
        "oi_change_after_sweep_pct": -1.23, "high_q": {"wick": True, "rr1": False, "passed": False},
        "checks": {"weekday": True},
    })
    assert sweep.splitlines() == [
        "✅ Cú quét: quét đáy ngày trước 0.7191, râu tới 0.7156, volume 2.1×",
        "✅ Đảo chiều: M15 đã đổi cấu trúc, nhịp bật mạnh",
        "Chưa đạt ⭐: TP đầu gần",
    ]
    brk = scorecard.breakout_volume({"direction": "LONG", "level_type": "wave", "break_atr": 1.32, "rel_volume": 2.4,
                                     "ema_fast_distance_atr": 3.06, "htf_trend": "with"})
    assert brk.splitlines() == ["✅ Phá đỉnh gần nhất của sóng giảm, vượt 1.3 ATR", "✅ Volume 2.4× trung bình",
                                "➖ Cách EMA20 3.1 ATR", "✅ H4 cùng chiều", "➖ Không đủ dữ liệu D1"]


def test_watch_note_names_the_level_and_what_ends_the_idea():
    from toolkit import scorecard

    facts = {"direction": "LONG", "level_type": "wave", "level": 0.002745, "break_atr": 0.6, "rel_volume": 3.1, "body_atr": 1.9,
             "htf_trend": "with", "ema_fast_distance_atr": 4.1, "checks": {"range_break": True, "volume": True}}
    assert scorecard.breakout_watch(facts).splitlines() == [
        "✅ Phá đỉnh sóng giảm 0.002745, vượt 0.6 ATR", "✅ Volume 3.1× trung bình", "✅ Nến phá mạnh, thân 1.9 ATR",
        "✅ H4 đang tăng", "➖ Đã cách EMA20 4.1 ATR", "⚠️ Cú phá hỏng nếu nến H1 đóng lại dưới 0.002745"]
    short = scorecard.breakout_watch({**facts, "direction": "SHORT", "level_type": "sideway", "level": 0.0000412}).splitlines()
    assert short[0].startswith("✅ Phá biên dưới vùng đi ngang 0.0000412,")
    assert short[3] == "✅ H4 đang giảm" and short[-1].endswith("đóng lại trên 0.0000412")
    assert scorecard.breakout_watch({**facts, "checks": {"range_break": True, "volume": False}}) is None
    assert scorecard.breakout_watch(None) is None


def test_breakout_scorecard_shows_the_quality_facts():
    from toolkit import scorecard
    facts = {"direction": "LONG", "level_type": "sideway", "break_atr": 0.8, "rel_volume": 2.4, "body_atr": 1.87,
             "decisive_close": True, "level_touches": 3, "clear_level": True, "squeezed": True}
    assert scorecard.breakout_volume(facts).splitlines()[2:6] == [
        "✅ Nến phá mạnh, thân 1.9 ATR", "✅ Đóng dứt khoát, gần đỉnh nến", "✅ Mốc đã được chạm 3 lần",
        "✅ Giá đã nén trước cú phá"]
    weak = {**facts, "direction": "SHORT", "decisive_close": False, "level_touches": 0, "clear_level": False,
            "squeezed": False}
    assert scorecard.breakout_volume(weak).splitlines()[3:6] == [
        "➖ Nến phá có râu ngược đáng kể", "➖ Mốc chưa được chạm lại trong 24 giờ", "➖ Chưa có nén giá trước cú phá"]


def test_what_kept_a_setup_from_the_star_is_named_once():
    from toolkit import scorecard
    # sweep: a mandatory confidence floor and a stricter ⭐ bar under one name
    review = {"checks": {"confidence": True, "weekday": True},
              "high_q": {"confidence": False, "wick": False, "passed": False}}
    assert scorecard._no_star(review, {"confidence": "độ tin cậy chưa đủ cao", "wick": "râu quét nông"}) == \
        ["Chưa đạt ⭐: độ tin cậy chưa đủ cao, râu quét nông"]
    assert scorecard._no_star({"checks": {"a": True}, "high_q": {"a": True, "b": True, "passed": True}}, {}) == []
    assert scorecard.trend_pullback(None) is None and scorecard.breakout_volume(None) is None


def test_every_star_condition_says_why_it_failed():
    from tests.test_watch import _cfg, _pump, _review
    from toolkit import scorecard
    assert set(scorecard._conditions(_review(*_pump(), _cfg())[1])) == set(scorecard._TREND_MISSES)


def test_a_bad_fact_is_never_left_out():
    from toolkit import scorecard
    review = {"filters": {"volatility": {"atr_pct_h1": 6.2}, "session": {"label": "thin", "thin_utc7": [0, 7]}},
              "checks": {"volatility": False, "not_crowded": False}, "high_q": {"funding_not_extreme": False, "poc": False}}
    lines = scorecard.trend_pullback(review, {"direction": "SHORT"}).splitlines()
    assert "⚠️ Biến động: bất thường (1 nến H1 ≈ 6.2% giá)" in lines and "⚠️ Thanh khoản: giờ vắng (0h–7h VN)" in lines
    assert lines[-1] == "Chưa đạt ⭐: biến động bất thường, quá đông một phía, funding quá lệch, không đo được PoC"


# --- D1 zone (2026-12-21) ----------------------------------------------------

class _D1Exchange(_Exchange):
    """H1 bars for every timeframe except "1d", which serves `d1` (or raises)."""

    def __init__(self, df, d1=None, boom=False):
        super().__init__(df)
        self.d1_rows = None if d1 is None else [
            [int(t.timestamp() * 1000), o, h, lo, c, v] for t, o, h, lo, c, v in
            d1[["timestamp", "open", "high", "low", "close", "volume"]].itertuples(index=False)]
        self.boom = boom
        self.timeframes = []

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        self.timeframes.append(timeframe)
        if timeframe == "1d":
            if self.boom:
                raise RuntimeError("binance 1d down")
            return self.d1_rows
        return super().fetch_ohlcv(symbol, timeframe, since, limit)


def _breakout_df():
    return _frame(last=(100.5, 106.5, 100.0, 106.0), last_volume=3000.0)


def _d1_zone_for(entry_gap_atr, ref=106.0):
    """D1 downtrend with its last lower high `entry_gap_atr` D1-ATRs above `ref`."""
    from tests.test_htf_zones import DOWN, LH, atr_of, frame

    a_raw = atr_of(frame(DOWN))
    k = ref / (LH - entry_gap_atr * a_raw)
    d1 = frame(DOWN)
    for col in ("open", "high", "low", "close"):
        d1[col] = d1[col] * k
    return d1


def _snap(ex, now=None, method=None):
    # the real config has the D1 check off; these tests exercise it switched on
    method = method or dataclasses.replace(CFG.resolve_method("breakout-volume"), d1_zone_check=True)
    return get_strategy("breakout-volume").build_snapshot(ex, "X/USDT:USDT", CFG, method, now=now)


def test_breakout_checks_end_with_d1_zone():
    snap = _snap(_D1Exchange(_breakout_df(), _d1_zone_for(5.0)))
    keys = list(snap["breakout"]["checks"])
    assert keys[:5] == ["range_break", "volume", "candle", "volatility", "htf_trend"]
    assert keys[-1] == "clear_of_d1_zone"
    assert snap["breakout"]["d1_zone"]["counter_trend"] is True
    assert snap["breakout"]["checks"]["clear_of_d1_zone"] is True  # zone 5 ATR away


def test_breakout_d1_zone_uses_live_entry():
    """Live entry is the orderbook mid (106.3), not the breakout close (106.0)."""
    df = _breakout_df()
    after = df["timestamp"].iloc[-1].to_pydatetime() + timedelta(hours=1, minutes=4)
    # zone 0.31 D1-ATR above the close: outside tol for the close, inside for the live mid
    d1 = _d1_zone_for(0.31, ref=106.0)
    live = _snap(_D1Exchange(df, d1))
    assert live["geometry"]["entry_source"] == "orderbook_mid"
    assert live["breakout"]["checks"]["clear_of_d1_zone"] is False
    past = _snap(_D1Exchange(df, d1), now=after)
    assert past["geometry"]["entry_source"] == "breakout_close"
    assert past["breakout"]["checks"]["clear_of_d1_zone"] is True
    # reverse: zone 0.31 ATR below the live mid -> outside for the mid, inside for the close
    d1b = _d1_zone_for(-0.31, ref=106.3)
    assert _snap(_D1Exchange(df, d1b))["breakout"]["checks"]["clear_of_d1_zone"] is True
    assert _snap(_D1Exchange(df, d1b), now=after)["breakout"]["checks"]["clear_of_d1_zone"] is False


def test_breakout_d1_zone_switch_off():
    df = _breakout_df()
    d1 = _d1_zone_for(0.1, ref=106.3)
    method = dataclasses.replace(CFG.resolve_method("breakout-volume"), d1_zone_check=True)
    assert _snap(_D1Exchange(df, d1), method=method)["breakout"]["checks"]["clear_of_d1_zone"] is False
    off = dataclasses.replace(method, d1_zone_check=False)
    snap = _snap(_D1Exchange(df, d1), method=off)
    assert snap["breakout"]["checks"]["clear_of_d1_zone"] is True
    assert snap["breakout"]["d1_zone"]["blocked"] is True  # facts still computed


def test_screen_symbol_ignores_d1():
    cand = B.screen_symbol("X/USDT:USDT", _breakout_df(), CFG, lambda: _trend(1))
    assert cand is not None
    assert "clear_of_d1_zone" not in json.dumps(cand.__dict__, default=str)


def test_no_breakout_does_not_fetch_d1():
    ex = _D1Exchange(_frame(), _d1_zone_for(0.1))
    snap = _snap(ex)
    assert snap["breakout"] is None
    assert "1d" not in ex.timeframes


def test_breakout_missing_d1_passes():
    snap = _snap(_D1Exchange(_breakout_df(), boom=True))
    assert snap["breakout"]["checks"]["clear_of_d1_zone"] is True
    assert snap["breakout"]["d1_zone"]["counter_trend"] is None


# --- D1 scorecard line --------------------------------------------------------

def test_d1_line_with_trend():
    from toolkit import scorecard
    assert scorecard._d1_line({"counter_trend": False}, "LONG") == "✅ D1 cùng chiều lệnh"


def test_d1_line_counter_with_distance():
    from toolkit import scorecard
    d1 = {"counter_trend": True, "nearest": {"type": "lower_high", "level": 1.0, "distance_atr": 1.42}}
    assert scorecard._d1_line(d1, "LONG") == "✅ D1 đang hồi, cản D1 còn cách 1.4 ATR ngày"
    assert scorecard._d1_line(d1, "SHORT") == "✅ D1 đang hồi, hỗ trợ D1 còn cách 1.4 ATR ngày"


def test_d1_line_counter_no_zone():
    from toolkit import scorecard
    for nearest in (None, {"type": "ema50", "level": 1.0, "distance_atr": -0.2}):
        d1 = {"counter_trend": True, "nearest": nearest}
        assert scorecard._d1_line(d1, "LONG") == "✅ D1 đang hồi, chưa có cản D1 phía trước"
        assert scorecard._d1_line(d1, "SHORT") == "✅ D1 đang hồi, chưa có hỗ trợ D1 phía trước"


def test_d1_line_no_data():
    from toolkit import scorecard
    assert scorecard._d1_line(None, "LONG") == "➖ Không đủ dữ liệu D1"
    assert scorecard._d1_line({"counter_trend": None}, "LONG") == "➖ Không đủ dữ liệu D1"


def test_scorecards_carry_the_d1_line_once():
    from toolkit import scorecard
    d1 = {"counter_trend": True, "nearest": {"type": "ema50", "level": 1.0, "distance_atr": 2.0}}
    review = {
        "trend_strength": {"htf_ema_gap_atr": 0.9}, "d1_zone": d1,
        "filters": {"volatility": {"atr_pct_h1": 1.0},
                    "session": {"label": "prime", "prime_utc7": [14, 21], "thin_utc7": [0, 7]}},
        "high_q": {"passed": False},
        "checks": {"trend_strength": True, "clear_of_d1_zone": False},
    }
    out = scorecard.trend_pullback(review, {"direction": "LONG", "params": {}}).splitlines()
    assert out[0] == "✅ Xu hướng: H4 tăng rõ, D1 đang hồi, cản D1 còn cách 2.0 ATR ngày"
    assert not any("⭐" in l for l in out)   # the D1 gate is not a ⭐ condition
    brk = scorecard.breakout_volume({"direction": "SHORT", "level_type": "sideway", "break_atr": 1.3, "rel_volume": 2.4,
                                     "htf_trend": "with", "d1_zone": d1}).splitlines()
    assert brk[3] == "✅ D1 đang hồi, hỗ trợ D1 còn cách 2.0 ATR ngày"


def test_d1_line_red_warning_when_blocked():
    from toolkit import scorecard
    d1 = {"counter_trend": True, "blocked": True, "nearest": {"type": "ema50", "level": 1.0, "distance_atr": 0.1}}
    assert scorecard._d1_line(d1, "LONG") == "\u2757 Giá đang ở vùng cản D1, D1 ngược chiều"
    assert scorecard._d1_line(d1, "SHORT") == "\u2757 Giá đang ở vùng hỗ trợ D1, D1 ngược chiều"
    assert scorecard._d1_line({**d1, "blocked": False}, "LONG").startswith("✅ D1 đang hồi")


def test_both_scorecards_show_the_red_warning_once():
    from toolkit import scorecard
    d1 = {"counter_trend": True, "blocked": True, "nearest": {"type": "ema50", "level": 1.0, "distance_atr": 0.1}}
    review = {
        "trend_strength": {"htf_ema_gap_atr": 0.9}, "d1_zone": d1,
        "filters": {"volatility": {"atr_pct_h1": 1.0},
                    "session": {"label": "prime", "prime_utc7": [14, 21], "thin_utc7": [0, 7]}},
        "high_q": {"passed": False},
        "checks": {"trend_strength": True, "clear_of_d1_zone": True},   # check off in config -> always true
    }
    out = scorecard.trend_pullback(review, {"direction": "LONG", "params": {}}).splitlines()
    assert out[0] == "✅ Xu hướng: H4 tăng rõ"
    assert out.count("\u2757 Giá đang ở vùng cản D1, D1 ngược chiều") == 1
    assert sum("D1" in l for l in out) == 1
    brk = scorecard.breakout_volume({"direction": "SHORT", "level_type": "sideway", "break_atr": 1.3, "rel_volume": 2.4,
                                     "htf_trend": "with", "d1_zone": d1}).splitlines()
    assert brk.count("\u2757 Giá đang ở vùng hỗ trợ D1, D1 ngược chiều") == 1
