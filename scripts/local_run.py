"""Local tool-calling loop against an OpenRouter model (any provider, Claude
included — provider is just a config string) — the cheap way to iterate on
SKILL.md/prompts; this is also the production agent loop (cron on the VPS). run() itself
is not unit tested: it makes a real network call to a real LLM. Verify it
by actually running it; see CLAUDE.md. _build_system_prompt and _call_tool
are pure and tested — _call_tool in particular is what keeps a
hallucinating/misbehaving model from crashing the whole loop.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from dotenv import load_dotenv

from scripts.agent_tools import (
    TOOL_SCHEMAS,
    emit_signal_tool,
    get_agent_run_history_tool,
    get_market_snapshot_tool,
    get_recent_candles_tool,
    get_setup_history_tool,
    log_no_setup_tool,
    record_shadow_setup_tool,
)
from scripts.openrouter_usage import check_openrouter_usage
from scripts.prefilter import MARKER, code_decision, comparison, first_failure, shadow_payload
from service.alerts import alert_once_a_day
from service.telegram import send_error_alert
from shared.config import load_config
from shared.openrouter import out_of_credit

MAX_TURNS = 10
# A text-only answer without a conclusion line (and no emit/shadow call) is
# treated as the model stopping mid-analysis: it is asked to continue, at most
# this many times. Seen live with deepseek: "Đã có dữ liệu snapshot. Hãy phân
# tích từng bước." returned as the final answer.
MAX_CONCLUSION_NUDGES = 2
CONCLUSION_MARKER = "KẾT LUẬN:"
# Markdown-tolerant: models write "**KẾT LUẬN**:", "## Kết luận:", ...
_CONCLUSION_RE = re.compile(r"k[ếe]t\s*lu[ậa]n\W{0,4}:", re.IGNORECASE)


NO_CREDIT = "Đã hết tiền AI (OpenRouter) nên scanner tạm dừng. Nạp thêm hoặc tăng hạn mức thì scanner tự chạy lại."


def _has_conclusion(text: str) -> bool:
    return bool(_CONCLUSION_RE.search(text or ""))


_NUDGE = (
    f"Bạn chưa kết luận. Tiếp tục phân tích theo đúng phương pháp tới cùng: gọi emit_signal "
    f"hoặc record_shadow_setup nếu phương pháp yêu cầu, hoặc trả lời bằng text kết thúc bằng "
    f"một dòng bắt đầu bằng `{CONCLUSION_MARKER}`."
)
# Ngưỡng cảnh báo sớm — không phải ngưỡng chặn (đó là remaining <= 0, xem
# run()). Chọn 5 vì method.max_candidates_per_run mặc định cũng là 5: còn
# đúng 1 lượt quét nữa là hết quota free-tier trong ngày.
FREE_QUOTA_WARN_THRESHOLD = 5

# Anchored to this module's own location, not the process cwd — same
# reasoning as shared/config.py's load_config(): a script invoked from
# anywhere other than the repo root must still find SKILL.md.
_REPO_ROOT = Path(__file__).resolve().parent.parent
ALERTS = _REPO_ROOT / ".alerts_sent.json"  # kinds of alert told today (service/alerts.py)


def _build_system_prompt(cfg, method=None) -> str:
    method = method or cfg.resolve_method()
    skill_path = _REPO_ROOT / ".claude" / "skills" / method.name / "SKILL.md"
    skill_text = skill_path.read_text(encoding="utf-8")
    preset = method.preset
    mid = f", mid = {preset.mid}" if preset.mid else ""
    return (
        f"Bạn là một nhà phân tích tín hiệu trading crypto futures, áp dụng đúng phương pháp "
        f"sau đây (method={method.name}, htf={preset.htf}{mid}, ltf={preset.ltf}):\n\n"
        f"{skill_text}\n\n"
        # Agent không có cách đọc config/config.yaml — các con số service sẽ
        # enforce phải nằm ngay trong prompt, nếu không agent sẽ đoán.
        "Giá trị cấu hình đang chạy (từ config/config.yaml — service enforce đúng các số này):\n"
        f"  - method = {method.name}; htf = {preset.htf}{mid}, ltf = {preset.ltf} "
        "(field `method`/`htf`/`ltf` của tín hiệu phải đúng các giá trị này)\n"
        f"  - risk.min_rr = {max(cfg.risk.min_rr, method.min_rr or 0)} (RR tối thiểu của TP1 hoặc TP duy nhất), "
        f"risk.min_rr_tp2 = {max(cfg.risk.min_rr_tp2, method.min_rr_tp2 or 0)} (RR tối thiểu của mọi TP từ TP2)"
        " — đã gồm mức riêng của method này\n"
        f"  - risk.max_rr = {cfg.risk.max_rr}; field `rr` tính theo phần tử CUỐI của take_profits\n"
        f"  - risk.max_price_drift_atr = {cfg.risk.max_price_drift_atr} "
        "(lệch tối đa giữa entry và giá live lúc gửi, tính theo atr LTF)\n"
        f"  - risk.max_price_drift_pct = {cfg.risk.max_price_drift_pct} "
        "(trần cứng % cho độ lệch đó)\n"
        f"  - risk.atr_period = {cfg.risk.atr_period}\n\n"
        "Dùng các tool được cung cấp để lấy dữ liệu thị trường. Phương pháp trên mô tả hành "
        "động bằng tên hàm/toolkit chung — map sang đúng tool thật bạn có:\n"
        "  - `snapshot <symbol>` / `python -m toolkit.market snapshot` → tool `get_market_snapshot`\n"
        "  - `fetch_ohlcv` → tool `get_recent_candles`\n"
        "  - `GET /stats?...` → tool `get_setup_history` (winrate/RR tổng hợp của setup này)\n"
        "  - `POST /signals` → tool `emit_signal`\n"
        "  - `POST /shadow-setups` → tool `record_shadow_setup`\n\n"
        "Ngoài ra có tool `get_agent_run_history` — đọc các lần agent từng kết luận về đúng "
        "symbol+method này gần đây (ACCEPTED/REJECTED kèm lý do, hoặc NO_SETUP), mới nhất "
        "trước. Gọi tool này trước khi kết luận: nếu setup đang xét vừa bị REJECTED gần đây "
        "vì cùng một lý do (vd rr_below_min) mà chưa được khắc phục, đừng đề xuất lại — rút "
        "ra là phương pháp hoặc dữ liệu hiện tại chưa cho ra setup tốt hơn.\n\n"
        "Nếu có setup hợp lệ theo đúng phương pháp trên, gọi tool emit_signal đúng 1 lần với đầy "
        "đủ field. Nếu không có setup, đừng gọi tool nào nữa — chỉ trả lời bằng text giải thích "
        "rõ vì sao không có setup. Câu trả lời cuối cùng (không gọi tool) phải kết thúc bằng "
        f"một dòng `{CONCLUSION_MARKER} <tóm tắt 1 câu>`; chỉ trả lời không gọi tool khi đã "
        "phân tích xong — đừng dừng giữa chừng."
    )


def _resolve_symbols(symbol: str | None, cfg, screener_fn, limit: int | None = None) -> tuple[list[str], int]:
    """Explicit symbol bypasses the screener entirely (debug mode — analyze
    exactly one coin). An empty string is treated the same as no symbol
    (final review, Minor #5) — a typo'd `""` must not silently become "the
    symbol to analyze is the empty string". No symbol means run the real
    screener and cap the result at method.max_candidates_per_run — a config
    field that has existed since Phase 0 with no code ever reading it until
    now. Returns (capped_symbols, total_candidates_found) — the total is
    needed so callers can report when the cap actually drops candidates
    (final review, Important #2)."""
    if symbol:
        return [symbol], 1
    candidates = screener_fn(cfg)
    capped = candidates[: limit or cfg.method.max_candidates_per_run]
    return [c.symbol for c in capped], len(candidates)


def _call_tool(name: str, raw_arguments: str, tool_fns: dict) -> dict:
    """Dispatch one model-requested tool call, never raising — a
    hallucinated tool name, malformed/non-object JSON arguments, or a
    wrong/missing/extra argument name must all come back as {"error": ...}
    so the model can see what went wrong and self-correct, instead of
    killing the whole run (final review, Critical #2).

    Each entry in `tool_fns` must be a callable whose own parameter names
    are exactly the tool's declared schema properties — binding shared
    context (base_url, token, cfg, exchange) in the callable's closure,
    never as a keyword the model's own arguments could shadow (final
    review, Important #1: functools.partial's bound keywords are
    overridable by call-time keywords of the same name).
    """
    fn = tool_fns.get(name)
    if fn is None:
        return {"error": f"tool '{name}' không tồn tại; các tool có sẵn: {', '.join(tool_fns)}"}

    try:
        args = json.loads(raw_arguments)
    except json.JSONDecodeError as exc:
        return {"error": f"tham số JSON không hợp lệ: {exc}"}
    if not isinstance(args, dict):
        return {"error": "tham số phải là object JSON (vd {\"symbol\": \"...\"}), không phải mảng hay giá trị đơn"}

    try:
        return fn(**args)
    except TypeError as exc:
        return {"error": f"sai tham số cho tool '{name}': {exc}"}


def _log_no_setup(
    symbol: str, cfg, summary: str, base_url: str, token: str, dry_run: bool, out=print,
    model: str | None = None, method: str | None = None,
) -> None:
    """Reports the NO_SETUP conclusion, unless dry_run — a dry run must not
    write to the real service journal any more than it POSTs a real signal
    (final review, Important #2). A failed report is not silent: the agent
    never retries this on its own, so a dropped row needs to be visible to
    whoever is watching the run (final review, Important #3)."""
    if dry_run:
        out(f"(dry-run: sẽ gọi POST /agent-runs cho {symbol} [model={model}] — summary: {summary})")
        return
    result = log_no_setup_tool(symbol, method or cfg.method.active, summary, base_url, token, model=model)
    if "error" in result:
        out(f"CẢNH BÁO: không ghi được NO_SETUP cho {symbol}: {result['error']}")


# Tools whose payload is stored per decision — the answering model is
# stamped onto their arguments (overriding anything the LLM put there).
_MODEL_STAMPED_TOOLS = {"emit_signal", "record_shadow_setup"}


def _stamp_model(raw_arguments: str, model: str, **extra) -> str:
    """Set `model` (and `extra` fields) in a tool call's JSON arguments.
    Malformed/non-object JSON is returned untouched so _call_tool reports it
    to the LLM."""
    try:
        args = json.loads(raw_arguments)
    except json.JSONDecodeError:
        return raw_arguments
    if not isinstance(args, dict):
        return raw_arguments
    args["model"] = model
    args.update(extra)
    return json.dumps(args, ensure_ascii=False)


def _code_setup(cfg, method, snapshot: dict, out=print) -> dict | None:
    """{"symbol", "setup"}: the trade code computed in this snapshot
    (Strategy.computed_setup; None = there is none). None when it cannot be read:
    the model's own numbers then go to the service, which checks them."""
    from toolkit.strategies import get_strategy

    try:
        strategy = get_strategy(method.name if method is not None else cfg.method.active)
        return {"symbol": snapshot["symbol"], "setup": strategy.computed_setup(snapshot, cfg)}
    except Exception as exc:  # noqa: BLE001
        out(f"CẢNH BÁO: không đọc được setup code tính, dùng số của agent: {exc!r}")
        return None


def _with_code_numbers(raw_arguments: str, found: dict | None, sending: bool) -> tuple[str, str | None]:
    """(arguments, why not): the levels, RR and candle of a tool call replaced by
    those code computed in the latest snapshot; the model decides, it does not
    type numbers. A signal for another coin or side than that snapshot's is
    refused; a shadow then keeps the model's numbers (nobody trades it)."""
    try:
        args = json.loads(raw_arguments)
    except json.JSONDecodeError:
        return raw_arguments, None
    if found is None or not isinstance(args, dict):
        return raw_arguments, None
    setup = found["setup"]
    if setup is None or (args.get("symbol"), args.get("direction")) != (found["symbol"], setup["direction"]):
        if not sending:
            return raw_arguments, None
        what = "không có setup nào" if setup is None else f"là {found['symbol']} {setup['direction']}"
        return raw_arguments, (f"Không gửi: snapshot mới nhất {what}. Gọi lại get_market_snapshot cho đúng coin "
                               "rồi quyết định lại.")
    entry, stop, targets = setup["entry"], setup["stop_loss"], setup["take_profits"]
    level = setup["invalidation_level"]
    args |= {"entry": entry, "stop_loss": stop, "take_profits": targets, "candle_ts": setup["candle_ts"],
             "invalidation_level": level if level is not None and min(entry, stop) < level < max(entry, stop) else None}
    if sending:
        args["rr"] = abs(targets[-1] - entry) / abs(entry - stop)
    return json.dumps(args, ensure_ascii=False), None


def _labels(snapshot: dict) -> dict:
    """What is stored with a signal or shadow to group results by: the snapshot's
    own `labels` when it has them (wave-pullback), else read from its facts."""
    own = snapshot.get("labels")
    own = own if isinstance(own, dict) else {}
    return {"fib_zone": _fib_zone(snapshot), "poc_zone": _poc_zone(snapshot),
            "zone_type": own.get("zone_type") or _zone_type(snapshot),
            "setup_score": own["setup_score"] if own.get("setup_score") is not None else _setup_score(snapshot),
            "pattern": own.get("pattern"), "context": snapshot.get("context"),
            # Only from a method whose ⭐ is code's alone; elsewhere the model copies it.
            **({"quality_tier": own["quality_tier"]} if own.get("quality_tier") else {})}


def _fib_zone(snapshot: dict) -> bool | None:
    """trend-pullback's review.ob_fib.in_zone; None for any other snapshot or
    when no block was touched."""
    review = snapshot.get("review")
    fib = review.get("ob_fib") if isinstance(review, dict) else None
    return fib.get("in_zone") if isinstance(fib, dict) else None


def _poc_zone(snapshot: dict) -> bool | None:
    """trend-pullback's review.poc.at_poc; None for any other snapshot or when
    the PoC could not be measured."""
    review = snapshot.get("review")
    poc = review.get("poc") if isinstance(review, dict) else None
    return poc.get("at_poc") if isinstance(poc, dict) else None


def _zone_type(snapshot: dict) -> str | None:
    """Where the setup reacted: trend-pullback's setup_geometry.setup_zone.zone_type
    (e.g. "order_block+ema50", "+after_pause" when the candle engulfed over a pause), or liquidity-sweep's swept pool ("pool_day",
    "pool_week", "pool_swing"); None for any other snapshot or no zone."""
    review = snapshot.get("review")
    if isinstance(review, dict) and review.get("pool_kind"):
        d1 = review.get("d1_level")
        return f"pool_{review['pool_kind']}" + ("" if not d1 else "+at_d1" if d1["reached"] else "+off_d1")
    geometry = snapshot.get("setup_geometry")
    zone = geometry.get("setup_zone") if isinstance(geometry, dict) else None
    kind = zone.get("zone_type") if isinstance(zone, dict) else None
    candle = review.get("confirmation") if isinstance(review, dict) else None
    # Its own group in the stats: a new pattern on trial (docs/research/pause-engulf.md).
    return f"{kind}+after_pause" if kind and candle and candle.get("pattern") == "engulfing_after_pause" else kind


def _setup_score(snapshot: dict) -> float | None:
    """The number service/repeat.py compares two setups of one method by:
    trend-pullback's setup_zone.confluence, liquidity-sweep's
    review.confidence.score; None for any other snapshot."""
    review, geometry = snapshot.get("review"), snapshot.get("setup_geometry")
    confidence = review.get("confidence") if isinstance(review, dict) else None
    if isinstance(confidence, dict):
        return confidence.get("score")
    zone = geometry.get("setup_zone") if isinstance(geometry, dict) else None
    return zone.get("confluence") if isinstance(zone, dict) else None


def _chart_notes(cfg, method, snapshot: dict, out=print) -> dict | None:
    """What the signal's picture points at; a signal goes out without it rather than not at all."""
    from toolkit.strategies import get_strategy

    try:
        return get_strategy(method.name if method is not None else cfg.method.active).chart_notes(snapshot)
    except Exception as exc:  # noqa: BLE001
        out(f"CẢNH BÁO: không dựng được dữ liệu ảnh chart: {exc!r}")
        return None


def _completion_kwargs(cfg) -> dict:
    """`model`, plus OpenRouter's `models` fallback list when configured."""
    kwargs = {"model": cfg.agent.model}
    if cfg.agent.fallback_models:
        kwargs["extra_body"] = {"models": [cfg.agent.model, *cfg.agent.fallback_models]}
    return kwargs


def _emit_reached_journal(result: dict) -> bool:
    """True only when the service actually decided (ACCEPTED/REJECTED, which
    it journals itself) or this is a dry run. A local schema error, an
    unreachable service, or a 5xx (live price/ATR unavailable — the service
    journals nothing) must still fall through to NO_SETUP."""
    if "error" in result:
        return False
    return result.get("status_code", 0) < 500


def _warn_if_shadow_missing(symbol: str, conclusion: str, shadow_recorded: bool, out=print) -> bool:
    """Shadow recording depends on the model remembering to call the tool. A
    NO_SETUP conclusion that quotes an RR *value* almost certainly had a
    concrete setup — flag it in the log so a dropped shadow is visible. (Not
    a bare "SL/TP" mention: conclusions that stop at the HTF check routinely
    say "didn't compute SL/TP".)"""
    if shadow_recorded or not re.search(r"\bRR\b[^0-9\n]{0,15}\d", conclusion):
        return False
    out(f"CẢNH BÁO: {symbol} kết luận NO_SETUP có nhắc RR/SL nhưng không gọi record_shadow_setup.")
    return True


def _analyze_symbol(
    symbol: str, dry_run: bool, cfg, client, tool_fns: dict, base_url: str, token: str,
    out=print, stop: threading.Event | None = None, method=None,
) -> None:
    """One candidate's tool-calling conversation. `out` receives every log
    line (run() buffers them so parallel candidates don't interleave);
    `stop` is set by run() after a 429 anywhere — checked before each LLM
    call, since every further request would 429 too."""
    messages = [
        {"role": "system", "content": _build_system_prompt(cfg, method)},
        {"role": "user", "content": f"Phân tích symbol {symbol} ngay bây giờ."},
    ]
    emitted = False
    shadow_recorded = False
    last_scorecard = None  # the latest snapshot's score line, stamped on emit_signal
    last_watch_note = None  # its watch_note, stamped on emit_signal
    last_context = None    # its context_lines, stamped on emit_signal
    last_chart = None      # its _chart_notes, stamped on emit_signal
    last_labels = _labels({})  # its _labels, stamped on emit/shadow
    last_setup = None      # its _code_setup: the numbers of what is emitted or recorded
    answered_by = cfg.agent.model
    nudges = 0

    for turn in range(MAX_TURNS):
        if stop is not None and stop.is_set():
            out("(dừng: lượt quét bị huỷ do OpenRouter từ chối ở candidate khác — không ghi NO_SETUP)")
            return
        response = client.chat.completions.create(
            **_completion_kwargs(cfg), messages=messages, tools=TOOL_SCHEMAS,
        )
        # The model that actually answered — differs from cfg.agent.model
        # when OpenRouter fell back to one of agent.fallback_models.
        answered_by = getattr(response, "model", None) or cfg.agent.model
        if response.usage:
            out(f"usage [{answered_by}]: {response.usage.model_dump()}")

        message = response.choices[0].message
        out(f"--- turn {turn + 1} ---")
        if message.content:
            out(message.content)

        if not message.tool_calls:
            content = message.content or ""
            if (
                not emitted and not shadow_recorded
                and not _has_conclusion(content)
                and nudges < MAX_CONCLUSION_NUDGES and turn + 1 < MAX_TURNS
            ):
                nudges += 1
                out(f"(agent dừng khi chưa kết luận — nhắc tiếp lần {nudges})")
                # An empty assistant turn (reasoning-only reply) is not
                # echoed back: several providers reject empty text blocks.
                if content.strip():
                    messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": _NUDGE})
                continue
            out("(agent kết luận xong, không gọi thêm tool)")
            if not emitted:
                _warn_if_shadow_missing(symbol, message.content or "", shadow_recorded, out=out)
                _log_no_setup(
                    symbol, cfg, message.content or "(không có nội dung)", base_url, token, dry_run, out=out,
                    model=answered_by, method=method.name if method else None,
                )
            return

        # Dựng lại message của assistant từ đúng 2 field cần cho vòng sau
        # (content + tool_calls), thay vì model_dump(exclude_none=True) thô
        # — tránh gửi ngược các field riêng của provider (vd "reasoning")
        # vào request kế tiếp, vốn có thể không được một provider khác
        # chấp nhận (Minor #6 — liên quan trực tiếp tới việc đổi provider
        # chỉ bằng 1 dòng config, đúng mục tiêu của toàn bộ thay đổi này).
        messages.append({
            "role": "assistant",
            "content": message.content,
            "tool_calls": [tc.model_dump() for tc in message.tool_calls],
        })
        for call in message.tool_calls:
            out(f"tool_call: {call.function.name}({call.function.arguments})")
            arguments, refusal = call.function.arguments, None
            if call.function.name in _MODEL_STAMPED_TOOLS:
                arguments, refusal = _with_code_numbers(arguments, last_setup, call.function.name == "emit_signal")
            if call.function.name == "emit_signal":
                # The Telegram score line: the latest snapshot's, set here so
                # the LLM never types (or rewrites) those numbers.
                arguments = _stamp_model(arguments, answered_by, scorecard=last_scorecard, watch_note=last_watch_note,
                                         chart=last_chart, context_lines=last_context, **last_labels)
            elif call.function.name in _MODEL_STAMPED_TOOLS:
                # Only code may have a note sent (scripts/prefilter.py): never the LLM's.
                arguments = _stamp_model(arguments, answered_by, watch_note=None, **last_labels)
            result = {"error": refusal} if refusal else _call_tool(call.function.name, arguments, tool_fns)
            if call.function.name == "get_market_snapshot" and "error" not in result:
                last_scorecard = result.get("scorecard")
                last_watch_note = result.get("watch_note")
                last_context = result.get("context_lines")
                last_chart = _chart_notes(cfg, method, result, out)
                last_labels = _labels(result)
                last_setup = _code_setup(cfg, method, result, out)
            out(f"tool_result: {json.dumps(result, ensure_ascii=False, default=str)[:800]}")
            # True only once the POST actually reached the service — a
            # locally-rejected payload or an unreachable service both come
            # back as {"error": ...} without ever writing ACCEPTED/REJECTED
            # server-side, so those must still fall through to NO_SETUP
            # (final review, Important #5).
            if call.function.name == "emit_signal" and _emit_reached_journal(result):
                emitted = True
            if call.function.name == "record_shadow_setup" and "error" not in result:
                shadow_recorded = True
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False, default=str),
            })

    if not emitted:
        _log_no_setup(
            symbol, cfg, "Dừng ở giới hạn vòng lặp, chưa có kết luận rõ ràng.", base_url, token, dry_run,
            out=out, model=answered_by, method=method.name if method else None,
        )
    out(f"(dừng: đã tới giới hạn {MAX_TURNS} vòng lặp)")


