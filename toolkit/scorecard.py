"""The analysis block of a signal's Telegram message, built by code from the
snapshot so every message grades the same way and no number is typed by the
LLM: scripts/local_run.py stamps the latest snapshot's block onto emit_signal.
Display only: nothing here decides anything.

One line per question (trend, zone, reaction...), in plain words, each marked
✅ (holds) / ⚠️ (weak) / ➖ (neither). Facts that are only normal are left out;
a bad one never is. trend-pullback and liquidity-sweep end with what kept the
setup from the ⭐."""

from __future__ import annotations

from decimal import Decimal

OK, WEAK, INFO = "✅", "⚠️", "➖"

_HTF_TREND = {"with": (OK, "H4 cùng chiều"), "against": (WEAK, "H4 ngược chiều"),
              "mixed": (INFO, "H4 chưa rõ chiều")}

# Why a setup has no ⭐: each condition (review `checks` + `high_q`), as it reads when it fails.
_TREND_MISSES = {
    "trend_strength": "xu hướng H4 yếu", "pullback_age": "nhịp hồi quá ngắn", "setup_zone": "không có vùng vào",
    "pullback_depth": "hồi nông", "confirmation": "nến xác nhận chưa đủ", "near_zone": "entry xa vùng",
    "volatility": "biến động bất thường", "not_crowded": "quá đông một phía", "confluence": "chưa đủ vùng trùng nhau",
    "rr1": "TP đầu gần", "funding_not_extreme": "funding quá lệch", "poc": "không trùng PoC",
}
_SWEEP_MISSES = {
    "no_close_back": "đã đóng lại qua pool", "weekday": "cuối tuần", "sweep_volume": "volume nến quét chưa đủ lớn",
    "confidence": "độ tin cậy chưa đủ cao", "rr1": "TP đầu gần", "wick": "râu quét nông",
    "rejection_wick": "nến quét không để lại râu rõ",
    "internal_fvg": "CHoCH không để lại FVG", "room": "pool đối diện quá gần",
}


def _line(mark: str, text: str) -> str:
    return f"{mark} {text}"


def _num(price: float) -> str:
    """6 significant digits, never as a power of ten (PEPE-sized prices)."""
    return format(Decimal(f"{price:.6g}"), "f")


def _conditions(review: dict) -> dict[str, bool]:
    """The ⭐ conditions, each counted once: a name in both `checks` and
    `high_q` (e.g. a mandatory floor and a stricter ⭐ bar) holds only when
    both hold. `clear_of_d1_zone` is left out: it is a D1 gate shown by its own line."""
    out: dict[str, bool] = {}
    for group in (review.get("checks") or {}, review.get("high_q") or {}):
        for name, held in group.items():
            if name not in ("passed", "clear_of_d1_zone"):   # D1 gate: own D1 line, not a ⭐ condition
                out[name] = out.get(name, True) and bool(held)
    return out


def _no_star(review: dict, names: dict[str, str]) -> list[str]:
    """What kept the setup from the ⭐; nothing when it has it."""
    missing = [names.get(k, k) for k, held in _conditions(review).items() if not held]
    return [f"Chưa đạt ⭐: {', '.join(missing)}"] if missing else []


def _d1_line(d1: dict | None, direction: str | None) -> str:
    """D1 context: a red warning at a strong D1 zone against the trade, else with
    the trade, a pullback inside a D1 counter-move (how far the D1
    resistance/support is), or no data."""
    ct = (d1 or {}).get("counter_trend")
    if (d1 or {}).get("blocked"):
        side = "vùng hỗ trợ D1" if direction == "SHORT" else "vùng cản D1"
        return f"\u2757 Giá đang ở {side}, D1 ngược chiều"
    if ct is None:
        return _line(INFO, "Không đủ dữ liệu D1")
    if not ct:
        return _line(OK, "D1 cùng chiều lệnh")
    side = "hỗ trợ D1" if direction == "SHORT" else "cản D1"
    nearest = d1.get("nearest")
    if nearest and nearest.get("distance_atr", -1) >= 0:
        return _line(OK, f"D1 đang hồi, {side} còn cách {nearest['distance_atr']:.1f} ATR ngày")
    return _line(OK, f"D1 đang hồi, chưa có {side} phía trước")


