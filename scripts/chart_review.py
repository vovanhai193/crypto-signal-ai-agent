"""The Trade Reviewer's reading of one signal: one model, one conversation,
two questions (docs/superpowers/specs/2026-12-23-single-reviewer-design.md).

Question 1 shows candles and volume only, coin unnamed, and does not say that
a trade exists; the answer is locked. Question 2 shows the proposed trade and
asks for a verdict. The scanner's reasons and confidence are never shown.
Checks are in shared/review.py. Nothing here stores, sends or trades."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from shared import review as rules
from shared.numbers import plain_number
from shared.submission import validate_submission
from toolkit.binance_client import _timeframe_to_ms
from toolkit.candle_table import closed_candles, table
from toolkit.strategies import STRATEGIES

_SKILL = Path(__file__).resolve().parent.parent / ".claude" / "skills" / "trade-review" / "SKILL.md"
_BTC = "BTC/USDT:USDT"
_NAMES = {"1d": "D1", "4h": "H4", "1h": "H1", "15m": "M15"}
VERSION = 3  # of the two questions; results of different versions are never counted together


class ReviewFailed(Exception):
    pass


class StopRun(Exception):
    """OpenRouter refused every model (429 rate/daily limit, 402 out of
    credit): further signals fail too. Nothing is stored, so the next run
    reviews these signals once it works again."""


def _refused(exc: Exception) -> bool:
    from openai import APIStatusError, RateLimitError

    return isinstance(exc, RateLimitError) or (isinstance(exc, APIStatusError) and exc.status_code == 402)


def prompts() -> tuple[str, str]:
    """The SKILL's two parts. The first must not hint at the second."""
    text = _SKILL.read_text(encoding="utf-8")
    first, second = text.split("## PHẦN 1\n", 1)[1].split("## PHẦN 2\n", 1)
    return first.strip(), second.strip()


def load_frames(exchange, symbol: str, cfg, at: datetime) -> dict:
    """{"1d": candles, ..., "btc_4h": candles, ...} closed by `at`."""
    rc = cfg.reviewer
    frames = {tf: closed_candles(exchange, symbol, tf, n, at) for tf, n in rc.candles.items()}
    if symbol != _BTC:
        frames |= {f"btc_{tf}": closed_candles(exchange, _BTC, tf, n, at) for tf, n in rc.btc_candles.items()}
    return frames


def chart_text(frames: dict) -> str:
    parts = [f"Giá hiện tại: {plain_number(rules.price_now(frames))}"]
    for key, df in frames.items():
        btc, _, tf = key.rpartition("_")
        parts.append(f"### {'BTC ' if btc else ''}{_NAMES.get(tf, tf)} (timeframe `{key}`) · ATR {plain_number(float(f"{df['atr'].iloc[-1]:.3g}"))}\n"
                     f"{table(df)}")
    return "\n\n".join(parts)


def _plan(signal: dict, cfg) -> str:
    ltf, method = signal.get("ltf"), signal.get("method")
    if not ltf or method not in cfg.method.methods:
        return rules.plan_text(signal, _NAMES.get(ltf, ltf or ""), None)
    hours = cfg.resolve_method(method).expire_after_bars * _timeframe_to_ms(ltf) / 3_600_000
    return rules.plan_text(signal, _NAMES.get(ltf, ltf), hours)


def trade_text(signal: dict, read: dict, price: float, cfg) -> str:
    strategy = STRATEGIES.get(signal.get("method"))
    style = f"- Kiểu lệnh: {strategy.style}\n" if strategy else ""
    tps = ", ".join(plain_number(tp) for tp in signal["take_profits"])
    plan = _plan(signal, cfg)
    return (f"### Lệnh được đề xuất\n- Coin: {signal['symbol'].split('/')[0]}\n- Hướng: {signal['direction']}\n{style}"
            f"- Entry {plain_number(signal['entry'])} · SL {plain_number(signal['stop_loss'])} · TP {tps}\n"
            f"{plan}{chr(10) if plan else ''}\n"
            f"### So với bạn\n{rules.compare(signal, read, price)}")