def _ai_available(alert) -> bool:
    """Whether OpenRouter would answer at all; when not, says so and why."""
    # Lỗi thật đã gặp trong production: "429 Rate limit exceeded:
    # free-models-per-day" — đây là trần THEO NGÀY, không phải lỗi thoáng
    # qua, nên kiểm tra TRƯỚC khi quét thị trường (screener vẫn tốn request
    # Binance dù sau đó chắc chắn 429 ở bước gọi LLM đầu tiên).
    usage = check_openrouter_usage(os.environ["OPENROUTER_API_KEY"])
    if "error" in usage:
        print(f"Không kiểm tra được quota OpenRouter: {usage['error']}")
    else:
        left = usage.get("limit_remaining")  # None = the key has no limit of its own
        if left is not None and left <= 0:
            alert("no_credit", NO_CREDIT)
            print("LỖI: key OpenRouter đã dùng hết hạn mức — bỏ qua lượt chạy này.")
            return False
        free_quota = usage.get("free_model_daily_requests") or {}
        used, limit, remaining = free_quota.get("used"), free_quota.get("limit"), free_quota.get("remaining")
        if remaining is not None:
            print(f"OpenRouter free-tier: {used}/{limit} request đã dùng hôm nay, còn {remaining}.")
            if remaining <= 0:
                alert("quota_empty", "Đã hết lượt gọi AI miễn phí của hôm nay. Scanner tạm dừng, tự chạy lại khi có lượt mới "
                                     "(7h sáng giờ VN).")
                print("Hết quota free-tier OpenRouter hôm nay — bỏ qua lượt chạy này.")
                return False
            if remaining <= FREE_QUOTA_WARN_THRESHOLD:
                alert("quota_low", f"Sắp hết lượt gọi AI miễn phí của hôm nay: còn {remaining}/{limit}. Hết thì scanner tạm dừng.")
    return True


