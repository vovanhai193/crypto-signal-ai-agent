import numpy as np
import pandas as pd
import pytest

from toolkit.liquidity import (
    H1_MS, H4_MS, M15_MS, find_choch, find_pools, find_sweeps, opposite_levels, oriented, real_price,
)

T0 = 1_700_000_000_000 // H4_MS * H4_MS


def frame(highs, lows=None, closes=None, step=H4_MS, t0=T0):
    highs = np.asarray(highs, float)
    lows = highs - 2 if lows is None else np.asarray(lows, float)
    closes = (highs + lows) / 2 if closes is None else np.asarray(closes, float)
    opens = np.concatenate([[closes[0]], closes[:-1]])
    return pd.DataFrame({"ts": t0 + step * np.arange(len(highs)), "open": opens, "high": highs,
                         "low": lows, "close": closes, "volume": 1.0})


def mirror(df):
    """The same chart upside down: a LONG test from a SHORT one."""
    return df.assign(open=-df.open, high=-df.low, low=-df.high, close=-df.close)


H4_HIGHS = [10, 11, 12, 13, 20, 13, 12, 11, 10, 9, 9, 9]  # swing high 20 at bar 4


def test_pool_is_known_only_after_swing_bars_close():
    pools = find_pools(frame(H4_HIGHS), "SHORT", swing=3)
    assert len(pools) == 1
    p = pools[0]
    assert p.bar == 4 and p.level == 20
    assert p.confirmed_ts == T0 + 7 * H4_MS + H4_MS  # bar 4 + 3 bars, at that bar's close


def test_pool_long_is_the_mirror_of_short():
    short = find_pools(frame(H4_HIGHS), "SHORT", swing=3)
    long_ = find_pools(mirror(frame(H4_HIGHS)), "LONG", swing=3)
    assert [(p.bar, p.level) for p in short] == [(p.bar, p.level) for p in long_]
    assert real_price(long_[0].level, "LONG") == -20


def test_equal_highs_counted_as_touches():
    highs = [10, 11, 20, 11, 10, 9, 10, 11, 20.05, 11, 10, 9, 9]
    pools = find_pools(frame(highs, lows=np.asarray(highs) - 2), "SHORT", swing=2, eq_tol_atr=0.1)
    assert [p.touches for p in pools] == [0, 1]


def _h1_after(pool_ts, highs, closes):
    t0 = pool_ts // H1_MS * H1_MS
    return frame(highs, lows=np.asarray(closes) - 1, closes=closes, step=H1_MS, t0=t0)


def test_sweep_wick_above_close_below():
    pool = find_pools(frame(H4_HIGHS), "SHORT", swing=3)
    h1 = _h1_after(pool[0].confirmed_ts, highs=[18, 19, 20.5, 19, 21, 19], closes=[17, 18, 19, 18, 19.5, 18])
    sweeps = find_sweeps(h1, pool, "SHORT")
    assert [s.h1 for s in sweeps] == [2, 4]
    assert [s.number for s in sweeps] == [1, 2]
    assert sweeps[1].extreme == 21


def test_close_above_kills_the_pool():
    pool = find_pools(frame(H4_HIGHS), "SHORT", swing=3)
    h1 = _h1_after(pool[0].confirmed_ts, highs=[18, 21, 20.5, 19], closes=[17, 20.5, 19, 18])
    assert find_sweeps(h1, pool, "SHORT") == []


def test_bars_before_confirmation_are_ignored():
    pool = find_pools(frame(H4_HIGHS), "SHORT", swing=3)
    h1 = _h1_after(pool[0].confirmed_ts - 2 * H1_MS, highs=[21, 18, 18, 20.5], closes=[19, 17, 17, 19])
    sweeps = find_sweeps(h1, pool, "SHORT")
    assert [s.h1 for s in sweeps] == [3]


def test_sweep_long_mirror():
    pool = find_pools(mirror(frame(H4_HIGHS)), "LONG", swing=3)
    h1 = mirror(_h1_after(pool[0].confirmed_ts, highs=[18, 19, 20.5, 19], closes=[17, 18, 19, 18]))
    sweeps = find_sweeps(h1, pool, "LONG")
    assert [s.h1 for s in sweeps] == [2]
    assert real_price(sweeps[0].extreme, "LONG") == -20.5


