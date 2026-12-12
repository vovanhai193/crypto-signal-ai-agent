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


# NOTE: max_distance_to_ema_atr is 10.0 here (not config.yaml's production 1.5) — see
# ledger "Task 5: Ruling" for why: a pure linear-ramp fixture with no pullback sits
# ~6.33 ATR units from its own EMA(20) in steady state, a property of this synthetic
# fixture, not of the (unchanged) screening algorithm or its production threshold.
SCREENER_CFG = ScreenerConfig(
    require_htf_trend=True, min_atr_pct=0.01, max_atr_pct=50.0,
    max_distance_to_ema_atr=10.0, ema_fast=20, ema_slow=50,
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
    # Final review, Important #13: test_extreme_volatility_rejected trips
    # the atr_pct gate first, so screener.py's max_distance_to_ema_atr
    # rejection branch was never exercised by any test. Use the fixture's
    # own numbers (see ledger "Task 5: Ruling" — distance ~6.33 at the
    # default ema_fast=20) against the real production threshold (1.5,
    # config.yaml's actual default) to prove the branch rejects.
    htf = _trending_df()
    ltf = _trending_df()
    tight_cfg = SCREENER_CFG.model_copy(update={"max_distance_to_ema_atr": 1.5})
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, tight_cfg, atr_period=14)
    assert result is None
