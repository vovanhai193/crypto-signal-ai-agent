"""The Trade Reviewer's two answers: their schemas, and what code checks in
them (docs/superpowers/specs/2026-12-23-single-reviewer-design.md).

First the reviewer reads candles without knowing of any trade and commits to
its own (`submit_read`): prices for the side it leans to even when it would not
enter now. Then it judges the proposed trade (`submit_review`).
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
# What the market is doing, so results can be grouped by it.
REGIMES = ["trend_up", "trend_down", "range", "turning"]
FRAMES = ["1d", "4h", "1h", "15m", "btc_4h", "btc_1h"]
_TOLERANCE_ATR = 0.1
_NEAR_STOP = 0.25  # of the way from the stop to the price: a warning in there says no more than the stop does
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


# What decides whether the target comes before the stop; judged one by one
# before the chance is named, so that it is more than the distances.
FACTORS = ["path", "trend", "reaction", "stop", "btc"]
_FACTOR = {**_evidence(with_side=False), "required": ["factor", "effect", "text"]}
_FACTOR["properties"] = {"factor": {"type": "string", "enum": FACTORS}, "effect": {"type": "string", "enum": ["good", "bad", "neutral"]},
                         **_FACTOR["properties"]}
_FACTORS = {"type": "array", "minItems": 4, "items": _FACTOR, "description": "mỗi yếu tố một dòng, chấm trước khi nghĩ tới con số %"}


def _tool(name: str, description: str, properties: dict, optional: tuple = ()) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": [k for k in properties if k not in optional]}}}


READ_SCHEMA = _tool("submit_read", "Nộp cách đọc chart của bạn. Nộp xong không sửa được.", {
    "regime": {"type": "string", "enum": REGIMES, "description": "thị trường của coin lúc này, nhìn ở H4 và H1"},
    "timeframes": {"type": "array", "minItems": 1, "items": {
        "type": "object", "required": ["timeframe", "note"],
        "properties": {"timeframe": {"type": "string", "enum": FRAMES}, "note": _TEXT}}},
    "observations": {"type": "array", "minItems": 2, "items": _evidence(with_side=True)},
    "resistance": {**_PRICE, "description": "mức gần nhất TRÊN giá hiện tại mà giá dễ quay đầu; bỏ trống nếu trong bảng không có"},
    "support": {**_PRICE, "description": "mức gần nhất DƯỚI giá hiện tại mà giá dễ quay đầu; bỏ trống nếu trong bảng không có"},
    "lean": {"type": "string", "enum": ["LONG", "SHORT"], "description": "phía dễ thắng hơn, kể cả khi đứng ngoài"},
    "decision": {"type": "string", "enum": ["LONG", "SHORT", "NONE"], "description": "NONE = chưa vào lúc này"},
    "entry_low": {**_PRICE, "description": "vùng vào cho phía `lean`, luôn phải có"}, "entry_high": _PRICE, "stop_loss": _PRICE,
    "take_profits": {"type": "array", "items": _PRICE, "description": "1-2 mức, gần trước"},
    "would_act_if": {**_TEXT, "description": "chỉ khi NONE: điều gì xảy ra thì bạn mới vào lệnh"},
}, optional=("resistance", "support", "would_act_if"))

REVIEW_SCHEMA = _tool("submit_review", "Nộp nhận xét về lệnh được đề xuất.", {
    "comparison": {**_TEXT, "description": "một câu: lệnh này so với cách đọc của bạn"},
    "factors": _FACTORS,
    "main_risk": {"type": "string", "enum": RISKS},
    "tp1_chance": {**_PRICE, "description": "bao nhiêu % khả năng lệnh chạm TP1 trước khi bị đóng, 1 đến 99"},
    "sl_chance": {**_PRICE, "description": "bao nhiêu % khả năng chạm SL trước đó; cộng với số trên không quá 100"},
    "wrong_if": {**_TEXT, "description": "phản ứng giá nào cho thấy lệnh đang sai, trước khi chạm SL"},
    "wrong_price": {**_PRICE, "description": "mức giá của phản ứng đó, không sát SL"},
    "wait_for": {**_TEXT, "description": "bắt buộc khi CAUTION: đúng một điều cần chờ"},
    "verdict": {"type": "string", "enum": VERDICTS},
}, optional=("wait_for",))


HOLD_VERDICTS = ["HOLD", "CAREFUL", "EXIT"]
HOLD_SCHEMA = _tool("submit_hold", "Nộp ý kiến về lệnh đang giữ.", {
    "comparison": {**_TEXT, "description": "một câu: lệnh đang giữ so với cách đọc của bạn"},
    "factors": _FACTORS,
    "target_chance": {**_PRICE, "description": "bao nhiêu % khả năng giá chạm mức đích trước khi chạm SL, 1 đến 99"},
    "sl_chance": {**_PRICE, "description": "bao nhiêu % khả năng chạm SL trước đó; cộng với số trên không quá 100"},
    "exit_if": {**_TEXT, "description": "phản ứng giá nào thì nên thoát sớm, trước khi chạm SL"},
    "exit_price": {**_PRICE, "description": "mức giá của phản ứng đó, không sát SL"},
    "verdict": {"type": "string", "enum": HOLD_VERDICTS},
})


REASON_FITS = ["RIGHT", "PARTLY", "WRONG", "UNCLEAR"]
_REASON = _evidence(with_side=False)["properties"]
REASON_SCHEMA = _tool("submit_reason", "Nộp nhận xét về lý do vào lệnh của trader.", {
    "fit": {"type": "string", "enum": REASON_FITS, "description": "điều trader nói có thấy trên chart không"},
    **{k: _REASON[k] for k in ("timeframe", "bars", "price")},
    "text": {**_TEXT, "description": "một hai câu ngắn cho trader, không nhắc số thứ tự nến"},
}, optional=("timeframe", "bars", "price"))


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


def _wrong_barriers(read: dict, frames: dict) -> dict[str, str]:
    """{field: what is wrong} for the two nearest levels. One may be left out
    only when the coin's own candles hold no price on that side."""
    price, out = price_now(frames), {}
    coin = [df for key, df in frames.items() if not key.startswith("btc_")]
    for name, sign, word in (("resistance", 1, "trên"), ("support", -1, "dưới")):
        level = read.get(name)
        reach = max(df["high"].max() for df in coin) if sign > 0 else min(df["low"].min() for df in coin)
        if level is None:
            if sign * (reach - price) > 0:
                out[name] = f"thiếu {name}: mức gần nhất {word} giá hiện tại {plain_number(price)}"
        elif sign * (level - price) <= 0:
            out[name] = f"{name} {plain_number(level)} phải nằm {word} giá hiện tại {plain_number(price)}"
        elif sign * (level - reach) > 0:
            out[name] = f"{name} {plain_number(level)} nằm ngoài mọi nến trong bảng"
    return out


