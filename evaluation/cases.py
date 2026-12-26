"""The case set: closed signals, each with the candles the Trade Reviewer would
have been given when it was made. A set never changes once written, so runs of
different prompts or models answer the same questions."""

from __future__ import annotations

import gzip
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

CASES_DIR = Path(__file__).parent / "cases"


@dataclass
class Case:
    id: int
    signal: dict  # what the reviewer may see
    outcome: dict  # what became of the trade: only for the graders
    candles: dict  # {"SYMBOL|timeframe": {"since": ms asked for, "rows": [...]}}


class Recorder:
    """An exchange that remembers the candles it handed out."""

    def __init__(self, exchange):
        self.exchange, self.candles = exchange, {}

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        rows = self.exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=limit)
        self.candles[f"{symbol}|{timeframe}"] = {"since": since, "rows": rows}
        return rows


class FrozenExchange:
    """Stored candles in place of Binance. What was not stored is an error,
    never a shorter table: the reviewer would be asked something else."""

    def __init__(self, candles: dict):
        self.candles = candles

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        kept = self.candles.get(f"{symbol}|{timeframe}")
        if kept is None or since is None or since < kept["since"]:
            raise LookupError(f"đề không có đủ nến {timeframe} của {symbol}: config reviewer đã đổi, cần tạo bộ đề mới")
        return [row for row in kept["rows"] if row[0] >= since][:limit]


def when(text: str) -> datetime:
    """A stored time; the database writes UTC without saying so."""
    at = datetime.fromisoformat(re.sub(r"Z$", "+00:00", text))
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def is_name(text: str) -> bool:
    """Usable as a file name, and only as that."""
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", text) is not None


def set_dir(name: str) -> Path:
    if not is_name(name):
        raise ValueError(f"tên bộ đề không hợp lệ: {name!r}")
    return CASES_DIR / name


def save(folder: Path, case: Case) -> None:
    data = json.dumps(asdict(case), ensure_ascii=False, separators=(",", ":")).encode()
    # mtime=0: the same case is the same file.
    (folder / f"{case.id:05d}.json.gz").write_bytes(gzip.compress(data, mtime=0))


def _files(name: str) -> list[Path]:
    files = sorted(set_dir(name).glob("*.json.gz"))
    if not files:
        raise FileNotFoundError(f"không có bộ đề {name!r} trong {CASES_DIR}")
    return files


def load_set(name: str) -> list[Case]:
    return [Case(**json.loads(gzip.decompress(f.read_bytes()))) for f in _files(name)]


def set_hash(name: str) -> str:
    # The unpacked content: another zlib packs the same case differently.
    return sha256(b"\n".join(gzip.decompress(f.read_bytes()) for f in _files(name))).hexdigest()[:12]
