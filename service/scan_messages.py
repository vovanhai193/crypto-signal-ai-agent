"""The answers to /scan: what the scanner saw, in words. Not a signal: no
entry, stop or target, and no text of the agent. The numbers come from
toolkit/scan.py; coins are grouped by what they wait for, not by a score,
because a coin one condition short became a signal within 12 hours only about
one time in ten (2026-12-26, 48 cases)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from service.real_messages import _VIETNAM, _num, binance_button
from service.telegram import _pct

_PATTERNS = {"engulfing": "nến nhấn chìm", "morning_star": "sao mai", "evening_star": "sao hôm", "pinbar": "pinbar",
             "engulfing_after_pause": "nhấn chìm cách nến nghỉ"}
_POOLS = {"day": "ngày trước", "week": "tuần trước", "swing": "H4"}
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


def _coin(view: dict) -> str:
    return view["symbol"].split("/")[0]


def _name(view: dict) -> str:
    return f"<b>{_coin(view)} {view['direction']}</b>"


def _clock(at: datetime) -> str:
    return at.astimezone(_VIETNAM).strftime("%H:%M")


def _closed_at(view: dict, minutes: int) -> datetime:
    """When the candle the view was read on closed (`candle_ts` is its open)."""
    return datetime.fromtimestamp(view["candle_ts"], timezone.utc) + timedelta(minutes=minutes)


def _missing(view: dict) -> list[str]:
    return [name for name, ok in view["checks"].items() if not ok]


def stage(view: dict) -> str:
    """READY, CANDLE (only the confirmation candle is missing), DEEPER (the
    pullback must go further first), FAR."""
    missing = set(_missing(view))
    if not missing:
        return "READY"
    if missing == {"confirmation"}:
        return "CANDLE"
    if "pullback_depth" in missing and missing <= {"pullback_depth", "confirmation"} and view["deep_level"] is not None:
        return "DEEPER"
    return "FAR"


def _head(view: dict, price: float | None) -> str:
    return f"{_name(view)} · giá {_num(price)}" if price is not None else _name(view)


def _zone(view: dict) -> str:
    low, high = view["zone"]
    first, *more = view["zones"]  # the prices are the first zone's
    at = _num(_short(low)) if low == high else f"{_num(_short(low))}–{_num(_short(high))}"
    return " + ".join([f"{first} ({at})", *more])


def _last_candle(view: dict) -> str:
    seen = _PATTERNS.get(view["pattern"], "chưa có mẫu nến")
    volume = "" if view["volume"] is None else f", volume {view['volume']:.1f}×"
    side = "trên" if view["direction"] == "LONG" else "dưới"
    return f"{seen}{volume}{'' if view['beyond_ema50'] else f', chưa đóng {side} EMA50'}"


def _waits_for_candle(view: dict, price: float | None) -> str:
    under = "dưới" if view["direction"] == "LONG" else "trên"
    lines = [_head(view, price)]
    if view["zone"]:
        lines.append(f"Đã hồi về {_zone(view)}")
    return "\n".join(lines + [
        f"Chờ: nến H1 đảo chiều, volume ≥ {view['min_volume']:g}×",
        f"(nến vừa rồi: {_last_candle(view)})",
        f"Hỏng nếu: H1 đóng {under} EMA50 ({_num(_short(view['ema50']))})"])


def _short(price: float) -> float:
    return float(f"{price:.6g}")


def _waits_for_depth(view: dict, price: float | None) -> str:
    level, sign = view["deep_level"], 1 if view["direction"] == "LONG" else -1
    reached = price is not None and sign * (price - level) <= 0
    if reached:
        wait = f"Giá đã tới mức cần hồi {_num(_short(level))}, chờ nến H1 xác nhận"
    else:
        move = f" ({_pct(price, level)})" if price is not None else ""
        wait = f"Chờ: giá về {_num(_short(level))}{move}, rồi có nến H1 xác nhận"
    return "\n".join([_head(view, price), wait] + ([f"Vùng đỡ: {_zone(view)}"] if view["zone"] else []))


def _ready(view: dict, price: float | None, fate: str) -> str:
    return f"{_head(view, price)}\n{fate}"


def fate(signal, shadow) -> str:
    """What became of a coin that met every condition."""
    if signal is not None:
        return f"Đã gửi tín hiệu #{signal.id}"
    if shadow is not None:
        return f"Không gửi: {_HELD.get(shadow.skip_reason, 'bị giữ lại để theo dõi thêm')}"
    return "Đủ điều kiện, scanner chưa gửi tín hiệu cho nến này"


def _stale(at: datetime, now: datetime, minutes: int) -> bool:
    return now - at > timedelta(minutes=2 * minutes)


def _age(run, now: datetime, minutes: int) -> list[str]:
    if not _stale(run.ran_at, now, minutes):
        return []
    at = run.ran_at.astimezone(_VIETNAM)
    return [f"⚠️ Lượt quét gần nhất lúc {at:%H:%M %d/%m}, đã cũ. Scanner có thể đang lỗi."]


def scan_message(trend, sweep, prices: dict[str, float | None], fates: dict[tuple[str, str], str], now: datetime,
                 weekdays_only: bool, next_runs: dict[str, datetime] | None = None) -> dict:
    """`trend` / `sweep`: the last stored scan of each method, or None.
    `prices`: symbol -> the price now. `fates`: (method, symbol) -> fate().
    `next_runs`: method -> its next scheduled scan, said while none is stored."""
    blocks, head, shown = [], "🔎 <b>SCAN</b>", []
    if trend is None:
        blocks.append("🧭 <b>HỒI TRONG XU HƯỚNG</b>\n" + _no_data(next_runs, "trend-pullback"))
    else:
        coins = [v for v in trend.coins if v.get("direction")]
        if coins:
            at = max(_closed_at(v, 60) for v in coins)
            if not _stale(trend.ran_at, now, 60):
                head += f" · nến H1 đóng lúc {_clock(at)}, nến kế {_clock(at + timedelta(hours=1))}"
        groups: dict[str, list[dict]] = {"READY": [], "CANDLE": [], "DEEPER": [], "FAR": []}
        for v in coins:
            groups[stage(v)].append(v)
        shown += [v for group in groups.values() for v in group]
        blocks += ["\n".join(_age(trend, now, 60))]
        for key, title, line in (
                ("READY", "✅ <b>ĐỦ ĐIỀU KIỆN</b>", lambda v, p: _ready(v, p, fates[("trend-pullback", v["symbol"])])),
                ("CANDLE", "🕯 <b>CHỜ NẾN XÁC NHẬN</b>", _waits_for_candle),
                ("DEEPER", "↩️ <b>CHỜ GIÁ HỒI THÊM</b>", _waits_for_depth)):
            if groups[key]:
                blocks.append(title + "\n" + "\n\n".join(line(v, prices.get(v["symbol"])) for v in groups[key]))
        if groups["FAR"]:
            blocks.append("💤 <b>CÒN XA</b>\n" + "\n".join(
                f"{_coin(v)} {v['direction']}: {_TREND_MISS.get(_missing(v)[0], _missing(v)[0])}" for v in groups["FAR"]))
        if not coins:
            blocks.append("Chưa có coin nào đang hồi trong xu hướng H4.")
        unread = len(trend.coins) - len(coins)
        if unread:
            blocks.append(f"{unread} coin không đọc được ở lượt này.")
    blocks.append(_sweep_block(sweep, prices, fates, now, weekdays_only, next_runs))
    if sweep is not None:
        shown += [v for v in sweep.coins if v.get("direction")]
    blocks.append("<i>Đây chưa phải tín hiệu, đa số sẽ không thành lệnh.</i>")
    names = list(dict.fromkeys(_coin(v) for v in shown))
    keys = [{"text": n, "callback_data": f"c:{n}:scan"} for n in names]
    return {"text": "\n\n".join([head, *(b for b in blocks if b)]),
            "reply_markup": {"inline_keyboard": [keys[i:i + 5] for i in range(0, len(keys), 5)]} if keys else None}


def _no_data(next_runs: dict[str, datetime] | None, method: str) -> str:
    at = (next_runs or {}).get(method)
    return "Chưa có dữ liệu." + (f" Lượt quét kế tiếp lúc {_clock(at)}, có kết quả sau khoảng 1 phút." if at else "")


def next_run(cron: str | None, now: datetime) -> datetime | None:
    """The next time of a "minutes * * * *" schedule; None for any other kind."""
    minutes, *rest = (cron or "").split() or [""]
    if rest != ["*"] * 4 or not all(m.isdecimal() for m in minutes.split(",")):
        return None
    allowed = {int(m) for m in minutes.split(",")}
    start = now.replace(second=0, microsecond=0)
    return next((t for t in (start + timedelta(minutes=i) for i in range(1, 61)) if t.minute in allowed), None)


def _sweep_block(sweep, prices, fates, now: datetime, weekdays_only: bool, next_runs=None) -> str:
    lines = ["🌊 <b>QUÉT THANH KHOẢN</b>"]
    if sweep is None:
        return "\n".join(lines + [_no_data(next_runs, "liquidity-sweep")])
    lines += _age(sweep, now, 15)
    coins = [v for v in sweep.coins if v.get("direction")]
    for v in coins:
        missing = _missing(v)
        lines.append(f"{_head(v, prices.get(v['symbol']))}\n{_swept(v)}\n" + (
            "Không gửi: " + ", ".join(_SWEEP_MISS.get(m, m) for m in missing) if missing
            else fates[("liquidity-sweep", v["symbol"])]))
    if not coins:
        lines.append("Chưa có cú quét mới nào vừa đảo chiều.")
    if weekdays_only and now.weekday() >= 5:  # UTC, as the rule itself
        lines.append("Cuối tuần không gửi tín hiệu loại này.")
    return "\n".join(lines)


def _swept(view: dict) -> str:
    side = "đáy" if view["direction"] == "LONG" else "đỉnh"
    return f"Đã quét {side} {_POOLS.get(view['kind'], view['kind'])} {_num(_short(view['pool']))}"


# ------------------------------------------------------------------ one coin

def coin_message(symbol: str, views: dict[str, dict], fates: dict[tuple[str, str], str], in_last_scan: bool,
                 active: list, now: datetime) -> dict:
    """`views`: method -> its view, read just now. `active`: open signals of the coin."""
    price = next((v["price"] for v in views.values() if v.get("price") is not None), None)
    head = f"🔎 <b>SCAN {symbol.split('/')[0]}</b> · {_clock(now)}" + (f"\nGiá {_num(price)}" if price is not None else "")
    blocks = [head]
    if active:
        blocks.append("\n".join(f"📡 Đang có tín hiệu #{s.id} {s.direction} mở" for s in active))
    trend, sweep = views.get("trend-pullback"), views.get("liquidity-sweep")
    blocks.append("🧭 <b>HỒI TRONG XU HƯỚNG</b>\n" + (
        "Không đọc được dữ liệu lúc này." if trend is None else _trend_detail(trend, fates, in_last_scan)))
    blocks.append("🌊 <b>QUÉT THANH KHOẢN</b>\n" + (
        "Không đọc được dữ liệu lúc này." if sweep is None else _sweep_detail(sweep, fates)))
    blocks.append("<i>Đây chưa phải tín hiệu.</i>")
    return {"text": "\n\n".join(blocks), "reply_markup": {"inline_keyboard": [[binance_button(symbol)]]}}


def _trend_detail(v: dict, fates: dict, in_last_scan: bool) -> str:
    if v["direction"] is None:
        h = v["h4"]
        return ("Không xét: H4 chưa có xu hướng rõ.\n"
                f"Giá H4 {_num(h['last_close'])}, EMA20 {_num(_short(h['ema_fast']))}, EMA50 {_num(_short(h['ema_slow']))}. "
                "Cần giá, EMA20, EMA50 xếp cùng một chiều.")
    ok, long = v["checks"], v["direction"] == "LONG"

    def line(check: str, good: str, bad: str) -> str:
        return f"✅ {good}" if ok.get(check) else f"⬜ {bad}"

    depth = "chưa đo được" if v["depth"] is None else f"{v['depth']:.0%} sóng đẩy"
    deep = "" if v["deep_level"] is None else f", tức về {_num(_short(v['deep_level']))}"
    stretched = v["gap"] >= v["min_gap"]
    weak = (f"Giá H4 đã chạy xa EMA20 {v['stretch']:.1f} ATR (tối đa {v['max_stretch']:g})" if stretched
            else f"Xu hướng H4 yếu: EMA20–EMA50 cách {v['gap']:.2f} ATR (cần {v['min_gap']:g})")
    funding = "" if v["funding"] is None else f" (funding {v['funding'] * 100:.3f}%)"
    zone = _zone(v) if v["zone"] else ""
    if v["to_zone"] is None:
        away = "Chưa có vùng để đo khoảng cách"
    elif v["to_zone"] > v["max_to_zone"]:
        away = f"Giá đã rời vùng vào: cách {v['to_zone']:.1f} ATR (tối đa {v['max_to_zone']:g})"
    else:
        away = f"Giá đã quay lại {'dưới' if long else 'trên'} EMA50 H1"
    # No leg to measure (toolkit/market.py::pullback_leg): one line for both checks.
    no_pullback = (f"⬜ Chưa có nhịp hồi mới: nến vừa rồi là {'đỉnh cao' if long else 'đáy thấp'} nhất "
                   f"{v['leg_window']} nến H1")
    lines = [
        f"{_name(v)} · đạt {sum(map(bool, ok.values()))}/{len(ok)} điều kiện",
        line("trend_strength", f"Xu hướng H4 rõ (EMA20–EMA50 cách {v['gap']:.2f} ATR)", weak),
        *([no_pullback] if v["bars"] is None else [
            line("pullback_age", f"Đã hồi {v['bars']} nến H1", f"Mới hồi {v['bars']} nến H1 (cần {v['min_bars']})")]),
        line("setup_zone", f"Đã chạm {zone}", "Chưa chạm vùng vào nào (OB, đỉnh/đáy sóng trước, EMA50)"),
        *([] if v["bars"] is None else [
            line("pullback_depth", f"Hồi {depth}", f"Hồi nông: {depth} (cần {v['min_depth']:.1%}{deep})")]),
        line("confirmation", f"Nến xác nhận: {_last_candle(v)}",
             f"Chưa có nến xác nhận: {_last_candle(v)} (cần mẫu nến, ≥ {v['min_volume']:g}×, đóng {'trên' if long else 'dưới'} EMA50)"),
        line("near_zone", "Giá còn sát vùng vào", away),
        line("volatility", f"Biến động vừa phải (1 nến H1 ≈ {v['atr_pct']:.1f}%)",
             f"Biến động 1 nến H1 ≈ {v['atr_pct']:.2f}% (cần {v['atr_band'][0]:g}–{v['atr_band'][1]:g}%)"),
        line("not_crowded", f"Không quá đông một phía{funding}", f"Quá đông cùng phía với lệnh{funding}"),
        "⚠️ Đang ở vùng cản D1, D1 ngược chiều" if v["d1_blocked"] else "✅ Chưa tới vùng cản D1",
    ]
    if v["to_ema50"] is not None and v["to_ema50"] > v["max_to_ema50"]:
        lines.append(f"⬜ Giá cách EMA50 H1 {v['to_ema50']:.1f} ATR (scanner chỉ xét khi ≤ {v['max_to_ema50']:g})")
    if not _missing(v):
        lines.append(fates[("trend-pullback", v["symbol"])])
    elif not in_last_scan:
        lines.append("Coin này không nằm trong lượt quét gần nhất.")
    return "\n".join(lines)


def _sweep_detail(v: dict, fates: dict) -> str:
    if v["direction"] is None:
        return "Gần đây chưa quét đỉnh/đáy nào."
    lines = [_name(v), f"✅ {_swept(v)}, râu tới {_num(_short(v['extreme']))}"]
    if not v["turned"]:
        return "\n".join(lines + ["⬜ M15 chưa đảo chiều (CHoCH)"])
    broke = "" if v["choch_level"] is None else f", phá {_num(_short(v['choch_level']))}"
    lines.append(f"{'✅' if v['fresh'] else '⬜'} M15 đã đảo chiều (CHoCH){broke}" + ("" if v["fresh"] else ", nhưng đã cũ"))
    ok = v["checks"]
    if v["volume"] is not None:
        lines.append(f"{'✅' if ok['sweep_volume'] else '⬜'} Volume cú quét {v['volume']:.1f}× (cần {v['min_volume']:g}×)")
    lines.append(f"{'✅' if ok['confidence'] else '⬜'} Độ tin cậy {v['confidence']:.0%} (cần {v['min_confidence']:.0%})")
    lines += [f"⬜ {_SWEEP_MISS[c][0].upper()}{_SWEEP_MISS[c][1:]}" for c in ("no_close_back", "internal_fvg", "weekday") if not ok.get(c, True)]
    if v["fresh"] and not _missing(v):
        lines.append(fates[("liquidity-sweep", v["symbol"])])
    return "\n".join(lines)
