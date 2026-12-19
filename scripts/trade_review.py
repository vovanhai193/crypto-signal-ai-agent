"""Trade Reviewer — a two-pass reasoning review of accepted live signals
(docs/superpowers/specs/2026-12-19-trade-reviewer-design.md).

Pass 1, Analyst (`reviewer.analyst_model`), is blind: it gets the coin,
direction, entry, stop and targets — not the method, reasons or confidence
of the scanner — and builds its own read from the facts in
scripts/review_tools.py. Pass 2, Critic (`reviewer.critic_model`, another
vendor), gets the scanner's reasons and the Analyst's report, red-teams both
and gives the verdict CONFIRM / CAUTION / REJECT.

Advisory only: the result goes to POST /signals/{id}/review, which stores it
and replies to the signal's Telegram message. Nothing here can change a
signal, send Telegram or place anything.

Cron (deploy/run_review.sh, `reviewer.cron`): review every open signal with
no review yet, created within `reviewer.max_age_minutes`.

  uv run python -m scripts.trade_review                    # what cron runs
  uv run python -m scripts.trade_review --dry-run          # same, print only
  uv run python -m scripts.trade_review --signal-id 42     # one signal, any age
  uv run python -m scripts.trade_review --trade ETH/USDT:USDT LONG 3500 3420 3600,3700 \\
      --method trend-pullback --reasons "chạm OB H4|nến nuốt H1"   # ad hoc, always dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

from scripts.local_run import _call_tool
from scripts.review_tools import (
    ANALYST_SUBMIT_SCHEMA,
    CRITIC_SUBMIT_SCHEMA,
    REVIEW_TOOL_SCHEMAS,
    ReviewContext,
    make_review_tool_fns,
)
from shared.config import load_config

_REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_SUBMIT_NUDGES = 2
VERDICTS = ("CONFIRM", "CAUTION", "REJECT")


class ReviewFailed(Exception):
    pass


def _skill(name: str) -> str:
    return (_REPO_ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def _model_kwargs(model: str, fallbacks: list[str]) -> dict:
    kwargs: dict = {"model": model}
    if fallbacks:
        kwargs["extra_body"] = {"models": [model, *fallbacks]}
    return kwargs


def _missing_fields(args: dict, schema: dict) -> list[str]:
    params = schema["function"]["parameters"]
    missing = [k for k in params["required"] if k not in args]
    for key, spec in params["properties"].items():
        if key in args and "enum" in spec and args[key] not in spec["enum"]:
            missing.append(f"{key} (phải là một trong {spec['enum']})")
    return missing


def run_pass(client, model_kwargs: dict, system: str, user: str, tool_fns: dict, submit_schema: dict,
             max_turns: int, out=print) -> tuple[dict | None, str]:
    """One tool-calling conversation that must end with the submit tool.
    Returns (submitted arguments or None, model that answered)."""
    submit = submit_schema["function"]["name"]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    tools = [*REVIEW_TOOL_SCHEMAS, submit_schema]
    answered = model_kwargs["model"]
    nudges = 0
    for turn in range(max_turns):
        response = client.chat.completions.create(**model_kwargs, messages=messages, tools=tools)
        answered = getattr(response, "model", None) or answered
        if getattr(response, "usage", None):
            out(f"usage [{answered}]: {response.usage.model_dump()}")
        message = response.choices[0].message
        out(f"--- {submit} turn {turn + 1} ---")
        if message.content:
            out(message.content)
        if not message.tool_calls:
            if nudges >= MAX_SUBMIT_NUDGES:
                break
            nudges += 1
            if (message.content or "").strip():
                messages.append({"role": "assistant", "content": message.content})
            messages.append({"role": "user", "content":
                             f"Chưa nộp. Phân tích tiếp nếu cần, rồi gọi tool `{submit}` đúng 1 lần để nộp kết quả."})
            continue
        messages.append({"role": "assistant", "content": message.content,
                         "tool_calls": [tc.model_dump() for tc in message.tool_calls]})
        for call in message.tool_calls:
            name, raw = call.function.name, call.function.arguments
            out(f"tool_call: {name}({raw[:300]})")
            if name == submit:
                try:
                    args = json.loads(raw)
                except json.JSONDecodeError as exc:
                    result = {"error": f"JSON không hợp lệ: {exc}"}
                else:
                    missing = _missing_fields(args, submit_schema) if isinstance(args, dict) else ["(không phải object)"]
                    if not missing:
                        return args, answered
                    result = {"error": f"thiếu/sai field: {', '.join(missing)} — gọi lại {submit} đủ field"}
            else:
                result = _call_tool(name, raw, tool_fns)
            text = json.dumps(result, ensure_ascii=False, default=str)
            out(f"tool_result: {text[:500]}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
    return None, answered


def _rr(trade: dict, tp: float) -> float:
    return round(abs(tp - trade["entry"]) / abs(trade["entry"] - trade["stop_loss"]), 2)


def _trade_text(trade: dict) -> str:
    tps = ", ".join(f"{tp:g} ({_rr(trade, tp)}R)" for tp in trade["take_profits"])
    return (f"- Coin: {trade['symbol']}\n- Hướng: {trade['direction']}\n- Entry: {trade['entry']:g}\n"
            f"- Stop loss: {trade['stop_loss']:g}\n- Take profit: {tps}\n"
            f"- Tín hiệu tạo lúc: {trade.get('created_at') or 'vừa xong'} (UTC)")


def analyst_messages(trade: dict) -> tuple[str, str]:
    """Blind by construction: only the trade's numbers reach the Analyst."""
    system = _skill("trade-review-analyst")
    user = ("Một lệnh vừa được đề xuất. Bạn KHÔNG được biết ai đề xuất hay vì sao. Tự phân tích thị trường "
            "bằng tool rồi nộp bằng `submit_analysis`.\n\n" + _trade_text(trade))
    return system, user