def zone_names(zone: dict, direction: str | None) -> list[str]:
    """Reacted zones in words: "OB H1", "breaker H4", "đỉnh sóng trước", "EMA50"."""
    names = []
    for z in zone.get("zones") or []:
        if not z.get("at_reaction"):
            continue
        if z["type"] == "order_block":
            frame = str(z.get("timeframe") or "")
            names.append(f"{'breaker' if z.get('kind') == 'breaker' else 'OB'} {frame[-1:].upper()}{frame[:-1]}".strip())
        elif z["type"] == "prior_high":
            names.append("đáy sóng trước" if direction == "SHORT" else "đỉnh sóng trước")
        elif z["type"] == "ema50":
            names.append("EMA50")
    return names


def _trend_line(strong: bool, d1: dict | None, direction: str | None) -> list[str]:
    """H4 and D1 in one line; a strong D1 zone against the trade keeps its own."""
    way = {"LONG": "tăng", "SHORT": "giảm"}.get(direction, "")
    text = f"Xu hướng: H4 {way} ".rstrip() + (" rõ" if strong else " yếu")
    d1_text = _d1_line(d1, direction)
    if (d1 or {}).get("blocked"):
        return [_line(OK if strong else WEAK, text), d1_text]
    if d1_text.startswith(OK):
        text += ", " + d1_text.removeprefix(f"{OK} ").removesuffix(" lệnh")
    else:
        text += ", không có dữ liệu D1"   # the D1 check never ran: say so
    return [_line(OK if strong else WEAK, text)]


def _zone_line(zone: dict | None, direction: str | None, conds: dict) -> str:
    names = zone_names(zone or {}, direction)
    if not names:
        return _line(WEAK, "Không có vùng vào (OB, đỉnh/đáy sóng trước, EMA50)")
    text = "Vùng vào: " + " + ".join(names)
    if (zone or {}).get("fib_band"):
        text += " + Fibo 50–61.8%"
    near = conds.get("near_zone", True)
    dist = (zone or {}).get("entry_to_zone_atr")
    if not near and dist is not None:
        return _line(WEAK, text + f" — entry đã cách vùng {dist:.1f} ATR")
    return _line(OK, text)


def _depth_line(fib: dict | None, min_depth: float, ok: bool) -> str | None:
    """How deep the pullback went on its impulse (toolkit.setup_zones.pullback_fib)."""
    if not fib:
        return None
    depth = fib["pullback_depth"]
    if ok:
        return _line(OK, f"Nhịp hồi: {depth:.0%} sóng đẩy")
    return _line(WEAK, f"Nhịp hồi: nông, mới {depth:.0%} sóng đẩy (cần ≥ {min_depth:.1%})")


_PATTERNS = {"engulfing": "nến nhấn chìm", "morning_star": "sao mai", "evening_star": "sao hôm",
             "pinbar": "pinbar râu dài", "engulfing_after_pause": "nhấn chìm"}


def _confirmation_line(c: dict | None, min_volume: float, direction: str | None) -> str | None:
    if not c:
        return None
    ema_side = "dưới" if direction == "SHORT" else "trên"
    parts = [_PATTERNS.get(c.get("pattern"), "không có mẫu nến")
             + (f" cách {c['pause_bars']} nến nghỉ" if c.get("pause_bars") else "")]
    vol = c.get("volume_ratio")
    if vol is not None:
        parts.append(f"volume {vol:.1f}×" + ("" if c.get("volume_ok") else f" (cần {min_volume:g}×)"))
    parts.append(f"đóng {ema_side} EMA50" if c.get("close_beyond_ema_slow") else f"chưa đóng {ema_side} EMA50")
    return _line(OK if c.get("ok") else WEAK, "Phản ứng: " + ("" if c.get("ok") else "chưa đủ, ") + ", ".join(parts))