class _Scan:
    """The coins of one run, read in parallel. A refusal that every further
    request would meet too (daily cap, no money) stops the coins not yet done."""

    def __init__(self, cfg, method, strategy, client, base_url: str, token: str, dry_run: bool, views: dict | None):
        self.cfg, self.method, self.strategy, self.client = cfg, method, strategy, client
        self.base_url, self.token, self.dry_run = base_url, token, dry_run
        self.views = views  # filled for /scan; None = not kept
        self.stop = threading.Event()
        self.rate_limited: list[str] = []
        self.busy: list[str] = []       # a passing 429: only that coin is skipped
        self.no_credit: list[str] = []
        self._print_lock = threading.Lock()

    def read(self, sym: str) -> None:
        from openai import RateLimitError

        lines = [f"\n===== {sym} ====="]
        started = time.monotonic()
        try:
            if self.stop.is_set():
                lines.append("(bỏ qua: lượt quét đã dừng vì OpenRouter từ chối)")
                return
            self._read(sym, lines)
        except RateLimitError as exc:
            if not _is_daily_rate_limit(exc, api_key=os.environ["OPENROUTER_API_KEY"]):
                # 429 theo phút / của provider upstream (model trả phí): SDK
                # đã retry rồi vẫn dính — chỉ bỏ candidate này, các candidate
                # khác vẫn chạy; gom lại báo 1 lần cuối lượt (không im lặng).
                self.busy.append(sym)
                lines.append(f"LỖI 429 tạm thời khi phân tích {sym}: {exc} — bỏ qua candidate này.")
                return
            # Trần THEO NGÀY: mọi request còn lại chắc chắn cũng 429 — chặn
            # các candidate chưa bắt đầu, và các candidate đang chạy dừng
            # trước lượt gọi LLM kế tiếp.
            self.stop.set()
            self.rate_limited.append(sym)
            lines.append(f"LỖI 429 (hết quota ngày) khi phân tích {sym}: {exc} — dừng hẳn lượt quét này.")
        except Exception as exc:
            if out_of_credit(exc):
                self.stop.set()
                self.no_credit.append(sym)
                lines.append(f"LỖI hết tiền OpenRouter khi phân tích {sym}: {exc} — dừng hẳn lượt quét này.")
                return
            # Một candidate lỗi khác (timeout, 5xx...) không làm mất các
            # candidate còn lại (final review, Important #1).
            lines.append(f"LỖI khi phân tích {sym}: {type(exc).__name__}: {exc} — bỏ qua candidate này.")
        finally:
            lines.append(f"({sym}: {time.monotonic() - started:.0f}s)")
            with self._print_lock:
                print("\n".join(lines), flush=True)

    def _read(self, sym: str, lines: list[str]) -> None:
        from toolkit.binance_client import make_exchange

        cfg, method, strategy = self.cfg, self.method, self.strategy
        # Mỗi thread 1 instance ccxt riêng — instance ccxt (session
        # requests, bộ đếm rate-limit) không được thiết kế để dùng chung
        # giữa các thread.
        tool_fns = _make_tool_fns(cfg, make_exchange(), self.base_url, self.token, self.dry_run, method)
        snapshot: dict = {"error": "prefilter tắt"}
        if cfg.agent.prefilter:
            snapshot = _call_tool("get_market_snapshot", json.dumps({"symbol": sym}), tool_fns)
            if self.views is not None:
                self.views[sym] = _scan_view(strategy, snapshot, sym, cfg)
            if _dropped_by_code(sym, snapshot, strategy, cfg, method, tool_fns, self.base_url, self.token,
                                self.dry_run, lines.append):
                return
        calls: list[tuple[str, dict]] = []
        _analyze_symbol(sym, self.dry_run, cfg, self.client, _recording(tool_fns, calls), self.base_url, self.token,
                        out=lines.append, stop=self.stop, method=method)
        if "error" not in snapshot and not self.stop.is_set():
            code = code_decision(snapshot, strategy, cfg)
            lines.append(MARKER + json.dumps(comparison(sym, method.name, code, calls), ensure_ascii=False))


