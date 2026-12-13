# Plan triển khai: `scripts/local_run.py` — agent loop chạy local qua OpenRouter

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** Có một agent loop thật, chạy được ngay trên máy (không cần hạ tầng Claude Managed
Agents, không cần VPS/domain mới), gọi model qua OpenRouter — đa provider (Claude, DeepSeek,
model free...) chỉ bằng cách đổi 1 chuỗi config, vì OpenRouter chuẩn hoá tool-calling về đúng 1
format cho mọi model.

**Kiến trúc:** `scripts/agent_tools.py` chứa các hàm tool **thuần, test được** (bọc lại
`toolkit.market`, `toolkit.binance_client`, `GET /stats`, `toolkit.emit` — không hàm nào tự quyết
định, chỉ trả fact hoặc post), cộng danh sách schema tool kiểu OpenAI function-calling.
`scripts/local_run.py` là vòng lặp tool-calling thật (gọi OpenRouter qua SDK `openai`, tương thích
ngược) — đây là CLI glue, gọi mạng thật tới 1 LLM thật, **không unit test được**, đúng tinh thần đã
áp dụng cho `toolkit/screener.py::run_screener` (chỉ hàm xây system prompt được tách ra test riêng).
Agent vẫn chỉ nói chuyện với service qua HTTP (`GET /stats`, `POST /signals`) — không đụng DB trực
tiếp, không có đường tắt nào quanh `validate.py`.

**Phạm vi bị gác lại cho v1** (chủ ý, không phải thiếu sót): bước đọc tin tức (`web_search` — chỉ
Claude API gốc có hosted tool này qua Managed Agents, OpenRouter không có) và bước ghi nhật ký vào
memory store (chưa có memory store thật). Cả hai để làm sau khi có agent loop thật chạy ổn trước.

**Spec:** chốt trong hội thoại này — user chọn OpenRouter (đa provider, có Claude), xác nhận chạy
local qua `scripts/local_run.py` trước, dùng model free để test (`nvidia/nemotron-3-ultra-550b-a55b:free`,
lấy từ catalog thật của OpenRouter — đổi được bất kỳ lúc nào qua `agent.model`).

## Ràng buộc chung

- Không hardcode provider nào — `agent.model` là một chuỗi OpenRouter tự do (`vendor/model` hoặc
  `vendor/model:free`), đổi provider chỉ cần đổi dòng này.
- `agent.effort` (khái niệm "thinking budget" riêng của Claude/Managed Agents) không có tương đương
  chung cho mọi model qua OpenRouter — bỏ hẳn field này thay vì giữ một field chết không ai dùng
  (đúng tinh thần CLAUDE.md "config field chưa triển khai là field không nên tồn tại").