def check_read(read: dict, frames: dict) -> Problems:
    problems = Problems(soft=[*_misplaced(read["observations"], frames), *_wrong_barriers(read, frames).values()])
    if {o["side"] for o in read["observations"]} != {"for_long", "for_short"}:
        problems.soft.append("observations cần ít nhất một ý for_long và một ý for_short")
    if read["decision"] == "NONE":
        if not str(read.get("would_act_if") or "").strip():
            problems.hard.append("chọn NONE thì phải ghi would_act_if")
    elif read["lean"] != read["decision"]:
        problems.hard.append("lean phải trùng với decision khi chọn LONG/SHORT")
    low, high, stop, tps = (read.get(k) for k in ("entry_low", "entry_high", "stop_loss", "take_profits"))
    if low is None or high is None or stop is None or not tps:
        problems.hard.append("phải có entry_low, entry_high, stop_loss, take_profits cho phía lean, kể cả khi chọn NONE")
        return problems
    price = price_now(frames)
    if low > high:
        problems.hard.append("entry_low phải ≤ entry_high")
    elif read["lean"] == "LONG" and not (stop < low and min(tps) > high):
        problems.hard.append("LONG: stop_loss phải dưới vùng vào, take_profits phải trên vùng vào")
    elif read["lean"] == "SHORT" and not (stop > high and max(tps) < low):
        problems.hard.append("SHORT: stop_loss phải trên vùng vào, take_profits phải dưới vùng vào")
    if not price * (1 - _MAX_DISTANCE) <= low <= high <= price * (1 + _MAX_DISTANCE):
        problems.hard.append(f"vùng vào quá xa giá hiện tại {plain_number(price)}")
    return problems


