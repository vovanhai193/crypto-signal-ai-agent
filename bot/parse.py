"""What the trader typed -> numbers. Strict on purpose: these are prices of a
real position, so anything unclear is refused with an example, never guessed."""

from __future__ import annotations

import re
import unicodedata

EXAMPLE = "entry 181.5 sl 178.5 tp 188,194 risk 40"
HELP = ("Mình chưa hiểu. Trả lời theo mẫu, chỉ ghi số muốn đổi:\n"
        f"{EXAMPLE}\n"
        "Số thập phân dùng dấu chấm, dấu phẩy chỉ để ngăn cách các TP.\n"
        "Sửa giá khớp: khớp 181.6 · Đóng lệnh: đóng 190")

_FIELDS = {"entry": "entry", "sl": "stop_loss", "tp": "take_profits", "risk": "risk_usd",
           "khớp": "fill_price", "khop": "fill_price", "đóng": "exit_price", "dong": "exit_price"}
_KEYWORD = re.compile(rf"(?<!\w)({'|'.join(_FIELDS)})(?!\w)\s*[:=]?")
_NUMBER = re.compile(r"\d+(\.\d+)?")


class ParseError(Exception):
    def __init__(self, message: str = HELP):
        super().__init__(message)
        self.message = message


def is_keyword(word: str) -> bool:
    return _KEYWORD.match(unicodedata.normalize("NFC", word).lower()) is not None


def _number(text: str) -> float:
    if not _NUMBER.fullmatch(text) or float(text) <= 0:
        raise ParseError
    return float(text)


def parse_edit(text: str) -> dict:
    """Keys: entry, stop_loss, take_profits, risk_usd, fill_price, or
    exit_price alone. Raises ParseError when any part is not understood."""
    before, *parts = _KEYWORD.split(unicodedata.normalize("NFC", text).lower())
    if before.strip() or not parts:
        raise ParseError
    out: dict = {}
    for keyword, value in zip(parts[::2], parts[1::2]):
        field = _FIELDS[keyword]
        if field in out:
            raise ParseError
        value = re.sub(r"\s*[,;]?\s*$", "", value).strip()
        if field == "take_profits":
            out[field] = [_number(tp) for tp in re.split(r"\s*,\s*|\s+", value)]
        else:
            out[field] = _number(value.removeprefix("$") if field == "risk_usd" else value)
    if "exit_price" in out and len(out) > 1:
        raise ParseError
    return out
