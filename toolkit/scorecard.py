"""The score block of a signal's Telegram message, built by code from the
snapshot so every message grades the same way and no number is typed by the
LLM: scripts/local_run.py stamps the latest snapshot's block onto emit_signal.
Display only: nothing here decides anything.

One line per fact, in plain words, each marked ✅ (holds) / ⚠️ (weak, or a
⭐ condition missing) / ➖ (information only). trend-pullback and
liquidity-sweep start with a header line counting the ⭐ conditions."""

from __future__ import annotations

OK, WEAK, INFO = "✅", "⚠️", "➖"

_HTF_TREND = {"with": (OK, "H4 cùng chiều"), "against": (WEAK, "H4 ngược chiều"),
              "mixed": (INFO, "H4 chưa rõ chiều")}

# ⭐ conditions (review `checks` + `high_q`), named for the trader.
_TREND_NAMES = {
    "trend_strength": "xu hướng H4 rõ", "reaction": "nến bật lên", "volatility": "biến động vừa phải",
    "not_crowded": "không quá đông một phía", "ob_score": "OB mạnh", "rr1": "TP đầu đủ xa",
    "funding_not_extreme": "funding bình thường",
}
_SWEEP_NAMES = {
    "no_close_back": "không đóng lại qua pool", "choch_bars": "CHoCH không quá vội",
    "sweep_volume": "volume nến quét lớn", "confidence": "độ tin cậy đủ cao", "rr1": "TP đầu đủ xa",
    "wick": "râu quét đủ sâu", "room": "đủ khoảng trống tới pool kế",
}


def _line(mark: str, text: str) -> str:
    return f"{mark} {text}"


def _conditions(review: dict) -> dict[str, bool]:
    """The ⭐ conditions, each counted once: a name in both `checks` and
    `high_q` (e.g. a mandatory floor and a stricter ⭐ bar) holds only when
    both hold."""
    out: dict[str, bool] = {}
    for group in (review.get("checks") or {}, review.get("high_q") or {}):
        for name, held in group.items():
            if name != "passed":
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


def _fib(fib: dict | None) -> str | None:
    """Where the block sits on the impulse (toolkit.market.ob_fib). Information
    only, not a ⭐ condition (docs/research/trend-fib.md)."""
    if not fib:
        return None
    near, far = fib["ob_fib_near"], fib["ob_fib_far"]
    lo, hi = fib.get("zone") or (0.5, 0.618)
    span = f"{near:.0%}–{far:.0%}"
    if fib["in_zone"]:
        return _line(OK, f"OB ở vùng Fibo đẹp: {span} sóng đẩy")
    depth = "Hồi nông" if far < lo else "Hồi sâu" if near > hi else "Hồi"
    return _line(INFO, f"{depth}: OB ở {span} sóng đẩy (vùng đẹp {lo:.0%}–{hi:.1%})")


def trend_pullback(review: dict | None) -> str | None:
    """`review`: toolkit.market.review_facts."""
    if not review:
        return None
    conds = _conditions(review)
    ob = review.get("ob_score")
    reaction = review.get("reaction_quality")
    vol = review["filters"]["volatility"]
    count = reaction["count"] if reaction else 0
    lines = [
        _header(review, _TREND_NAMES),
        _line(OK if conds.get("trend_strength", True) else WEAK,
              "Xu hướng H4 " + ("rõ" if conds.get("trend_strength", True) else "yếu")
              + f" (EMA20–EMA50 cách {review['trend_strength']['htf_ema_gap_atr']:.2f} ATR)"),
        _line(OK if conds.get("reaction", True) else WEAK,
              ("Nến xác nhận bật lên tốt" if conds.get("reaction", True) else "Nến xác nhận bật lên yếu")
              + f" ({count}/3 dấu hiệu)"),
        _line(OK if conds.get("volatility", True) else WEAK,
              ("Biến động vừa phải" if conds.get("volatility", True) else "Biến động bất thường")
              + f" (1 nến H1 ≈ {vol['atr_pct_h1']:.1f}% giá)"),
        _session(review["filters"]["session"]),
    ]
    if ob:
        strong = conds.get("ob_score", True)
        lines.append(_line(OK if strong else WEAK, f"Vùng OB {'mạnh' if strong else 'yếu'}: {ob['score']:.1f}/5.5 điểm"))
    fib = _fib(review.get("ob_fib"))
    if fib:
        lines.append(fib)
    shown = {"trend_strength", "reaction", "volatility"} | ({"ob_score"} if ob else set())
    lines += _extra_misses(review, _TREND_NAMES, shown)
    return "\n".join(lines)


def liquidity_sweep(review: dict | None) -> str | None:
    """`review`: toolkit.sweep.review_facts."""
    if not review:
        return None
    conds = _conditions(review)
    q = review["sweep_quality"]
    rv, wick, bars, oi = q.get("rel_volume"), q.get("wick_beyond_pool_atr"), review["choch_bars"], \
        review["oi_change_after_sweep_pct"]
    # No confidence line: the message header shows the agent's final one.
    lines = [_header(review, _SWEEP_NAMES),
             _line(INFO, f"Pool thanh khoản {review['pool_score']['score']:.1f}/5 điểm")]
    shown = set()
    if wick is not None:
        lines.append(_line(OK if conds.get("wick", True) else WEAK, f"Râu quét qua pool {wick:.1f} ATR"))
        shown.add("wick")
    if rv is not None:
        lines.append(_line(OK if conds.get("sweep_volume", True) else WEAK, f"Volume nến quét {rv:.1f}× trung bình"))
        shown.add("sweep_volume")
    if bars is not None:
        lines.append(_line(OK if conds.get("choch_bars", True) else WEAK, f"M15 đổi cấu trúc (CHoCH) sau {bars} nến"))
        shown.add("choch_bars")
    if oi is not None:
        lines.append(_line(INFO, f"OI sau cú quét {oi:+.1f}%"))
    lines += _extra_misses(review, _SWEEP_NAMES, shown)
    return "\n".join(lines)


def breakout_volume(facts: dict | None) -> str | None:
    """`facts`: toolkit.breakout.breakout_facts. No ⭐ for this method."""
    if not facts:
        return None
    dist = facts.get("ema_fast_distance_atr")
    lines = [
        _line(OK, f"Đóng vượt {'đỉnh' if facts.get('direction') == 'LONG' else 'đáy'} 20 nến "
                  f"{facts['break_atr']:.1f} ATR"),
        _line(OK, f"Volume {facts['rel_volume']:.1f}× trung bình"),
    ]
    if dist is not None:
        lines.append(_line(INFO, f"Cách EMA20 {dist:.1f} ATR"))
    trend = _HTF_TREND.get(facts.get("htf_trend"))
    if trend:
        lines.append(_line(*trend))
    lines.append(_line(OK, "Nến phá đầu tiên") if facts.get("first_close_beyond")
                 else _line(INFO, "Đã phá từ nến trước"))
    return "\n".join(lines)