def repair_read(read: dict, frames: dict) -> dict:
    return {**read, "observations": [o for o in read["observations"] if points_at_candle(o, frames)],
            **{name: None for name in _wrong_barriers(read, frames)}}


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


def breakeven_pct(trade: dict) -> float:
    """How often TP1 must come before the stop for the trade to pay, were
    everything closed at TP1; before fees."""
    risk = abs(trade["entry"] - trade["stop_loss"])
    return 100 * risk / (risk + abs(trade["take_profits"][0] - trade["entry"]))


def barrier_r(trade: dict, read: dict) -> float | None:
    """R from the entry to the nearest level the reviewer named in the trade's
    way; 0 when the entry is already at or past it."""
    long = trade["direction"] == "LONG"
    level = read.get("resistance" if long else "support")
    if level is None:
        return None
    ahead = (level - trade["entry"]) * (1 if long else -1)
    return max(0.0, ahead / abs(trade["entry"] - trade["stop_loss"]))


def _backed(factor: dict, frames: dict) -> bool:
    """A factor that helps or hurts points at candles; a neutral one need not."""
    return factor["effect"] == "neutral" or ({"timeframe", "bars", "price"} <= factor.keys() and points_at_candle(factor, frames))


def _check_factors(answer: dict, chance: float, base: float | None, frames: dict) -> Problems:
    """Every factor judged once, on evidence, and the chance on the side of
    `base` (the distances alone) that most of them point to."""
    factors, problems = answer["factors"], Problems()
    expected = [f for f in FACTORS if f != "btc" or any(key.startswith("btc_") for key in frames)]
    named = [f["factor"] for f in factors if f["factor"] in expected]
    if sorted(named) != sorted(expected):
        problems.hard.append(f"factors phải có đúng một dòng cho mỗi yếu tố: {', '.join(expected)}")
    problems.soft += [f"factors.{f['factor']}: giá và nến nêu ra không khớp bảng, hoặc còn thiếu" for f in factors if not _backed(f, frames)]
    good, bad = (sum(f["effect"] == effect for f in factors) for effect in ("good", "bad"))
    if base is not None and ((good - bad >= 2 and chance < base) or (bad - good >= 2 and chance > base)):
        problems.soft.append(f"bạn chấm {good} yếu tố tốt, {bad} xấu mà lại cho {chance:.0f}%, trong khi mức xuất phát là {base:.0f}%: "
                             "xem lại con số hoặc cách chấm")
    return problems


def _repair_factors(answer: dict, frames: dict) -> list[dict]:
    """Without the ones that point at nothing, in the order the trader reads them."""
    kept = {f["factor"]: f for f in answer["factors"] if _backed(f, frames)}
    return [kept[name] for name in FACTORS if name in kept]


def _check_chances(answer: dict, name: str) -> list[str]:
    """The two outcomes, as whole percentages that can both be true."""
    chance, stopped = answer[name], answer["sl_chance"]
    if not (1 <= chance <= 99 and 1 <= stopped <= 99):
        return [f"{name} và sl_chance là số % từ 1 đến 99, vd 45"]
    return [f"{name} + sl_chance = {chance + stopped:.0f}, không được quá 100"] if chance + stopped > 100 else []