def test_pool_expires():
    pool = find_pools(frame(H4_HIGHS), "SHORT", swing=3)
    n = 4 * 3 + 2
    highs = [18] * n + [20.5]
    h1 = _h1_after(pool[0].confirmed_ts, highs=highs, closes=[17] * n + [19])
    assert find_sweeps(h1, pool, "SHORT", max_age_h4=3) == []
    assert len(find_sweeps(h1, pool, "SHORT", max_age_h4=10)) == 1


def m15_frame(highs, lows, closes, sweep_end):
    n_before = len(highs)
    return frame(highs, lows=lows, closes=closes, step=M15_MS, t0=sweep_end - 8 * M15_MS)


def test_choch_breaks_last_swing_low():
    end = T0 + 100 * H1_MS
    #           before the sweep hour ends (8 bars)        | after
    highs = [15, 16, 15.5, 17, 18, 19, 20.5, 19.5, 19, 18.5, 17.5, 16]
    lows = [14.6, 15, 14.5, 16, 17, 18, 19, 18.5, 18, 17, 16.5, 15]
    closes = [15, 15.5, 15, 16.5, 17.5, 18.5, 19, 19, 18.5, 17.5, 16, 15.5]
    m15 = m15_frame(highs, lows, closes, end)
    ch = find_choch(m15, end, pool_level=20, extreme=20.5, direction="SHORT", fractal=2)
    # swing low 14.5 at index 2 is the last confirmed one; no close below it yet
    assert ch is None
    closes[-1] = 14.0
    lows[-1] = 13.5
    ch = find_choch(m15_frame(highs, lows, closes, end), end, 20, 20.5, "SHORT", fractal=2)
    assert ch is not None and ch.m15 == 11 and ch.level == 14.5 and ch.bars == 4


def test_choch_cancelled_by_hourly_close_above_pool():
    end = T0 + 100 * H1_MS
    highs = [15, 16, 15.5, 17, 18, 19, 20.5, 19.5, 21, 21, 21, 21.5, 19, 15]
    lows = [14, 15, 14.5, 16, 17, 18, 19, 18.5, 19, 20, 20, 20.5, 14, 13]
    closes = [15, 15.5, 15, 16.5, 17.5, 18.5, 19, 19, 20.5, 20.5, 20.5, 21, 14, 13.5]
    m15 = m15_frame(highs, lows, closes, end)
    assert find_choch(m15, end, 20, 20.5, "SHORT", fractal=2) is None


def body_frame(rows, sweep_end, before, flip):
    """rows: (open, high, low, close); `before` of them open before the sweep hour ends."""
    o, h, l, c = (np.array(x, float) for x in zip(*rows))
    if flip:
        o, h, l, c = -o, -l, -h, -c
    return pd.DataFrame({"ts": sweep_end + M15_MS * (np.arange(len(rows)) - before), "open": o, "high": h, "low": l,
                         "close": c, "volume": 1.0})


# TRUMP 2026-12-23: an old swing low (wick 14.0) before the sweep, a newer one after it whose
# bodies end at 17.0 (wick 16.2), then a close at 16.5: below the bodies, above every wick low.
EARLY = [(16, 16.5, 15.5, 16), (16, 16.2, 15, 15.2), (15.2, 15.5, 14, 15), (15, 17, 15, 17), (17, 19, 17, 19),
         (19, 20.5, 18.8, 19.2),
         (19.2, 19.3, 18, 18.2), (18.2, 18.3, 16.2, 17), (17, 18.4, 16.9, 18.3), (18.3, 19, 18, 18.8),
         (18.8, 18.9, 17.4, 17.6)]


