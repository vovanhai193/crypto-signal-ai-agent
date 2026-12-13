"""Local tool-calling loop against an OpenRouter model (any provider, Claude
included — provider is just a config string) — the cheap way to iterate on
SKILL.md/prompts before any cloud agent infrastructure exists. The loop
itself (run()) is not unit tested: it makes a real network call to a real
LLM. Verify it by actually running it; see CLAUDE.md.
"""

from __future__ import annotations

import argparse
import json
import os
from functools import partial

from dotenv import load_dotenv

from scripts.agent_tools import (
    TOOL_SCHEMAS,
    emit_signal_tool,
    get_market_snapshot_tool,
    get_recent_candles_tool,
    get_setup_history_tool,
)
from shared.config import load_config

MAX_TURNS = 10


def _build_system_prompt(cfg) -> str:
    skill_path = f".claude/skills/{cfg.method.active}/SKILL.md"
    with open(skill_path, encoding="utf-8") as f:
        skill_text = f.read()
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    return (
        f"Bạn là một nhà phân tích tín hiệu trading crypto futures, áp dụng đúng phương pháp "
        f"sau đây (method={cfg.method.active}, htf={preset.htf}, ltf={preset.ltf}):\n\n"
        f"{skill_text}\n\n"
        "Dùng các tool được cung cấp để lấy dữ liệu thị trường. Nếu có setup hợp lệ theo đúng "
        "phương pháp trên, gọi tool emit_signal đúng 1 lần với đầy đủ field. Nếu không có setup, "
        "đừng gọi tool nào nữa — chỉ trả lời bằng text giải thích rõ vì sao không có setup."
    )


def run(symbol: str, dry_run: bool) -> None:
    from openai import OpenAI
    from toolkit.binance_client import make_exchange

    load_dotenv()
    cfg = load_config()
    exchange = make_exchange()
    base_url = cfg.service.base_url
    token = os.environ.get("SIGNAL_API_TOKEN", "")

    tool_fns = {
        "get_market_snapshot": partial(get_market_snapshot_tool, exchange=exchange, cfg=cfg),
        "get_recent_candles": partial(get_recent_candles_tool, exchange=exchange),
        "get_setup_history": partial(get_setup_history_tool, base_url=base_url, token=token),
        "emit_signal": lambda **kwargs: emit_signal_tool(
            payload=kwargs, base_url=base_url, token=token, dry_run=dry_run
        ),
    }

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])
    messages = [
        {"role": "system", "content": _build_system_prompt(cfg)},
        {"role": "user", "content": f"Phân tích symbol {symbol} ngay bây giờ."},
    ]

    for turn in range(MAX_TURNS):
        response = client.chat.completions.create(
            model=cfg.agent.model, messages=messages, tools=TOOL_SCHEMAS,
        )
        message = response.choices[0].message
        print(f"--- turn {turn + 1} ---")
        if message.content:
            print(message.content)

        if not message.tool_calls:
            print("(agent kết luận xong, không gọi thêm tool)")
            return

        messages.append(message.model_dump(exclude_none=True))
        for call in message.tool_calls:
            args = json.loads(call.function.arguments)
            print(f"tool_call: {call.function.name}({args})")
            result = tool_fns[call.function.name](**args)
            print(f"tool_result: {json.dumps(result, ensure_ascii=False, default=str)[:800]}")
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False, default=str),
            })

    print(f"(dừng: đã tới giới hạn {MAX_TURNS} vòng lặp)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("symbol")
    parser.add_argument("--dry-run", action="store_true")
    parsed = parser.parse_args()
    run(parsed.symbol, parsed.dry_run)