class _Chat:
    """One conversation with one model."""

    def __init__(self, client, kwargs: dict, system: str, out):
        self.client, self.kwargs, self.out = client, kwargs, out
        self.messages: list[dict] = [{"role": "system", "content": system}]
        self.model, self.cost, self.resubmits = kwargs["model"], 0.0, 0

    def ask(self, user: str, schema: dict, check) -> tuple[dict, rules.Problems]:
        """The submission and the soft problems left in it. An answer with
        problems is sent back once; still unusable then: ReviewFailed."""
        name = schema["function"]["name"]
        self.messages.append({"role": "user", "content": user})
        for attempt in (1, 2):
            args, problems, call = self._answer(name, schema, check)
            if not problems or (attempt == 2 and not problems.hard):
                self._note(call, "đã ghi nhận")
                return args, problems
            text = "; ".join([*problems.hard, *problems.soft])
            self.out(f"{name} lần {attempt} chưa đạt: {text}")
            if attempt == 1:
                self.resubmits += 1
                self._note(call, f"Chưa nhận: {text}. Sửa lại rồi gọi `{name}` một lần nữa, đủ mọi field.")
        raise ReviewFailed(f"{self.model} không nộp được {name}: {text}")

    def _note(self, call, text: str) -> None:
        self.messages.append({"role": "tool", "tool_call_id": call.id, "content": text} if call
                             else {"role": "user", "content": text})

    def _answer(self, name: str, schema: dict, check):
        response = self.client.chat.completions.create(**self.kwargs, messages=self.messages, tools=[schema])
        self.model = getattr(response, "model", None) or self.model
        usage = response.usage.model_dump() if getattr(response, "usage", None) else {}
        self.cost += usage.get("cost") or 0.0
        choice = response.choices[0]
        self.out(f"usage [{self.model}] {name} finish={choice.finish_reason}: {usage}")
        calls = [c for c in choice.message.tool_calls or [] if c.function.name == name][:1]
        if not calls:
            if (choice.message.content or "").strip():
                self.messages.append({"role": "assistant", "content": choice.message.content})
            return None, rules.Problems(hard=[f"chưa gọi tool {name}"]), None
        call = calls[0]
        self.out(call.function.arguments)
        self.messages.append({"role": "assistant", "content": choice.message.content, "tool_calls": [call.model_dump()]})
        try:
            args = json.loads(call.function.arguments)
        except json.JSONDecodeError as exc:
            # A broken call echoed back is refused by some providers.
            self.messages.pop()
            return None, rules.Problems(hard=[f"JSON không hợp lệ hoặc bị cắt vì quá dài ({exc.msg})"]), None
        if isinstance(args, dict):
            args = {k: v for k, v in args.items() if v is not None}
        args, wrong = validate_submission(args, schema)
        return (args, check(args), call) if args is not None else (None, rules.Problems(hard=wrong), call)


def _review_with(client, model: str, effort: str | None, signal: dict, frames: dict, cfg, out) -> dict:
    rc = cfg.reviewer
    kwargs: dict = {"model": model, "max_tokens": rc.max_output_tokens}
    if effort:
        kwargs["extra_body"] = {"reasoning": {"effort": effort}}
    first, second = prompts()
    direction = signal["direction"]
    trade = {k: signal[k] for k in ("direction", "entry", "stop_loss", "take_profits")}
    chat = _Chat(client, kwargs, first, out)
    read, _ = chat.ask(chart_text(frames), rules.READ_SCHEMA, lambda a: rules.check_read(a, frames))
    read = rules.repair_read(read, frames)
    review, _ = chat.ask(f"{second}\n\n{trade_text(signal, read, rules.price_now(frames), cfg)}", rules.REVIEW_SCHEMA,
                         lambda a: rules.check_review(a, read, trade, frames))
    review = rules.repair_review(review, read, direction, frames)
    room = rules.barrier_r(trade, read)
    return {"version": VERSION, "verdict": review["verdict"], "relation": rules.relation(direction, read),
            "lean_relation": rules.lean_relation(direction, read), "read": read,
            "review": review, "breakeven_pct": round(rules.breakeven_pct(trade), 1),
            "barrier_r": None if room is None else round(room, 2), "model": chat.model, "cost_usd": round(chat.cost, 6), "resubmits": chat.resubmits}


def review_signal(signal: dict, cfg, client, exchange, out=print, model: str | None = None,
                  effort: str | None = None) -> dict:
    """The review of one signal on the market as it was when the signal was
    made. Raises ReviewFailed when neither the model nor the first fallback
    hands in a usable answer, StopRun when the account is refused."""
    rc = cfg.reviewer
    at = datetime.fromisoformat(re.sub(r"Z$", "+00:00", signal["created_at"]))
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    frames = load_frames(exchange, signal["symbol"], cfg, at)
    models = [model or rc.model, *([] if model else rc.fallback_models[:1])]
    failures, blocked = [], 0
    for name in models:
        try:
            return _review_with(client, name, effort or rc.reasoning_effort, signal, frames, cfg, out)
        except Exception as exc:  # noqa: BLE001 — whatever went wrong, the fallback may still manage
            blocked += _refused(exc)
            failures.append(f"{type(exc).__name__}: {exc}")
            out(f"LỖI với {name}: {failures[-1]}")
    # Every model refused before answering anything: the account, not the signal.
    raise (StopRun if blocked == len(models) else ReviewFailed)(" | ".join(failures))