- Mọi tool gọi ra ngoài (Binance, `GET /stats`, `POST /signals`) phải bắt lỗi và trả về
  `{"error": ...}` cho model, không được để exception văng ra làm chết cả vòng lặp — một tool lỗi
  không được chặn các bước còn lại (đúng tinh thần SKILL.md: "`/stats` thất bại hay trả về rỗng
  không được chặn việc ra tín hiệu").
- `emit_signal` tool phải validate schema (`SignalPayload`) **trước khi** gọi POST thật — lỗi schema
  phải trả về ngay cho model để nó tự sửa, không phải một exception khó hiểu.
- Không sửa `service/validate.py`, không thêm đường nào cho agent bỏ qua validate — `emit_signal`
  luôn đi qua `toolkit.emit.emit_signal` (POST thật), trừ khi `--dry-run`.

## Trọng tâm review

- **Một tool lỗi (mất mạng, symbol sai, service chưa chạy) không được làm crash toàn bộ vòng lặp** —
  mọi tool phải trả `{"error": ...}` thay vì raise.
- **`emit_signal` nhận payload sai schema** (thiếu field, sai kiểu) — phải trả lỗi rõ ràng cho model
  tự sửa, không phải traceback.
- **`--dry-run` không được gọi POST thật** — kiểm tra rõ bằng test rằng `emit_signal_tool` không hề
  gọi `toolkit.emit.emit_signal` khi `dry_run=True`.
- **Tool schema (`TOOL_SCHEMAS`) phải khớp đúng field của `SignalPayload`** — lệch field sẽ khiến
  model gửi payload mà `emit_signal_tool` luôn từ chối ngay từ bước validate schema.
- **Vòng lặp không được chạy vô hạn** nếu model cứ gọi tool mãi — cần một giới hạn số vòng cứng.

---

## Cấu trúc file

```
pyproject.toml              # SỬA — thêm dependency `openai`
shared/config.py            # SỬA — AgentConfig bỏ field `effort`
config/config.yaml          # SỬA — agent.model đổi sang chuỗi OpenRouter, bỏ dòng effort
.env.example                # SỬA — thêm OPENROUTER_API_KEY
scripts/__init__.py         # TẠO — để import được như package
scripts/agent_tools.py      # TẠO — 4 tool thuần + TOOL_SCHEMAS
scripts/local_run.py        # TẠO — vòng lặp tool-calling qua OpenRouter + CLI
tests/test_config.py        # SỬA — bỏ `effort` khỏi fixture YAML
tests/test_agent_tools.py   # TẠO
tests/test_local_run.py     # TẠO — chỉ test hàm xây system prompt (thuần, không gọi mạng)
CLAUDE.md                   # SỬA — Commands + ghi chú OPENROUTER_API_KEY, phạm vi v1
```

---

### Task 1: Bỏ `agent.effort`, thêm `OPENROUTER_API_KEY` + dependency `openai`

**File:**
- Sửa: `shared/config.py`, `config/config.yaml`, `.env.example`, `pyproject.toml`
- Test: `tests/test_config.py`

**Interface:**
- Sửa: `AgentConfig` — xoá field `effort: str`, giữ nguyên `model: str`,
  `per_session_budget_usd: float`, `schedule_timezone: str`, `schedule_offset_minutes: int`.

- [ ] **Bước 1: Viết test thất bại**

Pydantic v2 mặc định `extra="ignore"` — field thừa trong YAML không khớp model sẽ bị lặng lẽ bỏ
qua, không raise lỗi. Vì vậy không thể trông cậy vào YAML/model lệch nhau để tạo RED; test thẳng
vào field của model.

Trong `tests/test_config.py`, sửa `_BASE_YAML` — xoá dòng `effort: high` khỏi block `agent:` (để
fixture khớp trạng thái cuối cùng), và thêm:

```python
def test_agent_config_has_no_effort_field():
    from shared.config import AgentConfig

    assert "effort" not in AgentConfig.model_fields
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_config.py -v`
Kỳ vọng: FAIL — `assert "effort" not in AgentConfig.model_fields` sai vì field vẫn còn.

- [ ] **Bước 3: Implement**

1. `shared/config.py`: xoá dòng `effort: str` khỏi `class AgentConfig`.
2. `config/config.yaml`: trong block `agent:`, xoá dòng `effort: high`, đổi
   `model: claude-opus-5` thành `model: nvidia/nemotron-3-ultra-550b-a55b:free` (chuỗi OpenRouter,
   model free — đổi được bất kỳ lúc nào, không ảnh hưởng code).
3. `.env.example`: thêm dòng `OPENROUTER_API_KEY=` (sau `GOOGLE_SERVICE_ACCOUNT_JSON=`).
4. `pyproject.toml`: thêm `"openai>=1.0"` vào mảng `dependencies`.
5. Chạy `uv sync` để cài `openai`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_config.py -v`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add shared/config.py config/config.yaml .env.example pyproject.toml uv.lock tests/test_config.py
git commit -m "feat: drop agent.effort (no OpenRouter-wide equivalent), add OPENROUTER_API_KEY + openai dep"
```

---

### Task 2: `scripts/agent_tools.py` — 4 tool thuần + schema

**File:**
- Tạo: `scripts/__init__.py` (rỗng), `scripts/agent_tools.py`
- Test: `tests/test_agent_tools.py`

**Interface:**
- Produces:
  - `TOOL_SCHEMAS: list[dict]` — 4 schema kiểu OpenAI function-calling, tên tool:
    `get_market_snapshot`, `get_recent_candles`, `get_setup_history`, `emit_signal`. Field của
    `emit_signal` khớp chính xác 12 field của `shared/schemas.py::SignalPayload`.
  - `get_market_snapshot_tool(symbol: str, exchange, cfg) -> dict`
  - `get_recent_candles_tool(symbol: str, timeframe: str, exchange, limit: int = 10) -> dict` —
    trả `{"candles": [...]}`, mỗi candle là dict với `timestamp` đã chuyển thành chuỗi ISO (JSON
    serializable), hoặc `{"error": str}`.
  - `get_setup_history_tool(method: str, symbol: str, direction: str, base_url: str, token: str, client=None) -> dict`
  - `emit_signal_tool(payload: dict, base_url: str, token: str, dry_run: bool, client=None) -> dict`

- [ ] **Bước 1: Viết test thất bại**

Tạo `tests/test_agent_tools.py`:

```python
import httpx
import respx

from shared.schemas import Direction, SignalPayload
from scripts.agent_tools import (
    TOOL_SCHEMAS,
    emit_signal_tool,
    get_market_snapshot_tool,
    get_recent_candles_tool,
    get_setup_history_tool,
)


class _FakeExchange:
    def __init__(self, rows):
        self._rows = rows

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        return self._rows

    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[99.0, 1.0]], "asks": [[101.0, 1.0]]}


def _rows(n, start_ms=0, step_ms=3_600_000):
    return [[start_ms + i * step_ms, 100.0, 101.0, 99.0, 100.0, 10.0] for i in range(n)]


def test_tool_schemas_emit_signal_matches_signal_payload_fields():
    emit_schema = next(t for t in TOOL_SCHEMAS if t["function"]["name"] == "emit_signal")
    schema_fields = set(emit_schema["function"]["parameters"]["properties"])
    payload_fields = set(SignalPayload.model_fields)
    assert schema_fields == payload_fields


def test_get_market_snapshot_tool_returns_snapshot_shape():
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    exchange = _FakeExchange(_rows(60))
    result = get_market_snapshot_tool("BTC/USDT:USDT", exchange, cfg)
    assert result["symbol"] == "BTC/USDT:USDT"
    assert "htf" in result["timeframes"] and "ltf" in result["timeframes"]


def test_get_market_snapshot_tool_returns_error_not_raise_on_failure():
    class _BrokenExchange:
        def fetch_ohlcv(self, *a, **k):
            raise RuntimeError("boom")

    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    result = get_market_snapshot_tool("BTC/USDT:USDT", _BrokenExchange(), cfg)
    assert "error" in result


def test_get_recent_candles_tool_returns_json_serializable_candles():
    import json

    exchange = _FakeExchange(_rows(10))
    result = get_recent_candles_tool("BTC/USDT:USDT", "1h", exchange, limit=10)
    assert len(result["candles"]) == 10
    json.dumps(result)  # không raise -> JSON serializable
    assert isinstance(result["candles"][0]["timestamp"], str)


@respx.mock
def test_get_setup_history_tool_calls_stats_with_filters():
    route = respx.get("https://signals.example.com/stats").mock(
        return_value=httpx.Response(200, json={"win_rate": 0.5, "recent_outcomes": []})
    )
    result = get_setup_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "LONG", "https://signals.example.com", "tok"
    )
    assert route.called
    assert route.calls.last.request.url.params["symbol"] == "BTC/USDT:USDT"
    assert result["win_rate"] == 0.5


@respx.mock
def test_get_setup_history_tool_returns_error_on_failure_without_raising():
    respx.get("https://signals.example.com/stats").mock(side_effect=httpx.ConnectError("down"))
    result = get_setup_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "LONG", "https://signals.example.com", "tok"
    )
    assert "error" in result


def test_emit_signal_tool_rejects_bad_schema_without_raising():
    result = emit_signal_tool({"symbol": "BTC/USDT:USDT"}, "https://signals.example.com", "tok", dry_run=True)
    assert "error" in result


def test_emit_signal_tool_dry_run_does_not_post():
    payload = dict(
        symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    with respx.mock:
        route = respx.post("https://signals.example.com/signals")
        result = emit_signal_tool(payload, "https://signals.example.com", "tok", dry_run=True)
        assert not route.called
        assert result["dry_run"] is True


@respx.mock
def test_emit_signal_tool_posts_for_real_when_not_dry_run():
    route = respx.post("https://signals.example.com/signals").mock(
        return_value=httpx.Response(201, json={"accepted": True, "id": 1})
    )
    payload = dict(
        symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    result = emit_signal_tool(payload, "https://signals.example.com", "tok", dry_run=False)
    assert route.called
    assert result["accepted"] is True
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_agent_tools.py -v`
Kỳ vọng: FAIL — `ModuleNotFoundError: No module named 'scripts'` (chưa tạo file).

- [ ] **Bước 3: Implement**

Tạo `scripts/__init__.py` rỗng.

Tạo `scripts/agent_tools.py`:

```python
"""Tool wrappers exposed to the LLM in scripts/local_run.py's tool-calling
loop — each one is a thin, pure wrapper around an already-tested toolkit/
service call. Every tool catches its own failures and returns {"error":
...} instead of raising: one bad tool call must never crash the loop."""

from __future__ import annotations

import httpx
from pydantic import ValidationError

from shared.schemas import SignalPayload

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_market_snapshot",
            "description": "Lấy snapshot thị trường (EMA, ATR, RSI, nearest support/resistance, funding, orderbook) cho cả HTF và LTF của 1 symbol.",
            "parameters": {
                "type": "object",
                "properties": {"symbol": {"type": "string", "description": "vd BTC/USDT:USDT"}},
                "required": ["symbol"],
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
                    "reasons": {"type": "array", "items": {"type": "string"}},
                    "method": {"type": "string"},
                    "htf": {"type": "string"},
                    "ltf": {"type": "string"},
                    "candle_ts": {"type": "integer"},
                },
                "required": [
                    "symbol", "direction", "entry", "stop_loss", "take_profits", "rr",
                    "confidence", "reasons", "method", "htf", "ltf", "candle_ts",
                ],
            },
        },
    },
]


def get_market_snapshot_tool(symbol: str, exchange, cfg) -> dict:
    from toolkit.market import build_snapshot

    try:
        return build_snapshot(exchange, symbol, cfg)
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
    http_client = client or httpx.Client()
    try:
        response = http_client.get(
            f"{base_url}/stats",
            params={"method": method, "symbol": symbol, "direction": direction},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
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

    result = emit_signal(base_url, token, signal_payload, client=client)
    return {"accepted": result.accepted, "status_code": result.status_code, "body": result.body}
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_agent_tools.py -v`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add scripts/__init__.py scripts/agent_tools.py tests/test_agent_tools.py
git commit -m "feat: scripts/agent_tools.py — tool wrappers for the local agent loop"
```

---

### Task 3: `scripts/local_run.py` — vòng lặp tool-calling qua OpenRouter + CLI

**File:**
- Tạo: `scripts/local_run.py`
- Test: `tests/test_local_run.py` (chỉ test hàm xây system prompt — hàm `run()` gọi mạng thật,
  không unit test được, verify bằng tay ở Task 4)

**Interface:**
- Consumes: `TOOL_SCHEMAS`, 4 hàm tool từ Task 2 (`scripts.agent_tools`).
- Produces: `_build_system_prompt(cfg) -> str` (hàm thuần, test được) và `run(symbol: str, dry_run: bool) -> None`
  (CLI glue, không test được).

- [ ] **Bước 1: Viết test thất bại**

Tạo `tests/test_local_run.py`:

```python
from scripts.local_run import _build_system_prompt
from shared.config import load_config


def test_system_prompt_includes_skill_content_and_timeframes():
    cfg = load_config("config/config.yaml")
    prompt = _build_system_prompt(cfg)
    assert "trend-pullback" in prompt
    # Một câu đặc trưng chỉ có trong SKILL.md thật, không phải agent tự bịa ra.
    assert "SL phải nằm ở nơi mà nếu giá chạm tới" in prompt
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    assert preset.htf in prompt and preset.ltf in prompt
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_local_run.py -v`
Kỳ vọng: FAIL — `ModuleNotFoundError: No module named 'scripts.local_run'`.

- [ ] **Bước 3: Implement**

Tạo `scripts/local_run.py`:

```python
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
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_local_run.py -v`
Kỳ vọng: PASS

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add scripts/local_run.py tests/test_local_run.py
git commit -m "feat: scripts/local_run.py — local tool-calling loop against any OpenRouter model"
```

---

### Task 4: Cập nhật `CLAUDE.md` + verify end-to-end bằng model free thật

**File:**
- Sửa: `CLAUDE.md`

**Interface:**
- Không có — chỉ cập nhật tài liệu và verify thủ công.

- [ ] **Bước 1: Cập nhật `CLAUDE.md`**

Trong mục Commands, thay dòng cũ:
```
uv run python scripts/local_run.py --dry-run            # chạy agent trên máy để sửa prompt (rẻ)
```
bằng:
```
uv run python -m scripts.local_run <symbol> --dry-run   # chạy agent local qua OpenRouter (đa provider, kể cả Claude)
uv run python -m scripts.local_run <symbol>              # như trên, nhưng POST thật lên service
```
(invocation qua `-m` thay vì chạy file trực tiếp, nhất quán với `toolkit`/`service` — tránh lỗi
import khi `scripts/` cần `from scripts.agent_tools import ...`.)

Trong mục "Mọi thứ đều config", thêm 1 dòng cho `agent.model` (đã có phần mô tả `agent` nói chung,
thêm chú thích: giờ là chuỗi OpenRouter tự do, đổi provider chỉ cần đổi dòng này, không đổi code).

Thêm đoạn ngắn ghi rõ: `scripts/local_run.py` cần `OPENROUTER_API_KEY` trong `.env`; phạm vi v1
chưa đọc tin tức (`web_search`, chỉ có qua Claude API gốc) và chưa ghi memory store (chưa xây) —
agent chỉ chạy Bước 1-3, 5, 6 của playbook gốc, bỏ Bước 4 và 7.

- [ ] **Bước 2: Verify end-to-end bằng model free thật**

```bash
uv run pytest -v   # kỳ vọng pass toàn bộ

docker compose -f service/docker-compose.yml up -d --build   # cần service chạy để get_setup_history/emit_signal gọi được
uv run python -m scripts.local_run BTC/USDT:USDT --dry-run
```

Kỳ vọng: thấy transcript in ra — agent gọi `get_market_snapshot`, có thể gọi `get_recent_candles`/
`get_setup_history`, rồi hoặc kết luận không có setup (text), hoặc gọi `emit_signal` với payload
hợp lệ (dry-run nên không POST thật). Đọc kỹ xem agent có áp đúng logic `SKILL.md` không (đặc biệt
2 điều kiện bắt buộc mới: khoảng cách tới `ema_fast`, chạm vùng hồi) — nếu model free quá yếu để
theo được playbook, ghi nhận lại, đổi `agent.model` sang model khác trong danh sách free đã lấy từ
catalog OpenRouter, thử lại.

```bash
docker compose -f service/docker-compose.yml down -v
```

- [ ] **Bước 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: document scripts/local_run.py — local OpenRouter agent loop, v1 scope"
```

---

## Tiêu chí hoàn thành của plan này

`uv run pytest` pass toàn bộ. `uv run python -m scripts.local_run <symbol> --dry-run` chạy được
thật với model free qua OpenRouter, in ra transcript lý luận + tool call, không crash dù tool nào
lỗi. Đổi `agent.model` sang bất kỳ chuỗi OpenRouter nào khác (kể cả Claude) không cần sửa code.
Không có đường nào từ agent bỏ qua `validate.py`; `--dry-run` không POST thật.
