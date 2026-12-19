"""Trade Reviewer — a two-pass reasoning review of accepted live signals
(docs/superpowers/specs/2026-12-19-trade-reviewer-design.md).

Pass 1, Analyst (`reviewer.analyst_model`), is blind: it gets the coin,
direction, entry, stop and targets — not the method, reasons or confidence
of the scanner — and scores the 14 criteria of shared/review_rubric.py
(0/1/2) from the facts in scripts/review_tools.py. Pass 2, Critic
(`reviewer.critic_model`, another vendor), gets the scanner's reasons and the
Analyst's scores, re-scores only what it can disprove with data, and writes the
conclusion. Code sums the scores into the verdict CONFIRM / CAUTION / REJECT
(`reviewer.confirm_pct` / `caution_pct` / `cap_criteria` / `max_unknown`).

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
import re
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
from shared import review_rubric as rubric
from shared.config import load_config

_REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_SUBMIT_NUDGES = 2


class ReviewFailed(Exception):
    pass


class StopRun(Exception):
    """OpenRouter refused for the whole account (429 rate/daily limit, 402 out
    of credit): every further call fails too. Stop the run without storing
    FAILED, so the next cron run reviews these signals once it works again."""


def _account_blocked(exc: Exception) -> bool:
    try:
        from openai import APIStatusError, RateLimitError
    except ImportError:  # pragma: no cover
        return False
    return isinstance(exc, RateLimitError) or (isinstance(exc, APIStatusError) and exc.status_code == 402)


def _skill(name: str) -> str:
    return (_REPO_ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def _model_kwargs(model: str, fallbacks: list[str], max_tokens: int | None = None,
                  reasoning_effort: str | None = None) -> dict:
    """`reasoning_effort`: OpenRouter's `reasoning.effort` for hidden reasoning.
    Seen live (deepseek-v4.1-flash, 14-criteria scorecard): reasoning alone
    filled the whole output cap turn after turn, and the submission never
    came; a `reasoning.max_tokens` cap was not honoured by that model."""
    kwargs: dict = {"model": model}
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    extra: dict = {}
    if fallbacks:
        extra["models"] = [model, *fallbacks]
    if reasoning_effort:
        extra["reasoning"] = {"effort": reasoning_effort}
    if extra:
        kwargs["extra_body"] = extra
    return kwargs


_TYPES = {"string": (str,), "number": (int, float), "integer": (int,), "array": (list,), "object": (dict,)}


def _check(value, spec: dict, path: str, problems: list[str]):
    """Shallow JSON-schema check of one submitted value; returns it, with a
    stringified JSON array/object decoded (some models send those as text)."""
    kind = spec.get("type")
    if kind in ("array", "object") and isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            problems.append(f"{path} (phải là {kind} JSON, không phải chuỗi)")
            return value
    if kind in _TYPES and (not isinstance(value, _TYPES[kind]) or isinstance(value, bool)):
        problems.append(f"{path} (phải là {kind})")
        return value
    if "enum" in spec and value not in spec["enum"]:
        problems.append(f"{path} (phải là một trong {spec['enum']})")
    if kind == "array":
        if len(value) < spec.get("minItems", 0):
            problems.append(f"{path} (cần ít nhất {spec['minItems']} phần tử)")
        item = spec.get("items") or {}
        value = [_check(v, item, f"{path}[{i}]", problems) for i, v in enumerate(value)]
    if kind == "object" and "properties" in spec:
        value = _check_object(value, spec, path, problems)
    return value


def _check_object(args: dict, spec: dict, path: str, problems: list[str]) -> dict:
    out = dict(args)
    for key in spec.get("required", []):
        if key not in args:
            problems.append(f"{path}{key} (thiếu)" if not path else f"{path}.{key} (thiếu)")
    for key, sub in spec["properties"].items():
        if key in args:
            out[key] = _check(args[key], sub, f"{path}.{key}" if path else key, problems)
    return out


def _salvage_tagged_fields(args: dict, spec: dict) -> dict:
    """Seen live (claude-haiku via OpenRouter): the last fields of a long
    submission written as `<field>value</field>` text inside another string
    field instead of as JSON keys. Lift each missing top-level field out of
    such tags (coerced to its schema type) and strip the tags from the host
    string. Fields already present are never overwritten."""
    props = spec["properties"]
    out = dict(args)
    for key, sub in props.items():
        if key in out:
            continue
        pattern = re.compile(rf"<{key}>(.*?)</{key}>", re.DOTALL)
        for host, text in list(out.items()):
            if not isinstance(text, str):
                continue
            m = pattern.search(text)
            if not m:
                continue
            raw = m.group(1).strip()
            value = raw
            if sub.get("type") in ("number", "integer"):
                try:
                    value = float(raw) if sub["type"] == "number" else int(float(raw))
                except ValueError:
                    break
            elif sub.get("type") in ("array", "object"):
                try:
                    value = json.loads(raw)
                except json.JSONDecodeError:
                    break
            out[key] = value
            out[host] = pattern.sub("", text).strip()
            break
    return out


def validate_submission(args, schema: dict) -> tuple[dict | None, list[str]]:
    """(cleaned arguments, []) or (None, problems) for a submit tool call."""
    if not isinstance(args, dict):
        return None, ["(phải là object JSON)"]
    args = _salvage_tagged_fields(args, schema["function"]["parameters"])
    problems: list[str] = []
    cleaned = _check_object(args, schema["function"]["parameters"], "", problems)
    return (None, problems) if problems else (cleaned, [])


def run_pass(client, model_kwargs: dict, system: str, user: str, tool_fns: dict, submit_schema: dict,
             max_turns: int, out=print, tool_log: list | None = None, check=None) -> tuple[dict | None, str]:
    """One tool-calling conversation that must end with the submit tool.
    Returns (submitted arguments or None, model that answered).
    `tool_log`: every tool result text of this pass is appended to it.
    `check(submission) -> list[str]`: problems sent back ONCE so the model
    can fix them (fetch data, resubmit); a second submission is taken as is."""
    submit = submit_schema["function"]["name"]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    tools = [*REVIEW_TOOL_SCHEMAS, submit_schema]
    answered = model_kwargs["model"]
    nudges = 0
    checked = False
    for turn in range(max_turns):
        response = client.chat.completions.create(**model_kwargs, messages=messages, tools=tools)
        answered = getattr(response, "model", None) or answered
        if getattr(response, "usage", None):
            out(f"usage [{answered}]: {response.usage.model_dump()}")
        choice = response.choices[0]
        message = choice.message
        finish = getattr(choice, "finish_reason", None)
        out(f"--- {submit} turn {turn + 1} (finish={finish}) ---")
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
                    cleaned, problems = validate_submission(args, submit_schema)
                    if cleaned is not None and check is not None and not checked:
                        checked = True
                        issues = check(cleaned)
                        if issues:
                            result = {"error": " ".join(issues)}
                            text = json.dumps(result, ensure_ascii=False)
                            out(f"tool_result: {text[:500]}")
                            messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
                            continue
                    if cleaned is not None:
                        return cleaned, answered
                    hint = (" Câu trả lời vừa rồi bị cắt vì quá dài — viết NGẮN hơn (mỗi field 1-2 câu)."
                            if finish == "length" else "")
                    result = {"error": f"thiếu/sai field: {', '.join(problems)} — gọi lại {submit} cho đúng.{hint}"}
            else:
                result = _call_tool(name, raw, tool_fns)
                if tool_log is not None:
                    tool_log.append(json.dumps(result, ensure_ascii=False, default=str))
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
            "bằng tool, chấm 14 tiêu chí rồi nộp bằng `submit_analysis`.\n\n" + _trade_text(trade))
    return system, user


def critic_messages(trade: dict, scanner: dict, analysis: dict) -> tuple[str, str]:
    system = _skill("trade-review-critic")
    reasons = "\n".join(f"  {i}. {r}" for i, r in enumerate(scanner.get("reasons") or [], 1)) or "  (không có)"
    user = (
        "Lệnh cần phán quyết:\n" + _trade_text(trade) + "\n\n"
        f"Scanner đề xuất (method `{scanner.get('method')}`, khung {scanner.get('htf')}/{scanner.get('ltf')}, "
        f"confidence {scanner.get('confidence')}, nhãn {scanner.get('quality_tier') or '—'}). Lý do của scanner:\n"
        f"{reasons}\n\n"
        "Bảng chấm độc lập của Analyst (không biết lý do của scanner):\n"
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
    trade["candle_ts"] = signal.get("candle_ts")   # the confirmation candle: pullback depth is cut there
    ctx = ReviewContext(cfg, exchange, trade)
    tool_fns = make_review_tool_fns(ctx)

    system, user = analyst_messages(trade)
    analysis, analyst_model = run_pass(client, _model_kwargs(rc.analyst_model, rc.fallback_models, rc.max_output_tokens,
                                                              rc.reasoning_effort), system, user,
                                       tool_fns, ANALYST_SUBMIT_SCHEMA, rc.max_turns, out)
    if analysis is None:
        raise ReviewFailed(f"Analyst ({analyst_model}) không nộp bản phân tích")

    # A Critic raise counts only when its evidence cites a number from a tool
    # result of the Critic's own pass — not the scanner's reasons, not the trade.
    critic_log: list[str] = []
    trade_numbers = [trade["entry"], trade["stop_loss"], *trade["take_profits"]]

    def raise_ok(adj: dict) -> bool:
        return rubric.cites_tool_data(str(adj.get("evidence") or ""), rubric.tool_numbers(critic_log), trade_numbers)

    analyst_scores = analysis.get("criteria") or {}

    def check_raises(submission: dict) -> list[str]:
        bad = [a["key"] for a in submission.get("adjustments") or []
               if isinstance(a, dict) and a.get("key") in rubric.KEYS
               and rubric.is_raise(rubric.clean_score((analyst_scores.get(a["key"]) or {}).get("score")),
                                   rubric.clean_score(a.get("score")))
               and not raise_ok(a)]
        if not bad:
            return []
        return [f"Nâng điểm {', '.join(bad)} cần `evidence` trích đúng con số từ kết quả tool bạn đã gọi trong "
                f"lượt này (lý do của scanner hay entry/SL/TP không tính). Gọi tool lấy số liệu rồi nộp lại "
                f"`submit_review`; không có số liệu thì giữ điểm của Analyst."]

    raise_rule = rc.critic_raise_needs_tool_data
    system, user = critic_messages(trade, signal, analysis)
    critique, critic_model = run_pass(client, _model_kwargs(rc.critic_model, rc.fallback_models, rc.max_output_tokens,
                                                             rc.reasoning_effort), system, user,
                                      tool_fns, CRITIC_SUBMIT_SCHEMA, rc.max_turns, out,
                                      tool_log=critic_log, check=check_raises if raise_rule else None)
    if critique is None:
        raise ReviewFailed(f"Critic ({critic_model}) không nộp phản biện")
    # The verdict is code's: the Analyst's scores with the Critic's evidenced changes, summed.
    criteria = rubric.merge(analyst_scores, critique.get("adjustments"), raise_ok if raise_rule else None)
    criteria = rubric.cap_tp_target(criteria, rc.tp_target_max_if_obstacle)
    # Pullback methods: a pullback short of Fibo 0.382 has no entry zone (code, not the passes).
    if trade["method"] in rc.shallow_pullback_methods:
        try:
            fib = ctx.pullback_fib()
        except Exception as exc:  # noqa: BLE001 — a missing fact leaves the passes' score
            out(f"pullback_fib: {type(exc).__name__}: {exc}")
            fib = None
        criteria = rubric.apply_shallow_pullback(criteria, fib, rc.min_pullback_fib)
    score = rubric.verdict(criteria, rc.confirm_pct, rc.caution_pct, rc.cap_criteria, rc.max_unknown,
                           ["shallow_pullback"] if rc.shallow_pullback_rejects else [])
    return {"verdict": score["verdict"], "analyst": analysis, "critic": critique, "criteria": criteria,
            "score": score, "analyst_model": analyst_model, "critic_model": critic_model}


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
            if _account_blocked(exc):
                raise StopRun(f"{type(exc).__name__}: {exc}") from exc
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
        try:
            _print_review(_review_with_retry(signal, cfg, client, exchange, print))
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
            payload = _review_with_retry(signal, cfg, client, exchange, print)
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