def run(symbol: str | None, dry_run: bool, method_name: str | None = None) -> None:
    from openai import OpenAI

    from toolkit.strategies import get_strategy

    load_dotenv()
    cfg = load_config()
    method = cfg.resolve_method(method_name)
    strategy = get_strategy(method.name)  # fail before any paid call
    print(f"Method: {method.name} (mode={method.mode}, timeframes={method.preset_name})")

    # Kiểm tra trước khi quét thị trường — thiếu key là lỗi .env 1 dòng,
    # không đáng để chờ hết một lượt quét cả universe rồi mới báo
    # (final review, Minor #7).
    if "OPENROUTER_API_KEY" not in os.environ:
        raise SystemExit("OPENROUTER_API_KEY chưa được set trong .env — không gọi được OpenRouter.")

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    def alert(kind: str, text: str) -> None:
        alert_once_a_day(kind, text, bot_token, chat_id, ALERTS, send=send_error_alert)

    if not _ai_available(alert):
        return

    seen: list[dict] = []  # what the screener read of every coin, where it says so (Strategy.scan_all)
    symbols, total_found = _resolve_symbols(
        symbol, cfg, lambda cfg: strategy.screen(cfg, method, seen), method.max_candidates_per_run
    )
    # Chỉ lượt quét cả thị trường mới là câu trả lời cho /scan.
    save_scan = strategy.scan is not None and symbol is None and not dry_run
    views: dict[str, dict] = {s["symbol"]: _scan_view(strategy, s, s["symbol"], cfg) for s in seen} if save_scan else {}
    if not symbols:
        print("Screener không tìm thấy candidate nào — kết thúc.")
        if save_scan:
            _save_scan(cfg.service.base_url, os.environ.get("SIGNAL_API_TOKEN", ""), method.name, 0, list(views.values()))
        return
    if symbol is None:
        print(
            f"Screener: tìm thấy {total_found} candidate, phân tích {len(symbols)} "
            "(giới hạn method.max_candidates_per_run)."
        )

    base_url = cfg.service.base_url
    token = os.environ.get("SIGNAL_API_TOKEN", "")
    if not token:
        print("CẢNH BÁO: SIGNAL_API_TOKEN rỗng — get_setup_history/emit_signal sẽ bị 401.")

    # Client OpenAI (httpx) dùng chung được giữa các thread. Timeout/retry
    # đặt rõ: mặc định của SDK (600 s × 3 lần) cho phép 1 request treo giữ
    # cả lượt chạy quá 1 giờ, chồng lên lượt cron kế tiếp.
    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ["OPENROUTER_API_KEY"],
        timeout=cfg.agent.request_timeout_seconds,
        max_retries=cfg.agent.max_retries,
    )

    scan = _Scan(cfg, method, strategy, client, base_url, token, dry_run, views if save_scan else None)
    with ThreadPoolExecutor(max_workers=method.max_parallel) as pool:
        list(pool.map(scan.read, symbols))
    if save_scan:
        waiting = {s["symbol"]: {"waiting": s["waiting"]} for s in seen if s.get("waiting")}
        _save_scan(base_url, token, method.name, total_found,
                   [(views.get(s) or {"symbol": s, "direction": None}) | waiting.get(s, {}) for s in dict.fromkeys([*symbols, *views])])

    if scan.no_credit:
        alert("no_credit", NO_CREDIT)
    elif scan.rate_limited:
        alert("daily_limit", f"Đã hết lượt gọi AI của hôm nay khi đang đọc {_coins(scan.rate_limited)}. "
                             "Lượt quét này dừng giữa chừng, các coin còn lại bị bỏ qua.")
    elif scan.busy:
        alert("ai_busy", f"AI đang quá tải nên bỏ qua {len(scan.busy)}/{len(symbols)} coin ở lượt quét này: "
                         f"{_coins(scan.busy)}. Lượt sau đọc lại.")


