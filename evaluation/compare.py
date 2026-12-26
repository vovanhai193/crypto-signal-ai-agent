"""Two runs of evaluation/run.py side by side, on the cases both answered.

  uv run python -m evaluation.compare OLD NEW

It names no winner: read README.md before choosing."""

from __future__ import annotations

import sys

from evaluation import cases as K
from evaluation import graders as G
from evaluation.run import load_run


def compare(old: str, new: str) -> str:
    runs = [load_run(old), load_run(new)]
    if len({meta["set_hash"] for meta, _ in runs}) > 1:
        raise SystemExit("hai lượt chạy trên hai bộ đề khác nhau, không so được")
    answered = [{r["case"] for r in rows if r["kind"] != "call"} for _, rows in runs]
    shared = answered[0] & answered[1]
    cases = [c for c in K.load_set(runs[0][0]["cases"]) if c.id in shared]
    # The same number of answers a case: more of them agree less easily.
    repeats = min(meta["repeats"] for meta, _ in runs)
    kept = [[r for r in rows if r["case"] in shared and r["repeat"] <= repeats] for _, rows in runs]
    measured = [G.measure(rows, cases, repeats) for rows in kept]
    body = [(a[0], a[1], b[1]) for a, b in zip(*map(G.lines, measured))]
    before, after = map(G.majority, kept)
    changed = [(G.name_of(c), G.WORDS[before[c.id]], G.WORDS[after[c.id]]) for c in cases
               if c.id in before and c.id in after and before[c.id] != after[c.id]]
    alarms = "\n\n".join(f"{name}:\n\n{G.warning_text(m)}" for name, m in zip((old, new), measured))
    return (f"# {old} → {new}\n\n{len(cases)} đề chung, {repeats} lần mỗi đề\n\n## Cảnh báo\n\n{alarms}\n\n## Số đo\n\n"
            f"{G.table(['', old, new], body)}\n\n## Đề đổi kết luận ({len(changed)}/{len(cases)})\n\n"
            f"{G.table(['Lệnh', old, new], changed) if changed else 'Không có.'}\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(compare(*sys.argv[1:]))