def break_line(brk: dict | None, direction: str | None) -> str | None:
    """The pullback's newest high (SHORT: low) was closed through."""
    if not brk or not brk["broken"]:
        return None
    return _line(OK, f"Phá {'đáy' if direction == 'SHORT' else 'đỉnh'} hồi H1 gần nhất {_num(brk['level'])}"
                 + ("" if brk["beyond_wick"] else " (đóng vượt thân nến, chưa vượt râu)"))


def poc_line(poc: dict | None) -> str | None:
    """The reaction met the volume PoC of the impulse (toolkit.setup_zones.impulse_poc)."""
    if not poc:
        return None
    return _line(OK, f"PoC: trùng {_num(poc['level'])}") if poc["at_poc"] else _line(INFO, "PoC: không trùng")


def wait_line(zone: list[float] | None) -> str | None:
    if not zone:
        return None
    return f"⏳ Giá đã chạy một đoạn, nên chờ hồi về {_num(zone[0])}–{_num(zone[1])} (38–50% nến xác nhận)"


def trend_pullback(review: dict | None, geometry: dict | None = None) -> str | None:
    """`review`: toolkit.market.review_facts; `geometry`: the snapshot's
    setup_geometry (setup zone, direction, thresholds)."""
    if not review:
        return None
    geometry = geometry or {}
    params = geometry.get("params") or {}
    zone = geometry.get("setup_zone")
    direction = geometry.get("direction")
    conds = _conditions(review)
    filters = review["filters"]
    lines = [
        *_trend_line(conds.get("trend_strength", True), review.get("d1_zone"), direction),
        _zone_line(zone, direction, conds),
        poc_line(review.get("poc")),
        _depth_line((zone or {}).get("pullback_fib"), params.get("min_pullback_fib", 0.382),
                    conds.get("pullback_depth", True)),
        _confirmation_line(review.get("confirmation"), params.get("reaction_volume", 1.4), direction),
        break_line(review.get("pullback_break"), direction),
        wait_line(review.get("wait_zone")),
    ]
    if not conds.get("volatility", True):
        lines.append(_line(WEAK, f"Biến động: bất thường (1 nến H1 ≈ {filters['volatility']['atr_pct_h1']:.1f}% giá)"))
    if filters["session"].get("label") == "thin":
        thin = filters["session"].get("thin_utc7")
        lines.append(_line(WEAK, "Thanh khoản: giờ vắng" + (f" ({thin[0]}h–{thin[1]}h VN)" if thin else "")))
    names = _TREND_MISSES if review.get("poc") else {**_TREND_MISSES, "poc": "không đo được PoC"}
    return "\n".join([*filter(None, lines), *_no_star(review, names)])


_POOL_NAMES = {"day": "ngày trước", "week": "tuần trước", "swing": "swing H4"}


