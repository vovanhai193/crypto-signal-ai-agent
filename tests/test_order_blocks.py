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


def test_old_blocks_expire():
    htf = _df(_FLAT + [_OB, _BREAK] + [(96, 97, 95, 96)] * 5)
    ltf = _df([(103, 103, 95, 96), (96, 101, 96, 98)])
    kwargs = dict(bars_since_extreme=1, break_bars=3)
    assert touched_order_block({"4h": htf}, ltf, "SHORT", max_age={"4h": 5}, **kwargs) is not None
    assert touched_order_block({"4h": htf}, ltf, "SHORT", max_age={"4h": 4}, **kwargs) is None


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