def _late_warning(level: float, price: float, stop: float) -> list[str]:
    """What is wrong with a warning sign at `level`: at, near or past the stop."""
    if price == stop or (level - stop) / (price - stop) >= _NEAR_STOP:
        return []
    return [f"mức {plain_number(level)} sát hoặc quá SL {plain_number(stop)}: chạm SL thì ai cũng biết là sai. Nêu một phản ứng giá "
            f"đến sớm hơn, gần giá {plain_number(price)} hơn"]


def check_review(review: dict, read: dict, trade: dict, frames: dict) -> Problems:
    direction = trade["direction"]
    problems = _check_factors(review, review["tp1_chance"], breakeven_pct(trade), frames)
    if _contradicts(review, read, direction):
        problems.soft.append(f"bạn vừa tự chọn {read['decision']} mà lại CONFIRM một lệnh {direction}")
    problems.soft += _late_warning(review["wrong_price"], trade["entry"], trade["stop_loss"])
    chance, needed = review["tp1_chance"], breakeven_pct(trade)
    if wrong := _check_chances(review, "tp1_chance"):
        problems.hard += wrong
    elif review["verdict"] == "CONFIRM" and chance < needed:
        problems.soft.append(f"bạn CONFIRM nhưng chỉ cho {chance:.0f}% chạm TP1, trong khi cần khoảng {needed:.0f}% mới hoà vốn: "
                             "xem lại con số hoặc kết luận")
    if review["verdict"] == "CAUTION" and not (review.get("wait_for") or "").strip():
        problems.hard.append("CAUTION thì phải ghi wait_for; không có gì cụ thể để chờ thì chọn CONFIRM hoặc REJECT")
    return problems


def check_reason(answer: dict, frames: dict) -> Problems:
    """Whatever is said to be, or not be, on the chart points at candles."""
    problems = Problems()
    if not answer["text"].strip():
        problems.hard.append("thiếu text")
    if answer["fit"] != "UNCLEAR" and not ({"timeframe", "bars", "price"} <= answer.keys() and points_at_candle(answer, frames)):
        problems.hard.append("timeframe, bars, price phải có đủ và khớp với bảng nến, trừ khi fit là UNCLEAR")
    return problems


def repair_review(review: dict, read: dict, direction: str, frames: dict) -> dict:
    out = {**review, "wait_for": review.get("wait_for") or "", "factors": _repair_factors(review, frames)}
    if _contradicts(review, read, direction):
        out["verdict"] = "CAUTION"
    return out


def compare(trade: dict, read: dict, price: float) -> str:
    """The arithmetic between the two trades, so the model does not do it."""
    entry, stop = trade["entry"], trade["stop_loss"]
    risk = abs(entry - stop)
    targets = ", ".join(f"{plain_number(tp)} = {abs(tp - entry) / risk:.2f}R" for tp in trade["take_profits"])
    lines = [f"- SL cách entry {risk / entry:.2%} (1R); TP: {targets}",
             f"- Giá lúc này {plain_number(price)}, cách entry {abs(price - entry) / risk:.2f}R",
             f"- Mức xuất phát của tp1_chance: {breakeven_pct(trade):.0f}%"]
    room = barrier_r(trade, read)
    if room is not None:
        level = plain_number(read["resistance" if trade["direction"] == "LONG" else "support"])
        lines.append(f"- Mức cản gần nhất bạn nêu trên đường tới TP: {level}, cách entry {room:.2f}R")
    aside, same = read["decision"] == "NONE", lean_relation(trade["direction"], read) == "same"
    whose = "phía bạn nghiêng về" if aside else "bạn"
    if aside:
        lines.append("- Bạn đã chọn chưa vào lệnh")
    lines.append(f"- Lệnh này {'cùng' if same else 'ngược'} hướng với {whose}")
    if same:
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


