"""Mechanical (no-LLM) replay of trend-pullback's HARD conditions on real
Binance data, comparing SL/TP geometries. Uses only data closed at bar t
(HTF bars closed by t's close; swing pivots confirmed by t). Outcome scanned
on the next 24 1h bars, SL-first when a bar touches both (conservative).

Usage (deterministic, no LLM, public Binance data only):
  uv run python -m scripts.research.sl_geometry fetch        # cache to $RESEARCH_DIR
  HTF_LB=8 uv run python -m scripts.research.sl_geometry run # -> trades_lb8.pkl
See docs/research/sl-geometry.md for the findings.
"""
import os
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from toolkit.indicators import atr, ema, swing_highs, swing_lows  # noqa: E402

HERE = Path(os.environ.get("RESEARCH_DIR", "/tmp/sl_geometry"))
HERE.mkdir(parents=True, exist_ok=True)
CACHE = HERE / "data.pkl"
N_SYMBOLS = 40
LTF_BARS = 4000          # ~166 days of 1h
HTF_WINDOW = 400         # same as preset htf_bars
EXPIRE = 24
MIN_RR, MAX_RR = 1.5, 10.0
DEDUPE_BARS = 12


def fetch():
    import ccxt
    ex = ccxt.binanceusdm({"enableRateLimit": True})
    markets = ex.load_markets()
    tickers = ex.fetch_tickers()
    rows = []
    for sym, t in tickers.items():
        m = markets.get(sym)
        if not m or not sym.endswith("/USDT:USDT") or m.get("info", {}).get("underlyingType") != "COIN":
            continue
        if m.get("info", {}).get("contractType") != "PERPETUAL":
            continue
        rows.append((sym, t.get("quoteVolume") or 0))
    rows.sort(key=lambda r: -r[1])
    symbols = [s for s, v in rows if v >= 50e6][:N_SYMBOLS]
    now_ms = ex.milliseconds()

    def pull(sym, tf, bars, tf_ms):
        since = now_ms - bars * tf_ms
        out = []
        while since < now_ms:
            chunk = ex.fetch_ohlcv(sym, tf, since=since, limit=1500)
            if not chunk:
                break
            out += chunk
            since = chunk[-1][0] + tf_ms
        df = pd.DataFrame(out, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
        df = df[df["ts"] + tf_ms <= now_ms].reset_index(drop=True)  # closed only
        return df

    data = {}
    for s in symbols:
        try:
            ltf = pull(s, "1h", LTF_BARS, 3_600_000)
            htf = pull(s, "4h", LTF_BARS // 4 + HTF_WINDOW + 10, 14_400_000)
            data[s] = (ltf, htf)
            print(s, len(ltf), len(htf), flush=True)
        except Exception as e:  # noqa: BLE001
            print("skip", s, e)
    CACHE.write_bytes(pickle.dumps(data))


def htf_levels_factory(htf):
    """Return f(k_closed, ref, side) -> nearest-first swing levels available
    when HTF bar k_closed is the last closed one (pivot i usable iff i+5<=k)."""
    import os
    LB = int(os.environ.get("HTF_LB", "5"))
    hi_mask = swing_highs(htf["high"], LB).to_numpy()
    lo_mask = swing_lows(htf["low"], LB).to_numpy()
    highs = htf["high"].to_numpy()
    lows = htf["low"].to_numpy()
    hi_idx = np.flatnonzero(hi_mask)
    lo_idx = np.flatnonzero(lo_mask)

    def levels(k, ref, side, count=3):
        lo_bound = k - HTF_WINDOW + 1
        if side == "above":
            idx = hi_idx[(hi_idx + LB <= k) & (hi_idx >= lo_bound)]
            lv = sorted({float(highs[i]) for i in idx if highs[i] > ref})
        else:
            idx = lo_idx[(lo_idx + LB <= k) & (lo_idx >= lo_bound)]
            lv = sorted({float(lows[i]) for i in idx if lows[i] < ref}, reverse=True)
        return lv[:count]
    return levels


def simulate(direction, entry, sl, target, hi, lo, cl, start, be_at=None):
    """Return (R, mfe_R, mae_R, hit) over bars start..start+EXPIRE-1.
    target None = just measure MFE/MAE till SL or expiry. be_at: move SL to
    entry once price reaches be_at R (checked after the bar, conservative)."""
    risk = abs(entry - sl)
    sgn = 1 if direction == "LONG" else -1
    mfe = mae = 0.0
    cur_sl = sl
    end = min(start + EXPIRE, len(cl))
    if end - start < EXPIRE:
        return None
    for j in range(start, end):
        fav = (hi[j] - entry) / risk if sgn > 0 else (entry - lo[j]) / risk
        adv = (entry - lo[j]) / risk if sgn > 0 else (hi[j] - entry) / risk
        sl_hit = lo[j] <= cur_sl if sgn > 0 else hi[j] >= cur_sl
        if sl_hit:
            mae = max(mae, adv)
            r = (cur_sl - entry) / risk * sgn
            return r, mfe, mae, "SL" if r < 0 else "BE"
        mfe = max(mfe, fav)
        mae = max(mae, adv)
        if target is not None:
            tp_hit = hi[j] >= target if sgn > 0 else lo[j] <= target
            if tp_hit:
                return abs(target - entry) / risk, mfe, mae, "TP"
        if be_at is not None and mfe >= be_at:
            cur_sl = entry
    r = (cl[end - 1] - entry) / risk * sgn
    return r, mfe, mae, "EXP"


def sl_candidates(direction, t, hi, lo, a, entry):
    """SL price per method (before range filter). Buffer variants included."""
    out = {}
    long = direction == "LONG"
    ext = (lambda s, e: lo[s:e].min()) if long else (lambda s, e: hi[s:e].max())
    sgn = -1 if long else 1
    for n in (5, 10, 20):
        for b in (0.2, 0.4, 0.6):
            out[f"range{n}+{b}"] = ext(t - n + 1, t + 1) + sgn * b * a
    # pullback leg: from the trend extreme (peak for LONG) of last 30 bars to t
    for W in (20, 30, 50):
        win = slice(t - W + 1, t + 1)
        peak = (np.argmax(hi[win]) if long else np.argmin(lo[win])) + t - W + 1
        if peak < t:
            for b in (0.4, 0.5, 0.6):
                out[f"leg{W}+{b}"] = ext(peak, t + 1) + sgn * b * a
    # most recent confirmed LTF pivot (lookback 3) on the protective side
    for j in range(t - 3, t - 40, -1):
        seg = lo[j - 3:j + 4] if long else hi[j - 3:j + 4]
        v = lo[j] if long else hi[j]
        if (v == seg.min() if long else v == seg.max()) and ((v < entry) if long else (v > entry)):
            for b in (0.2, 0.4):
                out[f"pivot3+{b}"] = v + sgn * b * a
            break
    for k in (1.0, 1.5, 2.0):
        out[f"atr{k}"] = entry + sgn * k * a
    return out


def run():
    data = pickle.loads(CACHE.read_bytes())
    trades = []
    n_setups = 0
    for sym, (ltf, htf) in data.items():
        cl = ltf["close"].to_numpy(); hi = ltf["high"].to_numpy(); lo = ltf["low"].to_numpy()
        e20 = ema(ltf["close"], 20).to_numpy(); e50 = ema(ltf["close"], 50).to_numpy()
        a14 = atr(ltf, 14).to_numpy()
        h_close = htf["close"].to_numpy()
        h_e20 = ema(htf["close"], 20).to_numpy(); h_e50 = ema(htf["close"], 50).to_numpy()
        h_atr = atr(htf, 14).to_numpy()
        h_end = (htf["ts"] + 14_400_000).to_numpy()  # close time
        l_end = (ltf["ts"] + 3_600_000).to_numpy()
        levels = htf_levels_factory(htf)
        last_setup = -10**9
        for t in range(200, len(cl) - EXPIRE):
            k = np.searchsorted(h_end, l_end[t], side="right") - 1  # last HTF closed by t's close
            if k < HTF_WINDOW // 2:
                continue
            a = a14[t]
            if not np.isfinite(a) or a <= 0:
                continue
            # screener-ish: atr% within 0.8..8
            if not (0.8 <= a / cl[t] * 100 <= 8):
                continue
            if h_close[k] > h_e20[k] > h_e50[k]:
                d = "LONG"
            elif h_close[k] < h_e20[k] < h_e50[k]:
                d = "SHORT"
            else:
                continue
            if abs(h_e20[k] - h_e50[k]) < 0.5 * h_atr[k]:
                continue
            long = d == "LONG"
            if long and not (cl[t] > h_e50[k]) or (not long and not (cl[t] < h_e50[k])):
                continue
            if long and not (cl[t] > e20[t] > e50[t]):
                continue
            if not long and not (cl[t] < e20[t] < e50[t]):
                continue
            if abs(cl[t] - e20[t]) > 1.0 * a:
                continue
            zlo, zhi = min(e20[t], e50[t]) , max(e20[t], e50[t])
            touched = any(
                (lo[j] <= zhi + 0.25 * a and hi[j] >= zlo - 0.25 * a) for j in range(t - 9, t + 1)
            )
            if not touched:
                continue
            if t - last_setup < DEDUPE_BARS:
                continue
            last_setup = t
            n_setups += 1
            entry = cl[t]
            lv = levels(k, entry, "above" if long else "below")
            for name, sl in sl_candidates(d, t, hi, lo, a, entry).items():
                if (long and sl >= entry) or (not long and sl <= entry):
                    continue
                risk = abs(entry - sl)
                sl_atr = risk / a
                in_range = 0.5 <= sl_atr <= 2.5
                rrs = [abs(x - entry) / risk for x in lv]
                rec = dict(sym=sym, t=t, dir=d, sl_m=name, sl_atr=sl_atr, in_range=in_range,
                           rr1=rrs[0] if rrs else np.nan)
                # baseline MFE/MAE (no target)
                m = simulate(d, entry, sl, None, hi, lo, cl, t + 1)
                if m is None:
                    continue
                rec.update(mfe=m[1], mae=m[2], r_none=m[0])
                # current TP rule
                pick = next((i for i, r in enumerate(rrs) if r >= MIN_RR), None)
                if pick is not None and rrs[pick] <= MAX_RR:
                    res = simulate(d, entry, sl, lv[pick], hi, lo, cl, t + 1)
                    rec.update(rule_ok=True, rule_rr=rrs[pick], rule_lvl=pick + 1, rule_r=res[0], rule_hit=res[3])
                    res_be = simulate(d, entry, sl, lv[pick], hi, lo, cl, t + 1, be_at=1.0)
                    rec.update(rule_be_r=res_be[0])
                else:
                    rec.update(rule_ok=False)
                if rrs:
                    res = simulate(d, entry, sl, lv[0], hi, lo, cl, t + 1)
                    rec.update(l1_r=res[0], l1_hit=res[3])
                for R in (1.0, 1.5, 2.0, 3.0):
                    tgt = entry + (R * risk if long else -R * risk)
                    rec[f"fix{R}"] = simulate(d, entry, sl, tgt, hi, lo, cl, t + 1)[0]
                trades.append(rec)
    df = pd.DataFrame(trades)
    import os
    df.to_pickle(HERE / f"trades_lb{os.environ.get('HTF_LB','5')}.pkl")
    days = max(len(v[0]) for v in data.values()) / 24
    print(f"symbols={len(data)} days≈{days:.0f} setups(hard conditions)={n_setups} ({n_setups/days:.1f}/day)")


if __name__ == "__main__":
    t0 = time.time()
    {"fetch": fetch, "run": run}[sys.argv[1]]()
    print(f"({time.time()-t0:.0f}s)")
