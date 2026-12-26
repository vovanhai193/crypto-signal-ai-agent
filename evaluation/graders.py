"""Numbers out of the reviewer's answers. Pure functions, no model.

A row is one review asked for: {case, repeat, kind, cost, seconds, sent_back,
error, review}. kind: "ok"; "answer" = the model handed in nothing usable;
"call" = it was never properly asked (network, blocked), which says nothing
about the model and counts only towards the cost."""

from __future__ import annotations

import statistics as st
from collections import Counter, defaultdict

WORDS = {"CONFIRM": "ỦNG HỘ", "CAUTION": "THẬN TRỌNG", "REJECT": "PHẢN ĐỐI", None: "không thống nhất"}
MIN_SUBMITTED, MIN_SAME, MAX_SHARE = 0.95, 0.70, 0.80
MIN_CASES = 10  # below this no warning means anything
# What the checks of shared/review.py say -> why the answer was sent back.
_WHY = (("không nằm trong nến", "nêu sai nến"), ("không khớp bảng", "nêu sai nến"), ("chưa gọi tool", "không nộp bằng tool"),
        ("JSON", "JSON hỏng"), ("mà lại CONFIRM", "tự mâu thuẫn"), ("bạn CONFIRM nhưng", "tự mâu thuẫn"), ("mà lại cho", "tự mâu thuẫn"),
        ("sát hoặc quá SL", "cảnh báo sát SL"))


def _why(text: str) -> set[str]:
    """The kinds of problem in one "... chưa đạt: a; b; c" line."""
    problems = text.split(" chưa đạt: ", 1)[-1].split("; ")
    return {next((name for piece, name in _WHY if piece in p), "khác") for p in problems}


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _by_case(rows: list[dict]) -> dict[int, list[dict]]:
    out = defaultdict(list)
    for r in rows:
        if r["kind"] == "ok":
            out[r["case"]].append(r["review"])
    return dict(sorted(out.items()))


def majority(rows: list[dict]) -> dict[int, str | None]:
    """The verdict given most often on each case; None when two tie."""
    out = {}
    for case, reviews in _by_case(rows).items():
        top = Counter(r["verdict"] for r in reviews).most_common(2)
        out[case] = None if len(top) == 2 and top[0][1] == top[1][1] else top[0][0]
    return out


def reached_tp1(case) -> bool:
    """As service/stats.py::_review_odds."""
    s = case.signal
    return case.outcome["mfe_r"] >= abs(s["take_profits"][0] - s["entry"]) / abs(s["entry"] - s["stop_loss"]) - 1e-6


def measure(rows: list[dict], cases: list, repeats: int) -> dict:
    asked = [r for r in rows if r["kind"] != "call"]
    ok, groups = [r for r in rows if r["kind"] == "ok"], _by_case(rows)
    known = {c.id: c for c in cases}
    # Fewer answers agree more easily: only cases answered every time count.
    full = [g for g in groups.values() if len(g) == repeats] if repeats > 1 else []
    chances = {i: st.mean(r["review"]["tp1_chance"] for r in g) / 100 for i, g in groups.items()}
    base = {i: g[0]["breakeven_pct"] / 100 for i, g in groups.items()}

    def brier(guess: dict) -> float | None:
        return st.mean((p - reached_tp1(known[i])) ** 2 for i, p in guess.items()) if guess else None

    results = defaultdict(list)
    for i, verdict in majority(rows).items():
        results[verdict].append(known[i].outcome["net_r"])
    cost = sum(r["cost"] for r in rows)
    return {
        "cases": len({r["case"] for r in asked}), "reviews": len(asked), "call_errors": len(rows) - len(asked),
        "submitted": _share(len(ok), len(asked)),
        "sent_back": _share(sum(bool(r["sent_back"]) for r in asked), len(asked)),
        "sent_back_why": dict(Counter(w for r in asked for w in set().union(*map(_why, r["sent_back"]))).most_common()),
        "repeated_cases": len(full),
        "same_verdict": _share(sum(len({r["verdict"] for r in g}) == 1 for g in full), len(full)),
        "same_lean": _share(sum(len({r["read"]["lean"] for r in g}) == 1 for g in full), len(full)),
        "tp1_spread": st.mean(max(c) - min(c) for g in full for c in [[r["review"]["tp1_chance"] for r in g]]) if full else None,
        "verdicts": {k: n / len(ok) for k, n in Counter(r["review"]["verdict"] for r in ok).most_common()},
        "decisions": {k: n / len(ok) for k, n in Counter(r["review"]["read"]["decision"] for r in ok).most_common()},
        "brier": brier(chances), "brier_base": brier(base),
        "net_r": {k: (len(v), st.mean(v), st.stdev(v) / len(v) ** 0.5 if len(v) > 1 else None)
                  for k, v in sorted(results.items(), key=lambda kv: str(kv[0]))},
        "cost_total": cost, "cost_per_review": cost / len(asked) if asked else None,
        "seconds": st.median(r["seconds"] for r in asked) if asked else None,
    }


