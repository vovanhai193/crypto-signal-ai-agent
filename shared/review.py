"""The Trade Reviewer's two answers: their schemas, and what code checks in
them (docs/superpowers/specs/2026-12-23-single-reviewer-design.md).

First the reviewer reads candles without knowing of any trade and commits to
its own (`submit_read`); then it judges the proposed trade (`submit_review`).
Code never scores the market: it checks that prices make a trade, that every
observation points at a candle that exists, and that the verdict does not
contradict the reviewer's own read. Pure functions."""

from __future__ import annotations

from dataclasses import dataclass, field

from shared.numbers import plain_number

VERDICTS = ["CONFIRM", "CAUTION", "REJECT"]
# What could sink the trade, as a closed set so results can be grouped.
RISKS = ["against_htf", "chasing", "weak_reaction", "weak_volume", "stop_in_noise", "stop_sweepable",
         "target_blocked", "btc", "none"]
FRAMES = ["1d", "4h", "1h", "15m", "btc_4h", "btc_1h"]
_TOLERANCE_ATR = 0.1
_MAX_DISTANCE = 0.3  # an entry further than this from the price is a misread table

_TEXT = {"type": "string"}
_PRICE = {"type": "number"}


def _evidence(with_side: bool) -> dict:
    props = {
        "timeframe": {"type": "string", "enum": FRAMES},
        "bars": {"type": "array", "items": {"type": "integer"}, "minItems": 1,
                 "description": "số thứ tự nến trong bảng, vd [-3]; một đoạn thì ghi hai đầu, vd [-12, -5]"},
        "price": {**_PRICE, "description": "một mức giá nằm trong các nến đó"},
        "text": {**_TEXT, "description": "một câu ngắn cho trader, không nhắc số thứ tự nến"},
    }
    if with_side:
        props["side"] = {"type": "string", "enum": ["for_long", "for_short"]}
    return {"type": "object", "properties": props, "required": list(props)}


def _tool(name: str, description: str, properties: dict, optional: tuple = ()) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": [k for k in properties if k not in optional]}}}


READ_SCHEMA = _tool("submit_read", "Nộp cách đọc chart của bạn. Nộp xong không sửa được.", {
    "timeframes": {"type": "array", "minItems": 1, "items": {
        "type": "object", "required": ["timeframe", "note"],
        "properties": {"timeframe": {"type": "string", "enum": FRAMES}, "note": _TEXT}}},
    "observations": {"type": "array", "minItems": 2, "items": _evidence(with_side=True)},
    "lean": {"type": "string", "enum": ["LONG", "SHORT"], "description": "phía dễ thắng hơn, kể cả khi đứng ngoài"},
    "conviction": {"type": "integer", "enum": [1, 2, 3, 4, 5], "description": "1 = gần như 50/50, 5 = rất rõ"},
    "decision": {"type": "string", "enum": ["LONG", "SHORT", "NONE"]},
    "entry_low": _PRICE, "entry_high": _PRICE, "stop_loss": _PRICE,
    "take_profits": {"type": "array", "items": _PRICE, "description": "1-2 mức, gần trước"},
    "would_act_if": {**_TEXT, "description": "chỉ khi NONE: điều gì xảy ra thì bạn mới vào lệnh"},
}, optional=("entry_low", "entry_high", "stop_loss", "take_profits", "would_act_if"))

REVIEW_SCHEMA = _tool("submit_review", "Nộp nhận xét về lệnh được đề xuất.", {
    "comparison": {**_TEXT, "description": "một câu: lệnh này so với cách đọc của bạn"},
    "strengths": {"type": "array", "items": _evidence(with_side=False)},
    "risks": {"type": "array", "items": _evidence(with_side=False)},
    "main_risk": {"type": "string", "enum": RISKS},
    "wrong_if": {**_TEXT, "description": "điều gì xảy ra thì lệnh hết lý do"},
    "wait_for": {**_TEXT, "description": "bắt buộc khi CAUTION: đúng một điều cần chờ"},
    "verdict": {"type": "string", "enum": VERDICTS},
}, optional=("wait_for",))


@dataclass
class Problems:
    """`hard`: the answer cannot be used. `soft`: code can repair it."""

    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.hard or self.soft)


def price_now(frames: dict) -> float:
    """The coin's latest close: from the finest timeframe there is."""
    finest = [f for f in ("15m", "1h", "4h", "1d") if f in frames][0]
    return float(frames[finest]["close"].iloc[-1])


def points_at_candle(item: dict, frames: dict) -> bool:
    df = frames.get(item["timeframe"])
    bars = item["bars"]
    if df is None or not bars or not all(-len(df) <= b <= -1 for b in bars):
        return False
    cited = df.iloc[len(df) + min(bars): len(df) + max(bars) + 1]
    slack = _TOLERANCE_ATR * float(df["atr"].iloc[-1]) if df["atr"].iloc[-1] > 0 else 0.0
    slack += 1e-9 * abs(item["price"])
    return cited["low"].min() - slack <= item["price"] <= cited["high"].max() + slack


