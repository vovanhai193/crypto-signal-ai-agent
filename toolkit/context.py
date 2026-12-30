"""What surrounds a setup: the coin's 24h volume and change, its D1 trend, Bitcoin, the whole market, the
coin against Bitcoin, funding and open interest. Facts for the trader and for
later statistics: nothing here blocks a setup or adds to its score
(docs/research/wave-pullback.md). A part Binance does not answer for is None."""

from __future__ import annotations

import sys
import time
from typing import Callable

import pandas as pd

from shared.config import AppConfig
from toolkit.filters import oi_change
from toolkit.htf_zones import d1_zone_facts
from toolkit.indicators import ema

BTC = "BTC/USDT:USDT"
_MARKET_SECONDS = 300  # the market is the same for every coin of a run
_market: dict = {}     # {"at": time, "value": ...}


def _side(direction: str, move: float) -> str:
    return "with" if (move > 0) == (direction == "LONG") else "against"


def activity_context(ticker: dict | None, d1: pd.DataFrame | None, cfg: AppConfig) -> dict | None:
    """The coin's last 24h: its change, its volume in USDT, and that volume
    against the average of the closed days before (None with too few days)."""
    change, volume = (ticker or {}).get("percentage"), (ticker or {}).get("quoteVolume")
    if change is None or not volume:
        return None
    p, ratio = cfg.context, None
    if d1 is not None and len(d1) >= p.volume_days:
        usual = float((d1["volume"] * d1["close"]).tail(p.volume_days).mean())
        ratio = round(float(volume) / usual, 2) if usual > 0 else None
    label = "unknown" if ratio is None else "high" if ratio >= p.volume_high else "low" if ratio <= p.volume_low else "normal"
    return {"label": label, "change_24h": round(float(change), 2), "volume_24h": float(volume), "vs_usual": ratio, "days": p.volume_days}


def d1_context(d1: pd.DataFrame | None, direction: str, entry: float, cfg: AppConfig) -> dict | None:
    """The last closed day against its EMA, and whether entry is at a strong D1 zone against the trade."""
    period = cfg.context.d1_ema
    if d1 is None or len(d1) < period:
        return None
    move = float(d1["close"].iloc[-1] - ema(d1["close"], period).iloc[-1])
    return {"label": _side(direction, move), "up": move > 0,
            "at_zone": d1_zone_facts(d1, direction, entry, cfg.d1_zones, cfg.risk.atr_period)["blocked"]}


def btc_context(h4: pd.DataFrame | None, direction: str, cfg: AppConfig) -> dict | None:
    """Bitcoin's H4 trend by the two EMAs of wave-pullback."""
    if h4 is None or len(h4) < cfg.wave.ema_slow:
        return None
    move = float(ema(h4["close"], cfg.wave.ema_fast).iloc[-1] - ema(h4["close"], cfg.wave.ema_slow).iloc[-1])
    return {"label": _side(direction, move), "up": move > 0}


def market_moves(tickers: dict, markets: dict, cfg: AppConfig) -> dict[str, float]:
    """24h change, %, of the coins traded most (the same kinds of contract as the universe)."""
    suffix, kinds = f"/{cfg.universe.quote}:{cfg.universe.quote}", set(cfg.universe.underlying_types)
    coins = [(s, t) for s, t in tickers.items() if s.endswith(suffix) and t.get("percentage") is not None
             and (not kinds or ((markets.get(s) or {}).get("info") or {}).get("underlyingType") in kinds)]
    coins.sort(key=lambda x: -(x[1].get("quoteVolume") or 0))
    return {s: float(t["percentage"]) for s, t in coins[:cfg.context.market_coins]}


def market_context(moves: dict[str, float], direction: str, cfg: AppConfig) -> dict | None:
    if not moves:
        return None
    up = sum(m > 0 for m in moves.values()) / len(moves)
    along, bar = (up if direction == "LONG" else 1 - up), cfg.context.market_with
    return {"label": "with" if along >= bar else "against" if along <= 1 - bar else "mixed", "up_share": round(up, 3)}


