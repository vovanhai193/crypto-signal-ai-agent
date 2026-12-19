"""One line of scores for a signal's Telegram message ("Điểm: ..."), built by
code from the snapshot so every message grades the same way and no number
is typed by the LLM: scripts/local_run.py stamps the latest snapshot's line
onto emit_signal. Display only: nothing here decides anything."""

from __future__ import annotations

_SESSION = {"prime": "giờ chính", "thin": "giờ vắng", "normal": "giờ thường"}
_HTF_TREND = {"with": "H4 cùng chiều", "against": "H4 ngược chiều", "mixed": "H4 chưa rõ"}


def _join(parts: list[str | None]) -> str:
    return " · ".join(p for p in parts if p)


def _high_q(review: dict) -> str:
    """Over the same conditions as `high_q.passed` (its own flags and every
    mandatory check), so "n/n" always matches the ⭐."""
    held = [bool(v) for k, v in review["high_q"].items() if k != "passed"]
    held += [bool(v) for v in review["checks"].values()]
    return f"High-Q {sum(held)}/{len(held)}"


def _fib(fib: dict | None) -> str | None:
    """Where the block sits on the impulse (toolkit.market.ob_fib); ✓ when it
    overlaps the zone (0.5-0.618)."""
    if not fib:
        return None
    return f"Fibo OB {fib['ob_fib_near']:.2f}–{fib['ob_fib_far']:.2f}" + (" ✓" if fib["in_zone"] else "")


def trend_pullback(review: dict | None) -> str | None:
    """`review`: toolkit.market.review_facts."""
    if not review:
        return None
    ob = review.get("ob_score")
    fib = review.get("ob_fib")
    reaction = review.get("reaction_quality")
    vol = review["filters"]["volatility"]
    session = review["filters"]["session"]["label"]
    return _join([
        f"xu hướng H4 {review['trend_strength']['htf_ema_gap_atr']:.2f} ATR",
        f"OB {ob['score']:.1f}/5.5" if ob else None,
        _fib(fib),
        f"phản ứng {reaction['count'] if reaction else 0}/3",
        f"ATR {vol['atr_pct_h1']:.1f}%",
        _SESSION.get(session, session),
        _high_q(review),
    ])


def liquidity_sweep(review: dict | None) -> str | None:
    """`review`: toolkit.sweep.review_facts."""
    if not review:
        return None
    q = review["sweep_quality"]
    rv, wick, bars, oi = q.get("rel_volume"), q.get("wick_beyond_pool_atr"), review["choch_bars"], \
        review["oi_change_after_sweep_pct"]
    # No confidence here: the message header shows the agent's final one.
    return _join([
        f"pool {review['pool_score']['score']:.1f}/5",
        f"râu {wick:.1f} ATR" if wick is not None else None,
        f"volume quét {rv:.1f}×" if rv is not None else None,
        f"CHoCH sau {bars} nến" if bars is not None else None,
        f"OI {oi:+.1f}%" if oi is not None else None,
        _high_q(review),
    ])


def breakout_volume(facts: dict | None) -> str | None:
    """`facts`: toolkit.breakout.breakout_facts."""
    if not facts:
        return None
    dist = facts.get("ema_fast_distance_atr")
    return _join([
        f"phá {facts['break_atr']:.1f} ATR",
        f"volume {facts['rel_volume']:.1f}×",
        f"cách EMA20 {dist:.1f} ATR" if dist is not None else None,
        _HTF_TREND.get(facts.get("htf_trend")),
        "nến phá đầu tiên" if facts.get("first_close_beyond") else "đã phá từ nến trước",
    ])
