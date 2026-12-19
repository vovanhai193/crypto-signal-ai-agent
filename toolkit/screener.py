"""Deterministic, method-agnostic screener.

Decides whether a symbol is even worth the AI agent's attention this run.
Only excludes — never concludes a trade. Each check is a cheap, generic
filter (trend direction, volatility band, extension from EMA) independent
of whichever trading method (.claude/skills/<method>/SKILL.md) is active.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pandas as pd

from shared.config import AppConfig, ResolvedMethod, ScreenerConfig, load_config
from shared.schemas import Direction
from toolkit.indicators import atr, ema


METHOD = "trend-pullback"


@dataclass(frozen=True)
class Candidate:
    symbol: str
    direction_bias: Direction
    atr_pct: float
    distance_to_ema_atr: float


def screen_symbol(
    symbol: str,
    htf_df: pd.DataFrame,
    ltf_df: pd.DataFrame,
    screener_cfg: ScreenerConfig,
    atr_period: int,
) -> Candidate | None:
    htf_close = htf_df["close"]
    htf_ema_fast = ema(htf_close, screener_cfg.ema_fast).iloc[-1]
    htf_ema_slow = ema(htf_close, screener_cfg.ema_slow).iloc[-1]
    htf_last_close = htf_close.iloc[-1]

    if htf_last_close > htf_ema_fast > htf_ema_slow:
        direction_bias = Direction.LONG
    elif htf_last_close < htf_ema_fast < htf_ema_slow:
        direction_bias = Direction.SHORT
    elif screener_cfg.require_htf_trend:
        return None
    else:
        return None

    if screener_cfg.min_htf_ema_gap_atr is not None or screener_cfg.max_close_to_htf_ema_atr is not None:
        htf_atr = atr(htf_df, atr_period).iloc[-1]
        sign = 1 if direction_bias == Direction.LONG else -1
        gap = sign * (htf_ema_fast - htf_ema_slow) / htf_atr
        if screener_cfg.min_htf_ema_gap_atr is not None and gap < screener_cfg.min_htf_ema_gap_atr:
            return None
        stretch = sign * (ltf_df["close"].iloc[-1] - htf_ema_fast) / htf_atr
        if screener_cfg.max_close_to_htf_ema_atr is not None and stretch > screener_cfg.max_close_to_htf_ema_atr:
            return None

    ltf_close = ltf_df["close"]
    ltf_last_close = ltf_close.iloc[-1]
    ltf_atr = atr(ltf_df, atr_period).iloc[-1]

    atr_pct = ltf_atr / ltf_last_close * 100
    if atr_pct < screener_cfg.min_atr_pct or atr_pct > screener_cfg.max_atr_pct:
        return None

    # LTF side (2026-12-20): only a close beyond the LTF EMA50 — EMA20 no
    # longer gates. Distance is to the EMA50 too: a cheap "has it pulled back"
    # filter; the setup zone itself is the snapshot's job.
    ltf_ema_slow = ema(ltf_close, screener_cfg.ema_slow).iloc[-1]
    if screener_cfg.require_ltf_alignment:
        if direction_bias == Direction.LONG:
            aligned = ltf_last_close > ltf_ema_slow
        else:
            aligned = ltf_last_close < ltf_ema_slow
        if not aligned:
            return None

    distance_to_ema_atr = abs(ltf_last_close - ltf_ema_slow) / ltf_atr
    if distance_to_ema_atr > screener_cfg.max_distance_to_ema_atr:
        return None

    return Candidate(
        symbol=symbol,
        direction_bias=direction_bias,
        atr_pct=atr_pct,
        distance_to_ema_atr=distance_to_ema_atr,
    )


def rank_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """Closest to the LTF ema_slow (in ATR units) first — so the
    max_candidates_per_run cap keeps the freshest pullbacks instead of
    whatever happens to be first in universe (volume) order."""
    return sorted(candidates, key=lambda c: c.distance_to_ema_atr)


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None) -> list[Candidate]:
    """CLI glue: resolve the universe and screen every symbol on the method's
    timeframes (toolkit/strategies.py signature). Not unit tested."""
    from toolkit.binance_client import fetch_ohlcv, fetch_top_symbols, make_exchange

    exchange = make_exchange()
    preset = (method or cfg.resolve_method(METHOD)).preset
    symbols = fetch_top_symbols(exchange, cfg.universe)

    candidates: list[Candidate] = []
    for symbol in symbols:
        htf_df = fetch_ohlcv(exchange, symbol, preset.htf, preset.htf_bars)
        ltf_df = fetch_ohlcv(exchange, symbol, preset.ltf, preset.ltf_bars)
        candidate = screen_symbol(symbol, htf_df, ltf_df, cfg.screener, cfg.risk.atr_period)
        if candidate is not None:
            candidates.append(candidate)
    return rank_candidates(candidates)


if __name__ == "__main__":
    app_cfg = load_config()
    results = run_screener(app_cfg)
    print(json.dumps([c.__dict__ for c in results], default=str, indent=2))