def funding_context(rate: float | None, hours: float | None, direction: str, cfg: AppConfig) -> dict | None:
    """Funding as a yearly rate: coins pay it every 1, 4 or 8 hours. `pay` = this side pays."""
    if rate is None or not hours:
        return None
    apr = rate * 24 / hours * 365 * 100
    pays = (rate > 0) == (direction == "LONG")
    return {"label": "normal" if abs(apr) <= cfg.context.funding_apr_max else "pay" if pays else "receive",
            "rate": rate, "hours": hours, "apr": round(apr, 1)}


def oi_context(change: float | None, price_change: float | None, cfg: AppConfig) -> dict | None:
    """Open interest over 4h beside the price: new contracts, or closed ones."""
    if change is None or price_change is None:
        return None
    label = "flat" if abs(change) < cfg.context.oi_flat_pct else "opened" if change > 0 else "closed"
    return {"label": label, "change_4h": round(change, 2), "price_4h": round(price_change, 2)}


def _ask(what: str, fetch: Callable):
    """One missing part must not cost the signal."""
    try:
        return fetch()
    except Exception as e:
        print(f"CẢNH BÁO: bối cảnh thiếu {what}: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def _funding_hours(exchange, symbol: str) -> float:
    """Coins Binance does not list here pay every 8 hours."""
    market = exchange.market(symbol)["id"]
    return next((float(r["fundingIntervalHours"]) for r in exchange.fapiPublicGetFundingInfo() if r["symbol"] == market), 8.0)


def _read_market(exchange, cfg: AppConfig) -> dict:
    from toolkit.binance_client import fetch_ohlcv

    if _market and time.monotonic() - _market["at"] < _MARKET_SECONDS:
        return _market["value"]
    value = {"tickers": _ask("thị trường", lambda: exchange.fetch_tickers()), "markets": getattr(exchange, "markets", None) or {},
             "btc_h4": _ask("BTC", lambda: fetch_ohlcv(exchange, BTC, "4h", 400))}
    if value["tickers"] is not None and value["btc_h4"] is not None:
        _market.update(at=time.monotonic(), value=value)
    return value


def read_context(exchange, symbol: str, direction: str, entry: float, h1: pd.DataFrame, cfg: AppConfig) -> dict | None:
    """Live only: Binance's 24h changes and funding are of this moment. None when it cannot be read at all."""
    return _ask("tất cả", lambda: _read(exchange, symbol, direction, entry, h1, cfg))


def _read(exchange, symbol: str, direction: str, entry: float, h1: pd.DataFrame, cfg: AppConfig) -> dict:
    from toolkit.binance_client import fetch_ohlcv

    market = _read_market(exchange, cfg)
    tickers = market["tickers"] or {}
    btc = btc_context(market["btc_h4"], direction, cfg)
    btc_24h, coin_24h = ((tickers.get(s) or {}).get("percentage") for s in (BTC, symbol))
    if btc is not None:
        btc["change_24h"] = btc_24h
    d1 = _ask("D1", lambda: fetch_ohlcv(exchange, symbol, "1d", cfg.d1_zones.bars))
    funding = _ask("funding", lambda: (exchange.fetch_funding_rate(symbol)["fundingRate"], _funding_hours(exchange, symbol)))
    price_4h = (entry / float(h1["close"].iloc[-5]) - 1) * 100 if len(h1) >= 5 else None
    strength = None
    if btc_24h is not None and coin_24h is not None and symbol != BTC:
        ahead = float(coin_24h) - float(btc_24h)
        strength = {"label": _side(direction, ahead), "ahead_24h": round(ahead, 2)}
    return {
        "activity": activity_context(tickers.get(symbol), d1, cfg),
        "d1": d1_context(d1, direction, entry, cfg),
        "btc": btc,
        "market": market_context(market_moves(tickers, market["markets"], cfg), direction, cfg),
        "strength": strength,
        "funding": funding_context(*(funding or (None, None)), direction, cfg),
        "oi": oi_context((oi_change(exchange, symbol) or {}).get("4h"), price_4h, cfg),
    }
