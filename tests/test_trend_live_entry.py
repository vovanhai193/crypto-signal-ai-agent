"""trend-pullback enters at the price of the moment, not at the close a few
minutes ago (ENA 2026-12-23: every condition met, then price_drift_exceeded)."""

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

import toolkit.binance_client as binance_client
from shared.config import load_config
from toolkit import market

CFG = load_config("config/config.yaml")
FX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 18, 23, tzinfo=timezone.utc)  # the last closed H1 bar sits on a prior-high zone


def frames(flip):
    out = {}
    for tf in ("1h", "4h"):
        df = pd.read_csv(FX / f"ada_{tf}_2026-12-19T16.csv")[["ts", "open", "high", "low", "close", "volume"]]
        df = df[df.ts + {"1h": 3_600_000, "4h": 14_400_000}[tf] <= NOW.timestamp() * 1000]
        df["timestamp"] = pd.to_datetime(df.ts, unit="ms", utc=True)
        if flip:  # upside down around the last close: a LONG becomes a SHORT at the same price
            mid = 2 * frames(False)["1h"].close.iloc[-1]
            df = df.assign(open=mid - df.open, high=mid - df.low, low=mid - df.high, close=mid - df.close)
        out[tf] = df.reset_index(drop=True)
    return out


class Exchange:
    def __init__(self, price):
        self.price = price

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[self.price * 0.9999, 1.0]], "asks": [[self.price * 1.0001, 1.0]]}

    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}

    def fetch_open_interest_history(self, *a, **k):
        return []


@pytest.fixture(params=[False, True], ids=["long", "short"])
def snap(request, monkeypatch):
    fr = frames(request.param)

    def fetch(exchange, symbol, tf, n, now=None):
        if tf == "1d":
            raise RuntimeError("no d1")
        return fr[tf].tail(n).reset_index(drop=True)

    monkeypatch.setattr(binance_client, "fetch_ohlcv", fetch)
    close = float(fr["1h"].close.iloc[-1])
    sign = -1 if request.param else 1
    a = market._summarize_timeframe(fr["1h"], CFG)["atr"]

    def build(moved=0.0, now=None, cfg=CFG):
        """`moved`: how far price ran in the trade's direction since the close, in ATR H1."""
        return market.build_snapshot(Exchange(close + sign * moved * a), "ADA/USDT:USDT", cfg, now=now)

    build.close, build.sign, build.atr = close, sign, a
    return build


def test_entry_stop_and_targets_follow_the_live_price(snap):
    s = snap(0.4)
    g, live = s["setup_geometry"], snap.close + snap.sign * 0.4 * snap.atr
    assert g["entry_reference"] == pytest.approx(live) and g["entry_source"] == "orderbook_mid"
    assert g["move_since_close_atr"] == pytest.approx(0.4, abs=1e-3)
    assert g["direction"] == ("LONG" if snap.sign > 0 else "SHORT")
    assert g["sl_distance_atr"] == pytest.approx(abs(live - g["stop_loss"]) / snap.atr)
    first = g["tp_plan"]["take_profits"][0]
    assert abs(first - live) / abs(live - g["stop_loss"]) == pytest.approx(g["tp_plan"].get("rr1", g["tp_plan"]["rr"]))
    setup = market.computed_setup(s, CFG)
    assert setup["entry"] == g["entry_reference"] and setup["stop_loss"] == g["stop_loss"]
    assert setup["candle_ts"] == s["timeframes"]["ltf"]["last_closed_ts"]


def test_a_price_that_ran_away_from_the_zone_is_dropped(snap):
    near, far = snap(0.0), snap(3.0)
    d = lambda s: s["setup_geometry"]["setup_zone"]["entry_to_zone_atr"]  # noqa: E731
    assert d(far) == pytest.approx(3.0, abs=0.1)  # the close itself is 0.06 ATR from the zone
    assert near["review"]["checks"]["near_zone"] is True
    assert far["review"]["checks"]["near_zone"] is False


def test_a_price_back_across_ema50_is_dropped(snap):
    wide = CFG.model_copy(update={"setup_geometry": CFG.setup_geometry.model_copy(
        update={"max_entry_to_zone_atr": 99.0})})  # only the EMA50 side can fail
    ema50 = snap()["timeframes"]["ltf"]["ema_slow"]
    above = snap.sign * (snap.close - ema50) / snap.atr
    assert above > 0
    assert snap(-(above - 0.05), cfg=wide)["review"]["checks"]["near_zone"] is True
    crossed = snap(-(above + 0.05), cfg=wide)
    assert crossed["review"]["checks"]["near_zone"] is False
    assert crossed["review"]["confirmation"] == snap()["review"]["confirmation"]  # the candle is still judged at its close


def test_the_cautious_entry_goes_once_price_is_past_it(snap):
    level = snap()["setup_geometry"]["stop_entry"]["level"]
    past = snap.sign * (level - snap.close) / snap.atr + 0.1
    assert snap(past)["setup_geometry"]["stop_entry"] is None


def test_a_replay_still_enters_at_the_close(snap):
    s = snap(0.4, now=NOW)
    g = s["setup_geometry"]
    assert g["entry_reference"] == snap.close and g["entry_source"] == "close" and g["move_since_close_atr"] == 0
    assert market.computed_setup(s, CFG)["entry"] == snap.close


def test_the_skill_takes_a_new_price_before_sending():
    skill = Path(".claude/skills/trend-pullback/SKILL.md").read_text()
    assert "gọi lại\n`snapshot <symbol>` một lần, ngay trước `emit_signal`" in skill
    assert "`entry` = `last_close`" not in skill
