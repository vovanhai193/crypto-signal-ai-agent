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
from pathlib import Path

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
from service.telegram import send_error_alert
from shared.config import load_config

MAX_TURNS = 10
# Ngưỡng cảnh báo sớm — không phải ngưỡng chặn (đó là remaining <= 0, xem
# run()). Chọn 5 vì method.max_candidates_per_run mặc định cũng là 5: còn
# đúng 1 lượt quét nữa là hết quota free-tier trong ngày.
FREE_QUOTA_WARN_THRESHOLD = 5

# Anchored to this module's own location, not the process cwd — same
# reasoning as shared/config.py's load_config(): a script invoked from
# anywhere other than the repo root must still find SKILL.md.
_REPO_ROOT = Path(__file__).resolve().parent.parent


def _build_system_prompt(cfg) -> str:
    skill_path = _REPO_ROOT / ".claude" / "skills" / cfg.method.active / "SKILL.md"
    skill_text = skill_path.read_text(encoding="utf-8")
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    return (
        f"Bạn là một nhà phân tích tín hiệu trading crypto futures, áp dụng đúng phương pháp "
        f"sau đây (method={cfg.method.active}, htf={preset.htf}, ltf={preset.ltf}):\n\n"
        f"{skill_text}\n\n"
        # Agent không có cách đọc config/config.yaml — các con số service sẽ
        # enforce phải nằm ngay trong prompt, nếu không agent sẽ đoán.
        "Giá trị cấu hình đang chạy (từ config/config.yaml — service enforce đúng các số này):\n"
        f"  - htf = {preset.htf}, ltf = {preset.ltf}\n"
        f"  - risk.min_rr = {cfg.risk.min_rr}, risk.max_rr = {cfg.risk.max_rr} "
        "(RR tính theo phần tử CUỐI của take_profits)\n"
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
        "rõ vì sao không có setup."
    )


def _resolve_symbols(symbol: str | None, cfg, screener_fn) -> tuple[list[str], int]:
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
    capped = candidates[: cfg.method.max_candidates_per_run]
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


def _log_no_setup(symbol: str, cfg, summary: str, base_url: str, token: str, dry_run: bool) -> None:
    """Reports the NO_SETUP conclusion, unless dry_run — a dry run must not
    write to the real service journal any more than it POSTs a real signal
    (final review, Important #2). A failed report is not silent: the agent
    never retries this on its own, so a dropped row needs to be visible to
    whoever is watching the run (final review, Important #3)."""
    if dry_run:
        print(f"(dry-run: sẽ gọi POST /agent-runs cho {symbol} — summary: {summary})")
        return
    result = log_no_setup_tool(symbol, cfg.method.active, summary, base_url, token)
    if "error" in result:
        print(f"CẢNH BÁO: không ghi được NO_SETUP cho {symbol}: {result['error']}")


def _emit_reached_journal(result: dict) -> bool:
    """True only when the service actually decided (ACCEPTED/REJECTED, which
    it journals itself) or this is a dry run. A local schema error, an
    unreachable service, or a 5xx (live price/ATR unavailable — the service
    journals nothing) must still fall through to NO_SETUP."""
    if "error" in result:
        return False
    return result.get("status_code", 0) < 500


def _warn_if_shadow_missing(symbol: str, conclusion: str, shadow_recorded: bool) -> bool:
    """Shadow recording depends on the model remembering to call the tool. A
    NO_SETUP conclusion that quotes an RR *value* almost certainly had a
    concrete setup — flag it in the log so a dropped shadow is visible. (Not
    a bare "SL/TP" mention: conclusions that stop at the HTF check routinely
    say "didn't compute SL/TP".)"""
    if shadow_recorded or not re.search(r"\bRR\b[^0-9\n]{0,15}\d", conclusion):
        return False
    print(f"CẢNH BÁO: {symbol} kết luận NO_SETUP có nhắc RR/SL nhưng không gọi record_shadow_setup.")
    return True


def _analyze_symbol(symbol: str, dry_run: bool, cfg, client, tool_fns: dict, base_url: str, token: str) -> None:
    messages = [
        {"role": "system", "content": _build_system_prompt(cfg)},
        {"role": "user", "content": f"Phân tích symbol {symbol} ngay bây giờ."},
    ]
    emitted = False
    shadow_recorded = False

    for turn in range(MAX_TURNS):
        response = client.chat.completions.create(
            model=cfg.agent.model, messages=messages, tools=TOOL_SCHEMAS,
        )
        if response.usage:
            print(f"usage: {response.usage.model_dump()}")

        message = response.choices[0].message
        print(f"--- turn {turn + 1} ---")
        if message.content:
            print(message.content)

        if not message.tool_calls:
            print("(agent kết luận xong, không gọi thêm tool)")
            if not emitted:
                _warn_if_shadow_missing(symbol, message.content or "", shadow_recorded)
                _log_no_setup(
                    symbol, cfg, message.content or "(không có nội dung)", base_url, token, dry_run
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
            print(f"tool_call: {call.function.name}({call.function.arguments})")
            result = _call_tool(call.function.name, call.function.arguments, tool_fns)
            print(f"tool_result: {json.dumps(result, ensure_ascii=False, default=str)[:800]}")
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
            symbol, cfg, "Dừng ở giới hạn vòng lặp, chưa có kết luận rõ ràng.", base_url, token, dry_run
        )
    print(f"(dừng: đã tới giới hạn {MAX_TURNS} vòng lặp)")


