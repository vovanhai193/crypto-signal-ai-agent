import pandas as pd

from shared.config import ScreenerConfig
from shared.schemas import Direction
from toolkit.screener import screen_symbol


def _trending_df(n=120, start=100.0, step=1.0, noise=0.5):
    closes = [start + i * step for i in range(n)]
    return pd.DataFrame({
        "close": closes,
        "high": [c + noise for c in closes],
        "low": [c - noise for c in closes],
    })


def _flat_df(n=120, level=100.0, noise=0.1):
    return pd.DataFrame({
        "close": [level] * n, "high": [level + noise] * n, "low": [level - noise] * n,
    })


# NOTE: max_distance_to_ema_atr is 40.0 here (not config.yaml's production 4.0): a
# pure linear-ramp fixture with no pullback sits ~20 ATR units from its own EMA(50)
# (the distance is measured to the LTF EMA50 since 2026-12-20), a property of this
# synthetic fixture, not of the screening algorithm or its production threshold.
SCREENER_CFG = ScreenerConfig(
    require_htf_trend=True, min_atr_pct=0.01, max_atr_pct=50.0,
    max_distance_to_ema_atr=40.0, ema_fast=20, ema_slow=50,
)


def test_clear_uptrend_yields_long_candidate():
    htf = _trending_df()
    ltf = _trending_df()
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, SCREENER_CFG, atr_period=14)
    assert result is not None
    assert result.direction_bias == Direction.LONG


def test_flat_market_yields_no_candidate():
    htf = _flat_df()
    ltf = _flat_df()
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, SCREENER_CFG, atr_period=14)
    assert result is None


def test_extreme_volatility_rejected():
    htf = _trending_df()
    ltf = _trending_df(noise=80.0)
    tight_cfg = SCREENER_CFG.model_copy(update={"max_atr_pct": 1.0})
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, tight_cfg, atr_period=14)
    assert result is None


def test_too_far_from_ema_rejected():
    # test_extreme_volatility_rejected trips the atr_pct gate first, so the
    # max_distance_to_ema_atr branch needs its own test: the ramp sits ~20 ATR
    # from its EMA50, beyond the production threshold (4.0).
    htf = _trending_df()
    ltf = _trending_df()
    tight_cfg = SCREENER_CFG.model_copy(update={"max_distance_to_ema_atr": 4.0})
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, tight_cfg, atr_period=14)
    assert result is None


def _downtrend_df(n=120, start=300.0, step=1.0, noise=0.5):
    return _trending_df(n=n, start=start, step=-step, noise=noise)


def test_ltf_against_htf_rejected_when_alignment_required():
    # A LTF close on the wrong side of the LTF EMA50 has no confirmation
    # candle yet (SKILL condition 1): free to check before paying an LLM.
    htf = _trending_df()
    ltf = _downtrend_df()
    aligned_cfg = SCREENER_CFG.model_copy(update={"require_ltf_alignment": True})
    assert screen_symbol("BTC/USDT:USDT", htf, ltf, aligned_cfg, atr_period=14) is None


def test_ltf_against_htf_still_passes_when_alignment_not_required():
    htf = _trending_df()
    ltf = _downtrend_df()
    assert screen_symbol("BTC/USDT:USDT", htf, ltf, SCREENER_CFG, atr_period=14) is not None


def test_ltf_aligned_with_htf_passes_alignment_gate():
    htf = _trending_df()
    ltf = _trending_df()
    aligned_cfg = SCREENER_CFG.model_copy(update={"require_ltf_alignment": True})
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, aligned_cfg, atr_period=14)
    assert result is not None and result.direction_bias == Direction.LONG


def test_rank_candidates_puts_closest_to_ema_first():
    # Candidates used to be capped at max_candidates_per_run in universe
    # (volume) order, so the same top-5 were analyzed every hour and the
    # rest were never looked at. Closest to the pullback zone goes first.
    from toolkit.screener import Candidate, rank_candidates

    far = Candidate("A/USDT:USDT", Direction.LONG, 2.0, 1.4)
    near = Candidate("B/USDT:USDT", Direction.SHORT, 2.0, 0.1)
    mid = Candidate("C/USDT:USDT", Direction.LONG, 2.0, 0.7)
    assert [c.symbol for c in rank_candidates([far, near, mid])] == [
        "B/USDT:USDT", "C/USDT:USDT", "A/USDT:USDT",
    ]


def test_trend_strength_excludes_weak_or_stretched_htf_trends():
    htf, ltf = _trending_df(), _trending_df()
    # steady ramp: HTF EMA gap ~30 / ATR 1.0 — strong; close ~ 9.5 ATR above the HTF EMA20 — stretched
    strong = SCREENER_CFG.model_copy(update={"min_htf_ema_gap_atr": 0.7})
    assert screen_symbol("X", htf, ltf, strong, atr_period=14) is not None
    too_weak = SCREENER_CFG.model_copy(update={"min_htf_ema_gap_atr": 100.0})
    assert screen_symbol("X", htf, ltf, too_weak, atr_period=14) is None
    stretched = SCREENER_CFG.model_copy(update={"max_close_to_htf_ema_atr": 2.2})
    assert screen_symbol("X", htf, ltf, stretched, atr_period=14) is None


def test_ltf_below_ema20_but_above_ema50_passes_alignment():
    # 2026-12-20: EMA20 no longer gates the LTF — a pullback under EMA20 that
    # holds above EMA50 is exactly where a setup forms.
    from toolkit.indicators import ema

    htf = _trending_df()
    ltf = _trending_df()
    ltf.loc[ltf.index[-4:], "close"] = [210.0, 205.0, 203.0, 202.0]
    ltf["high"], ltf["low"] = ltf["close"] + 0.5, ltf["close"] - 0.5
    fast, slow = ema(ltf["close"], 20).iloc[-1], ema(ltf["close"], 50).iloc[-1]
    assert slow < ltf["close"].iloc[-1] < fast
    aligned_cfg = SCREENER_CFG.model_copy(update={"require_ltf_alignment": True})
    assert screen_symbol("X", htf, ltf, aligned_cfg, atr_period=14) is not None
