"""Closed live signals + their candles from Binance -> a new case set.

  uv run python -m evaluation.freeze 2026-12 signals.json [--total 30]

signals.json comes from evaluation/export_signals.py. Reads public market data
only; costs nothing."""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from evaluation import cases as K
from scripts.chart_review import load_frames
from toolkit.binance_client import _timeframe_to_ms

METHODS = ("trend-pullback", "liquidity-sweep")  # those sent to the trader
SHOWN = ("id", "symbol", "direction", "entry", "stop_loss", "take_profits", "method", "htf", "ltf", "created_at", "zone_type",
         "invalidation_level", "management")
OUTCOME = ("status", "net_r", "outcome_rr", "mfe_r", "close_reason")
# The longest a trade is held. A younger signal that has already closed is a
# quick one, so taking it would tilt the set towards quick trades.
SETTLED = timedelta(hours=48)
_MAX_FAILURES = 5


def pick(signals: list[dict], total: int, now: datetime) -> list[dict]:
    """The newest settled signals, half per method; one method fills in for
    the other. Results are never looked at."""
    usable = [s for s in signals if s["status"] != "ACTIVE" and s["net_r"] is not None and s["mfe_r"] is not None
              and now - K.when(s["created_at"]) >= SETTLED]
    first, second = (sorted((s for s in usable if s["method"] == m), key=lambda s: K.when(s["created_at"]), reverse=True)
                     for m in METHODS)
    n = min(len(first), max(total - total // 2, total - len(second)))
    return first[:n] + second[:total - n]


def _case(signal: dict, exchange, cfg) -> K.Case:
    recorder, at = K.Recorder(exchange), K.when(signal["created_at"])
    load_frames(recorder, signal["symbol"], cfg, at)
    for key, kept in recorder.candles.items():
        step = _timeframe_to_ms(key.split("|")[1])
        kept["rows"] = [r for r in kept["rows"] if r[0] + step < at.timestamp() * 1000]
    return K.Case(signal["id"], {k: signal.get(k) for k in SHOWN}, {k: signal.get(k) for k in OUTCOME}, recorder.candles)


def freeze(signals: list[dict], name: str, total: int, exchange, cfg, now: datetime, out=print) -> list[K.Case]:
    """Writes the set whole or not at all. A coin whose candles are gone is
    replaced by the next signal."""
    folder = K.set_dir(name)
    if folder.exists():
        raise FileExistsError(f"bộ đề {name!r} đã có; bộ đề không sửa được, hãy đặt tên mới")
    made: dict[int, K.Case] = {}
    failed: set[int] = set()
    while True:
        chosen = pick([s for s in signals if s["id"] not in failed], total, now)
        todo = [s for s in chosen if s["id"] not in made]
        if not todo:
            break
        for signal in todo:
            try:
                made[signal["id"]] = _case(signal, exchange, cfg)
            except Exception as exc:  # noqa: BLE001 — one coin; many in a row are caught below
                failed.add(signal["id"])
                out(f"bỏ #{signal['id']} {signal['symbol']}: {type(exc).__name__}: {exc}")
                if len(failed) > _MAX_FAILURES:
                    raise RuntimeError("quá nhiều lệnh không tải được nến, chưa tạo bộ đề") from exc
    if not chosen:
        raise RuntimeError("không có lệnh nào dùng được")
    result = sorted((made[s["id"]] for s in chosen), key=lambda c: c.id)
    part = folder.with_name(f".{name}.part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    for case in result:
        K.save(part, case)
    part.rename(folder)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name")
    parser.add_argument("signals", type=Path)
    parser.add_argument("--total", type=int, default=30)
    args = parser.parse_args()

    from shared.config import load_config
    from toolkit.binance_client import make_exchange

    done = freeze(json.loads(args.signals.read_text()), args.name, args.total, make_exchange(), load_config(), datetime.now(timezone.utc))
    counts = {m: sum(c.signal["method"] == m for c in done) for m in METHODS}
    print(f"{len(done)} đề -> {K.set_dir(args.name)} {counts}, từ {done[0].signal['created_at']} tới {done[-1].signal['created_at']}")


if __name__ == "__main__":
    main()
