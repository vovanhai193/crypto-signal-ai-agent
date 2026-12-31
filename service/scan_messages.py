"""The answers to /scan: what the scanner saw, in words. Not a signal: no
entry, stop or target, and no text of the agent. The numbers come from
toolkit/scan.py. One group = what the coins of one method wait for, the shared
condition said once, the coin short of the least first (trader's design,
2027-01-01). No score: a coin one condition short became a signal within 12
hours only about one time in ten (2026-12-26, 48 cases)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from service.format import num_text, pct_text, side_icon
from service.real_messages import binance_button
from shared.clock import VIETNAM

_PATTERNS = {"engulfing": "nến nhấn chìm", "morning_star": "sao mai", "evening_star": "sao hôm", "pinbar": "pinbar",
             "engulfing_after_pause": "nhấn chìm cách nến nghỉ"}
_POOLS = {"day": "ngày trước", "week": "tuần trước", "swing": "H4",
          "pool_day": "ngày trước", "pool_week": "tuần trước", "pool_swing": "H4", "pool_d1": "D1"}
_TREND_MISS = {
    "trend_strength": "xu hướng H4 yếu hoặc giá đã chạy xa", "pullback_age": "mới hồi vài nến",
    "setup_zone": "chưa về vùng vào", "pullback_depth": "hồi còn nông", "confirmation": "chưa có nến xác nhận",
    "near_zone": "giá đã rời vùng", "volatility": "biến động ngoài mức cho phép", "not_crowded": "quá đông một phía",
    "clear_of_d1_zone": "đang ở vùng cản D1",
}
_SWEEP_MISS = {
    "no_close_back": "giá đã đóng ngược lại qua mức bị quét", "sweep_volume": "volume cú quét nhỏ",
    "confidence": "độ tin cậy thấp", "weekday": "quét vào cuối tuần",
    "internal_fvg": "CHoCH không để lại FVG",
}
_HELD = {
    "desk_same_time": "đã có nhiều lệnh cùng hướng cùng lúc", "desk_week_full": "đã đủ số tín hiệu trong tuần",
    "repeat_not_better": "không tốt hơn lệnh đang mở của coin này", "repeat_too_soon": "quá gần lệnh đang mở của coin này",
    "sl_out_of_range": "SL quá xa hoặc quá gần", "low_confidence": "độ tin cậy thấp",
    "rr_below_min": "TP quá gần so với SL", "rejected_by_service": "không qua bước kiểm tra cuối",
}

_WAVE_MISS = {
    "structure": "sóng H4 đã phá đáy/đỉnh cũ hoặc giá ở sai phía EMA89", "ema_gap": "xu hướng H4 yếu",
    "depth": "hồi còn nông", "delta": "chưa có nến H1 đủ lực", "zone": "chưa chạm vùng nào", "volume": "volume thấp",
    "fast_ema": "giá chưa qua lại EMA34 H4", "d1_adx": "ADX D1 quá cao",
}
_SHIFT_MISS = {"stop": "SL quá xa hoặc giá đã qua mức SL"}
TREND, SWEEP, WAVE, SHIFT = METHODS = ("trend-pullback", "liquidity-sweep", "wave-pullback", "sweep-shift")
_MISS = {TREND: _TREND_MISS, SWEEP: _SWEEP_MISS, WAVE: _WAVE_MISS, SHIFT: _SHIFT_MISS}
_NAMES = {TREND: "🕯", SWEEP: "🌊", WAVE: "💪", SHIFT: "🎯"}
_CANDLE_MINUTES = {TREND: 60, SWEEP: 15, WAVE: 60, SHIFT: 60}
_SHORT_LIST = 5         # coins of one group before "+7 coin"
_MAX_TEXT = 3900        # Telegram refuses more than 4096 characters
_NOTE = "<i>Chưa phải tín hiệu, đa số sẽ không thành lệnh.</i>"
Fate = tuple[bool, str]  # (sent, what became of it)


# ------------------------------------------------------------------ one view

def _coin(view: dict) -> str:
    return view["symbol"].split("/")[0]


def _clock(at: datetime) -> str:
    return at.astimezone(VIETNAM).strftime("%H:%M")


def _missing(view: dict) -> list[str]:
    return [name for name, ok in view["checks"].items() if not ok]


def _short(price: float) -> float:
    return float(f"{price:.6g}")


def _price(value: float) -> str:
    return num_text(_short(value))


def _percent(share: float) -> str:
    """Never rounded up: 54.8% is short of 55%."""
    return f"{int(share * 100 + 1e-9)}%"


def stage(method: str, view: dict) -> str:
    """READY (every condition), HELD (a setup that a last condition stops),
    CANDLE (waits for the H1 candle), DEEPER (the pullback must go further
    first), FAR."""
    missing = set(_missing(view))
    if not missing:
        return "READY"
    if method in (SWEEP, SHIFT):
        return "HELD"
    if method == TREND:
        if missing == {"confirmation"}:
            return "CANDLE"
        deeper = "pullback_depth" in missing and missing <= {"pullback_depth", "confirmation"} and view["deep_level"] is not None
        return "DEEPER" if deeper else "FAR"
    if missing & {"structure", "ema_gap"}:
        return "FAR"
    if "depth" in missing:
        return "DEEPER"
    return "CANDLE" if missing & {"delta", "zone"} else "HELD"


def fate(signal, shadow) -> Fate:
    """What became of a coin that met every condition."""
    if signal is not None:
        return True, f"tín hiệu #{signal.id}"
    if shadow is not None:
        return False, _HELD.get(shadow.skip_reason, "bị giữ lại để theo dõi thêm")
    return False, "đủ điều kiện, scanner chưa gửi cho nến này"


def _outcome(method: str, view: dict, fates: dict) -> Fate:
    missing = _missing(view)
    return (False, ", ".join(_MISS[method].get(m, m) for m in missing)) if missing else fates[(method, view["symbol"])]


def _turned(view: dict) -> bool:
    """A sweep whose turn is a fact of now, not one that waits or is long past."""
    return bool(view.get("direction") and view.get("turned", True) and view.get("fresh", True))


def _waits(view: dict, now: datetime) -> list[dict]:
    """The sweeps of the coin that still wait, each with its symbol; not the
    side that has just turned."""
    done = view["direction"] if _turned(view) else None
    return [w | {"symbol": view["symbol"]} for w in view.get("waiting") or []
            if w["until_ts"] > now.timestamp() and w["direction"] != done]


def _left(until_ts: int, now: datetime) -> str:
    minutes = max(1, int((until_ts - now.timestamp()) // 60))
    hours, rest = divmod(minutes, 60)
    return f"còn {hours} giờ" + (f" {rest} phút" if rest and hours < 10 else "") if hours else f"còn {rest} phút"


def _away(level: float, price: float | None) -> str:
    return f" ({pct_text(price, level)})" if price is not None else ""


def _swept(w: dict) -> str:
    return f"quét {'đáy' if w['direction'] == 'LONG' else 'đỉnh'} {_POOLS.get(w['kind'], w['kind'])} {_price(w['pool'])}"


def _past(w: dict, price: float | None) -> bool:
    return price is not None and (price > w["level"] if w["direction"] == "LONG" else price < w["level"])


# ------------------------------------------------------------------ every coin

def _candle_line(v: dict) -> str:
    long, seen = v["direction"] == "LONG", []
    if v["pattern"]:
        seen.append(_PATTERNS.get(v["pattern"], v["pattern"]))
    if v["volume"] is not None:
        seen.append(f"volume {v['volume']:.1f}×")
    if not v["beyond_ema50"]:
        seen.append(f"chưa đóng {'trên' if long else 'dưới'} EMA50")
    return " · ".join([*seen, f"hỏng {'dưới' if long else 'trên'} {_price(v['ema50'])}"])


def _force(v: dict) -> str:
    if v["delta"] is None or v["volume"] is None:
        return "chưa đọc được nến H1"
    return (f"{'mua' if v['direction'] == 'LONG' else 'bán'} {_percent(v['delta'])} · volume {v['volume']:.1f}×"
            + (" · chưa chạm vùng" if v["checks"].get("zone") is False else ""))


def _short_of(v: dict) -> float:
    """How much of the asked force is missing, to put the closest coin first."""
    if v["delta"] is None or v["volume"] is None:
        return 9.0
    return (max(0.0, 1 - v["delta"] / v["min_delta"]) + max(0.0, 1 - v["volume"] / v["min_volume"])
            + (0.5 if v["checks"].get("zone") is False else 0.0))


def _to_level(v: dict, prices: dict) -> str:
    level, price = v["deep_level"], prices.get(v["symbol"])
    if price is not None and (price - level) * (1 if v["direction"] == "LONG" else -1) <= 0:
        return f"đã về {_price(level)}, chờ nến H1"
    return f"về {_price(level)}{_away(level, price)}"


def _to_break(w: dict, prices: dict) -> str:
    price, side = prices.get(w["symbol"]), "trên" if w["direction"] == "LONG" else "dưới"
    return f"{side} {_price(w['level'])}" + (", giá đã qua, chờ nến đóng" if _past(w, price) else _away(w["level"], price))


def _distance(level: float, price: float | None) -> float:
    return abs(level / price - 1) if price else 9.0


def _group(title: str, note: str, rows: list[tuple[dict, str]], limit: int | None) -> str:
    if not rows:
        return ""
    shown = rows[:limit]
    lines = [title, *([f"<i>{note}</i>"] if note else []),
             *(f"{side_icon(v['direction'])} <b>{_coin(v)}</b> · {said}" for v, said in shown)]
    if more := len(rows) - len(shown):
        unique = len({_coin(v) for v, _ in rows}) == len(rows)
        lines.append(f"<i>+{more} {'coin' if unique else 'setup'}</i>")
    return "\n".join(lines)


def needs_price(runs: dict) -> set[str]:
    """The coins whose line says how far a level is."""
    out = {v["symbol"] for m in (TREND, WAVE) if runs.get(m) for v in runs[m].coins if v.get("direction") and stage(m, v) == "DEEPER"}
    return out | {v["symbol"] for v in (runs[SHIFT].coins if runs.get(SHIFT) else []) if v.get("waiting")}


def scan_message(runs: dict, prices: dict[str, float | None], fates: dict[tuple[str, str], Fate], now: datetime,
                 weekdays_only: bool, next_runs: dict[str, datetime] | None = None, full: bool = False) -> dict:
    """`runs`: method -> its last stored scan, or None. `prices`: symbol -> the
    price now. `fates`: (method, symbol) -> fate(). `next_runs`: method -> its
    next scheduled scan, said while none is stored. `full`: every coin."""
    blocks = []
    for limit in (None, 25, 15, 10) if full else (_SHORT_LIST,):
        blocks = _blocks(runs, prices, fates, now, weekdays_only, next_runs or {}, full, limit)
        if len(re.sub(r"<[^>]+>", "", "\n\n".join(blocks))) <= _MAX_TEXT:
            break
    return {"text": "\n\n".join(blocks), "reply_markup": {"inline_keyboard": [[
        {"text": "Thu gọn", "callback_data": "scan:short"} if full else {"text": "Xem đủ", "callback_data": "scan:full"},
        {"text": "🔄 Làm mới", "callback_data": "scan:full" if full else "scan:short"}]]}}


def _blocks(runs, prices, fates, now, weekdays_only, next_runs, full: bool, limit: int | None) -> list[str]:
    coins = {m: [v for v in runs[m].coins if v.get("direction")] if runs.get(m) else [] for m in METHODS}
    at = {m: {s: [v for v in coins[m] if stage(m, v) == s] for s in ("READY", "HELD", "CANDLE", "DEEPER", "FAR")} for m in METHODS}
    waiting = {m: [w for v in (runs[m].coins if runs.get(m) else []) for w in _waits(v, now)] for m in (SWEEP, SHIFT)}
    ended = [(m, v, *_outcome(m, v, fates)) for m in METHODS for v in at[m]["READY"] + at[m]["HELD"] if _turned(v)]

    def sort_key(v: dict) -> tuple:  # a pattern first, then the volume
        return v["pattern"] is None, not v["beyond_ema50"], -(v["volume"] or 0)

    candle = sorted(at[TREND]["CANDLE"], key=sort_key)
    force = sorted(at[WAVE]["CANDLE"], key=_short_of)
    groups = [
        _group("✅ <b>ĐÃ GỬI</b>", "", [(v, f"{said} · {m}") for m, v, sent, said in ended if sent], None),
        _group("🚫 <b>KHÔNG GỬI</b>", "", [(v, f"{said} · {m}") for m, v, sent, said in ended if not sent], limit),
        _group(f"🕯 <b>CHỜ NẾN ĐẢO CHIỀU</b> · {TREND}", f"Cần nến H1 đảo chiều, volume ≥ {candle[0]['min_volume']:g}×" if candle else "",
               [(v, _candle_line(v)) for v in candle], limit),
        _group(f"🌊 <b>CHỜ M15 ĐẢO CHIỀU</b> · {SWEEP}", "Đã quét, cần nến M15 đóng qua đỉnh/đáy gần nhất",
               [(w, f"{_swept(w)} · {_left(w['until_ts'], now)}") for w in sorted(waiting[SWEEP], key=lambda w: -w["until_ts"])], limit),
        _group(f"💪 <b>CHỜ LỰC MUA/BÁN</b> · {WAVE}",
               f"Cần ≥ {force[0]['min_delta']:.0%} cùng chiều, volume ≥ {force[0]['min_volume']:g}×" if force else "",
               [(v, _force(v)) for v in force], limit),
        _group(f"🎯 <b>CHỜ PHÁ MỐC</b> · {SHIFT}", "Đã quét, cần nến H1 đóng qua mốc",
               [(w, _to_break(w, prices)) for w in sorted(
                   waiting[SHIFT], key=lambda w: (not _past(w, prices.get(w["symbol"])), _distance(w["level"], prices.get(w["symbol"]))))], limit),
        *(_group(f"↩️ <b>CHỜ HỒI THÊM</b> · {m}", "", [(v, _to_level(v, prices)) for v in sorted(
            at[m]["DEEPER"], key=lambda v: _distance(v["deep_level"], prices.get(v["symbol"])))], limit) for m in (TREND, WAVE)),
    ]
    if full:
        groups.append(_group(f"💤 <b>CÒN XA</b> · {TREND}", "", [(v, _far(v)) for v in at[TREND]["FAR"]], limit))
        if at[WAVE]["FAR"]:
            groups.append(f"💤 <b>CÒN XA</b> · {WAVE}\n{len(at[WAVE]['FAR'])} coin chưa có sóng H4 rõ")
    found = [g for g in groups if g]
    return [_head(runs, now), *(found or ["Chưa có coin nào đang chờ."]), *_warnings(runs, now, weekdays_only, next_runs), _NOTE]


def _far(v: dict) -> str:
    first = _missing(v)[0]
    if first == "pullback_age" and v["bars"] is None:
        return "chưa có nhịp hồi mới"
    return _TREND_MISS.get(first, first)


def _head(runs: dict, now: datetime) -> str:
    """The H1 candle the lists were read on; `candle_ts` is its open."""
    read = [v["candle_ts"] for m in (TREND, WAVE) if runs.get(m) and not _stale(runs[m], m, now)
            for v in runs[m].coins if v.get("candle_ts")]
    if not read:
        return "🔎 <b>SCAN</b>"
    at = datetime.fromtimestamp(max(read), timezone.utc) + timedelta(hours=1)
    return f"🔎 <b>SCAN</b> · nến H1 {_clock(at)}, nến kế {_clock(at + timedelta(hours=1))}"


def _stale(run, method: str, now: datetime) -> bool:
    return now - run.ran_at > timedelta(minutes=2 * _CANDLE_MINUTES[method])


def _warnings(runs: dict, now: datetime, weekdays_only: bool, next_runs: dict[str, datetime]) -> list[str]:
    lines, unread = [], set()
    for m in METHODS:
        run = runs.get(m)
        if run is None:
            at = next_runs.get(m)
            lines.append(f"⚠️ {m}: chưa có dữ liệu" + (f", lượt quét kế tiếp lúc {_clock(at)}" if at else ""))
            continue
        if _stale(run, m, now):
            lines.append(f"⚠️ {m}: lượt quét gần nhất lúc {run.ran_at.astimezone(VIETNAM):%H:%M %d/%m}, đã cũ. Scanner có thể đang lỗi.")
        unread |= {v["symbol"] for v in run.coins if not v.get("direction") and "waiting" not in v}
    if unread:
        lines.append(f"⚠️ {len(unread)} coin không đọc được ở lượt này")
    if weekdays_only and now.weekday() >= 5:  # UTC, as the rule itself
        lines.append(f"⚠️ {SWEEP}: {_WEEKEND}")
    return ["\n".join(lines)] if lines else []


_WEEKEND = "cuối tuần không gửi tín hiệu"


def next_run(cron: str | None, now: datetime) -> datetime | None:
    """The next time of a "minutes * * * *" schedule; None for any other kind."""
    minutes, *rest = (cron or "").split() or [""]
    if rest != ["*"] * 4 or not all(m.isdecimal() for m in minutes.split(",")):
        return None
    allowed = {int(m) for m in minutes.split(",")}
    start = now.replace(second=0, microsecond=0)
    return next((t for t in (start + timedelta(minutes=i) for i in range(1, 61)) if t.minute in allowed), None)


# ------------------------------------------------------------------ one coin

def coin_message(symbol: str, views: dict[str, dict], fates: dict[tuple[str, str], Fate], in_last_scan: bool,
                 active: list, now: datetime, weekdays_only: bool = False) -> dict:
    """`views`: method -> its view, read just now. `active`: open signals of the
    coin. What a method waits for comes first; one with nothing gets one line."""
    price = next((v["price"] for v in views.values() if v.get("price") is not None), None)
    if price is None:
        price = next((w["price"] for v in views.values() for w in v.get("waiting") or [] if w.get("price")), None)
    name = _coin({"symbol": symbol})
    busy, idle = [], []
    for method in METHODS:
        if method not in views:
            idle.append(f"{method}: không đọc được dữ liệu lúc này")
            continue
        blocks, nothing = _READ[method](views[method], fates, price, now)
        if blocks and method == TREND and not in_last_scan:
            blocks[-1] += "\n⚠️ Coin này không nằm trong lượt quét gần nhất"
        if blocks and method == SWEEP and weekdays_only and now.weekday() >= 5:
            blocks[-1] += f"\n⚠️ {_WEEKEND.capitalize()}"
        busy += blocks
        if not blocks:
            idle.append(f"{method}: {nothing}")
    blocks = [f"🔎 <b>SCAN {name}</b> · {_clock(now)}" + (f"\nGiá {num_text(price)}" if price is not None else "")]
    if active:
        blocks.append("\n".join(f"📡 Đang có tín hiệu #{s.id} {s.direction} mở · {s.method}" for s in active))
    blocks += busy
    if idle:
        blocks.append("💤 <b>Chưa có gì</b>\n" + "\n".join(idle))
    return {"text": "\n\n".join([*blocks, "<i>Chưa phải tín hiệu.</i>"]), "reply_markup": {"inline_keyboard": [
        [{"text": "🔄 Làm mới", "callback_data": f"c:{name}:scan"}], [binance_button(symbol)]]}}


def _block(method: str, direction: str, first: str, *lines: str) -> str:
    return "\n".join([f"{_NAMES[method]} <b>{method}</b> · {side_icon(direction)} {direction}", first, *(x for x in lines if x)])


def _said(outcome: Fate) -> str:
    sent, said = outcome
    return f"<b>Đã gửi {said}</b>" if sent else f"<b>Không gửi: {said}</b>"


def _zone(view: dict) -> str:
    low, high = view["zone"]
    first, *more = view["zones"]  # the prices are the first zone's
    return " + ".join([f"{first} {_price(low)}" if low == high else f"{first} {_price(low)}–{_price(high)}", *more])


def _trend_blocks(v: dict, fates: dict, price: float | None, now: datetime) -> tuple[list[str], str]:
    if v["direction"] is None:
        return [], "H4 chưa có xu hướng rõ"
    at, long = stage(TREND, v), v["direction"] == "LONG"
    if at == "FAR":
        return [], _far(v)
    if at == "READY":
        first = _said(_outcome(TREND, v, fates))
    elif at == "CANDLE":
        seen = [_PATTERNS.get(v["pattern"], "chưa có mẫu nến")] + ([f"{v['volume']:.1f}×"] if v["volume"] is not None else [])
        seen += [] if v["beyond_ema50"] else [f"chưa đóng {'trên' if long else 'dưới'} EMA50"]
        first = f"<b>Chờ: nến H1 đảo chiều, volume ≥ {v['min_volume']:g}×</b> (vừa rồi {', '.join(seen)})"
    else:
        first = f"<b>Chờ: giá {_to_level(v, {v['symbol']: price})}</b>, rồi có nến H1 đảo chiều"
    far = v["to_ema50"] is not None and v["to_ema50"] > v["max_to_ema50"]
    return [_block(TREND, v["direction"], first,
                   f"✅ Đã hồi về {_zone(v)}" if v["zone"] else "",
                   "⚠️ Đang ở vùng cản D1, D1 ngược chiều" if v["d1_blocked"] else "",
                   f"⚠️ Giá cách EMA50 H1 {v['to_ema50']:.1f} ATR, scanner chỉ xét khi ≤ {v['max_to_ema50']:g}" if far else "",
                   f"❌ Hỏng nếu H1 đóng {'dưới' if long else 'trên'} EMA50 {_price(v['ema50'])}")], ""


def _sweep_blocks(v: dict, fates: dict, price: float | None, now: datetime) -> tuple[list[str], str]:
    out = []
    if _turned(v):
        out.append(_block(SWEEP, v["direction"], _said(_outcome(SWEEP, v, fates)), f"✅ Đã {_swept(v)}", "✅ M15 đã đảo chiều"))
    for w in _waits(v, now):
        long = w["direction"] == "LONG"
        out.append(_block(SWEEP, w["direction"], f"<b>Chờ: nến M15 đóng qua {'đỉnh' if long else 'đáy'} gần nhất</b>",
                          f"✅ Đã {_swept(w)}", f"⏳ {_left(w['until_ts'], now).capitalize()}, quá hạn thì bỏ",
                          f"❌ Hỏng nếu H1 đóng {'dưới' if long else 'trên'} {_price(w['pool'])}"))
    if v["direction"] is None:
        return out, "chưa quét đỉnh/đáy nào"
    return out, "cú quét gần nhất đã đảo chiều từ trước" if v["turned"] else "cú quét gần nhất không đảo chiều"


def _wave_blocks(v: dict, fates: dict, price: float | None, now: datetime) -> tuple[list[str], str]:
    if not v.get("listed", True):
        return [], "không theo dõi coin này"
    if v["direction"] is None:
        return [], "chưa đủ dữ liệu để xét"
    if v["depth"] is None:
        return [], "chưa có sóng H4 đang hồi"
    at, long = stage(WAVE, v), v["direction"] == "LONG"
    if at == "FAR":
        return [], _WAVE_MISS[_missing(v)[0]]
    depth = f"✅ Đã hồi {_percent(v['depth'])} sóng H4"
    if at in ("READY", "HELD"):
        first = _said(_outcome(WAVE, v, fates))
    elif at == "DEEPER":
        first, depth = f"<b>Chờ: giá {_to_level(v, {v['symbol']: price})}</b>", f"⬜ Mới hồi {_percent(v['depth'])} sóng H4, cần {v['min_depth']:.1%}"
    else:
        last = "chưa đọc được" if v["delta"] is None else f"{_percent(v['delta'])}, {v['volume'] or 0:.1f}×"
        first = (f"<b>Chờ: nến H1 có {'mua' if long else 'bán'} chủ động ≥ {v['min_delta']:.0%}, volume ≥ {v['min_volume']:g}×</b> "
                 f"(vừa rồi {last})")
    return [_block(WAVE, v["direction"], first, depth, "⬜ Chưa chạm vùng nào" if v["checks"].get("zone") is False else "",
                   f"❌ Hỏng nếu {'phá đáy' if long else 'vượt đỉnh'} cũ {_price(v['old_low'])}")], ""


def _shift_blocks(v: dict, fates: dict, price: float | None, now: datetime) -> tuple[list[str], str]:
    if not v.get("listed", True):
        return [], "không theo dõi coin này"
    out = []
    if _turned(v):
        out.append(_block(SHIFT, v["direction"], _said(_outcome(SHIFT, v, fates)), f"✅ Đã {_swept(v)}",
                          f"✅ H1 đã đóng qua mốc {_price(v['choch_level'])}", f"✅ Chế độ {v['mode'].upper()}"))
    for w in _waits(v, now):
        ago = max(0, int((now.timestamp() - w["sweep_ts"]) // 3600 - 1))  # since that candle closed
        out.append(_block(SHIFT, w["direction"], f"<b>Chờ: H1 đóng {_to_break(w, {w['symbol']: price})}</b>",
                          f"✅ Đã {_swept(w)}, {f'{ago} giờ trước' if ago else 'vừa xong'}", f"✅ Chế độ {w['mode'].upper()}",
                          f"⏳ {_left(w['until_ts'], now).capitalize()}, quá hạn thì bỏ"))
    return out, "chưa có cú quét đúng chế độ nào đang chờ"


_READ = {TREND: _trend_blocks, SWEEP: _sweep_blocks, WAVE: _wave_blocks, SHIFT: _shift_blocks}
