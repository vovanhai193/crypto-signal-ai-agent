"""Trade Reviewer — reviews accepted live signals, one model reading candles
(scripts/chart_review.py; docs/superpowers/specs/2026-12-23-single-reviewer-design.md).

Advisory only: the result goes to POST /signals/{id}/review, which stores it
and replies to the signal's Telegram message. Nothing here can change a
signal, send Telegram or place anything.

Cron (deploy/run_review.sh, `reviewer.cron`): review every open signal with
no review yet, created within `reviewer.max_age_minutes`.

  uv run python -m scripts.trade_review                    # what cron runs
  uv run python -m scripts.trade_review --dry-run          # same, print only
  uv run python -m scripts.trade_review --signal-id 42     # one signal, any age
  uv run python -m scripts.trade_review --trade ETH/USDT:USDT LONG 3500 3420 3600,3700 \\
      --method trend-pullback                              # ad hoc, always dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx
from dotenv import load_dotenv

from scripts.chart_review import VERSION, ReviewFailed, StopRun, review_signal
from shared.config import load_config


def pending(signals: list[dict], max_age_minutes: float, now: datetime) -> list[dict]:
    """Open signals with no review yet, created within max_age_minutes."""
    cutoff = now - timedelta(minutes=max_age_minutes)
    out = []
    for s in signals:
        if s.get("review_verdict") or s.get("status", "ACTIVE") != "ACTIVE":
            continue
        try:
            created = datetime.fromisoformat(s["created_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if created >= cutoff:
            out.append(s)
    return out


def _post_review(base_url: str, token: str, signal_id: int, payload: dict) -> dict:
    try:
        r = httpx.post(f"{base_url}/signals/{signal_id}/review", json=payload,
                       headers={"Authorization": f"Bearer {token}"}, timeout=60)
        return {"status_code": r.status_code, "body": r.json()}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def review_or_failed(signal: dict, cfg, client, exchange, out) -> dict:
    """The review, or a FAILED one, stored so the cron does not pay for the
    same failure every 5 minutes. A hiccup before the model was asked (candles)
    is tried once more; ReviewFailed already includes the fallback model."""
    for attempt in (1, 2):
        try:
            return review_signal(signal, cfg, client, exchange, out)
        except StopRun:
            raise
        except Exception as exc:  # noqa: BLE001 — one signal's failure never stops the run
            error = f"{type(exc).__name__}: {exc}"
            out(f"LỖI review #{signal.get('id')} (lần {attempt}): {error}")
            if isinstance(exc, ReviewFailed):
                break
    return {"version": VERSION, "verdict": "FAILED", "error": error}


def _print_review(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="không POST kết quả lên service")
    parser.add_argument("--signal-id", type=int, help="review đúng 1 signal đang mở (bỏ qua giới hạn tuổi)")
    parser.add_argument("--trade", nargs=5, metavar=("SYMBOL", "DIRECTION", "ENTRY", "SL", "TPS"),
                        help="review 1 lệnh tự nhập (luôn dry-run); TPS cách nhau bằng dấu phẩy")
    parser.add_argument("--method", help="(với --trade) method của scanner")
    args = parser.parse_args(argv)

    from openai import OpenAI
    from toolkit.binance_client import make_exchange

    load_dotenv()
    cfg = load_config()
    now = datetime.now(timezone.utc)
    print(f"{now.isoformat(timespec='seconds')} trade_review: {cfg.reviewer.model}", flush=True)
    if not cfg.reviewer.enabled and not (args.trade or args.signal_id):
        print("reviewer.enabled = false — bỏ qua.")
        return 0
    if "OPENROUTER_API_KEY" not in os.environ:
        raise SystemExit("OPENROUTER_API_KEY chưa được set trong .env")
    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"],
                    timeout=cfg.agent.request_timeout_seconds, max_retries=cfg.agent.max_retries)
    exchange = make_exchange()

    if args.trade:
        symbol, direction, entry, sl, tps = args.trade
        signal = {"symbol": symbol, "direction": direction.upper(), "entry": float(entry), "stop_loss": float(sl),
                  "take_profits": [float(t) for t in tps.split(",")], "method": args.method,
                  "created_at": now.isoformat()}
        try:
            _print_review(review_or_failed(signal, cfg, client, exchange, print))
        except StopRun as exc:
            print(f"OpenRouter từ chối: {exc}")
            return 1
        return 0

    base_url, token = cfg.service.base_url, os.environ.get("SIGNAL_API_TOKEN", "")
    try:
        r = httpx.get(f"{base_url}/signals", headers={"Authorization": f"Bearer {token}"}, timeout=30)
        r.raise_for_status()
        signals = r.json()
    except Exception as exc:  # noqa: BLE001
        print(f"LỖI: không đọc được GET /signals: {exc}")
        return 1
    if args.signal_id is not None:
        todo = [s for s in signals if s["id"] == args.signal_id]
        if not todo:
            print(f"Signal #{args.signal_id} không có trong danh sách đang mở.")
            return 1
    else:
        todo = pending(signals, cfg.reviewer.max_age_minutes, now)
    if not todo:
        print("Không có tín hiệu nào cần review.")
        return 0

    for signal in todo:
        print(f"\n===== review #{signal['id']} {signal['symbol']} {signal['direction']} ({signal['method']}) =====",
              flush=True)
        try:
            payload = review_or_failed(signal, cfg, client, exchange, print)
        except StopRun as exc:
            print(f"DỪNG lượt review: OpenRouter từ chối ({exc}) — không ghi FAILED, lượt cron sau thử lại.")
            return 1
        print(f"verdict: {payload['verdict']}")
        if args.dry_run:
            _print_review(payload)
            continue
        print(f"POST /signals/{signal['id']}/review -> {_post_review(base_url, token, signal['id'], payload)}",
              flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