def liquidity_sweep(review: dict | None) -> str | None:
    """`review`: toolkit.sweep.review_facts."""
    if not review:
        return None
    conds = _conditions(review)
    q, long, parts = review["sweep_quality"], review["direction"] == "LONG", review["confidence"]["parts"]
    d1, sweep, against = review.get("d1_level"), review["sweep"], review.get("h4_against")
    lines = []
    if against is not None:
        lines.append(_line(WEAK if against else OK, f"Xu hướng: H4 đang {'tăng' if long != against else 'giảm'}, "
                                                    f"{'ngược' if against else 'thuận'} lệnh"))
    # The sweep, the break and the nearest level are written here, not by the
    # agent: it mixed them up (DOGE 2026-12-24).
    number = f" (lần {sweep['number']})" if sweep["number"] > 1 else ""
    volume = f", volume {q['rel_volume']:.1f}×" if q.get("rel_volume") is not None else ""
    rejected = conds.get("rejection_wick", True)
    lines.append(_line(OK if rejected and conds.get("wick", True) and conds.get("sweep_volume", True) else WEAK,
                       f"Cú quét: quét {'đáy' if long else 'đỉnh'} {_POOL_NAMES.get(sweep['kind'], sweep['kind'])} "
                       f"{sweep['pool']:.7g}{number}, râu tới {sweep['extreme']:.7g}{volume}"
                       + ("" if rejected else ", nến quét không để lại râu rõ, dễ là sắp breakout")))
    if review["choch_bars"] is not None:
        level = review.get("choch_level")
        broke = "M15 đã đổi cấu trúc" if level is None else f"M15 đã phá {level:.7g}"
        lines.append(_line(OK, f"Đảo chiều: {broke}, nhịp bật mạnh") if "displacement_fvg" in parts
                     else _line(INFO, f"Đảo chiều: {broke}, nhưng nhịp bật chưa mạnh"))
    # Signs that the level is really breaking; normal OI and funding are left out.
    if "oi_building" in parts:
        heavy = " kèm volume cực lớn" if "extreme_volume_oi_up" in parts else ""
        lines.append(_line(WEAK, f"OI: tăng {review['oi_change_after_sweep_pct']:.1f}% sau cú quét{heavy}, có thể là phá thật"))
    if "funding_with_breakout" in parts:
        lines.append(_line(WEAK, "Funding: lệch mạnh theo hướng cú phá"))
    if "near_obstacle" in parts:
        near = review["nearest_obstacle"]
        name = "Kháng cự" if near["side"] == "resistance" else "Hỗ trợ"
        at = f" {near['level']:.7g}" if near.get("level") is not None else ""
        lines.append(_line(WEAK, f"{name} H4{at} rất gần, chỉ cách entry {near['pct']:.1f}%"))
    if d1:
        name = f"{'đáy' if long else 'đỉnh'} cũ"
        lines.append(_line(OK, f"Vùng D1: quét đúng {name} {d1['level']:.7g}") if d1["reached"]
                     else _line(WEAK if d1["h4_against"] else INFO,
                                f"Vùng D1: chưa tới {name} {d1['level']:.7g} (cách entry {d1['pct']:.1f}%)"))
    names = _SWEEP_MISSES if review.get("nearest_obstacle") else {**_SWEEP_MISSES, "room": "không đo được pool đối diện"}
    return "\n".join([*lines, *_no_star(review, names)])


_BREAK_LEVEL = {
    ("wave", "LONG"): "Phá đỉnh gần nhất của sóng giảm",
    ("wave", "SHORT"): "Phá đáy gần nhất của sóng tăng",
    ("sideway", "LONG"): "Phá biên trên vùng đi ngang",
    ("sideway", "SHORT"): "Phá biên dưới vùng đi ngang",
}


_WATCH_LEVEL = {
    ("wave", "LONG"): "Phá đỉnh sóng giảm", ("wave", "SHORT"): "Phá đáy sóng tăng",
    ("sideway", "LONG"): "Phá biên trên vùng đi ngang", ("sideway", "SHORT"): "Phá biên dưới vùng đi ngang",
}


def breakout_watch(facts: dict | None) -> str | None:
    """The body of the THEO DÕI note sent for a breakout-volume shadow
    (service/telegram.py::format_watch_note): what broke and the close that
    ends the idea. No entry, stop or target. None unless every check holds."""
    if not facts or not all(facts["checks"].values()):
        return None
    long, level = facts["direction"] == "LONG", _num(facts["level"])
    lines = [
        _line(OK, f"{_WATCH_LEVEL[facts['level_type'], facts['direction']]} {level}, vượt {facts['break_atr']:.1f} ATR"),
        _line(OK, f"Volume {facts['rel_volume']:.1f}× trung bình"),
        _line(OK, f"Nến phá mạnh, thân {facts['body_atr']:.1f} ATR"),
    ]
    if facts.get("htf_trend") == "with":
        lines.append(_line(OK, f"H4 đang {'tăng' if long else 'giảm'}"))
    lines += [
        _line(INFO, f"Đã cách EMA20 {facts['ema_fast_distance_atr']:.1f} ATR"),
        _line(WEAK, f"Cú phá hỏng nếu nến H1 đóng lại {'dưới' if long else 'trên'} {level}"),
    ]
    return "\n".join(lines)