def critic_messages(trade: dict, scanner: dict, analysis: dict) -> tuple[str, str]:
    system = _skill("trade-review-critic")
    reasons = "\n".join(f"  {i}. {r}" for i, r in enumerate(scanner.get("reasons") or [], 1)) or "  (không có)"
    user = (
        "Lệnh cần phán quyết:\n" + _trade_text(trade) + "\n\n"
        f"Scanner đề xuất (method `{scanner.get('method')}`, khung {scanner.get('htf')}/{scanner.get('ltf')}, "
        f"confidence {scanner.get('confidence')}, nhãn {scanner.get('quality_tier') or '—'}). Lý do của scanner:\n"
        f"{reasons}\n\n"
        "Bản phân tích độc lập của Analyst (không biết lý do của scanner):\n"
        + json.dumps(analysis, ensure_ascii=False, indent=1)
        + "\n\nPhản biện cả hai, kiểm bằng tool chỗ còn nghi ngờ, rồi nộp bằng `submit_review`."
    )
    return system, user


def review_signal(signal: dict, cfg, client, exchange, out=print) -> dict:
    """Both passes on one signal; a ReviewPayload dict. Raises ReviewFailed
    when either pass ends without a valid submission."""
    rc = cfg.reviewer
    trade = {k: signal[k] for k in ("symbol", "direction", "entry", "stop_loss", "take_profits")}
    trade["method"] = signal.get("method")
    trade["created_at"] = signal.get("created_at")
    tool_fns = make_review_tool_fns(ReviewContext(cfg, exchange, trade))

    system, user = analyst_messages(trade)
    analysis, analyst_model = run_pass(client, _model_kwargs(rc.analyst_model, rc.fallback_models), system, user,
                                       tool_fns, ANALYST_SUBMIT_SCHEMA, rc.max_turns, out)
    if analysis is None:
        raise ReviewFailed(f"Analyst ({analyst_model}) không nộp bản phân tích")

    system, user = critic_messages(trade, signal, analysis)
    critique, critic_model = run_pass(client, _model_kwargs(rc.critic_model, rc.fallback_models), system, user,
                                      tool_fns, CRITIC_SUBMIT_SCHEMA, rc.max_turns, out)
    if critique is None or critique.get("verdict") not in VERDICTS:
        raise ReviewFailed(f"Critic ({critic_model}) không nộp phán quyết hợp lệ")
    return {"verdict": critique["verdict"], "analyst": analysis, "critic": critique,
            "analyst_model": analyst_model, "critic_model": critic_model}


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


def _review_with_retry(signal: dict, cfg, client, exchange, out) -> dict:
    """One retry (a transient timeout/5xx); then a FAILED review, stored so
    the cron does not pay for the same failure every 5 minutes."""
    last = None
    for attempt in (1, 2):
        try:
            return review_signal(signal, cfg, client, exchange, out)
        except Exception as exc:  # noqa: BLE001 — one signal's failure never stops the run
            last = f"{type(exc).__name__}: {exc}"
            out(f"LỖI review #{signal.get('id')} (lần {attempt}): {last}")
    return {"verdict": "FAILED", "error": last}


def _print_review(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="không POST kết quả lên service")
    parser.add_argument("--signal-id", type=int, help="review đúng 1 signal đang mở (bỏ qua giới hạn tuổi)")
    parser.add_argument("--trade", nargs=5, metavar=("SYMBOL", "DIRECTION", "ENTRY", "SL", "TPS"),
                        help="review 1 lệnh tự nhập (luôn dry-run); TPS cách nhau bằng dấu phẩy")
    parser.add_argument("--method", help="(với --trade) method của scanner")
    parser.add_argument("--reasons", default="", help="(với --trade) lý do scanner, cách nhau bằng |")
    args = parser.parse_args(argv)

    from openai import OpenAI
    from toolkit.binance_client import make_exchange

    load_dotenv()
    cfg = load_config()
    now = datetime.now(timezone.utc)
    print(f"{now.isoformat(timespec='seconds')} trade_review: analyst={cfg.reviewer.analyst_model} "
          f"critic={cfg.reviewer.critic_model}", flush=True)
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
                  "reasons": [r for r in args.reasons.split("|") if r], "created_at": now.isoformat()}
        _print_review(_review_with_retry(signal, cfg, client, exchange, print))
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
        payload = _review_with_retry(signal, cfg, client, exchange, print)
        print(f"verdict: {payload['verdict']}")
        if args.dry_run:
            _print_review(payload)
            continue
        print(f"POST /signals/{signal['id']}/review -> {_post_review(base_url, token, signal['id'], payload)}",
              flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