def warnings(m: dict) -> list[str]:
    if m["cases"] < MIN_CASES:
        return []
    out = []
    if m["submitted"] < MIN_SUBMITTED:
        out.append(f"Chỉ nộp được {pct(m['submitted'])} (cần ≥ {pct(MIN_SUBMITTED)})")
    if m["same_verdict"] is not None and m["same_verdict"] < MIN_SAME:
        out.append(f"Hỏi lại thì chỉ {pct(m['same_verdict'])} số đề giữ nguyên kết luận (cần ≥ {pct(MIN_SAME)})")
    for title, shares in (("Kết luận", m["verdicts"]), ("Tự đọc", m["decisions"])):
        for name, share in shares.items():
            if share > MAX_SHARE:
                out.append(f"{title}: {WORDS.get(name, name)} chiếm {pct(share)}, gần như không phân biệt được lệnh nào")
    return out


def warning_text(m: dict) -> str:
    if m["cases"] < MIN_CASES:
        return f"- Dưới {MIN_CASES} đề: chỉ là chạy thử, chưa đánh giá được."
    return "\n".join(f"- ⚠️ {w}" for w in warnings(m)) or "- Không có."


def pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f}%"


def _num(x: float | None, form: str, unit: str = "") -> str:
    return "–" if x is None else f"{x:{form}}{unit}"


def _shares(shares: dict) -> str:
    return ", ".join(f"{WORDS.get(k, k)} {pct(v)}" for k, v in shares.items()) or "–"


def lines(m: dict) -> list[tuple[str, str]]:
    """The measures as text, in the order of the report and the comparison."""
    why = ", ".join(f"{k} {n}" for k, n in m["sent_back_why"].items())
    return [
        ("Nộp được", pct(m["submitted"])),
        ("Bị trả lại để sửa", pct(m["sent_back"]) + (f" ({why})" if why else "")),
        ("Hỏi lại vẫn cùng kết luận", f"{pct(m['same_verdict'])} của {m['repeated_cases']} đề"),
        ("Hỏi lại vẫn cùng phía", pct(m["same_lean"])),
        ("% chạm TP1 lệch giữa các lần", _num(m["tp1_spread"], ".0f", " điểm")),
        ("Kết luận", _shares(m["verdicts"])),
        ("Tự đọc", _shares(m["decisions"])),
        ("Chi phí", f"{_num(m['cost_per_review'], '.4f', '$')}/review, tổng {m['cost_total']:.2f}$"),
        ("Thời gian", _num(m["seconds"], ".0f", " giây/review")),
        ("(tham khảo) Sai số đoán chạm TP1", f"{_num(m['brier'], '.3f')} · dùng mức hoà vốn: {_num(m['brier_base'], '.3f')} (thấp hơn là sát hơn)"),
        ("(tham khảo) R sau phí theo kết luận", "; ".join(
            f"{WORDS[k]} {n} lệnh {mean:+.2f}R{f' ±{error:.2f}' if error is not None else ''}" for k, (n, mean, error) in m["net_r"].items()) or "–"),
    ]


def table(columns: list[str], rows: list[tuple]) -> str:
    return "\n".join("| " + " | ".join(map(str, r)) + " |" for r in (columns, ["---"] * len(columns), *rows))


def name_of(case) -> str:
    s = case.signal
    return f"#{case.id} {s['symbol'].split('/')[0]} {s['direction']} ({s['method']})"


def report(meta: dict, rows: list[dict], cases: list) -> str:
    m = measure(rows, cases, meta["repeats"])
    known = {c.id: c for c in cases}
    done = sum(r["kind"] != "call" for r in rows)
    notes = warning_text(m)
    if done < meta["planned"]:
        notes += f"\n- **Chưa chạy hết: {done}/{meta['planned']} review.**"
    if m["call_errors"]:
        notes += f"\n- {m['call_errors']} lần gọi lỗi (mạng, bị chặn), không tính vào số đo."
    about = " · ".join(f"{k}: {meta[k]}" for k in ("model", "effort", "cases", "set_hash", "version", "questions", "commit", "started") if k in meta)
    each = []
    for i, reviews in _by_case(rows).items():
        case = known[i]
        each.append((name_of(case), " / ".join(WORDS[r["verdict"]] for r in reviews),
                     " / ".join(r["read"]["decision"] for r in reviews), " / ".join(f"{r['review']['tp1_chance']:.0f}%" for r in reviews),
                     "có" if reached_tp1(case) else "không", f"{case.outcome['net_r']:+.2f}R"))
    errors = "\n".join(f"- #{r['case']} lần {r['repeat']}: {r['error']}" for r in rows if r["kind"] != "ok")
    return (f"# Reviewer: {meta['label']}\n\n{about}\n\n## Cảnh báo\n\n{notes}\n\n## Số đo\n\n{table(['', meta['label']], lines(m))}\n\n"
            f"## Từng đề\n\n{table(['Lệnh', 'Kết luận', 'Tự đọc', '% TP1', 'Chạm TP1', 'R sau phí'], each)}\n"
            + (f"\n## Lỗi\n\n{errors}\n" if errors else ""))