def _coins(symbols: list[str]) -> str:
    return ", ".join(s.split("/")[0] for s in symbols)


def _scan_view(strategy, snapshot: dict, symbol: str, cfg) -> dict:
    """toolkit/scan.py; a coin that could not be read has no direction. Never
    raises: /scan must not cost a signal."""
    try:
        return strategy.scan_view(snapshot, cfg)
    except Exception as exc:  # noqa: BLE001
        print(f"CẢNH BÁO: không tóm tắt được {symbol} cho /scan: {exc!r}")
        return {"symbol": symbol, "direction": None}


def _save_scan(base_url: str, token: str, method: str, found: int, coins: list[dict]) -> None:
    try:
        httpx.post(f"{base_url}/scans", headers={"Authorization": f"Bearer {token}"}, timeout=15,
                   json={"method": method, "found": found, "coins": coins}).raise_for_status()
    except Exception as exc:  # noqa: BLE001
        print(f"CẢNH BÁO: không lưu được kết quả quét cho /scan: {type(exc).__name__}: {exc}")


def _is_daily_rate_limit(exc: Exception, api_key: str | None = None) -> bool:
    """OpenRouter's daily cap vs. a transient per-minute/upstream 429 — only
    the former justifies cancelling the rest of the run. Matched on the
    production message ("Rate limit exceeded: free-models-per-day") OR, so a
    reworded message isn't missed, on the key's own quota being exhausted
    (same GET /api/v1/key check run() does before the scan)."""
    if re.search(r"per-day|per day|daily", str(exc), re.IGNORECASE):
        return True
    if not api_key:
        return False
    usage = check_openrouter_usage(api_key)
    remaining = (usage.get("free_model_daily_requests") or {}).get("remaining")
    return remaining is not None and remaining <= 0