@pytest.mark.parametrize("flip", [False, True])
def test_early_choch_breaks_the_bodies_of_the_newest_swing(flip):
    end, side = T0 + 100 * H1_MS, "LONG" if flip else "SHORT"
    m15 = body_frame(EARLY + [(17.6, 17.7, 16.4, 16.5)], end, 6, flip)
    ch = find_choch(m15, end, 20, 20.5, side, break_atr=0.1)
    assert ch is not None and (ch.m15, ch.level, ch.bars, ch.extreme) == (11, 17.0, 6, 20.5)
    assert find_choch(m15, end, 20, 20.5, side) is None  # the retired rule still waits for 14.0


@pytest.mark.parametrize("flip", [False, True])
def test_early_choch_needs_a_close_clearly_beyond(flip):
    end, side = T0 + 100 * H1_MS, "LONG" if flip else "SHORT"
    m15 = body_frame(EARLY + [(17.6, 17.7, 16.0, 16.95)], end, 6, flip)  # a long wick, the body barely through
    assert find_choch(m15, end, 20, 20.5, side, break_atr=0.1) is None
    assert find_choch(m15, end, 20, 20.5, side, break_atr=0.0) is not None


def test_early_choch_uses_a_swing_only_once_two_candles_closed_after_it():
    end = T0 + 100 * H1_MS
    # the bar right after the 17.0 low closes below it: that low is no swing yet, 15.0 still counts
    m15 = body_frame(EARLY[:8] + [(17, 17.1, 16, 16.2)], end, 6, False)
    assert find_choch(m15, end, 20, 20.5, "SHORT", break_atr=0.1) is None


def test_early_choch_is_still_cancelled_by_an_hourly_close_beyond_the_pool():
    end = T0 + 100 * H1_MS
    rows = EARLY[:9] + [(18.3, 20.8, 18, 20.6), (20.6, 20.7, 17.4, 17.6), (17.6, 17.7, 16.4, 16.5)]
    assert find_choch(body_frame(rows, end, 6, False), end, 20, 20.5, "SHORT", break_atr=0.1) is None


def test_opposite_levels_only_known_ones():
    lows = [10, 9, 8, 5, 8, 9, 10, 11, 12, 13, 14, 15]
    h4 = frame(np.asarray(lows) + 2, lows=lows)
    assert opposite_levels(h4, "SHORT", before_ts=T0 + 6 * H4_MS, swing=3) == []
    assert opposite_levels(h4, "SHORT", before_ts=T0 + 7 * H4_MS, swing=3) == [5.0]


def test_oriented_rejects_bad_direction():
    with pytest.raises(ValueError):
        oriented(frame(H4_HIGHS), "UP")


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("low,found", [(16.4, False), (16.2, False), (16.1, True)])
def test_body_breaks_body_and_wick_breaks_wick(flip, low, found):
    """The swing's bodies end at 17.0, its wick at 16.2: a close at 16.5 is enough once the wick passes 16.2."""
    end, side = T0 + 100 * H1_MS, "LONG" if flip else "SHORT"
    m15 = body_frame(EARLY + [(17.6, 17.7, low, 16.5)], end, 6, flip)
    ch = find_choch(m15, end, 20, 20.5, side, break_atr=0.1, break_wick=True)
    assert (ch is not None) is found and (ch is None or ch.level == 17.0)


def test_strk_102_did_not_change_structure():
    """2026-12-30, M15 from 11:00 UTC: 13:15 closed at 0.06643 under the bodies (0.06661), its wick 0.06625 above 0.06605."""
    rows = [(.06701, .06714, .06556, .06627), (.06626, .06719, .06618, .06697), (.06696, .06797, .06639, .06764),
            (.06764, .0679, .06661, .06691), (.06691, .06817, .06614, .06787), (.06788, .06789, .06605, .06698),
            (.06699, .06703, .06612, .06661), (.06662, .0689, .06661, .0682), (.0682, .06845, .06658, .06725),
            (.06726, .06754, .06625, .06643)]
    end = T0 + 100 * H1_MS
    m15 = body_frame(rows, end, 8, False)
    assert find_choch(m15, end, .06845, .0689, "SHORT", break_atr=0.05).level == .06661
    assert find_choch(m15, end, .06845, .0689, "SHORT", break_atr=0.05, break_wick=True) is None
