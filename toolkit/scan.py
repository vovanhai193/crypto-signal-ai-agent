"""What a scan saw of one coin, small enough to keep: the numbers behind the
/scan command (service/scan_messages.py words them). Facts only, taken from the
snapshot the agent already built; `checks` are the method's own conditions."""

from __future__ import annotations

from typing import Any

from shared.config import AppConfig
from toolkit.scorecard import zone_names


def trend_view(snapshot: dict, cfg: AppConfig) -> dict[str, Any]:
    htf, ltf = snapshot["timeframes"]["htf"], snapshot["timeframes"]["ltf"]
    geometry, review = snapshot.get("setup_geometry"), snapshot.get("review")
    out: dict[str, Any] = {"symbol": snapshot["symbol"], "direction": None, "candle_ts": ltf["last_closed_ts"]}
    if not geometry or not review:  # H4 points nowhere
        return out | {"h4": {k: htf[k] for k in ("last_close", "ema_fast", "ema_slow")}}
    direction, params = geometry["direction"], geometry["params"]
    zone = geometry.get("setup_zone") or {}
    fib, leg = zone.get("pullback_fib") or {}, geometry.get("pullback_leg") or {}
    touched = next((z for z in zone.get("zones") or [] if z.get("at_reaction")), None)
    candle, trend, filters = review["confirmation"] or {}, review["trend_strength"], review["filters"]
    need_depth = params["min_pullback_fib"]
    deep = None
    if fib.get("trend_extreme") is not None and fib.get("impulse_start") is not None:
        deep = fib["trend_extreme"] - need_depth * (fib["trend_extreme"] - fib["impulse_start"])
    return out | {
        "direction": direction, "price": geometry["entry_reference"], "checks": review["checks"],
        "gap": trend["htf_ema_gap_atr"], "min_gap": trend["min"],
        "stretch": trend["close_to_htf_ema_fast_atr"], "max_stretch": trend["max"],
        "bars": leg.get("bars_since_trend_extreme"), "min_bars": params["min_pullback_bars"],
        "leg_window": params["leg_lookback_bars"],
        "zones": zone_names(zone, direction), "zone": [touched["low"], touched["high"]] if touched else None,
        "to_zone": zone.get("entry_to_zone_atr"), "max_to_zone": params["max_entry_to_zone_atr"],
        "depth": fib.get("pullback_depth"), "min_depth": need_depth, "deep_level": deep,
        "pattern": candle.get("pattern"), "volume": candle.get("volume_ratio"), "min_volume": params["reaction_volume"],
        "beyond_ema50": candle.get("close_beyond_ema_slow"), "ema50": ltf["ema_slow"],
        "to_ema50": round(abs(ltf["last_close"] - ltf["ema_slow"]) / ltf["atr"], 2) if ltf["atr"] else None,
        "max_to_ema50": cfg.screener.max_distance_to_ema_atr,
        "atr_pct": filters["volatility"]["atr_pct_h1"], "atr_band": filters["volatility"]["band"],
        "funding": filters["crowding"]["funding_rate"], "d1_blocked": bool((review.get("d1_zone") or {}).get("blocked")),
    }


