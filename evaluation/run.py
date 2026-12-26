"""The live Trade Reviewer (scripts/chart_review.py) on a frozen case set, each
case asked several times. Nothing is posted or sent. COSTS OpenRouter credit,
from the key the live system uses: about $0.45 for 30 cases x 3.

  uv run python -m evaluation.run LABEL --cases 2026-12 [--limit 2 --repeats 1]
  uv run python -m evaluation.run LABEL --cases 2026-12          # again: carries on where it stopped

Answers go to data/evaluation/LABEL/, the report to evaluation/results/LABEL.md."""

from __future__ import annotations

import argparse
import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from evaluation import cases as K
from evaluation import graders as G
from scripts.chart_review import VERSION, ReviewFailed, StopRun, review_signal

_ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = _ROOT / "data" / "evaluation"
RESULTS_DIR = Path(__file__).parent / "results"

FIRST_ESTIMATE = 0.01  # $ a review, until one has been paid for
KEEP_ON_KEY = 2.0  # $ of the key's limit left to the live system
CALL_ERRORS_IN_A_ROW = 3
# Everything that decides what the model is asked and what is accepted.
_QUESTIONS = (".claude/skills/trade-review/SKILL.md", "scripts/chart_review.py", "shared/review.py", "toolkit/candle_table.py")
_SAME = ("model", "effort", "set_hash", "questions")  # one label = one of each


class Meter:
    """The client, adding up what each call cost, whatever became of it."""

    def __init__(self, client):
        self.client, self.cost, self.unknown = client, 0.0, False
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        response = self.client.chat.completions.create(**kwargs)
        usage = response.usage.model_dump() if getattr(response, "usage", None) else {}
        if usage.get("cost") is None:
            self.unknown = True
        self.cost += usage.get("cost") or 0.0
        return response


def questions_hash(cfg) -> str:
    asked = cfg.reviewer.model_dump(include={"candles", "btc_candles", "max_output_tokens"})
    digest = sha256(json.dumps(asked, sort_keys=True).encode())
    for name in _QUESTIONS:
        digest.update((_ROOT / name).read_bytes())
    return digest.hexdigest()[:12]


def describe(cfg, set_name: str, model: str | None = None, effort: str | None = None) -> dict:
    def git(*args) -> str:
        return subprocess.run(["git", *args], cwd=_ROOT, capture_output=True, text=True).stdout.strip()

    commit = git("rev-parse", "--short", "HEAD") + (" + sửa chưa commit" if git("status", "--porcelain", "--untracked-files=no") else "")
    return {"model": model or cfg.reviewer.model, "effort": effort or cfg.reviewer.reasoning_effort, "cases": set_name,
            "set_hash": K.set_hash(set_name), "version": VERSION, "questions": questions_hash(cfg), "commit": commit,
            "started": datetime.now(timezone.utc).isoformat(timespec="minutes")}


def room_on_key(usage: dict, max_cost: float) -> str | None:
    """Why this run may not start, if it may not."""
    if "error" in usage or "limit_remaining" not in usage:
        return f"không đọc được hạn mức của key OpenRouter: {usage.get('error', usage)}"
    left = usage["limit_remaining"]
    if left is not None and round(left - max_cost, 6) < KEEP_ON_KEY:
        return f"key còn ${left:.2f}; chạy hết trần ${max_cost:.2f} thì hệ thống live còn dưới ${KEEP_ON_KEY:.2f}"
    return None


def _folder(label: str) -> Path:
    if not K.is_name(label):
        raise SystemExit(f"tên lượt chạy không hợp lệ: {label!r}")
    return RUNS_DIR / label


def load_run(label: str) -> tuple[dict, list[dict]]:
    folder = _folder(label)
    if not (folder / "meta.json").exists():
        raise SystemExit(f"không có lượt chạy {label!r} trong {RUNS_DIR}")
    return json.loads((folder / "meta.json").read_text()), _rows(folder / "reviews.jsonl")


