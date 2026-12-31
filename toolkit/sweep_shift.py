"""sweep-shift: price sweeps a large high/low on H1, then an H1 candle closes
beyond the last H1 swing (CHoCH), in the direction the market's mode allows
(docs/research/sweep-shift.md). Facts and price geometry only; the rules in
words are .claude/skills/sweep-shift/SKILL.md.

Everything is computed as a LONG; a SHORT is the same on negated prices. No
state is kept: every run reads the last 48 hours of sweeps again.

  uv run python -m toolkit.sweep_shift screen
  uv run python -m toolkit.sweep_shift snapshot BTC/USDT:USDT
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from shared.config import AppConfig, ResolvedMethod, SweepShiftConfig, load_config
from toolkit import scorecard
from toolkit.indicators import adx, atr, ema

METHOD = "sweep-shift"
BTC = "BTC/USDT:USDT"
H1, H4, DAY = 3_600_000, 14_400_000, 86_400_000
_ATR = 14
_H4_BARS, _D1_BARS = 600, 400      # enough for the EMAs and the ADX to forget where they started
_MIN_H4, _MIN_D1 = 300, 45         # fewer = the coin is too new to be read
_KINDS = ("pool_day", "pool_week", "pool_swing", "pool_d1")  # in the order the trader reads them

REPLAY_NOTE = ("Replay 2020–2026: 18 coin này +0.20 ± 0.07R/lệnh, 50 coin khác +0.16 ± 0.06R; vào ngẫu nhiên cùng chế độ cũng được khoảng một nửa. "
               "Khoảng 55% lệnh không thắng, hơn nửa lãi nằm ở 20 lệnh lớn nhất. Chưa chứng minh có lãi (docs/research/sweep-shift.md).")


@dataclass(frozen=True)
class Trend:
    """H4 trend and D1 strength of one coin, readable at any past moment."""

    h4_close: np.ndarray  # close times, ms
    gap: np.ndarray       # (EMA fast - EMA slow) / ATR
    d1_close: np.ndarray
    adx: np.ndarray

    @classmethod
    def of(cls, h4: pd.DataFrame, d1: pd.DataFrame, p: SweepShiftConfig) -> "Trend":
        if len(h4) < _MIN_H4 or len(d1) < _MIN_D1:
            raise ValueError(f"không đủ nến để đọc xu hướng: {len(h4)} nến H4, {len(d1)} nến D1")
        gap = (ema(h4["close"], p.ema_fast) - ema(h4["close"], p.ema_slow)) / atr(h4, _ATR)
        return cls(_ms(h4) + H4, gap.to_numpy(float), _ms(d1) + DAY, adx(d1, p.adx_period).to_numpy(float))

    def at(self, ts: int) -> tuple[float, float]:
        """(gap, ADX) on the last candles closed by `ts`; NaN before the first."""
        i, j = (int(np.searchsorted(x, ts, side="right")) - 1 for x in (self.h4_close, self.d1_close))
        return float(self.gap[i]) if i >= 0 else np.nan, float(self.adx[j]) if j >= 0 else np.nan


def _ms(df: pd.DataFrame) -> np.ndarray:
    return df["timestamp"].dt.as_unit("ms").astype("int64").to_numpy()


def mode_at(coin: Trend, btc: Trend, side: int, ts: int, p: SweepShiftConfig) -> dict | None:
    """The market's mode for one side when the sweep candle closed; None = stay out."""
    (gap, strength), (btc_gap, btc_strength) = coin.at(ts), btc.at(ts)
    if side * gap > p.trend_min_gap_atr and strength <= p.trend_max_adx and btc_strength <= p.trend_max_adx \
            and side * btc_gap <= p.trend_max_btc_gap_atr:
        label = "trend"
    elif strength < p.sideway_max_adx and abs(gap) < p.sideway_max_gap_atr:
        label = "sideway"
    else:
        return None
    return {"label": label, "gap_atr": round(gap, 2), "d1_adx": round(strength, 1), "btc_gap_atr": round(btc_gap, 2),
            "btc_d1_adx": round(btc_strength, 1)}


def _swing_lows(low: np.ndarray, n: int) -> np.ndarray:
    """Candles whose low is strictly under the `n` on each side."""
    if len(low) < 2 * n + 1:
        return np.array([], dtype=int)
    window = np.lib.stride_tricks.sliding_window_view(low, 2 * n + 1)
    return np.flatnonzero((np.delete(window, n, axis=1) > window[:, [n]]).all(axis=1)) + n


