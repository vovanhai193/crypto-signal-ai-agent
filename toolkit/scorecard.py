"""The score block of a signal's Telegram message, built by code from the
snapshot so every message grades the same way and no number is typed by the
LLM: scripts/local_run.py stamps the latest snapshot's block onto emit_signal.
Display only: nothing here decides anything.

One line per fact, in plain words, each marked ✅ (holds) / ⚠️ (weak, or a
⭐ condition missing) / ➖ (information only). trend-pullback and
liquidity-sweep start with a header line counting the ⭐ conditions."""

from __future__ import annotations

from decimal import Decimal

OK, WEAK, INFO = "✅", "⚠️", "➖"

_HTF_TREND = {"with": (OK, "H4 cùng chiều"), "against": (WEAK, "H4 ngược chiều"),
              "mixed": (INFO, "H4 chưa rõ chiều")}

# ⭐ conditions (review `checks` + `high_q`), named for the trader.
_TREND_NAMES = {
    "trend_strength": "xu hướng H4 rõ", "pullback_age": "nhịp hồi đủ dài", "setup_zone": "có vùng vào",
    "pullback_depth": "hồi đủ sâu", "confirmation": "nến xác nhận", "near_zone": "entry sát vùng",
    "volatility": "biến động vừa phải", "not_crowded": "không quá đông một phía",
    "confluence": "≥ 2 vùng trùng nhau", "rr1": "TP đầu đủ xa", "funding_not_extreme": "funding bình thường",
    "clear_of_d1_zone": "chưa tới vùng cản D1",
}
_SWEEP_NAMES = {
    "no_close_back": "không đóng lại qua pool", "weekday": "ngày trong tuần",
    "sweep_volume": "volume nến quét lớn", "confidence": "độ tin cậy đủ cao", "rr1": "TP đầu đủ xa",
    "wick": "râu quét đủ sâu", "room": "đủ khoảng trống tới pool kế",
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


def _header(review: dict, names: dict[str, str]) -> str:
    conds = _conditions(review)
    held = sum(conds.values())
    head = f"Setup {held}/{len(conds)}"
    if (review.get("high_q") or {}).get("passed"):
        return f"{head} — đạt ⭐ High-Q"
    missing = [names.get(k, k) for k, v in conds.items() if not v]
    # Each miss also has its own ⚠️ line; named here only while it stays short.
    return f"{head} — chưa đạt ⭐" + (f" (thiếu: {', '.join(missing)})" if 0 < len(missing) <= 2 else "")


def _extra_misses(review: dict, names: dict[str, str], shown: set[str]) -> list[str]:
    """⚠️ lines for missing ⭐ conditions that have no line of their own."""
    return [_line(WEAK, f"Thiếu: {names.get(k, k)}") for k, v in _conditions(review).items()
            if not v and k not in shown]


def _session(session: dict) -> str:
    label = session.get("label")
    prime, thin = session.get("prime_utc7"), session.get("thin_utc7")
    if label == "prime":
        return _line(OK, "Giờ thanh khoản tốt" + (f" ({prime[0]}h–{prime[1]}h VN)" if prime else ""))
    if label == "thin":
        return _line(WEAK, "Giờ vắng, thanh khoản mỏng" + (f" ({thin[0]}h–{thin[1]}h VN)" if thin else ""))
    return _line(INFO, "Giờ thường")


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


def _zone_names(zone: dict, direction: str | None) -> list[str]:
    """Reacted zones in words: "OB 1h", "breaker 4h", "đỉnh sóng trước", "EMA50"."""
    names = []
    for z in zone.get("zones") or []:
        if not z.get("at_reaction"):
            continue
        if z["type"] == "order_block":
            names.append(f"{'breaker' if z.get('kind') == 'breaker' else 'OB'} {z.get('timeframe', '')}".strip())
        elif z["type"] == "prior_high":
            names.append("đáy sóng trước" if direction == "SHORT" else "đỉnh sóng trước")
        elif z["type"] == "ema50":
            names.append("EMA50")
    return names


def _zone_line(zone: dict | None, direction: str | None, conds: dict) -> str:
    names = _zone_names(zone or {}, direction)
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
        return _line(OK, f"Hồi {depth:.0%} sóng đẩy")
    return _line(WEAK, f"Hồi nông: mới {depth:.0%} sóng đẩy (cần ≥ {min_depth:.1%})")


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
    head = "Nến xác nhận: " if c.get("ok") else "Nến xác nhận chưa đủ: "
    return _line(OK if c.get("ok") else WEAK, head + ", ".join(parts))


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
    return _line(OK, f"Trùng vùng PoC {_num(poc['level'])}") if poc["at_poc"] else _line(INFO, "Không trùng PoC")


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
    ob = review.get("ob_score")
    vol = review["filters"]["volatility"]
    lines = [
        _header(review, _TREND_NAMES),
        _line(OK if conds.get("trend_strength", True) else WEAK,
              "Xu hướng H4 " + ("rõ" if conds.get("trend_strength", True) else "yếu")
              + f" (EMA20–EMA50 cách {review['trend_strength']['htf_ema_gap_atr']:.2f} ATR)"),
        _d1_line(review.get("d1_zone"), direction),
        _zone_line(zone, direction, conds),
    ]
    shown = {"trend_strength", "setup_zone", "near_zone", "clear_of_d1_zone"}
    poc = poc_line(review.get("poc"))
    if poc:
        lines.append(poc)
    depth = _depth_line((zone or {}).get("pullback_fib"), params.get("min_pullback_fib", 0.382),
                        conds.get("pullback_depth", True))
    if depth:
        lines.append(depth)
        shown.add("pullback_depth")
    confirm = _confirmation_line(review.get("confirmation"), params.get("reaction_volume", 1.4), direction)
    if confirm:
        lines.append(confirm)
        shown.add("confirmation")
    lines += filter(None, (break_line(review.get("pullback_break"), direction), wait_line(review.get("wait_zone"))))
    lines += [
        _line(OK if conds.get("volatility", True) else WEAK,
              ("Biến động vừa phải" if conds.get("volatility", True) else "Biến động bất thường")
              + f" (1 nến H1 ≈ {vol['atr_pct_h1']:.1f}% giá)"),
        _session(review["filters"]["session"]),
    ]
    shown.add("volatility")
    if ob and any(z.get("type") == "order_block" and z.get("at_reaction") for z in (zone or {}).get("zones") or []):
        lines.append(_line(INFO, f"Điểm OB {ob['score']:.1f}/5.5"))
    if "confluence" in conds:
        shown.add("confluence")   # the zone line already names every zone
    lines += _extra_misses(review, _TREND_NAMES, shown)
    return "\n".join(lines)


_POOL_NAMES = {"day": "ngày trước", "week": "tuần trước", "swing": "swing H4"}


def liquidity_sweep(review: dict | None) -> str | None:
    """`review`: toolkit.sweep.review_facts."""
    if not review:
        return None
    conds = _conditions(review)
    q = review["sweep_quality"]
    rv, wick, bars, oi = q.get("rel_volume"), q.get("wick_beyond_pool_atr"), review["choch_bars"], \
        review["oi_change_after_sweep_pct"]
    # No confidence line: the message header shows the agent's final one.
    # The sweep, the break and the nearest level are written here, not by the
    # agent: it mixed them up (DOGE 2026-12-24).
    lines = [_header(review, _SWEEP_NAMES)]
    if sweep := review.get("sweep"):
        side = "đáy" if review["direction"] == "LONG" else "đỉnh"
        lines.append(_line(OK, f"Quét {side} {_POOL_NAMES.get(sweep['kind'], sweep['kind'])} {sweep['pool']:.7g} "
                               f"(lần {sweep['number']}), râu tới {sweep['extreme']:.7g}"))
    lines += [_line(INFO, f"Pool thanh khoản {review['pool_score']['score']:.1f}/5 điểm")]
    shown = set()
    if wick is not None:
        lines.append(_line(OK if conds.get("wick", True) else WEAK, f"Râu quét qua pool {wick:.1f} ATR"))
        shown.add("wick")
    if rv is not None:
        lines.append(_line(OK if conds.get("sweep_volume", True) else WEAK, f"Volume nến quét {rv:.1f}× trung bình"))
        shown.add("sweep_volume")
    if bars is not None:
        level = review.get("choch_level")
        broke = "đổi cấu trúc" if level is None else f"phá {level:.7g}"
        lines.append(_line(INFO, f"M15 {broke} (CHoCH) sau {bars} nến"))
    if "displacement_fvg" in review["confidence"]["parts"]:
        lines.append(_line(OK, "Nhịp đảo chiều mạnh, để lại khoảng trống giá (FVG)"))
    else:
        lines.append(_line(INFO, "Nhịp đảo chiều chưa mạnh, không có FVG đáng kể"))
    if "near_obstacle" in review["confidence"]["parts"]:
        near = review["nearest_obstacle"]
        name = "Kháng cự" if near["side"] == "resistance" else "Hỗ trợ"
        at = f" {near['level']:.7g}" if near.get("level") is not None else ""
        lines.append(_line(WEAK, f"{name} H4{at} rất gần, chỉ cách entry {near['pct']:.1f}%"))
        shown.add("room")
    if review.get("d1_level"):
        d1, long = review["d1_level"], review["direction"] == "LONG"
        name = f"{'đáy' if long else 'đỉnh'} cũ D1"
        if d1["reached"]:
            lines.append(_line(OK, f"Quét đúng vùng {name} ({d1['level']:.7g})"))
        else:
            against = f", H4 đang {'giảm' if long else 'tăng'} ngược lệnh" if d1["h4_against"] else ""
            lines.append(_line(WEAK if against else INFO,
                               f"Chưa tới {name} {d1['level']:.7g} (cách entry {d1['pct']:.1f}%){against}"))
    if oi is not None:
        lines.append(_line(INFO, f"OI sau cú quét {oi:+.1f}%"))
    lines += _extra_misses(review, _SWEEP_NAMES, shown)
    return "\n".join(lines)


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