def breakout_volume(facts: dict | None) -> str | None:
    """`facts`: toolkit.breakout.breakout_facts. No ⭐ for this method."""
    if not facts:
        return None
    dist = facts.get("ema_fast_distance_atr")
    lines = [
        _line(OK, f"{_BREAK_LEVEL[facts['level_type'], facts['direction']]}, vượt {facts['break_atr']:.1f} ATR"),
        _line(OK, f"Volume {facts['rel_volume']:.1f}× trung bình"),
    ]
    if facts.get("body_atr") is not None:
        lines.append(_line(OK, f"Nến phá mạnh, thân {facts['body_atr']:.1f} ATR"))
        lines.append(_line(OK, "Đóng dứt khoát, gần đỉnh nến" if facts["direction"] == "LONG" else "Đóng dứt khoát, gần đáy nến")
                     if facts["decisive_close"] else _line(INFO, "Nến phá có râu ngược đáng kể"))
        n = facts["level_touches"]
        lines.append(_line(OK if facts["clear_level"] else INFO,
                           f"Mốc đã được chạm {n} lần" if n else "Mốc chưa được chạm lại trong 24 giờ"))
        lines.append(_line(OK, "Giá đã nén trước cú phá") if facts["squeezed"]
                     else _line(INFO, "Chưa có nén giá trước cú phá"))
    if dist is not None:
        lines.append(_line(INFO, f"Cách EMA20 {dist:.1f} ATR"))
    trend = _HTF_TREND.get(facts.get("htf_trend"))
    if trend:
        lines.append(_line(*trend))
    lines.append(_d1_line(facts.get("d1_zone"), facts.get("direction")))
    return "\n".join(lines)


def _daily_lines(facts: dict) -> list[str]:
    side = "tăng" if facts["direction"] == "LONG" else "giảm"
    checks = facts["checks"]
    return [
        _line(OK if checks["range_break"] else WEAK,
              f"Nến ngày đóng {side} {facts['break_ratio']:.2f} lần biên độ hôm trước"),
        _line(OK if checks["volume"] else WEAK, f"Volume ngày {facts['rel_volume']:.1f}× trung bình {facts['volume_days']} ngày"),
    ]


def daily_breakout(facts: dict | None) -> str | None:
    """`facts`: toolkit.daily_breakout.daily_facts. No ⭐ for this method."""
    return "\n".join(_daily_lines(facts)) if facts else None


def daily_watch(facts: dict | None, hold_days: int) -> str | None:
    """The body of the THEO DÕI note of a daily-breakout shadow; None unless
    every check holds."""
    if not facts or not all(facts["checks"].values()):
        return None
    return "\n".join([*_daily_lines(facts), _line(INFO, f"Theo dõi tối đa {hold_days} ngày")])


_WAVE_PATTERNS = {
    "engulfing": "Nến nhấn chìm", "morning_star": "Sao mai", "evening_star": "Sao hôm", "hammer": "Nến hammer",
    "shooting_star": "Nến shooting star", "dragonfly_doji": "Dragonfly doji", "gravestone_doji": "Gravestone doji",
    "piercing": "Nến xuyên thấu", "dark_cloud": "Mây đen che phủ",
}


def _wave_zones(facts: dict) -> list[str]:
    """Each zone price turned at."""
    zones, long = facts["zones"], facts["direction"] == "LONG"
    if not zones:
        return [_line(WEAK, "Không chạm vùng nào")]
    n = len(zones)
    lines = [_line(OK if facts["zone"]["enough"] else WEAK, f"Chạm {n} vùng{' trùng nhau' if n > 1 else ''}")]

    def span(z: dict) -> str:
        return f"{_num(z['low'])}–{_num(z['high'])}"

    if z := zones.get("order_block"):
        lines.append(f"• OB H4 {span(z)}, FVG {z['gap_atr']:.1f} ATR" + (", chưa bị chạm lại" if z["fresh"] else ""))
    if z := zones.get("breaker"):
        lines.append(f"• BB H4 {span(z)}, FVG {z['gap_atr']:.1f} ATR")
    if z := zones.get("poc"):
        lines.append(f"• PoC của sóng {_num(z['level'])}")
    if z := zones.get("fib_high"):
        lines.append(f"• {'Đỉnh' if long else 'Đáy'} cũ {_num(z['level'])} ở Fibo {z['fib']:.2f}")
    if z := zones.get("old_low"):
        lines.append(f"• Sát {'đáy' if long else 'đỉnh'} cũ {_num(z['level'])}")
    return lines