def _recording(tool_fns: dict, calls: list) -> dict:
    """The same tools, each call noted in `calls` as (name, arguments)."""
    def wrap(name, fn):
        def call(**kwargs):
            result = fn(**kwargs)
            calls.append((name, kwargs))
            return result
        return call
    return {name: wrap(name, fn) for name, fn in tool_fns.items()}


def _dropped_by_code(symbol: str, snapshot: dict, strategy, cfg, method, tool_fns: dict, base_url: str, token: str,
                     dry_run: bool, out) -> bool:
    """scripts/prefilter.py: True when the coin fails a mandatory condition;
    it is then journaled as NO_SETUP (and its setup scored as a shadow), no
    model asked."""
    failure = first_failure(snapshot, strategy)
    if failure is None:
        return False
    check, reason = failure
    summary = f"Bộ lọc: `{check}` không đạt ({reason.value}), không gọi model."
    out(summary)
    payload = shadow_payload(snapshot, strategy, cfg, method, check, reason)
    if payload is not None:
        result = tool_fns["record_shadow_setup"](**(payload | _labels(snapshot)))
        out(f"shadow: {json.dumps(result, ensure_ascii=False, default=str)[:300]}")
    _log_no_setup(symbol, cfg, summary, base_url, token, dry_run, out=out, method=method.name)
    return True