def _pools(h4: pd.DataFrame, d1: pd.DataFrame, side: int, p: SweepShiftConfig) -> list[tuple[float, int, int, str]]:
    """(level, known from, ends at, kind), levels on LONG prices, times in ms."""
    def lows(df: pd.DataFrame) -> np.ndarray:
        return (df["low"] if side > 0 else -df["high"]).to_numpy(float)

    day, day_ts = lows(d1), _ms(d1)
    out = [(low, t + DAY, t + 2 * DAY, "pool_day") for low, t in zip(day, day_ts)]
    monday = (day_ts - 4 * DAY) // (7 * DAY) * (7 * DAY) + 4 * DAY   # epoch day 0 was a Thursday
    for start in np.unique(monday):
        inside = monday == start
        if inside.sum() == 7:
            out.append((day[inside].min(), start + 7 * DAY, start + 14 * DAY, "pool_week"))
    for df, ms, n, bars, kind in ((h4, H4, p.h4_swing, p.h4_pool_bars, "pool_swing"), (d1, DAY, p.d1_swing, p.d1_pool_days, "pool_d1")):
        low, ts = lows(df), _ms(df)
        out += [(low[i], ts[i + n] + ms, ts[i] + (bars + 1) * ms, kind) for i in _swing_lows(low, n)]
    return [(float(level), int(start), int(end), kind) for level, start, end, kind in out]


def _swept(low: np.ndarray, close: np.ndarray, ts: np.ndarray, pools: list, first: int) -> dict[int, list[tuple[float, str]]]:
    """{H1 candle: the pools it swept} from candle `first` on. A close under a
    pool ends it; a wick through it does not."""
    found: dict[int, list[tuple[float, str]]] = {}
    for level, start, end, kind in pools:
        i, j = np.searchsorted(ts, [start, end])
        broken = np.flatnonzero(close[i:j] < level)
        j = i + int(broken[0]) if len(broken) else j
        for k in range(max(i, first), j):
            if low[k] < level:
                found.setdefault(k, []).append((level, kind))
    return found


