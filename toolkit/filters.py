"""Filters both methods share (docs/strategies-review.md, "Filter chung"):
volatility band, trading session, crowded futures (funding + open interest).

Facts only (CLAUDE.md rule 3): each returns the measured value, the band it
is compared with, and whether it is inside. SKILL.md decides what to do.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

UTC7 = timezone(timedelta(hours=7))


def volatility(atr_value: float, close: float, band: tuple[float, float]) -> dict:
    """ATR of the H1 frame as % of its close, against `band` (filters.atr_pct_h1)."""
    pct = atr_value / close * 100 if close else float("nan")
    lo, hi = band
    return {"atr_pct_h1": round(pct, 3), "band": [lo, hi], "ok": bool(lo <= pct <= hi)}


def _in(hour: int, window: tuple[int, int]) -> bool:
    start, end = window
    return start <= hour < end if start <= end else hour >= start or hour < end


def session(bar_close_ms: int, prime: tuple[int, int], thin: tuple[int, int]) -> dict:
    """Session of the decision bar's close, by hour in UTC+7 (the windows are
    configured that way, filters.session_*_utc7): "prime", "thin" or "normal"."""
    at = datetime.fromtimestamp(bar_close_ms / 1000, tz=timezone.utc).astimezone(UTC7)
    label = "prime" if _in(at.hour, prime) else "thin" if _in(at.hour, thin) else "normal"
    return {"hour_utc7": at.hour, "label": label, "prime_utc7": list(prime), "thin_utc7": list(thin)}


def crowding(direction: str, funding_rate: float | None, oi_change_4h_pct: float | None, cfg) -> dict:
    """Crowded futures against the trade (docs/strategies-review.md): LONG with
    funding above funding_long_max and open interest up at least oi_up_pct over
    4h; SHORT with funding below funding_short_min and open interest up. None
    of the inputs known -> crowded null."""
    if funding_rate is None or oi_change_4h_pct is None:
        crowded = None
    elif direction == "LONG":
        crowded = funding_rate > cfg.funding_long_max and oi_change_4h_pct >= cfg.oi_up_pct
    else:
        crowded = funding_rate < cfg.funding_short_min and oi_change_4h_pct >= cfg.oi_up_pct
    return {
        "funding_rate": funding_rate, "oi_change_4h_pct": oi_change_4h_pct, "crowded": crowded,
        "funding_long_max": cfg.funding_long_max, "funding_short_min": cfg.funding_short_min,
        "oi_up_pct": cfg.oi_up_pct,
    }


def oi_change(exchange, symbol: str) -> dict | None:
    """Open interest change over the last 1h and 4h, %, from Binance's hourly
    history. None when unavailable."""
    try:
        rows = exchange.fetch_open_interest_history(symbol, "1h", limit=5)
        oi = [float(r["openInterestAmount"]) for r in rows]
        return {"1h": round((oi[-1] / oi[-2] - 1) * 100, 3), "4h": round((oi[-1] / oi[0] - 1) * 100, 3)}
    except Exception:
        return None