def _make_tool_fns(cfg, exchange, base_url: str, token: str, dry_run: bool, method=None) -> dict:
    """Mỗi lambda chỉ nhận đúng tên tham số mà TOOL_SCHEMAS khai báo cho tool
    đó — base_url/token/cfg/exchange nằm trong closure, model không có cách
    nào đặt tên một argument để ghi đè chúng (Important #1)."""
    return {
        "get_market_snapshot": lambda symbol: get_market_snapshot_tool(symbol, exchange=exchange, cfg=cfg, method=method),
        "get_recent_candles": lambda symbol, timeframe, limit=10: get_recent_candles_tool(
            symbol, timeframe, exchange=exchange, limit=limit
        ),
        "get_setup_history": lambda method, symbol, direction: get_setup_history_tool(
            method, symbol, direction, base_url=base_url, token=token
        ),
        "get_agent_run_history": lambda method, symbol: get_agent_run_history_tool(
            method, symbol, base_url=base_url, token=token
        ),
        "emit_signal": lambda **kwargs: emit_signal_tool(
            payload=kwargs, base_url=base_url, token=token, dry_run=dry_run
        ),
        "record_shadow_setup": lambda **kwargs: record_shadow_setup_tool(
            payload=kwargs, base_url=base_url, token=token, dry_run=dry_run
        ),
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("symbol", nargs="?", default=None, help="Bỏ trống để tự quét bằng toolkit.screener")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--method", default=None, help="Tên method (mặc định method.active); xem method.methods")
    parsed = parser.parse_args()
    run(parsed.symbol, parsed.dry_run, parsed.method)