_POOLS = {"pool_day": "ngày trước", "pool_week": "tuần trước", "pool_swing": "gần nhất trên H4", "pool_d1": "gần nhất trên D1"}
_ZONES = {"order_block": "order block", "breaker": "breaker block", "ema50": "EMA50 {ltf}"}


def _premise(trade: dict, ltf: str) -> str | None:
    """The level the trade stands on, from the signal's `zone_type`."""
    long = trade["direction"] == "LONG"
    parts = (trade.get("zone_type") or "").split("+")
    if parts[0] in _POOLS:
        level = trade.get("invalidation_level")
        return (f"{'đáy' if long else 'đỉnh'} {_POOLS[parts[0]]}{f' {plain_number(level)}' if level else ''} vừa bị quét, "
                "giá đã đóng lại")
    names = {**_ZONES, "prior_high": f"{'đỉnh' if long else 'đáy'} sóng trước"}
    zones = [names[p].format(ltf=ltf) for p in parts if p in names]
    return f"giá hồi về {', '.join(zones)}" if zones else None


def plan_text(trade: dict, ltf: str, hold_hours: float | None) -> str:
    """What the trade stands on and how it will be managed: the plan stored
    with the signal (service/management.py), as lines. Numbers only, never the
    scanner's reasons. Empty for a trade typed in by hand."""
    entry, risk = trade["entry"], abs(trade["entry"] - trade["stop_loss"])
    sign = 1 if trade["direction"] == "LONG" else -1
    plan = trade.get("management") or {}

    def r(price: float) -> float:
        return sign * (price - entry) / risk

    lines = []
    if premise := _premise(trade, ltf):
        lines.append(f"- Lệnh dựa trên: {premise}")
    if plan.get("invalidation_level") and plan.get("invalidation_bars"):
        lines.append(f"- Thoát sớm nếu nến {ltf} đóng lại {'dưới' if sign > 0 else 'trên'} "
                     f"{plain_number(plan['invalidation_level'])} trong {plan['invalidation_bars']} nến đầu")
    if plan.get("lock_trigger"):
        stop = r(plan["lock_stop"])
        lines.append(f"- Chạm {r(plan['lock_trigger']):.1f}R thì dời SL về "
                     + ("entry" if abs(stop) < 0.005 else f"mức khoá {stop:+.2f}R"))
    exits, lock = plan.get("exits") or [], plan.get("lock_trigger")
    # After a lock the stop is already at the entry or beyond, and never goes back.
    to_entry = plan.get("stop_to_entry_after_exit") and exits and not (lock and r(lock) < r(exits[0]["price"]))
    for i, e in enumerate(exits):
        move = ", rồi SL về entry" if i == 0 and to_entry else ""
        lines.append(f"- Chốt {e['fraction']:.0%} ở {r(e['price']):.1f}R ({plain_number(e['price'])}){move}")
    if exits and 1 - sum(e["fraction"] for e in exits) > 1e-9:
        target = f"tới {r(plan['final']):.1f}R" if plan.get("final") is not None else "không đặt TP"
        lines.append(f"- Phần còn lại {target}{f', SL kéo theo swing {ltf}' if plan.get('trail') else ''}")
    elif plan.get("trail_distance") and plan.get("final") is None:
        lines.append(f"- Không đặt TP ({r(trade['take_profits'][-1]):.1f}R chỉ là mốc tham khảo): SL luôn dời theo, cách giá tốt nhất "
                     f"{plan['trail_distance'] / risk:.1f}R")
    elif plan and not exits and plan.get("final") is not None:
        lines.append(f"- Đóng hết ở {r(plan['final']):.1f}R")
    if lines and hold_hours:
        lines.append(f"- Giữ tối đa {hold_hours:g} giờ")
    return "\n".join(lines)


# ------------------------------------------------------------- a trade being held

