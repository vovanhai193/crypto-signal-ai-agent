"""Facts for the Trade Reviewer (scripts/trade_review.py).

The reviewer is a reasoning agent independent from the scanner SKILLs: it
does not re-check their criteria (no review.checks / scorecard / high_q). It
reads the market across timeframes and perspectives — structure, levels,
liquidity, derivatives positioning, market context, trade geometry, odds —
from the facts here (docs/superpowers/specs/2026-12-19-trade-reviewer-design.md).

Facts only (CLAUDE.md rule 3): nothing here decides; every function returns
measured values. Closed candles only (fetch_ohlcv default). Pure functions
take DataFrames; the `fetch_*` / `*_facts` functions take an `exchange` so
tests never touch the network.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from toolkit.indicators import atr as atr_series
from toolkit.indicators import ema, rsi, swing_highs, swing_lows

ATR_PERIOD = 14
_BREAK_LOOKBACK = 150   # bars searched for the latest break of structure
_SWINGS_SHOWN = 4


def _r(x, nd: int = 4):
    if x is None:
        return None
    x = float(x)
    return None if not np.isfinite(x) else round(x, nd)


def _price(x):
    """Round a price to 6 significant digits (coins span 1e-5 .. 1e5)."""
    if x is None or not np.isfinite(x):
        return None
    return float(f"{float(x):.6g}")


def _swing_points(df: pd.DataFrame, swing: int) -> tuple[list[int], list[int]]:
    """Indices of confirmed swing highs / lows (fractal ±swing bars)."""
    hi = np.flatnonzero(swing_highs(df["high"], swing).to_numpy())
    lo = np.flatnonzero(swing_lows(df["low"], swing).to_numpy())
    return hi.tolist(), lo.tolist()


def _sequence(values: list[float], up: str, down: str) -> list[str]:
    return [up if b > a else down for a, b in zip(values, values[1:])]


def _last_break(df: pd.DataFrame, highs: list[int], lows: list[int], swing: int) -> dict | None:
    """Latest close beyond the latest confirmed swing (a swing at j is known
    from bar j + swing on). Up = close above a swing high, down = below a low."""
    close, high, low = df["close"].to_numpy(), df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    last = None
    hi_ptr = lo_ptr = 0
    cur_hi = cur_lo = None
    for i in range(max(1, n - _BREAK_LOOKBACK), n):
        while hi_ptr < len(highs) and highs[hi_ptr] + swing < i:
            cur_hi = high[highs[hi_ptr]]
            hi_ptr += 1
        while lo_ptr < len(lows) and lows[lo_ptr] + swing < i:
            cur_lo = low[lows[lo_ptr]]
            lo_ptr += 1
        if cur_hi is not None and close[i] > cur_hi >= close[i - 1]:
            last = {"direction": "up", "level": _price(cur_hi), "bars_ago": n - 1 - i}
        if cur_lo is not None and close[i] < cur_lo <= close[i - 1]:
            last = {"direction": "down", "level": _price(cur_lo), "bars_ago": n - 1 - i}
    return last


def _ema_fact(close: pd.Series, period: int, atr_now: float) -> dict | None:
    if len(close) < period:
        return None
    e = ema(close, period)
    slope_ref = e.iloc[-11] if len(e) > 10 else e.iloc[0]
    return {
        "value": _price(e.iloc[-1]),
        "dist_atr": _r((close.iloc[-1] - e.iloc[-1]) / atr_now, 2),
        "slope_pct_10": _r((e.iloc[-1] / slope_ref - 1) * 100, 3),
    }


def timeframe_view(df: pd.DataFrame, swing: int) -> dict:
    """One timeframe, as a trader would read it: trend (EMA 20/50/200 position
    and slope), momentum (RSI), volatility (ATR and its percentile), structure
    (last swings, HH/HL/LH/LL sequence, latest break), where price sits in its
    50-bar range, and relative volume."""
    close = df["close"]
    a = atr_series(df, ATR_PERIOD)
    atr_now = float(a.iloc[-1])
    hist = a.dropna().iloc[-200:]
    highs, lows = _swing_points(df, swing)
    n = len(df)
    hi_vals = [float(df["high"].iloc[i]) for i in highs[-_SWINGS_SHOWN:]]
    lo_vals = [float(df["low"].iloc[i]) for i in lows[-_SWINGS_SHOWN:]]
    window = df.iloc[-50:]
    rng_hi, rng_lo = float(window["high"].max()), float(window["low"].min())
    vol = df["volume"]
    base_vol = vol.iloc[-53:-3].mean() if n > 10 else float("nan")
    return {
        "last_closed": df["timestamp"].iloc[-1].isoformat(),
        "close": _price(close.iloc[-1]),
        "change_pct_10": _r((close.iloc[-1] / close.iloc[max(0, n - 11)] - 1) * 100, 2),
        "ema": {str(p): _ema_fact(close, p, atr_now) for p in (20, 50, 200)},
        "rsi14": _r(rsi(close, 14).iloc[-1], 1),
        "atr": _price(atr_now),
        "atr_pct": _r(atr_now / close.iloc[-1] * 100, 3),
        "atr_percentile": _r((hist <= atr_now).mean() * 100, 0) if len(hist) else None,
        "structure": {
            "swing_highs": [{"price": _price(df["high"].iloc[i]), "bars_ago": n - 1 - i}
                            for i in highs[-_SWINGS_SHOWN:]],
            "swing_lows": [{"price": _price(df["low"].iloc[i]), "bars_ago": n - 1 - i}
                           for i in lows[-_SWINGS_SHOWN:]],
            "highs_sequence": _sequence(hi_vals, "HH", "LH"),
            "lows_sequence": _sequence(lo_vals, "HL", "LL"),
            "last_break": _last_break(df, highs, lows, swing),
        },
        "range_50": {"high": _price(rng_hi), "low": _price(rng_lo)},
        "range_position_50": _r((close.iloc[-1] - rng_lo) / (rng_hi - rng_lo), 3) if rng_hi > rng_lo else None,
        "rel_volume_3": _r(vol.iloc[-3:].mean() / base_vol, 2) if base_vol and base_vol > 0 else None,
    }


def key_levels(frames: dict[str, pd.DataFrame], price: float, atr: float, swing: int,
               merge_atr: float, count: int = 5) -> dict:
    """Swing highs and lows of every frame, grouped into zones no wider than
    merge_atr × atr: its mean price, how many swings formed it
    and on which timeframes. Nearest `count` above and below `price`."""
    points: list[tuple[float, str]] = []
    for tf, df in frames.items():
        highs, lows = _swing_points(df, swing)
        points += [(float(df["high"].iloc[i]), tf) for i in highs]
        points += [(float(df["low"].iloc[i]), tf) for i in lows]
    points.sort()
    clusters: list[list[tuple[float, str]]] = []
    for p, tf in points:
        if clusters and p - clusters[-1][0][0] <= merge_atr * atr:  # zone width, not a chain
            clusters[-1].append((p, tf))
        else:
            clusters.append([(p, tf)])

    def fact(c):
        level = float(np.mean([p for p, _ in c]))
        return {
            "price": _price(level),
            "touches": len(c),
            "timeframes": sorted({tf for _, tf in c}, key=list(frames).index),
            "dist_pct": _r((level - price) / price * 100, 3),
            "dist_atr": _r((level - price) / atr, 2),
        }

    levels = [fact(c) for c in clusters]
    above = sorted((lv for lv in levels if lv["price"] > price), key=lambda lv: lv["price"])
    below = sorted((lv for lv in levels if lv["price"] <= price), key=lambda lv: -lv["price"])
    return {"above": above[:count], "below": below[:count]}


def period_levels(d1: pd.DataFrame) -> dict:
    """Previous day's and previous full week's high/low (UTC), from closed
    daily candles: the last closed day is "yesterday"."""
    last = d1.iloc[-1]
    today = last["timestamp"].normalize() + timedelta(days=1)
    week_start = today - timedelta(days=today.weekday())
    prev = d1[(d1["timestamp"] >= week_start - timedelta(days=7)) & (d1["timestamp"] < week_start)]
    return {
        "prev_day_high": _price(last["high"]),
        "prev_day_low": _price(last["low"]),
        "prev_week_high": _price(prev["high"].max()) if len(prev) else None,
        "prev_week_low": _price(prev["low"].min()) if len(prev) else None,
    }


def trade_geometry(trade: dict, atrs: dict[str, float], levels: dict, live_price: float | None,
                   near_sl_atr: float = 0.5) -> dict:
    """The proposed trade measured against the market: stop and targets in
    ATR of each timeframe, the zones standing between entry and the last
    target (in R from entry), zones between entry and stop or just beyond it
    (within near_sl_atr × the lowest-timeframe ATR), live price in R."""
    sign = 1 if trade["direction"] == "LONG" else -1
    entry, sl = float(trade["entry"]), float(trade["stop_loss"])
    tps = [float(t) for t in trade["take_profits"]]
    risk = abs(entry - sl)

    def r_of(px: float) -> float:
        return _r((px - entry) * sign / risk, 2)

    all_levels = list(levels.get("above", [])) + list(levels.get("below", []))
    last_tp = tps[-1]
    obstacles = sorted(
        (dict(lv, r=r_of(lv["price"])) for lv in all_levels
         if 0 < (lv["price"] - entry) * sign < (last_tp - entry) * sign),
        key=lambda lv: lv["r"],
    )
    fine_atr = atrs[list(atrs)[-1]] if atrs else 0.0
    near_sl = []
    for lv in all_levels:
        beyond = (sl - lv["price"]) * sign  # > 0: past the stop
        if 0 < (entry - lv["price"]) * sign <= risk:
            near_sl.append(dict(lv, r=r_of(lv["price"]), side="between_entry_sl"))
        elif 0 < beyond <= near_sl_atr * fine_atr:
            near_sl.append(dict(lv, r=r_of(lv["price"]), side="beyond_sl"))
    return {
        "direction": trade["direction"],
        "risk": _price(risk),
        "risk_pct": _r(risk / entry * 100, 3),
        "sl_atr": {tf: _r(risk / a, 2) for tf, a in atrs.items() if a},
        "targets": [{"price": _price(tp), "r": r_of(tp),
                     "dist_atr": {tf: _r(abs(tp - entry) / a, 2) for tf, a in atrs.items() if a}}
                    for tp in tps],
        "obstacles_to_tp": obstacles,
        "levels_near_sl": near_sl,
        "live": None if live_price is None else {"price": _price(live_price), "r_from_entry": r_of(live_price)},
    }


def equal_levels(df: pd.DataFrame, swing: int, tol_atr: float) -> list[dict]:
    """Equal highs / equal lows — two or more swings within tol_atr × ATR —
    that price has not traded through since the last of them: resting stop
    liquidity. `price` is the outermost swing of the group."""
    a = float(atr_series(df, ATR_PERIOD).iloc[-1])
    highs, lows = _swing_points(df, swing)
    n = len(df)
    out = []
    for side, idx, col in (("high", highs, "high"), ("low", lows, "low")):
        pts = sorted(((float(df[col].iloc[i]), i) for i in idx))
        groups: list[list[tuple[float, int]]] = []
        for p, i in pts:
            if groups and p - groups[-1][0][0] <= tol_atr * a:
                groups[-1].append((p, i))
            else:
                groups.append([(p, i)])
        for g in groups:
            if len(g) < 2:
                continue
            level = max(p for p, _ in g) if side == "high" else min(p for p, _ in g)
            last_i = max(i for _, i in g)
            after = df[col].iloc[last_i + 1:]
            swept = bool((after > level).any()) if side == "high" else bool((after < level).any())
            if swept:
                continue
            out.append({"side": side, "price": _price(level), "count": len(g),
                        "first_bars_ago": n - 1 - min(i for _, i in g), "last_bars_ago": n - 1 - last_i})
    return out


def orderbook_walls(order_book: dict, band_pct: float, top: int = 3) -> dict:
    """Largest resting orders within ±band_pct% of mid, per side, and the
    total quote value inside the band."""
    bids, asks = order_book.get("bids") or [], order_book.get("asks") or []
    if not bids or not asks:
        return {"bids": [], "asks": [], "bid_usd": None, "ask_usd": None, "imbalance": None}
    mid = (bids[0][0] + asks[0][0]) / 2
    band = band_pct / 100

    def side(levels):
        inside = [(px, px * q) for px, q, *_ in levels if abs(px - mid) / mid <= band]
        walls = sorted(inside, key=lambda x: -x[1])[:top]
        return ([{"price": _price(px), "usd": round(usd), "dist_pct": _r((px - mid) / mid * 100, 3)}
                 for px, usd in walls], sum(usd for _, usd in inside))

    bid_walls, bid_usd = side(bids)
    ask_walls, ask_usd = side(asks)
    return {"band_pct": band_pct, "bids": bid_walls, "asks": ask_walls, "bid_usd": round(bid_usd, 2),
            "ask_usd": round(ask_usd, 2), "imbalance": _r(bid_usd / ask_usd, 3) if ask_usd else None}


def setup_odds(m15: pd.DataFrame, trade: dict, horizon_bars: int, paths: int, block: int,
               seed: int = 0) -> dict:
    """Odds that TP1 is touched before the stop within `horizon_bars`, by
    block-bootstrapping the coin's own bars (each bar as open/high/low/close
    relative to the previous close; blocks keep short-term momentum). Stop is
    checked first inside a bar. From trading-skills' trading-odds. Assumes
    the future resembles the sampled past — a fact, not a forecast."""
    c = m15["close"].to_numpy(float)
    rh = m15["high"].to_numpy(float)[1:] / c[:-1]
    rl = m15["low"].to_numpy(float)[1:] / c[:-1]
    rc = c[1:] / c[:-1]
    m = len(rc)
    block = max(1, min(block, m))
    n_blocks = -(-horizon_bars // block)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, m - block + 1, size=(paths, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)).reshape(paths, -1)[:, :horizon_bars]
    entry, sl, tp = float(trade["entry"]), float(trade["stop_loss"]), float(trade["take_profits"][0])
    cum = np.cumprod(rc[idx], axis=1)
    prev = np.concatenate([np.ones((paths, 1)), cum[:, :-1]], axis=1) * entry
    hi, lo = prev * rh[idx], prev * rl[idx]
    if trade["direction"] == "LONG":
        sl_hit, tp_hit = lo <= sl, hi >= tp
    else:
        sl_hit, tp_hit = hi >= sl, lo <= tp
    never = horizon_bars + 1
    first_sl = np.where(sl_hit.any(axis=1), sl_hit.argmax(axis=1), never)
    first_tp = np.where(tp_hit.any(axis=1), tp_hit.argmax(axis=1), never)
    tp_first = (first_tp < first_sl).mean()
    sl_first = ((first_sl <= first_tp) & (first_sl < never)).mean()
    rr = abs(tp - entry) / abs(entry - sl)
    return {
        "target": _price(tp),
        "rr": _r(rr, 2),
        "horizon_bars_15m": horizon_bars,
        "paths": paths,
        "p_tp_first": _r(tp_first, 3),
        "p_sl_first": _r(sl_first, 3),
        "p_neither": _r(1 - tp_first - sl_first, 3),
        "breakeven_winrate": _r(1 / (1 + rr), 3),
    }


def return_correlation(a: pd.Series, b: pd.Series) -> dict:
    """Correlation and beta of a's log returns on b's (same index)."""
    ra, rb = np.log(a).diff().dropna(), np.log(b).diff().dropna()
    ra, rb = ra.align(rb, join="inner")
    if len(ra) < 10 or rb.var() == 0:
        return {"corr": None, "beta": None, "bars": len(ra)}
    return {"corr": _r(ra.corr(rb), 3), "beta": _r(ra.cov(rb) / rb.var(), 3), "bars": len(ra)}


# ---------------------------------------------------------------- with exchange

def fetch_frames(exchange, symbol: str, timeframes: list[str], bars: int) -> dict[str, pd.DataFrame]:
    from toolkit.binance_client import fetch_ohlcv

    return {tf: fetch_ohlcv(exchange, symbol, tf, bars) for tf in timeframes}


def mtf_facts(frames: dict[str, pd.DataFrame], swing: int) -> dict:
    return {tf: timeframe_view(df, swing) for tf, df in frames.items()}


def levels_facts(frames: dict[str, pd.DataFrame], cfg) -> dict:
    """Zones from the higher frames (all but the finest), merged on the 4h ATR
    when present, plus previous day/week high/low."""
    rc = cfg.reviewer
    tfs = list(frames)
    htf = {tf: frames[tf] for tf in tfs[:-1]} or frames
    ref = frames.get("4h", frames[tfs[0]])
    a = float(atr_series(ref, ATR_PERIOD).iloc[-1])
    price = float(frames[tfs[-1]]["close"].iloc[-1])
    out = key_levels(htf, price, a, rc.swing, rc.level_merge_atr)
    out["merge_atr_ref"] = {"timeframe": "4h" if "4h" in frames else tfs[0], "atr": _price(a)}
    if "1d" in frames:
        out["period"] = period_levels(frames["1d"])
    return out


def live_price(exchange, symbol: str) -> float | None:
    try:
        t = exchange.fetch_ticker(symbol)
        return float(t.get("last") or t.get("close"))
    except Exception:
        return None


def derivatives_facts(exchange, symbol: str) -> dict:
    """Funding, open interest, account long/short ratio, taker buy/sell —
    Binance public futures data. Each part null when unavailable."""
    out: dict = {}
    try:
        hist = exchange.fetch_funding_rate_history(symbol, limit=9)
        rates = [float(h["fundingRate"]) for h in hist]
        out["funding"] = {"last": rates[-1], "avg_3d": _r(np.mean(rates), 6),
                          "max_3d": max(rates), "min_3d": min(rates)}
    except Exception:
        out["funding"] = None
    try:
        rows = exchange.fetch_open_interest_history(symbol, "1h", limit=25)
        oi = [float(r["openInterestAmount"]) for r in rows]
        val = rows[-1].get("openInterestValue")
        out["open_interest"] = {
            "change_pct": {"1h": _r((oi[-1] / oi[-2] - 1) * 100, 3), "4h": _r((oi[-1] / oi[-5] - 1) * 100, 3),
                           "24h": _r((oi[-1] / oi[0] - 1) * 100, 3)},
            "value_usd": round(float(val)) if val else None,
        }
    except Exception:
        out["open_interest"] = None
    market_id = None
    try:
        market_id = exchange.market(symbol)["id"]
    except Exception:
        pass

    def ratio(method: str, key: str):
        rows = getattr(exchange, method)({"symbol": market_id, "period": "1h", "limit": 24})
        vals = [float(r[key]) for r in rows]
        return {"last": _r(vals[-1], 3), "24h_ago": _r(vals[0], 3)}

    for name, method, key in (
        ("long_short_accounts", "fapiDataGetGlobalLongShortAccountRatio", "longShortRatio"),
        ("top_trader_positions", "fapiDataGetTopLongShortPositionRatio", "longShortRatio"),
        ("taker_buy_sell", "fapiDataGetTakerlongshortRatio", "buySellRatio"),
    ):
        try:
            out[name] = ratio(method, key) if market_id else None
        except Exception:
            out[name] = None
    return out


def breadth(tickers: dict, quote: str = "USDT") -> dict:
    """Share of USDT-M perpetuals up over 24h, and the median change."""
    suffix = f"/{quote}:{quote}"
    ch = [float(t["percentage"]) for s, t in tickers.items()
          if s.endswith(suffix) and t.get("percentage") is not None]
    if not ch:
        return {"symbols": 0, "pct_up_24h": None, "median_change_24h": None}
    return {"symbols": len(ch), "pct_up_24h": _r(np.mean([c > 0 for c in ch]) * 100, 1),
            "median_change_24h": _r(np.median(ch), 2)}


def market_context_facts(exchange, symbol: str, cfg) -> dict:
    """BTC and ETH on 4h and 1d, the coin's correlation/beta to BTC (1h, 7
    days), relative strength vs BTC, and market breadth."""
    from toolkit.binance_client import fetch_ohlcv

    swing = cfg.reviewer.swing
    out: dict = {}
    for name, sym in (("BTC", "BTC/USDT:USDT"), ("ETH", "ETH/USDT:USDT")):
        try:
            out[name] = {tf: timeframe_view(fetch_ohlcv(exchange, sym, tf, 250), swing) for tf in ("1d", "4h")}
        except Exception as exc:
            out[name] = {"error": str(exc)}
    try:
        coin = fetch_ohlcv(exchange, symbol, "1h", 170).set_index("timestamp")["close"]
        btc = fetch_ohlcv(exchange, "BTC/USDT:USDT", "1h", 170).set_index("timestamp")["close"]
        out["correlation_btc_1h_7d"] = return_correlation(coin, btc)
        coin, btc = coin.align(btc, join="inner")
        out["relative_strength_vs_btc_pct"] = {
            "24h": _r(((coin.iloc[-1] / coin.iloc[-25]) - (btc.iloc[-1] / btc.iloc[-25])) * 100, 2),
            "7d": _r(((coin.iloc[-1] / coin.iloc[0]) - (btc.iloc[-1] / btc.iloc[0])) * 100, 2),
        }
    except Exception as exc:
        out["correlation_btc_1h_7d"] = {"error": str(exc)}
    try:
        out["breadth"] = breadth(exchange.fetch_tickers(), cfg.universe.quote)
    except Exception as exc:
        out["breadth"] = {"error": str(exc)}
    return out