def run(symbol: str | None, dry_run: bool) -> None:
    from openai import OpenAI, RateLimitError
    from toolkit.binance_client import make_exchange
    from toolkit.screener import run_screener

    load_dotenv()
    cfg = load_config()

    # Kiểm tra trước khi quét thị trường — thiếu key là lỗi .env 1 dòng,
    # không đáng để chờ hết một lượt quét cả universe rồi mới báo
    # (final review, Minor #7).
    if "OPENROUTER_API_KEY" not in os.environ:
        raise SystemExit("OPENROUTER_API_KEY chưa được set trong .env — không gọi được OpenRouter.")

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    # Lỗi thật đã gặp trong production: "429 Rate limit exceeded:
    # free-models-per-day" — đây là trần THEO NGÀY, không phải lỗi thoáng
    # qua, nên kiểm tra TRƯỚC khi quét thị trường (screener vẫn tốn request
    # Binance dù sau đó chắc chắn 429 ở bước gọi LLM đầu tiên).
    usage = check_openrouter_usage(os.environ["OPENROUTER_API_KEY"])
    if "error" in usage:
        print(f"Không kiểm tra được quota OpenRouter: {usage['error']}")
    else:
        free_quota = usage.get("free_model_daily_requests") or {}
        used, limit, remaining = free_quota.get("used"), free_quota.get("limit"), free_quota.get("remaining")
        if remaining is not None:
            print(f"OpenRouter free-tier: {used}/{limit} request đã dùng hôm nay, còn {remaining}.")
            if remaining <= 0:
                send_error_alert(
                    f"OpenRouter đã hết quota free-tier hôm nay ({used}/{limit}) — bỏ qua lượt chạy này.",
                    bot_token, chat_id,
                )
                print("Hết quota free-tier OpenRouter hôm nay — bỏ qua lượt chạy này.")
                return
            if remaining <= FREE_QUOTA_WARN_THRESHOLD:
                send_error_alert(
                    f"OpenRouter free-tier sắp hết: còn {remaining}/{limit} request hôm nay.",
                    bot_token, chat_id,
                )

    symbols, total_found = _resolve_symbols(symbol, cfg, run_screener)
    if not symbols:
        print("Screener không tìm thấy candidate nào — kết thúc.")
        return
    if symbol is None:
        print(
            f"Screener: tìm thấy {total_found} candidate, phân tích {len(symbols)} "
            "(giới hạn method.max_candidates_per_run)."
        )

    exchange = make_exchange()
    base_url = cfg.service.base_url
    token = os.environ.get("SIGNAL_API_TOKEN", "")
    if not token:
        print("CẢNH BÁO: SIGNAL_API_TOKEN rỗng — get_setup_history/emit_signal sẽ bị 401.")

    # Mỗi lambda chỉ nhận đúng tên tham số mà TOOL_SCHEMAS khai báo cho tool
    # đó — base_url/token/cfg/exchange nằm trong closure, model không có
    # cách nào đặt tên một argument để ghi đè chúng (Important #1).
    tool_fns = {
        "get_market_snapshot": lambda symbol: get_market_snapshot_tool(symbol, exchange=exchange, cfg=cfg),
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

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])

    for sym in symbols:
        print(f"\n===== {sym} =====")
        try:
            _analyze_symbol(sym, dry_run, cfg, client, tool_fns, base_url, token)
        except RateLimitError as exc:
            # Quota free-tier là trần THEO NGÀY, không phải lỗi thoáng qua
            # — khác với except Exception bên dưới, mọi candidate còn lại
            # CHẮC CHẮN cũng sẽ 429 (đã kiểm tra quota trước vòng lặp này
            # rồi mà vẫn dính, nghĩa là vừa hết ngay giữa lượt quét). Dừng
            # hẳn thay vì tốn thêm request Binance vô ích cho từng candidate.
            print(f"LỖI 429 (rate limit) khi phân tích {sym}: {exc} — dừng hẳn lượt quét này.")
            send_error_alert(
                f"OpenRouter rate limit (429) khi phân tích {sym} — dừng lượt quét, "
                "các candidate còn lại chưa được phân tích.",
                bot_token, chat_id,
            )
            break
        except Exception as exc:
            # Một candidate lỗi khác (timeout, 5xx thoáng qua...) không
            # được làm mất hết các candidate còn lại của cả lượt quét, vốn
            # đã tốn công quét thị trường (final review, Important #1).
            print(f"LỖI khi phân tích {sym}: {type(exc).__name__}: {exc} — bỏ qua, sang candidate tiếp theo.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("symbol", nargs="?", default=None, help="Bỏ trống để tự quét bằng toolkit.screener")
    parser.add_argument("--dry-run", action="store_true")
    parsed = parser.parse_args()
    run(parsed.symbol, parsed.dry_run)