def wave_pullback(facts: dict | None, rules) -> str | None:
    """`facts`: toolkit.wave.wave_facts, `rules`: its config (WaveConfig)."""
    if not facts or not facts.get("zone"):
        return None
    long, r, checks = facts["direction"] == "LONG", facts["reaction"], facts["checks"]
    ends = ("đáy", "trên") if long else ("đỉnh", "dưới")
    lines = _wave_zones(facts) + [""]
    traded, volume = f"{'Mua' if long else 'Bán'} chủ động {r['delta']:.0%}", f"volume {r['volume_ratio']:.1f}×"
    lines.append(_line(OK, f"{traded}, {volume}") if checks["volume"]
                 else _line(WEAK, f"{traded}, nhưng {volume} còn thấp (cần {rules.min_volume:g}×)"))
    if r["pattern"]:
        lines.append(_line(OK, _WAVE_PATTERNS[r["pattern"]]))
    if facts.get("d1_adx") is not None:
        lines.append(_line(OK, f"ADX D1 {facts['d1_adx']:.0f}, xu hướng ngày chưa quá mạnh") if checks["d1_adx"]
                     else _line(WEAK, f"ADX D1 {facts['d1_adx']:.1f}, quá {rules.max_d1_adx:g}"))
    lines.append(_line(OK, f"Hồi {facts['wave']['depth']:.0%} về {ends[0]} cũ {_num(facts['wave']['old_low'])}, chưa phá"))
    if not checks["fast_ema"]:
        lines.append(_line(WEAK, f"Giá chưa về {ends[1]} EMA34 H4 {_num(facts['ema_fast'])}"))
    if facts["late_wave"]:
        lines.append(_line(WEAK, "Sóng H4 đã chạy lâu, dễ hết đà"))
    if not facts.get("poc_measured"):
        lines.append(_line(INFO, "Không đo được PoC"))
    if not r["pattern"]:
        lines.append(_line(INFO, "Chưa đạt ⭐: không có nến đảo chiều"))
    return "\n".join(lines)


def wave_watch(facts: dict | None, rules, context_lines: str | None = None) -> str | None:
    """The body of the THEO DÕI note: the same lines, the price that ends the
    idea, and the context. No entry, stop or target."""
    body = wave_pullback(facts, rules)
    if body is None:
        return None
    end = "đáy" if facts["direction"] == "LONG" else "đỉnh"
    return f"{body}\n{_line(WEAK, f'Hỏng nếu giá phá {end} phản ứng')} {_num(facts['reaction_low'])}" + \
        (f"\n\nBối cảnh\n{context_lines}" if context_lines else "")


_SHIFT_POOLS = {"pool_day": "ngày trước", "pool_week": "tuần trước", "pool_swing": "H4", "pool_d1": "D1"}


def sweep_shift(facts: dict | None) -> str | None:
    """`facts`: toolkit.sweep_shift.shift_facts. No ⭐ for this method."""
    if not facts:
        return None
    long, mode = facts["direction"] == "LONG", facts["mode"]
    low, high = ("đáy", "đỉnh") if long else ("đỉnh", "đáy")
    pools = ", ".join(_SHIFT_POOLS[kind] for kind in facts["pools"])
    if mode["label"] == "trend":
        state = f"TREND: H4 đang {'tăng' if long else 'giảm'}, ADX D1 {mode['d1_adx']:.0f} (BTC {mode['btc_d1_adx']:.0f})"
    else:
        state = f"SIDEWAY: ADX D1 {mode['d1_adx']:.0f}, H4 không có xu hướng rõ"
    return "\n".join([
        _line(OK, state),
        _line(OK, f"Quét {low} {pools} {_num(facts['pool_level'])}, {facts['bars_ago']} giờ trước"),
        _line(OK, f"H1 đóng {'trên' if long else 'dưới'} {high} gần nhất {_num(facts['choch_level'])}"),
    ])