def _misplaced(items: list[dict], frames: dict) -> list[str]:
    return [f"giá {plain_number(i['price'])} không nằm trong nến {i['bars']} của bảng {i['timeframe']}"
            for i in items if not points_at_candle(i, frames)]


def check_read(read: dict, frames: dict) -> Problems:
    problems = Problems(soft=_misplaced(read["observations"], frames))
    if {o["side"] for o in read["observations"]} != {"for_long", "for_short"}:
        problems.soft.append("observations cần ít nhất một ý for_long và một ý for_short")
    if read["decision"] == "NONE":
        if not str(read.get("would_act_if") or "").strip():
            problems.hard.append("chọn NONE thì phải ghi would_act_if")
        return problems
    if read["lean"] != read["decision"]:
        problems.hard.append("lean phải trùng với decision khi chọn LONG/SHORT")
    low, high, stop, tps = (read.get(k) for k in ("entry_low", "entry_high", "stop_loss", "take_profits"))
    if low is None or high is None or stop is None or not tps:
        problems.hard.append("chọn LONG/SHORT thì phải có entry_low, entry_high, stop_loss, take_profits")
        return problems
    price = price_now(frames)
    if low > high:
        problems.hard.append("entry_low phải ≤ entry_high")
    elif read["decision"] == "LONG" and not (stop < low and min(tps) > high):
        problems.hard.append("LONG: stop_loss phải dưới vùng vào, take_profits phải trên vùng vào")
    elif read["decision"] == "SHORT" and not (stop > high and max(tps) < low):
        problems.hard.append("SHORT: stop_loss phải trên vùng vào, take_profits phải dưới vùng vào")
    if not price * (1 - _MAX_DISTANCE) <= low <= high <= price * (1 + _MAX_DISTANCE):
        problems.hard.append(f"vùng vào quá xa giá hiện tại {plain_number(price)}")
    return problems


def repair_read(read: dict, frames: dict) -> dict:
    return {**read, "observations": [o for o in read["observations"] if points_at_candle(o, frames)]}


def relation(direction: str, read: dict) -> str:
    """The trade against the reviewer's own blind decision."""
    if read["decision"] == "NONE":
        return "none"
    return "same" if read["decision"] == direction else "opposite"


def lean_relation(direction: str, read: dict) -> str:
    """As above for the side it leaned to, which it always has to name."""
    return "same" if read["lean"] == direction else "opposite"


def _contradicts(review: dict, read: dict, direction: str) -> bool:
    return review["verdict"] == "CONFIRM" and relation(direction, read) == "opposite"


def check_review(review: dict, read: dict, direction: str, frames: dict) -> Problems:
    problems = Problems(soft=_misplaced([*review["strengths"], *review["risks"]], frames))
    if _contradicts(review, read, direction):
        problems.soft.append(f"bạn vừa tự chọn {read['decision']} mà lại CONFIRM một lệnh {direction}")
    if review["verdict"] == "CAUTION" and not (review.get("wait_for") or "").strip():
        problems.hard.append("CAUTION thì phải ghi wait_for; không có gì cụ thể để chờ thì chọn CONFIRM hoặc REJECT")
    return problems


def repair_review(review: dict, read: dict, direction: str, frames: dict) -> dict:
    out = {**review, "wait_for": review.get("wait_for") or ""}
    for side in ("strengths", "risks"):
        out[side] = [i for i in review[side] if points_at_candle(i, frames)]
    if _contradicts(review, read, direction):
        out["verdict"] = "CAUTION"
    return out


def compare(trade: dict, read: dict, price: float) -> str:
    """The arithmetic between the two trades, so the model does not do it."""
    entry, stop = trade["entry"], trade["stop_loss"]
    risk = abs(entry - stop)
    targets = ", ".join(f"{plain_number(tp)} = {abs(tp - entry) / risk:.2f}R" for tp in trade["take_profits"])
    lines = [f"- SL cách entry {risk / entry:.2%} (1R); TP: {targets}",
             f"- Giá lúc này {plain_number(price)}, cách entry {abs(price - entry) / risk:.2f}R"]
    kind = relation(trade["direction"], read)
    if kind == "none":
        return "\n".join([*lines, "- Bạn đã chọn chưa vào lệnh"])
    lines.append("- Lệnh này cùng hướng với bạn" if kind == "same" else "- Lệnh này ngược hướng với bạn")
    if kind == "same":
        low, high = read["entry_low"], read["entry_high"]
        if low <= entry <= high:
            lines.append("- Entry nằm trong vùng vào của bạn")
        else:
            edge, word = (high, "cao") if entry > high else (low, "thấp")
            lines.append(f"- Entry {word} hơn vùng vào của bạn {abs(entry - edge) / edge:.2%} "
                         f"({abs(entry - edge) / risk:.2f}R)")
        gap = stop - read["stop_loss"]
        lines.append(f"- SL {'cao' if gap > 0 else 'thấp'} hơn SL của bạn {abs(gap) / entry:.2%}" if gap
                     else "- SL trùng SL của bạn")
    return "\n".join(lines)
