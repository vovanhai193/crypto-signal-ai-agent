"""Tool wrappers exposed to the LLM in scripts/local_run.py's tool-calling
loop — each one is a thin, pure wrapper around an already-tested toolkit/
service call. Every tool catches its own failures and returns {"error":
...} instead of raising: one bad tool call must never crash the loop.
"""

from __future__ import annotations

import httpx
from pydantic import ValidationError

from shared.schemas import ShadowSetupPayload, SignalPayload, SkipReason

# Not offered to the agent: rejected_by_service, method_shadow_mode, desk_* and repeat_* are set by the service itself;
# pullback_not_reached belonged to a rule removed on 2026-12-15, and the four
# below to gates dropped after the 2026-12-19 replay (the service still accepts them).
_NOT_AGENT_SKIP_REASONS = {
    SkipReason.REJECTED_BY_SERVICE, SkipReason.PULLBACK_NOT_REACHED, SkipReason.METHOD_SHADOW_MODE,
    SkipReason.DESK_SAME_TIME, SkipReason.DESK_WEEK_FULL, SkipReason.REPEAT_NOT_BETTER,
    SkipReason.REPEAT_TOO_SOON,
    SkipReason.LOW_OB_SCORE, SkipReason.LOW_POOL_SCORE, SkipReason.ENTRY_FAR_FROM_POOL, SkipReason.NO_ROOM_TO_POOL,
    # trend-pullback entry rules replaced on 2026-12-20 (setup zones + confirmation candle).
    SkipReason.NO_ORDER_BLOCK_TOUCH, SkipReason.NO_LTF_REACTION, SkipReason.WEAK_REACTION,
    SkipReason.LOW_VOLUME, SkipReason.BELOW_FAST_EMA, SkipReason.D1_ADX_HIGH,  # wave-pullback: set by scripts/prefilter.py
    SkipReason.CHOCH_TOO_FAST,  # liquidity-sweep, dropped on 2026-12-22 (docs/research/sweep-smc.md)
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_market_snapshot",
            "description": "Lấy snapshot thị trường (fact JSON) của 1 symbol theo đúng mục 'Dữ liệu có sẵn' của phương pháp đang chạy, kèm hình học SL/TP do code tính sẵn.",
            "parameters": {
                "type": "object",
                "properties": {"symbol": {"type": "string", "description": "vd BTC/USDT:USDT"}},
                "required": ["symbol"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_candles",
            "description": "Lấy N nến đã đóng gần nhất (OHLCV) của 1 symbol/timeframe.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "timeframe": {"type": "string", "description": "vd 1h, 4h"},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["symbol", "timeframe"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_setup_history",
            "description": "Đọc GET /stats đã lọc theo method/symbol/direction — lịch sử của đúng setup đang xét.",
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {"type": "string"},
                    "symbol": {"type": "string"},
                    "direction": {"type": "string", "enum": ["LONG", "SHORT"]},
                },
                "required": ["method", "symbol", "direction"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_agent_run_history",
            "description": (
                "Đọc GET /agent-runs đã lọc theo method/symbol — các lần agent từng kết luận "
                "về đúng setup này (ACCEPTED/REJECTED kèm lý do bị từ chối, hoặc NO_SETUP), mới "
                "nhất trước. Dùng để tránh đề xuất lại một setup vừa bị từ chối vì lý do chưa "
                "được khắc phục."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {"type": "string"},
                    "symbol": {"type": "string"},
                },
                "required": ["method", "symbol"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "emit_signal",
            "description": "Gửi tín hiệu đề xuất để service validate. Gọi đúng 1 lần nếu có setup hợp lệ; nếu không có setup, đừng gọi tool này.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "direction": {"type": "string", "enum": ["LONG", "SHORT"]},
                    "entry": {"type": "number"},
                    "stop_loss": {"type": "number"},
                    "take_profits": {"type": "array", "items": {"type": "number"}},
                    "rr": {"type": "number"},
                    "confidence": {"type": "number"},
                    "reasons": {"type": "array", "items": {"type": "string"}, "maxItems": 2, "description": "1-2 câu ngắn, tiếng Việt dễ hiểu cho người đọc Telegram, không lặp số entry/SL/TP/RR — xem SKILL"},
                    "method": {"type": "string"},
                    "htf": {"type": "string"},
                    "ltf": {"type": "string"},
                    "candle_ts": {"type": "integer"},
                    "quality_tier": {"type": "string", "enum": ["high_q", "standard"],
                                     "description": "chép từ snapshot (high_q.passed): high_q nếu true, standard nếu false"},
                    "invalidation_level": {"type": "number",
                                           "description": "chỉ khi SKILL yêu cầu (liquidity-sweep: mức pool bị quét); bỏ trống nếu không"},
                },
                "required": [
                    "symbol", "direction", "entry", "stop_loss", "take_profits", "rr",
                    "confidence", "reasons", "method", "htf", "ltf", "candle_ts",
                ],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_shadow_setup",
            "description": (
                "Ghi lại một setup ĐÃ tính được entry/SL/TP cụ thể nhưng quyết định KHÔNG gửi "
                "(RR ngoài khoảng, SL ngoài khoảng cho phép, confidence < 0.5...). Không gửi "
                "Telegram, không phải tín hiệu — chỉ để hệ thống theo dõi xem quyết định bỏ có "
                "đúng không. Gọi tối đa 1 lần, và không gọi nếu đã gọi emit_signal."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "direction": {"type": "string", "enum": ["LONG", "SHORT"]},
                    "entry": {"type": "number"},
                    "stop_loss": {"type": "number"},
                    "take_profits": {"type": "array", "items": {"type": "number"}},
                    "confidence": {"type": "number", "description": "bỏ trống nếu chưa chấm tới bước confidence"},
                    "reasons": {"type": "array", "items": {"type": "string"}, "maxItems": 3, "description": "1-3 câu ngắn: lý do bỏ + con số chính"},
                    "method": {"type": "string"},
                    "htf": {"type": "string"},
                    "ltf": {"type": "string"},
                    "candle_ts": {"type": "integer"},
                    "quality_tier": {"type": "string", "enum": ["high_q", "standard"]},
                    "invalidation_level": {"type": "number"},
                    "skip_reason": {
                        "type": "string",
                        "enum": [r.value for r in SkipReason if r not in _NOT_AGENT_SKIP_REASONS],
                    },
                },
                "required": [
                    "symbol", "direction", "entry", "stop_loss", "take_profits", "reasons",
                    "method", "htf", "ltf", "candle_ts", "skip_reason",
                ],
                "additionalProperties": False,
            },
        },
    },
]


