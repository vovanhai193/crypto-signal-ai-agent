"""The Trade Reviewer's scorecard: 14 criteria, each scored 0 / 1 / 2 by the
reviewer passes (null = no data), summed and turned into the verdict by code
so the same scores always give the same verdict.

Shared by scripts/trade_review.py (schema, verdict), service/telegram.py
(the review message) and service/stats.py (per-criterion results). Method
agnostic: every criterion reads the trade (entry, stop, targets) against the
market, whatever strategy proposed it."""

from __future__ import annotations

import re

# (key, group, label shown on Telegram, what the reviewer scores)
CRITERIA: list[tuple[str, str, str, str]] = [
    ("entry_zone", "entry", "Vùng vào lệnh",
     "entry có nằm ở vùng cầu (LONG) / cung (SHORT) mạnh không: OB/breaker H1-H4 chưa bị chạm nhiều lần, mức "
     "cũ đã phá nay test lại, pool vừa bị quét; có hợp lưu mức khung lớn không; lệnh hồi: nhịp hồi đã tới Fibo "
     "0.382 của sóng đẩy chưa (chưa tới = 0, code chấm)"),
    ("reaction", "entry", "Phản ứng",
     "giá đã phản ứng đúng hướng tại vùng chưa: nến xác nhận H1/M15 (thân, râu, nuốt), volume nến phản ứng"),
    ("entry_price", "entry", "Entry",
     "entry đã tối ưu chưa: vào sâu trong vùng hay đuổi xa khỏi vùng; giá live đã chạy xa entry chưa"),
    ("ltf_zone", "entry", "Vùng khung nhỏ",
     "có hỗ trợ (LONG) / kháng cự (SHORT) M15 ngay giữa entry và SL đỡ giá không"),
    ("sl_structure", "stop", "SL",
     "SL nằm sau cấu trúc (đáy/đỉnh swing, vùng) và đủ xa nhiễu (ATR H1/M15) chưa"),
    ("sl_sweep", "stop", "Quét SL",
     "có thanh khoản (đỉnh/đáy bằng nhau, đỉnh/đáy ngày-tuần, vùng nhiều lần chạm) ngay sau SL dễ bị quét không; "
     "2 = không có, 0 = pool rõ ngay sau SL"),
    ("tp_target", "target", "TP",
     "TP có hợp lý không: so với biên độ (ATR H4/D1), swing gần nhất, mục tiêu tự nhiên (pool, vùng) phía trước"),
    ("tp_obstacle", "target", "Cản trước TP",
     "có vùng cản khung lớn (H4/D1, nhiều lần chạm) giữa entry và TP đầu không; 2 = đường thoáng, 0 = cản mạnh sát entry"),
    ("htf_trend", "trend", "Khung lớn",
     "D1 và H4 có ủng hộ hướng lệnh không (cấu trúc đỉnh/đáy, EMA)"),
    ("ltf_trend", "trend", "Khung nhỏ",
     "H1 và M15 đã quay theo hướng lệnh chưa (cấu trúc, phá swing gần nhất)"),
    ("momentum", "trend", "Momentum",
     "sóng đẩy theo hướng lệnh mạnh hơn sóng điều chỉnh không (tốc độ, độ dài, volume), có phân kỳ RSI chống lệnh không"),
    ("volume_profile", "trend", "Volume profile",
     "entry ở nút volume dày (giá được chấp nhận, đỡ tốt) hay mỏng; đường tới TP qua vùng volume mỏng (dễ đi) hay dày"),
    ("btc_market", "market", "BTC & thị trường",
     "BTC H4/D1 và độ rộng thị trường thuận hay ngược hướng lệnh; coin mạnh/yếu hơn BTC"),
    ("derivatives", "market", "Phái sinh",
     "funding, OI, tỷ lệ long/short: phe cùng hướng lệnh có quá đông (rủi ro bị xả) không"),
]

GROUPS: list[tuple[str, str]] = [
    ("entry", "Vùng vào lệnh"), ("stop", "Stop loss"), ("target", "Take profit"),
    ("trend", "Xu hướng & động lượng"), ("market", "Thị trường"),
]

KEYS = [k for k, *_ in CRITERIA]
LABELS = {k: label for k, _, label, _ in CRITERIA}
MAX_POINTS = 2


def clean_score(value) -> int | None:
    """0, 1, 2, or None for no data (submitted as -1); anything else is None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value in (0, 1, 2):
        return int(value)
    return None


_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?(?:[eE]-?\d+)?(%?)")


def _numbers(text: str) -> list[tuple[float, bool]]:
    """(value, is_percent) of every number written in `text`; a decimal comma
    is read as a point."""
    out = []
    for m in _NUMBER.finditer(text or ""):
        raw = m.group(0).rstrip("%").replace(",", ".")
        try:
            out.append((float(raw), bool(m.group(1))))
        except ValueError:
            continue
    return out


def tool_numbers(texts: list[str]) -> list[float]:
    """Every number in the tool results a pass received."""
    return [v for t in texts for v, _ in _numbers(t)]


def _trivial(x: float) -> bool:
    """Counts, scores, timeframe digits (1h, 4h, 15m), years: match anything."""
    return x == int(x) and (abs(x) < 20 or 2000 <= x <= 2100)


def cites_tool_data(evidence: str, seen: list[float], exclude: list[float] = (), rel_tol: float = 0.005) -> bool:
    """True when `evidence` writes a number found (±0.5%) in `seen` — the tool
    results of the pass — that is not one of `exclude` (the trade's own entry,
    SL and TPs, which the pass was given, not measured). A percentage also
    matches its fraction (27% ~ 0.27)."""
    def near(a, b):
        return b != 0 and abs(a - b) <= rel_tol * abs(b)

    for value, pct in _numbers(evidence):
        for x in ((value, value / 100) if pct else (value,)):
            if _trivial(x) or any(near(x, e) for e in exclude):
                continue
            if any(near(x, y) for y in seen):
                return True
    return False


def is_raise(old: int | None, new: int | None) -> bool:
    """A higher score than the Analyst's (no data counts as 0)."""
    return new is not None and new > (old or 0)


