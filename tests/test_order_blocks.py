"""Order blocks: the last pullback-coloured candle before a break of structure."""
import pandas as pd
import pytest

from toolkit.order_blocks import find_order_blocks, touched_order_block

# SHORT story, (open, high, low, close): flat, a green candle 100-104, then a
# red close below the lows of the 3 candles before it.
_FLAT = [(101, 102, 99, 100.5)] * 4
_OB = (100.5, 104, 100, 103)
_BREAK = (103, 103, 95, 96)


def _df(rows, long=False):
    if long:
        rows = [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in rows]
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"]).astype(float)
    df["timestamp"] = pd.date_range("2026-01-01", periods=len(df), freq="h", tz="UTC")
    return df


def _zone(low, high, long):
    return (200 - high, 200 - low) if long else (low, high)


@pytest.mark.parametrize("long", [False, True])
def test_last_opposite_candle_before_the_break_is_the_block(long):
    side = "LONG" if long else "SHORT"
    [block] = find_order_blocks(_df(_FLAT + [_OB, _BREAK], long), side, break_bars=3)
    assert (block["low"], block["high"]) == _zone(100, 104, long)
    assert block["index"] == 4 and block["formed_index"] == 5


def test_no_break_of_structure_no_block():
    assert find_order_blocks(_df(_FLAT + [_OB, (103, 103, 99, 99.5)]), "SHORT", break_bars=3) == []


def test_a_close_beyond_the_block_kills_it_but_a_wick_does_not():
    wick = _df(_FLAT + [_OB, _BREAK, (96, 105, 96, 103.5)])
    closed = _df(_FLAT + [_OB, _BREAK, (96, 105, 96, 104.5)])
    assert len(find_order_blocks(wick, "SHORT", break_bars=3)) == 1
    assert find_order_blocks(closed, "SHORT", break_bars=3) == []


@pytest.mark.parametrize("long", [False, True])
@pytest.mark.parametrize("bounce_high, bounce_close, touched", [
    (100.5, 98, True),     # a wick into 100-104 is enough
    (99.5, 98, False),     # short of it
    (105, 104.5, False),   # an LTF close beyond the block: taken out, not respected
])
def test_touch_is_judged_after_the_trend_extreme(bounce_high, bounce_close, touched, long):
    side = "LONG" if long else "SHORT"
    htf = _df(_FLAT + [_OB, _BREAK], long)
    # LTF: the low is bar 0 (whose own high 103 must not count), then the bounce.
    ltf = _df([(103, 103, 95, 96), (96, bounce_high, 96, bounce_close), (98, 99, 97, 97)], long)
    block = touched_order_block({"4h": htf}, ltf, side, bars_since_extreme=2, break_bars=3, max_age={"4h": 60})
    if not touched:
        assert block is None
        return
    assert block["timeframe"] == "4h" and (block["low"], block["high"]) == _zone(100, 104, long)
    assert block["candle_ts"] == int(htf["timestamp"].iloc[4].timestamp())


def test_old_blocks_expire_counting_from_the_block_candle():
    # block candle at 4, break at 5, last bar 10: the candle is 6 bars old.
    htf = _df(_FLAT + [_OB, _BREAK] + [(96, 97, 95, 96)] * 5)
    ltf = _df([(103, 103, 95, 96), (96, 101, 96, 98)])
    kwargs = dict(bars_since_extreme=1, break_bars=3)
    assert touched_order_block({"4h": htf}, ltf, "SHORT", max_age={"4h": 6}, **kwargs) is not None
    assert touched_order_block({"4h": htf}, ltf, "SHORT", max_age={"4h": 5}, **kwargs) is None


def test_ltf_blocks_must_exist_before_the_pullback_and_htf_wins():
    # LTF block formed at index 5 = the trend extreme itself, touched at 6.
    ltf = _df(_FLAT + [_OB, _BREAK, (96, 101, 96, 98)])
    kwargs = dict(bars_since_extreme=1, break_bars=3)
    only_ltf = touched_order_block({"1h": ltf}, ltf, "SHORT", max_age={"1h": 120}, **kwargs)
    assert only_ltf["timeframe"] == "1h"
    both = touched_order_block({"4h": _df(_FLAT + [_OB, _BREAK]), "1h": ltf}, ltf, "SHORT",
                               max_age={"4h": 60, "1h": 120}, **kwargs)
    assert both["timeframe"] == "4h"
    # Seen from an extreme at index 4, a block formed at 5 is part of the pullback.
    late = touched_order_block({"1h": ltf}, ltf, "SHORT", max_age={"1h": 120}, bars_since_extreme=2, break_bars=3)
    assert late is None


# --- validity (BlockRules) -------------------------------------------------------

from pathlib import Path

from shared.config import load_config
from toolkit.order_blocks import BlockRules, find_breaker_blocks

_FIX = Path(__file__).parent / "fixtures"