def _signed(value: float, digits: int = 1) -> str:
    value = round(value, digits)
    return f"{value:+.{digits}f}".replace("-", "−") if value else f"{0:.{digits}f}"


def _usd(value: float) -> str:
    return f"${value / 1e9:.1f} tỷ" if value >= 999.5e6 else f"${value / 1e6:.0f} triệu"


def context(facts: dict, direction: str) -> str:
    """The "Bối cảnh" lines (toolkit/context.py::read_context). ⚠️ only for what
    the replay or the trader calls a risk: D1 against the trade, extreme
    funding. A part without data says so."""
    long, out = direction == "LONG", []

    def mark(part: dict) -> str:
        return OK if part["label"] == "with" else INFO

    if seen := facts["activity"]:
        ratio, days = seen["vs_usual"], seen["days"]
        said = f"Coin 24h {_signed(seen['change_24h'])}%, volume {_usd(seen['volume_24h'])}"
        out.append(_line(INFO, said if ratio is None else f"{said} ({ratio:.1f}× trung bình {days} ngày)"))
    else:
        out.append(_line(INFO, "Volume 24h: không có dữ liệu"))
    d1 = facts["d1"]
    if d1 is None:
        out.append(_line(INFO, "D1: không đủ dữ liệu"))
    else:
        way = "tăng" if d1["up"] else "giảm"
        out.append(_line(OK, f"D1 {way}, cùng chiều lệnh") if d1["label"] == "with"
                   else _line(WEAK, f"D1 {way}, ngược chiều lệnh"))
        if d1["at_zone"]:
            out.append(f"❗ Giá đang ở vùng {'cản' if long else 'hỗ trợ'} D1")
    if btc := facts["btc"]:
        change = f", 24h {_signed(btc['change_24h'])}%" if btc.get("change_24h") is not None else ""
        out.append(_line(mark(btc), f"BTC {'tăng' if btc['up'] else 'giảm'} trên H4{change}"))
    else:
        out.append(_line(INFO, "BTC: không có dữ liệu"))
    if market := facts["market"]:
        out.append(_line(mark(market), f"Thị trường: {market['up_share']:.0%} coin tăng trong 24h"))
    if strength := facts["strength"]:
        ahead = strength["ahead_24h"]
        out.append(_line(mark(strength), f"{'Mạnh' if ahead > 0 else 'Yếu'} hơn BTC {abs(ahead):.1f}% (24h)"))
    if funding := facts["funding"]:
        said = f"Funding {_signed(funding['rate'] * 100, 3)}%/{funding['hours']:g}h (APR {_signed(funding['apr'], 0)}%)"
        out.append(_line(INFO, f"{said}, bình thường") if funding["label"] == "normal"
                   else _line(WEAK, f"{said}, lệch mạnh, lệnh này {'phải trả' if funding['label'] == 'pay' else 'được nhận'}"))
    else:
        out.append(_line(INFO, "Funding: không có dữ liệu"))
    if oi := facts["oi"]:
        up = oi["price_4h"] > 0
        why = {"flat": "gần như không đổi",
               "opened": f"giá {'tăng' if up else 'giảm'}: có lệnh mới đẩy giá {'lên' if up else 'xuống'}",
               "closed": f"giá {'tăng' if up else 'giảm'}: chủ yếu do {'short' if up else 'long'} đóng lệnh"}[oi["label"]]
        out.append(_line(INFO, f"OI 4h {_signed(oi['change_4h'])}%, {why}"))
    else:
        out.append(_line(INFO, "OI: không có dữ liệu"))
    return "\n".join(out)