def merge(analyst: dict, adjustments: list | None, raise_ok=None) -> dict[str, dict]:
    """The Analyst's scores with the Critic's changes applied. Each entry:
    {"score", "note", "by"} where "by" is "analyst" or "critic" (or "code":
    apply_shallow_pullback, cap_tp_target). `raise_ok(adj) -> bool`: when
    given, a Critic adjustment that raises the score is applied only if it
    returns True; otherwise the Analyst's entry stays, with the dropped raise
    kept under "critic_raise_dropped"."""
    out: dict[str, dict] = {}
    for key in KEYS:
        item = analyst.get(key) if isinstance(analyst, dict) else None
        item = item if isinstance(item, dict) else {}
        out[key] = {"score": clean_score(item.get("score")), "note": str(item.get("note") or ""), "by": "analyst"}
    for adj in adjustments or []:
        if not isinstance(adj, dict) or adj.get("key") not in out:
            continue
        new = clean_score(adj.get("score"))
        if raise_ok is not None and is_raise(out[adj["key"]]["score"], new) and not raise_ok(adj):
            out[adj["key"]] = dict(out[adj["key"]], critic_raise_dropped={
                "score": new, "note": str(adj.get("note") or ""), "evidence": str(adj.get("evidence") or "")})
            continue
        out[adj["key"]] = {"score": new, "note": str(adj.get("note") or ""), "by": "critic"}
    return out


def cap_tp_target(criteria: dict[str, dict], max_score: int) -> dict[str, dict]:
    """A strong barrier before TP1 (`tp_obstacle` 0) makes the target
    unrealistic: `tp_target` is at most `max_score`, set by code."""
    tp = criteria.get("tp_target") or {}
    if (criteria.get("tp_obstacle") or {}).get("score") != 0 or tp.get("score") is None or tp["score"] <= max_score:
        return criteria
    out = dict(criteria)
    out["tp_target"] = {"score": max_score, "by": "code",
                        "note": (tp.get("note") or "").rstrip(". ") + " — nhưng có cản mạnh trước TP"}
    return out


def apply_shallow_pullback(criteria: dict[str, dict], fib: dict | None, min_depth: float) -> dict[str, dict]:
    """A pullback that has not retraced `min_depth` (0.382) of its impulse has
    no entry zone, however strong the trend: `entry_zone` is 0, set by code
    ("by": "code") over whatever the passes scored. No fib fact = unchanged."""
    if not fib or fib.get("pullback_depth") is None or fib["pullback_depth"] >= min_depth:
        return criteria
    out = dict(criteria)
    level = fib["trend_extreme"] + (fib["impulse_start"] - fib["trend_extreme"]) * min_depth
    out["entry_zone"] = {
        "score": 0, "by": "code", "rule": "shallow_pullback",
        "note": f"Hồi nông: mới {fib['pullback_depth'] * 100:.0f}% sóng đẩy, chưa tới Fibo {min_depth:g} "
                f"({level:.6g}); entry ở {fib['entry_fib'] * 100:.0f}%",
    }
    return out


def verdict(criteria: dict[str, dict], confirm_pct: float, caution_pct: float,
            cap_keys: list[str], max_unknown: int, reject_rules: list[str] = ()) -> dict:
    """Points, percentage and the verdict:
    - a criterion set by a code rule listed in `reject_rules` (its "rule",
      e.g. "shallow_pullback") → REJECT whatever the points;
    - pct ≥ confirm_pct → CONFIRM; ≥ caution_pct → CAUTION; below → REJECT;
    - a 0 on any `cap_keys` criterion, or more than `max_unknown` criteria
      without data, caps the verdict at CAUTION."""
    scores = [c["score"] for c in criteria.values()]
    known = [s for s in scores if s is not None]
    points, max_points = sum(known), MAX_POINTS * len(known)
    pct = round(points / max_points * 100, 1) if max_points else 0.0
    result = "CONFIRM" if pct >= confirm_pct else "CAUTION" if pct >= caution_pct else "REJECT"
    caps = [k for k in cap_keys if criteria.get(k, {}).get("score") == 0]
    unknown = len(scores) - len(known)
    if unknown > max_unknown:
        caps.append("too_many_unknown")
    if result == "CONFIRM" and caps:
        result = "CAUTION"
    rejected = [c["rule"] for c in criteria.values() if c.get("rule") in reject_rules]
    if rejected:
        result = "REJECT"
    return {"points": points, "max_points": max_points, "pct": pct, "unknown": unknown,
            "verdict": result, "capped_by": caps, "rejected_by": rejected}
