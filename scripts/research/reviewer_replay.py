"""Replay of the Trade Reviewer (scripts/chart_review.py) on closed signals:
the live code on candles cut at each signal's creation. Read only: nothing is
posted or sent. Costs OpenRouter credit (about a cent per signal).

data/research/reviewer/signals.json: closed signals exported from the server's
database (id, symbol, direction, entry, stop_loss, take_profits, method,
created_at, net_r, review_verdict).

  uv run python -m scripts.research.reviewer_replay run LABEL --model M [--effort E] [--every 3] [--limit 20]
  uv run python -m scripts.research.reviewer_replay report LABEL [LABEL2]    # two labels: also their agreement
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import statistics as st
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1
from pathlib import Path

DIR = Path("data/research/reviewer")


class CachedExchange:
    """Candles from disk when an earlier run fetched the same ones."""

    def __init__(self):
        self.local = threading.local()

    def fetch_ohlcv(self, *args, **kwargs):
        path = DIR / "candles" / f"{sha1(repr((args, sorted(kwargs.items()))).encode()).hexdigest()}.pkl"
        if path.exists():
            return pickle.loads(path.read_bytes())
        if not hasattr(self.local, "exchange"):
            from toolkit.binance_client import make_exchange
            self.local.exchange = make_exchange()
        rows = self.local.exchange.fetch_ohlcv(*args, **kwargs)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}")
        tmp.write_bytes(pickle.dumps(rows))
        tmp.replace(path)
        return rows


def run(args) -> None:
    from dotenv import load_dotenv
    from openai import OpenAI

    from scripts.chart_review import StopRun, review_signal
    from shared.config import load_config

    load_dotenv()
    cfg = load_config()
    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"],
                    timeout=cfg.agent.request_timeout_seconds, max_retries=cfg.agent.max_retries)
    signals = json.loads((DIR / "signals.json").read_text())[:: args.every][: args.limit]
    exchange, stop = CachedExchange(), threading.Event()

    def one(signal: dict) -> dict | None:
        if stop.is_set():
            return None
        log: list[str] = []
        started = time.time()
        try:
            out = review_signal(signal, cfg, client, exchange, lambda *a: log.append(" ".join(map(str, a))),
                                model=args.model, effort=args.effort)
        except StopRun as exc:
            stop.set()
            print("STOP", exc)
            return None
        except Exception as exc:  # noqa: BLE001
            out = {"verdict": "FAILED", "error": f"{type(exc).__name__}: {exc}"[:500]}
        return {"signal": signal, "seconds": round(time.time() - started, 1), "log": log, **out}

    with ThreadPoolExecutor(args.parallel) as pool:
        rows = [r for r in pool.map(one, signals) if r]
    (DIR / f"{args.label}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    report_one(args.label)


def _line(name: str, values: list[float]) -> str:
    if not values:
        return f"  {name:<12} 0"
    error = st.stdev(values) / len(values) ** 0.5 if len(values) > 1 else float("nan")
    return (f"  {name:<12} {len(values):>3}  thắng {sum(v > 0 for v in values):>2}  tổng {sum(values):+.2f}R  "
            f"tb {st.mean(values):+.2f}R ±{error:.2f}")


def report_one(label: str) -> list[dict]:
    rows = json.loads((DIR / f"{label}.json").read_text())
    done = [r for r in rows if r["verdict"] != "FAILED"]
    print(f"\n== {label}: {len(done)}/{len(rows)} nộp được; {done[0]['model'] if done else '-'}")
    for r in rows:
        if r["verdict"] == "FAILED":
            print("  hỏng", r["signal"]["id"], r["error"][:160])
    if not done:
        return rows
    misplaced = sum("không nằm trong nến" in line for r in rows for line in r["log"] if "chưa đạt" in line)
    print(f"  chi phí ${sum(r['cost_usd'] for r in done) / len(done):.4f}/review; {st.median(r['seconds'] for r in done):.0f}s; "
          f"trả lại {sum(r['resubmits'] for r in done)} lần ({misplaced} vì nêu sai nến)")
    for title, key in (("kết luận", lambda r: r["verdict"]), ("tự đọc", lambda r: r["relation"]),
                       ("nghiêng về", lambda r: r["lean_relation"]),
                       ("thị trường", lambda r: r["read"]["regime"]),
                       ("% TP1", lambda r: f"{r['review']['tp1_chance'] // 10 * 10:.0f}%"),
                       ("rủi ro", lambda r: r["review"]["main_risk"])):
        groups = defaultdict(list)
        for r in done:
            groups[key(r)].append(r["signal"]["net_r"])
        print(f" {title}:")
        for name, values in sorted(groups.items()):
            print(_line(name, values))
    return rows


def report(args) -> None:
    runs = [report_one(label) for label in args.labels]
    if len(runs) == 2:
        a, b = ({r["signal"]["id"]: r for r in rows if r["verdict"] != "FAILED"} for rows in runs)
        both = a.keys() & b.keys()
        for key in ("verdict", "lean_relation"):
            same = sum(a[i][key] == b[i][key] for i in both)
            print(f"\ngiống nhau về {key}: {same}/{len(both)}", dict(Counter((a[i][key], b[i][key]) for i in both)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("run")
    p.add_argument("label")
    p.add_argument("--model", required=True)
    p.add_argument("--effort")
    p.add_argument("--every", type=int, default=1)
    p.add_argument("--limit", type=int)
    p.add_argument("--parallel", type=int, default=6)
    p.set_defaults(fn=run)
    p = sub.add_parser("report")
    p.add_argument("labels", nargs="+")
    p.set_defaults(fn=report)
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