def hold_needs_pct(held: dict, price: float) -> float | None:
    """How often the target must come before the stop for holding to beat
    closing at `price`; None when the price is not between the two."""
    ahead, behind = held["target"] - price, price - held["stop"]
    return 100 * behind / (ahead + behind) if ahead * behind > 0 else None


def _odds_disagree(answer: dict, needed: float | None) -> bool:
    """The verdict against the reviewer's own chance of reaching the target."""
    verdict, chance = answer["verdict"], answer["target_chance"]
    return needed is not None and ((verdict == "HOLD" and chance < needed) or (verdict == "EXIT" and chance > needed))


def check_hold(answer: dict, read: dict, held: dict, frames: dict) -> Problems:
    verdict, chance = answer["verdict"], answer["target_chance"]
    needed = hold_needs_pct(held, price_now(frames))
    problems = _check_factors(answer, chance, needed, frames)
    problems.soft += _late_warning(answer["exit_price"], price_now(frames), held["stop"])
    if not str(answer["exit_if"]).strip():
        problems.hard.append("phải ghi exit_if")
    if wrong := _check_chances(answer, "target_chance"):
        problems.hard += wrong
    elif _odds_disagree(answer, needed):
        problems.soft.append(f"bạn chọn {verdict} nhưng cho {chance:.0f}% chạm đích, trong khi giữ chỉ lợi hơn đóng ngay khi trên "
                             f"{needed:.0f}%: xem lại con số hoặc kết luận")
    if verdict == "HOLD" and relation(held["direction"], read) == "opposite":
        problems.soft.append(f"bạn vừa tự chọn {read['decision']} mà lại HOLD một lệnh {held['direction']}")
    return problems


def repair_hold(answer: dict, read: dict, held: dict, frames: dict) -> dict:
    out = {**answer, "factors": _repair_factors(answer, frames)}
    if ((out["verdict"] == "HOLD" and relation(held["direction"], read) == "opposite")
            or _odds_disagree(out, hold_needs_pct(held, price_now(frames)))):
        out["verdict"] = "CAREFUL"
    return out


def held_text(held: dict, read: dict, price: float) -> str:
    """The trade as it stands, in numbers. `held`: direction, entry, stop,
    target, target_name, risk (1R as a price distance), taken (fraction), trail (bool, or
    "distance")."""
    sign, risk = 1 if held["direction"] == "LONG" else -1, held["risk"]

    def r(level: float) -> float:
        return sign * (level - held["entry"]) / risk

    lines = [f"- Vào {plain_number(held['entry'])}, giá lúc này {plain_number(price)} ({r(price):+.2f}R)",
             f"- SL hiện tại {plain_number(held['stop'])} ({r(held['stop']):+.2f}R), cách giá {abs(price - held['stop']) / price:.2%}",
             f"- Đích: {held['target_name']} {plain_number(held['target'])} ({r(held['target']):+.2f}R), "
             f"cách giá {abs(held['target'] - price) / price:.2%}"]
    if (base := hold_needs_pct(held, price)) is not None:
        lines.append(f"- Mức xuất phát của target_chance: {base:.0f}%")
    if held["taken"] > 0:
        lines.append(f"- Đã chốt {held['taken']:.0%}, còn giữ {1 - held['taken']:.0%}")
    if held["trail"]:
        lines.append(f"- SL được kéo theo {'giá' if held['trail'] == 'distance' else 'swing'} khi giá đi tiếp")
    level = read.get("resistance" if sign > 0 else "support")
    if level is not None and sign * (held["target"] - level) > 0:
        lines.append(f"- Mức cản gần nhất bạn nêu nằm trước đích: {plain_number(level)}, cách giá {abs(level - price) / price:.2%}")
    same = lean_relation(held["direction"], read) == "same"
    whose = "phía bạn nghiêng về" if read["decision"] == "NONE" else "lệnh bạn tự chọn"
    return "\n".join([*lines, f"- Lệnh này {'cùng' if same else 'ngược'} hướng với {whose}"])