def get_market_snapshot_tool(symbol: str, exchange, cfg, method=None) -> dict:
    """The running method's snapshot (toolkit/strategies.py): each method has
    its own data contract, the "Dữ liệu có sẵn" part of its SKILL.md."""
    from toolkit.strategies import get_strategy

    try:
        method = method or cfg.resolve_method()
        return get_strategy(method.name).build_snapshot(exchange, symbol, cfg, method)
    except Exception as exc:
        return {"error": str(exc)}


def get_recent_candles_tool(symbol: str, timeframe: str, exchange, limit: int = 10) -> dict:
    from toolkit.binance_client import fetch_ohlcv

    try:
        df = fetch_ohlcv(exchange, symbol, timeframe, limit)
    except Exception as exc:
        return {"error": str(exc)}
    df = df.assign(timestamp=df["timestamp"].apply(lambda t: t.isoformat()))
    return {"candles": df.to_dict(orient="records")}


def get_setup_history_tool(
    method: str, symbol: str, direction: str, base_url: str, token: str, client: httpx.Client | None = None
) -> dict:
    # Broad except, not just httpx.HTTPError: a 200 with a non-JSON body
    # (reverse proxy, captive portal, HTML error page) raises from
    # response.json() itself, not from the HTTP layer — final review I2.
    try:
        http_client = client or httpx.Client(timeout=10)
        response = http_client.get(
            f"{base_url}/stats",
            params={"method": method, "symbol": symbol, "direction": direction},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        return {"error": str(exc)}


def get_agent_run_history_tool(
    method: str, symbol: str, base_url: str, token: str, limit: int = 10, client: httpx.Client | None = None
) -> dict:
    # Same broad-except convention as get_setup_history_tool: a 200 with a
    # non-JSON body must not propagate out of the tool either.
    try:
        http_client = client or httpx.Client(timeout=10)
        response = http_client.get(
            f"{base_url}/agent-runs",
            params={"method": method, "symbol": symbol, "limit": limit},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return {"runs": response.json()}
    except Exception as exc:
        return {"error": str(exc)}


def emit_signal_tool(
    payload: dict, base_url: str, token: str, dry_run: bool, client: httpx.Client | None = None
) -> dict:
    try:
        signal_payload = SignalPayload.model_validate(payload)
    except ValidationError as exc:
        return {"error": f"schema đầu vào sai: {exc}"}

    if dry_run:
        return {"dry_run": True, "payload": signal_payload.model_dump(mode="json")}

    from toolkit.emit import emit_signal

    # Broad except: a down service (the single most likely failure on a
    # dev box) must come back as {"error": ...}, not crash the loop —
    # final review Critical #1.
    try:
        result = emit_signal(base_url, token, signal_payload, client=client)
        return {"accepted": result.accepted, "status_code": result.status_code, "body": result.body}
    except Exception as exc:
        return {"error": str(exc)}


def log_no_setup_tool(
    symbol: str, method: str, summary: str, base_url: str, token: str,
    client: httpx.Client | None = None, model: str | None = None,
) -> dict:
    """Reports to the service that the agent concluded there's no setup —
    the one outcome only the agent ever sees, since nothing gets POSTed to
    /signals in that case. Not a model-facing tool (not in TOOL_SCHEMAS):
    scripts/local_run.py calls this itself after a conversation ends
    without emit_signal, same broad-except convention as every other tool
    here."""
    try:
        http_client = client or httpx.Client(timeout=10)
        response = http_client.post(
            f"{base_url}/agent-runs",
            json={"symbol": symbol, "method": method, "summary": summary, "model": model},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        return {"error": str(exc)}


def record_shadow_setup_tool(
    payload: dict, base_url: str, token: str, dry_run: bool, client: httpx.Client | None = None
) -> dict:
    """POST /shadow-setups. Same never-raise convention as emit_signal_tool."""
    try:
        shadow = ShadowSetupPayload.model_validate(payload)
    except ValidationError as exc:
        return {"error": f"schema đầu vào sai: {exc}"}

    if dry_run:
        return {"dry_run": True, "payload": shadow.model_dump(mode="json")}

    try:
        http_client = client or httpx.Client(timeout=10)
        response = http_client.post(
            f"{base_url}/shadow-setups",
            json=shadow.model_dump(mode="json"),
            headers={"Authorization": f"Bearer {token}"},
        )
        return {"status_code": response.status_code, "body": response.json()}
    except Exception as exc:
        return {"error": str(exc)}
