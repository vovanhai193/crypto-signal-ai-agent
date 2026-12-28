"""liquidity-sweep, 2026-12-25 (DOGE #68, ADA #69): the entry is the price of
the moment, levels price already broke are no targets, and the card writes the
sweep, the break and the nearest level itself."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from shared.config import load_config
from tests.test_review_sweep import _double_sweep, _review_cfg
from tests.test_sweep import mirror
from toolkit import liquidity as L
from toolkit import scorecard
from toolkit import sweep as S


class Exchange:
    def __init__(self, price=None):
        self.price = price

    def fetch_order_book(self, symbol, limit=5):
        if self.price is None:
            raise RuntimeError("no book")
        return {"bids": [[self.price - 0.01, 1.0]], "asks": [[self.price + 0.01, 1.0]]}


@pytest.fixture(params=[False, True], ids=["short", "long"])
def snap(request, monkeypatch):
    fr = dict(zip(("4h", "1h", "15m"), _double_sweep(3.0, 2.5)))
    if request.param:
        fr = {k: mirror(v) for k, v in fr.items()}
    monkeypatch.setattr("toolkit.binance_client.fetch_ohlcv", lambda ex, sym, tf, n, now=None: fr[tf])
    sign = -1 if request.param else 1  # +1: a lower price is further in the trade's direction
    close = float(fr["15m"].close.iloc[-1])

    def build(moved=0.0, now=None, book=True):
        return S.build_snapshot(Exchange(close - sign * moved if book else None), "X/USDT:USDT", _review_cfg(), now=now)

    build.close, build.sign = close, sign
    return build


def test_entry_and_targets_follow_the_live_price(snap):
    base, s = snap(0.0)["sweep_geometry"], snap(0.5)
    g, live = s["sweep_geometry"], snap.close - snap.sign * 0.5
    assert g["entry_reference"] == pytest.approx(live) and g["entry_source"] == "orderbook_mid"
    assert g["stop_loss"] == pytest.approx(base["stop_loss"])  # the stop is about the sweep, not the entry
    risk = abs(live - g["stop_loss"])
    assert abs(g["take_profits"][0] - live) / risk == pytest.approx(1.7)
    assert S.computed_setup(s, _review_cfg())["entry"] == g["entry_reference"]
    assert g["candle_ts"] == base["candle_ts"] and s["trigger_15m"]["choch"] == snap(0.0)["trigger_15m"]["choch"]
    assert s["review"]["entry_to_pool_atr"] > snap(0.0)["review"]["entry_to_pool_atr"]


def test_without_a_book_or_in_a_replay_the_entry_is_the_close(snap):
    for s in (snap(0.5, book=False), snap(0.5, now=pd.Timestamp("2026-12-24", tz="UTC"))):
        assert s["sweep_geometry"]["entry_reference"] == snap.close
        assert s["sweep_geometry"]["entry_source"] == "close"


@pytest.mark.parametrize("flip", [False, True])
def test_a_level_price_closed_through_is_no_longer_opposite(flip):
    #        low 5 at bar 3, closed through at bar 9; low 3 at bar 9 stands
    lows = [10, 9, 8, 5, 8, 9, 10, 9, 8, 3, 8, 9, 10, 11, 12, 13]
    closes = [x + 1 for x in lows]
    h4 = pd.DataFrame({"ts": np.arange(16) * L.H4_MS, "open": closes, "high": [x + 2 for x in lows], "low": lows,
                       "close": closes, "volume": 1.0}).astype({"open": float, "high": float, "low": float, "close": float})
    wick_only = h4.assign(close=[max(c, 5.5) for c in closes])
    side = "LONG" if flip else "SHORT"
    if flip:
        h4, wick_only = mirror(h4), mirror(wick_only)
    levels = lambda df, **k: [L.real_price(x, side) for x in L.opposite_levels(df, side, 16 * L.H4_MS, swing=3, **k)]  # noqa: E731
    real = lambda x: float(mirror(pd.DataFrame({"high": [x], "low": [x], "open": [x], "close": [x]})).low[0]) if flip else x  # noqa: E731
    assert levels(h4) == [real(5.0), real(3.0)]
    assert levels(h4, standing_only=True) == [real(3.0)]
    assert levels(wick_only, standing_only=True) == [real(5.0), real(3.0)]  # a wick through is not a break


def test_the_live_scan_drops_broken_levels():
    assert load_config("config/config.yaml").liquidity.standing_levels_only is True


def test_the_card_writes_the_sweep_and_the_break(snap):
    s = snap()
    g, choch = s["sweep_geometry"], s["trigger_15m"]["choch"]
    lines = s["scorecard"].splitlines()
    name = "đỉnh" if snap.sign > 0 else "đáy"
    pool = s["review"]["invalidation_level"]
    assert any(f"Cú quét: quét {name} swing H4 {pool:.7g} (lần 2), râu tới {g['cluster_extreme']:.7g}, volume" in x for x in lines)
    assert any(f"Đảo chiều: M15 đã phá {choch['level']:.7g}" in x for x in lines)


@pytest.mark.parametrize("kind,word", [("day", "đáy ngày trước"), ("week", "đáy tuần trước"), ("swing", "đáy swing H4")])
def test_the_card_names_the_pool(snap, kind, word):
    review = {**snap()["review"], "direction": "LONG"}
    review["sweep"] = {**review["sweep"], "kind": kind}
    assert f"quét {word} " in scorecard.liquidity_sweep(review)


def test_the_near_level_is_written_with_its_own_price(snap):
    review = snap()["review"]
    review["confidence"] = {**review["confidence"], "parts": {"near_obstacle": -0.1}}
    review["nearest_obstacle"] = {"side": "support", "r": 0.04, "pct": 0.079, "level": 0.05075}
    assert "Hỗ trợ H4 0.05075 rất gần, chỉ cách entry 0.1%" in scorecard.liquidity_sweep(review)


def test_the_near_level_is_the_nearest_target(snap):
    s = snap()
    targets, near = s["sweep_geometry"]["targets"], s["review"]["nearest_obstacle"]
    assert targets and near["level"] == targets[0]["level"] and near["r"] == pytest.approx(targets[0]["rr"], abs=1e-3)


def test_the_skill_leaves_the_numbers_to_the_card_and_takes_a_new_price():
    skill = Path(".claude/skills/liquidity-sweep/SKILL.md").read_text()
    assert "gọi lại\n`snapshot <symbol>` một lần, ngay trước `emit_signal`" in skill
    assert "(lần 1), CHoCH M15 phá 2.452" not in skill and "không ghi mức giá" in skill
