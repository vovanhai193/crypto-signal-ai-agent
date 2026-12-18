"""Download public order-flow history from data.binance.vision for the replay.

Per coin of data/research/hist/raw (and data/research/recent with --recent):
  - 15m klines with taker-buy volume  -> <out>/<COIN>_taker.pkl   (ts, volume, taker_buy)
  - funding rate history              -> <out>/<COIN>_funding.pkl (ts, rate)
  - open interest, 5m, for given days -> <out>/<COIN>_oi.pkl      (ts, oi)   [`oi` mode, days from a file]

Public data, no key. Monthly files first; the last, unfinished month falls back to daily files.

  uv run python -m scripts.research.fetch_orderflow base            # taker + funding, 2024-06..2026-12
  uv run python -m scripts.research.fetch_orderflow oi <days.csv>   # OI for (coin, day) rows
"""

from __future__ import annotations

import io
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

BASE = "https://data.binance.vision/data/futures/um"
OUT = Path("data/research/hist/orderflow")
RAW = Path("data/research/hist/raw")
MONTHS = pd.period_range("2024-06", "2026-11", freq="M")
LAST_DAYS = pd.date_range("2026-12-01", "2026-12-15", freq="D")
_session = requests.Session()


def _csv(url: str) -> pd.DataFrame | None:
    for _ in range(3):
        try:
            r = _session.get(url, timeout=60)
        except requests.RequestException:
            continue
        if r.status_code == 404:
            return None
        if r.ok:
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                raw = z.read(z.namelist()[0])
            first = raw[:40].decode(errors="ignore")
            header = 0 if first[:1].isalpha() else None
            return pd.read_csv(io.BytesIO(raw), header=header)
    return None


def _taker(coin: str) -> pd.DataFrame:
    sym = coin + "USDT"
    urls = [f"{BASE}/monthly/klines/{sym}/15m/{sym}-15m-{m}.zip" for m in MONTHS]
    urls += [f"{BASE}/daily/klines/{sym}/15m/{sym}-15m-{d:%Y-%m-%d}.zip" for d in LAST_DAYS]
    parts = []
    for u in urls:
        df = _csv(u)
        if df is None:
            continue
        if df.columns[0] != "open_time":
            df.columns = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
                          "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"][:len(df.columns)]
        parts.append(pd.DataFrame({"ts": df.open_time.astype("int64"), "volume": df.volume.astype(float),
                                   "taker_buy": df.taker_buy_volume.astype(float)}))
    if not parts:
        return pd.DataFrame(columns=["ts", "volume", "taker_buy"])
    return pd.concat(parts).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


def _funding(coin: str) -> pd.DataFrame:
    sym = coin + "USDT"
    parts = []
    for m in list(MONTHS) + [pd.Period("2026-12", freq="M")]:
        df = _csv(f"{BASE}/monthly/fundingRate/{sym}/{sym}-fundingRate-{m}.zip")
        if df is None:
            continue
        if df.columns[0] != "calc_time":
            df.columns = ["calc_time", "funding_interval_hours", "last_funding_rate"][:len(df.columns)]
        parts.append(pd.DataFrame({"ts": df.calc_time.astype("int64"), "rate": df.last_funding_rate.astype(float)}))
    if not parts:
        return pd.DataFrame(columns=["ts", "rate"])
    return pd.concat(parts).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


def _oi(coin: str, days: list[str]) -> pd.DataFrame:
    sym = coin + "USDT"
    parts = []
    for d in days:
        df = _csv(f"{BASE}/daily/metrics/{sym}/{sym}-metrics-{d}.zip")
        if df is None or "sum_open_interest" not in df:
            continue
        ts = pd.to_datetime(df.create_time, utc=True).dt.as_unit("ms").astype("int64")
        parts.append(pd.DataFrame({"ts": ts, "oi": df.sum_open_interest.astype(float)}))
    if not parts:
        return pd.DataFrame(columns=["ts", "oi"])
    return pd.concat(parts).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


def coins() -> list[str]:
    names = {f.stem for f in RAW.glob("*.pkl")}
    recent = Path("data/research/recent/data.pkl")
    if recent.exists():
        names |= {s.split("/")[0] for s in pd.read_pickle(recent)}
    return sorted(names)


def base() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    def one(coin: str) -> str:
        done = []
        for kind, fn in (("taker", _taker), ("funding", _funding)):
            path = OUT / f"{coin}_{kind}.pkl"
            if not path.exists():
                fn(coin).to_pickle(path)
                done.append(kind)
        return f"{coin}: {','.join(done) or 'cached'}"

    with ThreadPoolExecutor(8) as ex:
        for line in ex.map(one, coins()):
            print(line, flush=True)


def oi(days_csv: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    want = pd.read_csv(days_csv)  # columns: coin, day (YYYY-MM-DD)

    def one(item):
        coin, g = item
        path = OUT / f"{coin}_oi.pkl"
        have = pd.read_pickle(path) if path.exists() else pd.DataFrame(columns=["ts", "oi"])
        if len(have):  # older files stored seconds (object dtype): normalise to ms
            ts = have.ts.astype("int64")
            have = have.assign(ts=ts.where(ts > 10**11, ts * 1000), oi=have.oi.astype(float))
        seen = set(pd.to_datetime(have.ts, unit="ms", utc=True).dt.strftime("%Y-%m-%d")) if len(have) else set()
        days = sorted(set(g.day) - seen)
        if days:
            have = pd.concat([have, _oi(coin, days)]).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
            have.to_pickle(path)
        return f"{coin}: +{len(days)} days"

    with ThreadPoolExecutor(16) as ex:
        for line in ex.map(one, want.groupby("coin")):
            print(line, flush=True)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "base"
    if what == "base":
        base()
    elif what == "oi":
        oi(sys.argv[2])