def _oriented(h1: pd.DataFrame, side: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(high, low, close) on LONG prices."""
    high, low = (h1["high"], h1["low"]) if side > 0 else (-h1["low"], -h1["high"])
    return high.to_numpy(float), low.to_numpy(float), (side * h1["close"]).to_numpy(float)


def _open_sweeps(h4: pd.DataFrame, h1: pd.DataFrame, d1: pd.DataFrame, coin: Trend, btc: Trend, side: int,
                 p: SweepShiftConfig) -> list[tuple[int, list, float, dict]]:
    """(candle, pools, CHoCH level, mode) of every sweep in an allowed mode
    whose level no candle before the last one closed beyond."""
    ts, last = _ms(h1), len(h1) - 1
    high, low, close = _oriented(h1, side)
    peaks = _swing_lows(-high, p.h1_swing)
    out = []
    for k, pools in _swept(low, close, ts, _pools(h4, d1, side, p), max(0, last - p.wait_bars)).items():
        before = peaks[peaks <= k - p.choch_min_bars_ago]
        if not len(before):
            continue
        choch = float(high[before[-1]])
        # The first close beyond it is the signal: an earlier one was this sweep's.
        if (close[k + 1:last] > choch).any():
            continue
        if mode := mode_at(coin, btc, side, int(ts[k]) + H1, p):
            out.append((k, pools, choch, mode))
    return out


def _named(pools: list[tuple[float, str]], side: int) -> tuple[list[str], float]:
    """The kinds of the swept pools and the level of the first kind."""
    kinds = [kind for kind in _KINDS if any(kind == found for _, found in pools)]
    return kinds, side * min(level for level, kind in pools if kind == kinds[0])


def _shift(h4: pd.DataFrame, h1: pd.DataFrame, d1: pd.DataFrame, coin: Trend, btc: Trend, side: int, p: SweepShiftConfig) -> dict | None:
    """The sweep whose CHoCH is the last closed H1 candle, or None."""
    ts, last = _ms(h1), len(h1) - 1
    _, low, close = _oriented(h1, side)
    done = [x for x in _open_sweeps(h4, h1, d1, coin, btc, side, p) if x[0] != last and close[last] > x[2]]
    if not done:
        return None
    k, pools, choch, mode = min(done, key=lambda x: (x[3]["label"] != "trend", x[0]))   # TREND first, then the oldest sweep
    kinds, level = _named(pools, side)
    return {"direction": "LONG" if side > 0 else "SHORT", "mode": mode, "pools": kinds, "pool_level": level,
            "sweep_ts": int(ts[k]) // 1000, "bars_ago": last - k, "choch_level": side * choch, "choch_ts": int(ts[last]) // 1000,
            "extreme": side * float(low[k:].min()), "close": float(h1["close"].iloc[-1]), "atr_h1": float(atr(h1, _ATR).iloc[-1])}


def waiting_shifts(h4: pd.DataFrame, h1: pd.DataFrame, d1: pd.DataFrame, btc: Trend, cfg: AppConfig) -> list[dict]:
    """For /scan: per side, the sweep whose CHoCH level is the nearest of those
    still waiting for an H1 close beyond it."""
    p, out = cfg.sweep_shift, []
    if h1.empty:
        return out
    ts, last, coin = _ms(h1), len(h1) - 1, Trend.of(h4, d1, p)
    for side in (1, -1):
        close = _oriented(h1, side)[2]
        still = [x for x in _open_sweeps(h4, h1, d1, coin, btc, side, p)
                 if (x[0] == last or close[last] <= x[2]) and last - x[0] < p.wait_bars]
        if still:
            k, pools, choch, mode = min(still, key=lambda x: x[2])
            kinds, level = _named(pools, side)
            out.append({"direction": "LONG" if side > 0 else "SHORT", "kind": kinds[0], "pool": level, "level": side * choch,
                        "mode": mode["label"], "sweep_ts": int(ts[k]) // 1000,
                        "until_ts": (int(ts[k]) + (p.wait_bars + 1) * H1) // 1000, "price": float(h1["close"].iloc[-1])})
    return out


def shift_facts(h4: pd.DataFrame, h1: pd.DataFrame, d1: pd.DataFrame, btc: Trend, cfg: AppConfig, price: float | None = None) -> dict | None:
    """The setup of the last closed H1 candle, or None. `price`: what a market
    order gets now (default: that candle's close)."""
    p = cfg.sweep_shift
    coin = Trend.of(h4, d1, p)
    if h1.empty:
        return None
    found = [f for side in (1, -1) if (f := _shift(h4, h1, d1, coin, btc, side, p))]
    if not found:
        return None
    f = min(found, key=lambda x: x["mode"]["label"] != "trend")
    side = 1 if f["direction"] == "LONG" else -1
    f["price"] = f["close"] if price is None else price
    level = f["extreme"] - side * p.sl_buffer_atr * f["atr_h1"]
    distance = max(side * (f["price"] - level), p.min_sl_atr * f["atr_h1"])
    f["stop_loss"], f["sl_atr"] = f["price"] - side * distance, distance / f["atr_h1"]
    f["checks"] = {
        "mode": True, "sweep": True, "choch": True,
        # Not so far that it is another trade, and price is not already past where the stop belongs.
        "stop": bool(distance <= p.max_sl_atr * f["atr_h1"] and side * (f["price"] - level) > 0),
    }
    return f


def _round(price: float) -> float:
    return float(f"{price:.8g}")


def shift_geometry(facts: dict | None, cfg: AppConfig, source: str) -> dict | None:
    if not facts or not all(facts["checks"].values()):
        return None
    entry, stop = facts["price"], facts["stop_loss"]
    return {"direction": facts["direction"], "entry_reference": _round(entry), "entry_source": source, "stop_loss": _round(stop),
            "take_profits": [_round(entry + cfg.sweep_shift.tp_r * (entry - stop))], "rr": cfg.sweep_shift.tp_r,
            "sl_atr": round(facts["sl_atr"], 2), "candle_ts": facts["choch_ts"]}


def computed_setup(snapshot: dict, cfg: AppConfig) -> dict | None:
    """toolkit/strategies.py `setup`."""
    g = snapshot.get("geometry")
    if not g:
        return None
    return {"direction": g["direction"], "entry": g["entry_reference"], "stop_loss": g["stop_loss"],
            "take_profits": g["take_profits"], "candle_ts": g["candle_ts"], "sl_in_range": True,
            "confidence": cfg.sweep_shift.confidence, "invalidation_level": None}


# ------------------------------------------------------------------- reading

def _candles(exchange, symbol: str, timeframe: str, days: int, now: datetime | None) -> pd.DataFrame:
    from toolkit.binance_client import fetch_ohlcv_range

    end = now or datetime.now(timezone.utc)
    return fetch_ohlcv_range(exchange, symbol, timeframe, int((end - timedelta(days=days)).timestamp() * 1000),
                             int(end.timestamp() * 1000), now=now)


def _big(exchange, symbol: str, now: datetime | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    return _candles(exchange, symbol, "4h", _H4_BARS // 6, now), _candles(exchange, symbol, "1d", _D1_BARS, now)


def read_btc(exchange, cfg: AppConfig, now: datetime | None = None) -> Trend:
    return Trend.of(*_big(exchange, BTC, now), cfg.sweep_shift)


def _read(exchange, symbol: str, btc: Trend, cfg: AppConfig, now: datetime | None, price: float | None = None,
          waiting: list | None = None) -> dict | None:
    """`waiting`: filled with waiting_shifts, from the same candles."""
    h4, d1 = _big(exchange, symbol, now)
    # A D1 pool lives 60 days and dies by an H1 close: all of them are needed.
    p = cfg.sweep_shift
    h1 = _candles(exchange, symbol, "1h", p.d1_pool_days + p.wait_bars // 24 + 3, now)
    if waiting is not None:
        waiting += waiting_shifts(h4, h1, d1, btc, cfg)
    return shift_facts(h4, h1, d1, btc, cfg, price)


@dataclass(frozen=True)
class ShiftCandidate:
    symbol: str
    direction: str
    mode: str


def run_screener(cfg: AppConfig, method: ResolvedMethod | None = None, now: datetime | None = None,
                 seen: list[dict] | None = None) -> list[ShiftCandidate]:
    """The coins of `sweep_shift.symbols` with a setup on the last closed H1
    candle, TREND first. `seen`: gets every coin read, for /scan."""
    from toolkit.binance_client import make_exchange

    exchange, found, errors = make_exchange(), [], []
    btc = read_btc(exchange, cfg, now)   # every coin needs it: without it there is no run
    symbols = cfg.sweep_shift.symbols
    for symbol in symbols:
        waiting: list[dict] | None = None if seen is None else []
        try:
            f = _read(exchange, symbol, btc, cfg, now, waiting=waiting)
        except Exception as e:
            # "LỖI" at the start of a line is what scripts/monitor.py counts.
            print(f"LỖI khi đọc nến của {symbol}: {type(e).__name__}: {e} — bỏ qua coin này lượt này.")
            errors.append(e)
            continue
        if seen is not None:
            seen.append({"symbol": symbol, "sweep_shift": f, "waiting": waiting})
        if f and f["checks"]["stop"]:
            found.append(ShiftCandidate(symbol, f["direction"], f["mode"]["label"]))
    if errors and len(errors) == len(symbols):
        raise errors[-1]    # Binance unreachable is not "no candidate"
    return sorted(found, key=lambda x: x.mode != "trend")


def build_snapshot(exchange, symbol: str, cfg: AppConfig, method: ResolvedMethod | None = None,
                   now: datetime | None = None, waiting: list | None = None) -> dict:
    """The sweep-shift data contract (toolkit/strategies.py signature)."""
    method = method or cfg.resolve_method(METHOD)
    price, source = None, "last_close"
    if now is None:  # live: the price the trader would get now, so the service's drift check holds
        try:
            book = exchange.fetch_order_book(symbol, limit=5)
            price, source = (float(book["bids"][0][0]) + float(book["asks"][0][0])) / 2, "orderbook_mid"
        except Exception:
            pass
    facts = _read(exchange, symbol, read_btc(exchange, cfg, now), cfg, now, price, waiting)
    return {
        "symbol": symbol,
        "method": method.name,
        "timeframes": {"htf": method.preset.htf, "ltf": method.preset.ltf},
        "sweep_shift": facts,
        "geometry": shift_geometry(facts, cfg, source),
        # Stored with the signal (scripts/local_run.py), for GET /stats and the Sheet.
        "labels": {"zone_type": "+".join(facts["pools"])} if facts else None,
        "context": {"mode": {**facts["mode"], **{k: facts[k] for k in ("pool_level", "sweep_ts", "choch_level")}}} if facts else None,
        "scorecard": scorecard.sweep_shift(facts),
        "confidence": {"score": cfg.sweep_shift.confidence, "note": "cố định, không xếp hạng lệnh"},
        "replay_note": REPLAY_NOTE,
    }


if __name__ == "__main__":
    app_cfg = load_config()
    if len(sys.argv) >= 2 and sys.argv[1] == "screen":
        for cand in run_screener(app_cfg):
            print(cand)
    elif len(sys.argv) >= 3 and sys.argv[1] == "snapshot":
        from toolkit.binance_client import make_exchange

        print(json.dumps(build_snapshot(make_exchange(), sys.argv[2], app_cfg), indent=2, ensure_ascii=False))
    else:
        raise SystemExit("usage: python -m toolkit.sweep_shift screen | snapshot <symbol>")