def sweep_view(snapshot: dict, cfg: AppConfig) -> dict[str, Any]:
    if "trigger_15m" not in snapshot:  # from the screener: only what it waits for
        return {"symbol": snapshot["symbol"], "direction": None, "waiting": snapshot["waiting"]}
    trigger, review, geometry = snapshot["trigger_15m"], snapshot.get("review"), snapshot.get("sweep_geometry")
    out: dict[str, Any] = {"symbol": snapshot["symbol"], "direction": None, "candle_ts": trigger["last_closed_ts"] // 1000}
    if not review or not geometry:
        return out
    from toolkit.sweep import FRESH_CHOCH_BARS

    choch, bar = trigger["choch"] or {}, 15 * 60 * 1000
    at = choch.get("confirm_bar_ts")
    return out | {
        "direction": review["direction"], "price": geometry["entry_reference"], "checks": review["checks"],
        "pool": review["sweep"]["pool"], "kind": review["sweep"]["kind"], "extreme": review["sweep"]["extreme"],
        "choch_level": review["choch_level"], "turned": bool(choch.get("confirmed")),
        "fresh": at is not None and at > trigger["last_closed_ts"] - FRESH_CHOCH_BARS * bar,
        "volume": review["sweep_quality"].get("rel_volume"), "min_volume": cfg.liquidity.min_sweep_volume,
        "confidence": review["confidence"]["score"], "min_confidence": cfg.liquidity.min_confidence,
    }


def wave_view(snapshot: dict, cfg: AppConfig) -> dict[str, Any]:
    """`listed`: the method reads only the coins of `wave.symbols`."""
    f, p = snapshot.get("wave_pullback"), cfg.wave
    out: dict[str, Any] = {"symbol": snapshot["symbol"], "direction": None, "listed": snapshot["symbol"] in p.symbols}
    if not f:
        return out
    wave, candle = f["wave"], f["reaction"] or {}
    deep = wave and wave["top"] - p.min_depth * (wave["top"] - wave["old_low"])
    return out | {
        "direction": f["direction"], "candle_ts": f["candle_ts"], "price": f["price"], "checks": f["checks"],
        "gap": f["ema_gap_atr"], "min_gap": p.min_ema_gap_atr, "old_low": wave and wave["old_low"],
        "depth": wave and wave["depth"], "min_depth": p.min_depth, "deep_level": deep,
        "delta": candle.get("delta"), "min_delta": p.min_delta, "volume": candle.get("volume_ratio"), "min_volume": p.min_volume,
        "zones": list(f["zones"]) if f["zone"] else None, "ema_fast": f["ema_fast"],
        "d1_adx": f["d1_adx"], "max_d1_adx": p.max_d1_adx,
    }


def shift_view(snapshot: dict, cfg: AppConfig) -> dict[str, Any]:
    """`waiting`: from the screener, else added by scan_coin."""
    f = snapshot["sweep_shift"]
    out: dict[str, Any] = {"symbol": snapshot["symbol"], "direction": None}
    if "waiting" in snapshot:
        out["waiting"] = snapshot["waiting"]
    if not f:
        return out
    return out | {"direction": f["direction"], "candle_ts": f["choch_ts"], "price": f["price"], "checks": f["checks"],
                  "kind": f["pools"][0], "pool": f["pool_level"], "choch_level": f["choch_level"], "mode": f["mode"]["label"]}


def find_symbol(coin: str, markets) -> str | None:
    """"sol", "SOLUSDT", "SOL/USDT:USDT" or "pepe" (1000PEPE) -> the ccxt symbol."""
    base = coin.strip().upper().split("/")[0]
    names = [base] + ([base[:-4]] if base.endswith("USDT") else [])
    for name in [n for n in names if n] + [f"1000{n}" for n in names if n]:
        if f"{name}/USDT:USDT" in markets:
            return f"{name}/USDT:USDT"
    return None


def scan_coin(coin: str) -> dict | None:
    """One coin read right now for every method that has a view: `{"symbol",
    "views": {method: view}}`, a method that could not be read left out. None:
    Binance futures has no such coin."""
    import logging

    from shared.config import load_config
    from toolkit.binance_client import make_exchange
    from toolkit.strategies import STRATEGIES

    cfg, exchange = load_config(), make_exchange()
    exchange.timeout = 8000  # ms: someone is waiting for the answer
    symbol = find_symbol(coin, exchange.load_markets())
    if symbol is None:
        return None
    views = {}
    for name, strategy in STRATEGIES.items():
        if strategy.scan is None or name not in cfg.method.methods:
            continue
        if not strategy.reads(symbol, cfg):
            views[name] = {"symbol": symbol, "direction": None, "listed": False}
            continue
        try:
            waiting: list[dict] = []
            snapshot = strategy.build_snapshot(exchange, symbol, cfg, cfg.resolve_method(name), waiting=waiting)
            views[name] = strategy.scan_view(snapshot, cfg) | ({"waiting": waiting} if strategy.waits else {})
        except Exception as exc:  # noqa: BLE001 — a young coin may lack candles for one method
            logging.getLogger(__name__).warning("scan of %s for %s failed: %r", symbol, name, exc)
    return {"symbol": symbol, "views": views}