def _rows(path: Path) -> list[dict]:
    """Only whole lines: a killed run may have left half of one."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines(keepends=True) if line.endswith("\n")]


def _open_run(label: str, meta: dict, repeats: int, planned: int) -> tuple[Path, list[dict]]:
    folder = _folder(label)
    path = folder / "reviews.jsonl"
    if (folder / "meta.json").exists():
        before, rows = load_run(label)
        changed = [k for k in _SAME if before[k] != meta[k]]
        if changed:
            raise SystemExit(f"lượt {label!r} đã chạy với {', '.join(changed)} khác; hãy đặt tên mới")
        meta = {**meta, "started": before["started"]}
        repeats, planned = max(repeats, before["repeats"]), max(planned, before["planned"])
    else:
        folder.mkdir(parents=True, exist_ok=True)
        rows = []
    path.write_text("".join(_line(r) for r in rows))
    (folder / "meta.json").write_text(json.dumps({**meta, "label": label, "repeats": repeats, "planned": planned}, ensure_ascii=False, indent=1))
    return path, rows


def _line(row: dict) -> str:
    return json.dumps(row, ensure_ascii=False) + "\n"


def ask(case: K.Case, repeat: int, cfg, client, meta: dict) -> tuple[dict, str | None]:
    """One review, and why the whole run must stop after it, if it must."""
    meter, log, started, stop = Meter(client), [], time.monotonic(), None
    row = {"case": case.id, "repeat": repeat, "kind": "ok", "error": None, "review": None}
    try:
        row["review"] = review_signal(case.signal, cfg, meter, K.FrozenExchange(case.candles), lambda *a: log.append(" ".join(map(str, a))),
                                      model=meta["model"], effort=meta["effort"])
    except StopRun as exc:
        row |= {"kind": "call", "error": str(exc)[:500]}
        stop = f"OpenRouter từ chối: {exc}"
    except ReviewFailed as exc:
        # review_signal names what each model died of; ReviewFailed = its answer.
        row |= {"kind": "answer" if str(exc).startswith("ReviewFailed:") else "call", "error": str(exc)[:500]}
    if meter.unknown:
        stop = "OpenRouter không báo chi phí, không giữ được trần chi phí"
    return {**row, "cost": round(meter.cost, 6), "seconds": round(time.monotonic() - started, 1),
            "sent_back": [line for line in log if " chưa đạt: " in line and " lần 1 " in line], "log": log}, stop


def run(label: str, cases: list[K.Case], cfg, client, meta: dict, repeats: int, max_cost: float, parallel: int, out=print) -> list[dict]:
    """Every row of the label, those of earlier runs included. `max_cost` is
    for the label as a whole."""
    path, rows = _open_run(label, meta, repeats, len(cases) * repeats)
    done = {(r["case"], r["repeat"]) for r in rows if r["kind"] != "call"}
    # Every case once before any case twice: a run cut short still covers the set.
    todo = [(c, n) for n in range(1, repeats + 1) for c in cases if (c.id, n) not in done]
    lock, state = threading.Lock(), SimpleNamespace(stop=None, running=0, errors=0)

    def next_one():
        with lock:
            if state.stop or not todo:
                return None
            each = max([r["cost"] for r in rows if r["kind"] != "call"], default=FIRST_ESTIMATE)
            if sum(r["cost"] for r in rows) + each * (state.running + 1) > max_cost + 1e-9:
                if not state.running:
                    state.stop = f"tới trần chi phí ${max_cost:.2f}"
                return None
            state.running += 1
            return todo.pop(0)

    def worker():
        while job := next_one():
            try:
                row, stop = ask(*job, cfg, client, meta)
            except BaseException as exc:
                with lock:
                    state.stop = f"{type(exc).__name__}: {exc}"
                raise
            with lock:
                state.running -= 1
                rows.append(row)
                with path.open("a") as f:
                    f.write(_line(row))
                state.errors = state.errors + 1 if row["kind"] == "call" else 0
                if state.errors >= CALL_ERRORS_IN_A_ROW:
                    stop = stop or f"{state.errors} lần gọi lỗi liên tiếp: {row['error']}"
                state.stop = state.stop or stop
                out(f"[{len(rows)}] #{row['case']} lần {row['repeat']}: {row['review']['verdict'] if row['review'] else row['error']} "
                    f"${row['cost']:.4f} {row['seconds']:.0f}s")

    with ThreadPoolExecutor(parallel) as pool:
        workers = [pool.submit(worker) for _ in range(parallel)]
        try:
            for w in workers:
                w.result()
        except BaseException:  # Ctrl-C too: no new review, the running ones finish
            state.stop = state.stop or "bị ngắt"
            raise
    if state.stop:
        out(f"DỪNG: {state.stop}. Chạy lại đúng lệnh này để làm tiếp.")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("label")
    parser.add_argument("--cases", required=True)
    parser.add_argument("--model", help="mặc định reviewer.model")
    parser.add_argument("--effort", help="mặc định reviewer.reasoning_effort")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--limit", type=int, help="chỉ mấy đề đầu, để thử")
    parser.add_argument("--max-cost", type=float, default=0.60, help="$ cho cả lượt chạy này, tính cả các lần chạy tiếp")
    parser.add_argument("--parallel", type=int, default=2)
    args = parser.parse_args()
    if min(args.repeats, args.parallel, args.limit or 1) < 1:
        parser.error("--repeats, --parallel, --limit phải ≥ 1")

    import os

    from dotenv import load_dotenv
    from openai import OpenAI

    from scripts.openrouter_usage import check_openrouter_usage
    from shared.config import load_config

    load_dotenv()
    cfg = load_config()
    if not (key := os.environ.get("OPENROUTER_API_KEY")):
        raise SystemExit("OPENROUTER_API_KEY chưa được set trong .env")
    cases = K.load_set(args.cases)[: args.limit]
    meta = describe(cfg, args.cases, args.model, args.effort)
    if refused := room_on_key(check_openrouter_usage(key), args.max_cost):
        raise SystemExit(f"Không chạy: {refused}")
    print(f"{len(cases)} đề x {args.repeats} lần, {meta['model']}; ước tính ${len(cases) * args.repeats * 0.005:.2f}, trần ${args.max_cost:.2f}")
    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key, timeout=cfg.agent.request_timeout_seconds,
                    max_retries=cfg.agent.max_retries)
    run(args.label, cases, cfg, client, meta, args.repeats, args.max_cost, args.parallel)
    text = G.report(*load_run(args.label), K.load_set(args.cases))
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / f"{args.label}.md").write_text(text)
    print(f"\n{text}\n-> {RESULTS_DIR / args.label}.md")


if __name__ == "__main__":
    main()