def _csv(name):
    df = pd.read_csv(_FIX / name)
    df["timestamp"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df


def test_ada_signal_40_wick_breaker_from_two_weeks_ago_is_not_a_block():
    """ADA #40 (19/12 16:00 UTC, LONG 0.1342): the "OB 1h" was the 04/12 20:00
    candle (0.1316-0.1355, ~3 ATR tall, tiny body) turned breaker by a close
    one tick above it, and price never left it before the 'touch'."""
    h1, h4 = _csv("ada_1h_2026-12-19T16.csv"), _csv("ada_4h_2026-12-19T16.csv")
    p = load_config().setup_geometry
    kwargs = dict(bars_since_extreme=6, break_bars=p.order_block_break_bars,
                  max_age={"4h": p.order_block_max_age_htf, "1h": p.order_block_max_age_ltf}, include_breakers=True)
    # Before 20/12: no validity bars, and age counted from the break (9 bars).
    old = touched_order_block({"4h": h4, "1h": h1}, h1, "LONG", **dict(kwargs, max_age={"4h": 60, "1h": 500}))
    assert (old["low"], old["high"], old["kind"]) == (0.1316, 0.1355, "breaker")
    # The block candle is 356 H1 bars old: the age rule alone drops it...
    assert touched_order_block({"4h": h4, "1h": h1}, h1, "LONG", **kwargs) is None
    # ...and so do the validity bars of config.yaml.
    new = touched_order_block({"4h": h4, "1h": h1}, h1, "LONG", rules=BlockRules.from_config(p, 14),
                              **dict(kwargs, max_age={"4h": 60, "1h": 500}))
    assert new is None


def test_each_ada_rule_alone_rejects_the_block():
    h1, h4 = _csv("ada_1h_2026-12-19T16.csv"), _csv("ada_4h_2026-12-19T16.csv")
    kwargs = dict(bars_since_extreme=6, break_bars=10, max_age={"4h": 60, "1h": 500}, include_breakers=True)
    for rules in (BlockRules(max_height_atr=1.5), BlockRules(breaker_break_atr=0.3), BlockRules(leave_atr=1.0)):
        got = touched_order_block({"4h": h4, "1h": h1}, h1, "LONG", rules=rules, **kwargs)
        assert got is None or (got["low"], got["high"]) != (0.1316, 0.1355), rules


def _flat_atr(rows, n=16):
    """Pad with quiet 2-wide bars so ATR(14) ~ 2 at the interesting part."""
    return [(101, 102, 100, 101)] * n + rows


def test_doji_is_skipped_for_the_last_candle_with_a_real_body():
    # SHORT: real green (body 1.5) then a green doji (body 0.1), then the break.
    rows = _flat_atr([(100.5, 102.5, 100, 102), (102, 102.6, 101.5, 102.1), (102, 102, 97, 97.5)])
    df = _df(rows)
    [old] = find_order_blocks(df, "SHORT", break_bars=3)
    assert old["index"] == 17
    [new] = find_order_blocks(df, "SHORT", break_bars=3, rules=BlockRules(min_body_atr=0.3))
    assert new["index"] == 16


def test_a_zone_taller_than_the_cap_is_not_a_block():
    rows = _flat_atr([(100.5, 106, 99, 103), (103, 103, 96, 96.5)])  # 7 tall vs ATR ~2
    df = _df(rows)
    assert len(find_order_blocks(df, "SHORT", break_bars=3)) == 1
    assert find_order_blocks(df, "SHORT", break_bars=3, rules=BlockRules(max_height_atr=1.5)) == []


def test_breaker_needs_a_clean_close_through():
    # supply block (green 100-102 before a down-break), then a close above 102.
    base = [(100, 101, 99, 100)] * 16 + [(100, 102, 99.8, 101.8)] + [(101, 101.5, 100.5, 101)] * 5 \
        + [(100.5, 100.6, 97, 97.2)] + [(97.2, 99, 97, 98.8)]
    tick = _df(base + [(98.8, 102.2, 98.5, 102.05)])
    clean = _df(base + [(98.8, 103.5, 98.5, 103.2)])
    rules = BlockRules(breaker_break_atr=0.3)
    assert len(find_breaker_blocks(tick, "LONG", 10)) == 1
    assert find_breaker_blocks(tick, "LONG", 10, rules) == []
    assert len(find_breaker_blocks(clean, "LONG", 10, rules)) == 1


def test_price_must_leave_the_zone_before_a_touch_counts():
    htf = _df(_FLAT + [_OB, _BREAK])                    # SHORT block 100-104
    near = _df([(100, 100, 99.5, 99.6), (99.6, 100.5, 99.6, 100)])   # extreme 99.5: 0.5 below
    far = _df([(103, 103, 95, 96), (96, 100.5, 96, 98)])             # extreme 95: 5 below
    kwargs = dict(bars_since_extreme=1, break_bars=3, max_age={"4h": 60}, rules=BlockRules(leave_atr=1.0, atr_period=1))
    assert touched_order_block({"4h": htf}, near, "SHORT", **kwargs) is None
    assert touched_order_block({"4h": htf}, far, "SHORT", **kwargs) is not None


def test_reaction_bars_only_counts_wicks_of_the_last_bars():
    """reaction_bars=N: a block reached early in the pullback (bar 1) but not
    by the last N bars is no reaction zone now; without it, it still counts."""
    htf = _df(_FLAT + [_OB, _BREAK])
    ltf = _df([(103, 103, 95, 96), (96, 101, 96, 98), (98, 99, 97, 97), (97, 98, 96.5, 97)])
    kwargs = dict(bars_since_extreme=3, break_bars=3, max_age={"4h": 60})
    assert touched_order_block({"4h": htf}, ltf, "SHORT", **kwargs) is not None
    assert touched_order_block({"4h": htf}, ltf, "SHORT", reaction_bars=2, **kwargs) is None
    assert touched_order_block({"4h": htf}, ltf, "SHORT", reaction_bars=3, **kwargs) is not None
