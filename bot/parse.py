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


NEW_EXAMPLE = "/vao sol long entry 181.5 sl 178.5 tp 188,194 lý do hồi về đáy cũ"
NEW_HELP = (f"✍️ Nhập lệnh của bạn, ví dụ:\n{NEW_EXAMPLE}\n\n"
            "Bắt buộc: coin, long hoặc short, sl, tp (1 hoặc 2 mức).\n"
            "Bỏ entry: vào theo giá lúc bấm nút. Lý do không bắt buộc, luôn ghi cuối cùng; có giá trong lý do thì ghi chữ lý do ở trước.\n"
            "Khối lượng do máy tính sẵn. AI đọc chart xong bạn mới quyết định vào hay không.")
_REASON = re.compile(r"(?<!\w)l[ýyíi]\s+do(?!\w)\s*[:=]?\s*(.*)$", re.IGNORECASE | re.DOTALL)
_BARE_REASON = re.compile(r"(.*(?<![\w.])\d+(?:\.\d+)?)[\s,;:–-]+([^\W\d].*)", re.DOTALL)  # words after the last price
_LOOSE_NUMBER = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)")  # "0.124", not the digits of "H1", "EMA50" or "4h"
_REASON_MAX = 300  # shared/schemas.py::RealEditPayload.reason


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


def _split_reason(text: str) -> tuple[str, dict]:
    """The numbers, and {"reason"} when there is one: everything after the first
    "lý do", as written, whatever numbers or keywords it holds."""
    text = unicodedata.normalize("NFC", text)
    match = _REASON.search(text)
    if match is None:
        return text, {}
    if not match[1].strip():
        raise ParseError("Bạn chưa ghi gì sau chữ lý do.")
    return text[:match.start()], _reason(match[1])


def _reason(words: str) -> dict:
    reason = " ".join(words.split())
    if len(reason) > _REASON_MAX:
        raise ParseError(f"Lý do dài quá {_REASON_MAX} ký tự, bạn viết ngắn lại nhé.")
    return {"reason": reason}


def parse_new(text: str) -> dict:
    """What follows /vao: coin, direction, stop_loss, take_profits, and maybe
    entry and reason. Names what is missing instead of guessing. The reason may
    come without "lý do" when it holds no keyword or number on its own, which
    could be a mistyped price; "H1" or "EMA50" is fine."""
    numbers, reason = _split_reason(text)
    bare = None if reason else _BARE_REASON.fullmatch(numbers.strip())
    if bare and not _KEYWORD.search(bare[2].lower()) and not _LOOSE_NUMBER.search(bare[2]):
        numbers, reason = bare[1], _reason(bare[2])
    words = numbers.split(None, 2)
    if len(words) >= 2 and words[0].lower() in ("long", "short"):
        words[:2] = words[1], words[0]
    if len(words) < 2 or is_keyword(words[0]) or words[1].lower() not in ("long", "short"):
        raise ParseError(f"Cần ghi coin rồi tới long hoặc short, ví dụ:\n{NEW_EXAMPLE}")
    out = parse_edit(words[2]) if len(words) == 3 else {}
    if "risk_usd" in out:
        raise ParseError("Không cần ghi risk: khối lượng do máy tính sẵn. Bạn bỏ phần đó rồi gửi lại nhé.")
    if "fill_price" in out or "exit_price" in out:
        raise ParseError("Lệnh mới chưa có giá khớp hay giá đóng. Bấm Vào lệnh xong mới ghi được.")
    missing = [name for name, key in (("sl", "stop_loss"), ("tp", "take_profits")) if key not in out]
    if missing:
        raise ParseError(f"Thiếu {' và '.join(missing)}. Ví dụ:\n{NEW_EXAMPLE}")
    return {"coin": words[0], "direction": words[1].upper(), **out, **reason}


def parse_close(text: str) -> dict:
    """What follows /dong: nothing, a coin, or a coin and the exit price."""
    words = text.split()
    if len(words) > 2:
        raise ParseError("Ghi /dong sol để đóng ở giá hiện tại, hoặc /dong sol 190 nếu bạn đã thoát ở giá 190.")
    out: dict = {"coin": words[0]} if words else {}
    if len(words) == 2:
        out["price"] = _number(words[1])
    return out


def parse_edit(text: str) -> dict:
    """Keys: entry, stop_loss, take_profits, risk_usd, fill_price, reason, or
    exit_price alone. Raises ParseError when any part is not understood."""
    text, reason = _split_reason(text)
    if reason and not text.strip():
        return reason
    before, *parts = _KEYWORD.split(text.lower())
    if before.strip() or not parts:
        raise ParseError
    out: dict = dict(reason)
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
