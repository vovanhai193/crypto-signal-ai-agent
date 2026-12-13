# Plan triển khai: `telegram_notified` + bảng `agent_runs` (nhật ký mọi kết luận của agent)

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** Hai gap thật trong database hiện tại: (1) `POST /signals` biết `notified` (Telegram gửi
thành công hay không) nhưng không lưu vào DB, chỉ trả trong response rồi mất; (2) chỉ signal được
**chấp nhận** mới để lại dấu vết — signal bị từ chối (422) và những lần agent tự kết luận "không có
setup" (phần lớn số lần chạy thật) hoàn toàn không có trong DB. Thêm cột `telegram_notified` vào
`signals`, và một bảng mới `agent_runs` ghi lại **mọi** lần agent đi tới kết luận — chấp nhận, bị từ
chối, hay không có setup.

**Kiến trúc:** `ACCEPTED`/`REJECTED` được **service tự ghi** ngay trong `POST /signals` — service
đã có đủ thông tin (payload + kết quả `validate_signal`) để biết hai trường hợp này mà không cần
agent tự báo cáo lại. `NO_SETUP` là trường hợp duy nhất chỉ phía agent biết (không hề gọi
`POST /signals`), nên cần một endpoint mới, `POST /agent-runs`, để agent chủ động báo lại — agent
vẫn không có quyền ghi DB trực tiếp, chỉ báo cáo qua HTTP, service quyết định lưu gì. Việc báo cáo
`NO_SETUP` nằm trong `_analyze_symbol` (code, không phải một tool model tự quyết định gọi) — tự
động chạy sau khi vòng lặp kết thúc mà chưa từng gọi `emit_signal`, không phụ thuộc model có "nhớ"
báo cáo hay không.

**Spec:** chốt trong hội thoại này — user xác nhận gộp cả 2 việc (`telegram_notified` + bảng
`agent_runs`) trong 1 lần làm.

## Ràng buộc chung

- Agent vẫn **không có quyền ghi DB trực tiếp** — `POST /agent-runs` là HTTP, giống hệt
  `POST /signals`, không phải một đường tắt nào khác.
- Signal **trùng** (response `200 duplicate: true`) không tạo thêm dòng `agent_runs` — đây không
  phải một kết luận phân tích mới, chỉ là re-POST của cùng 1 signal.
- `mark_notified` lỗi (hiếm, nhưng về lý thuyết có thể) không được làm hỏng response của
  `POST /signals` — response đã tính `notified` xong trước khi gọi `mark_notified`, lỗi ở đây chỉ
  nên log, không raise.
- `log_no_setup_tool` (gọi `POST /agent-runs`) không được làm crash `_analyze_symbol` nếu service
  down — bắt lỗi, chỉ in cảnh báo, giống mọi tool khác trong `agent_tools.py`.
- **Không xây `GET /agent-runs`**, không dùng bảng này để chỉnh `confidence` hay feedback vào
  SKILL.md trong plan này — phạm vi chỉ là **lưu**, đọc lại để dành cho sau.
- Bảng `agent_runs` tự được tạo bởi `Base.metadata.create_all()` (đã chạy trong
  `SignalStore.__init__`) — không cần sửa `_ensure_columns`, cơ chế đó chỉ dành cho cột mới trên
  bảng **đã tồn tại** (`signals`), không phải bảng mới hoàn toàn.

## Trọng tâm review

- **`REJECTED` phải lưu đúng `errors`** (danh sách mã lỗi thật từ `validate_signal`, ví dụ
  `rr_below_min`), không phải một chuỗi mô tả chung chung.
- **Signal trùng không tạo thêm `agent_runs` row** — test phải POST 2 lần signal giống hệt nhau,
  xác nhận chỉ có đúng 1 dòng `agent_runs` (ứng với lần đầu).
- **`telegram_notified` phản ánh đúng giá trị `False` thật** khi Telegram gửi thất bại — không
  mặc định `True` hay bỏ qua lỗi.
- **`NO_SETUP` vẫn ghi được khi `MAX_TURNS` hết mà chưa có kết luận text rõ ràng** — không được bỏ
  qua việc ghi chỉ vì không có `summary` đẹp.
- **Bảng `agent_runs` được tạo tự động cho DB đã tồn tại từ trước** (một `signals.db` cũ chỉ có
  bảng `signals`) — `create_all()` phải tạo thêm bảng mới mà không đụng tới dữ liệu `signals` cũ.

---

## Cấu trúc file

```
service/models.py        # SỬA — thêm cột telegram_notified vào SignalRecord, thêm model AgentRunRecord
service/store.py         # SỬA — thêm mark_notified(), record_agent_run()
service/app.py           # SỬA — gọi record_agent_run() trong create_signal (ACCEPTED/REJECTED),
                          #       gọi mark_notified() sau khi gửi Telegram, thêm route POST /agent-runs
shared/schemas.py        # SỬA — thêm AgentRunPayload (symbol, method, summary)
scripts/agent_tools.py   # SỬA — thêm log_no_setup_tool()
scripts/local_run.py     # SỬA — _analyze_symbol gọi log_no_setup_tool khi kết thúc mà chưa emit_signal
tests/test_store.py      # SỬA/TẠO — test mark_notified, record_agent_run
tests/test_app.py        # SỬA — test logging ACCEPTED/REJECTED, không log khi duplicate
tests/test_agent_tools.py # SỬA — test log_no_setup_tool
tests/test_local_run.py  # SỬA — test _analyze_symbol gọi log_no_setup khi không emit
docs/api.md               # SỬA — document POST /agent-runs
CLAUDE.md                 # SỬA — ghi chú ngắn
```

---

### Task 1: Cột `telegram_notified` trên `signals`

**File:**
- Sửa: `service/models.py`, `service/store.py`, `service/app.py`
- Test: `tests/test_store.py` (tạo nếu chưa có — kiểm tra file hiện có trước)

**Interface:**
- Sửa: `SignalRecord` thêm `telegram_notified: Mapped[bool]` (default `False`).
- Thêm: `SignalStore.mark_notified(signal_id: int, notified: bool) -> None`.

- [ ] **Bước 1: Viết test thất bại**

Kiểm tra `tests/test_store.py` đã tồn tại chưa (`ls tests/test_store.py`); nếu có, đọc hết nội dung
trước khi thêm để theo đúng style sẵn có. Thêm:

```python
def test_mark_notified_updates_flag(tmp_path):
    from shared.schemas import Direction, SignalPayload

    store = SignalStore(f"sqlite:///{tmp_path}/test.db")
    payload = SignalPayload(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    record = store.save(payload)
    assert record.telegram_notified is False  # default

    store.mark_notified(record.id, True)
    [reloaded] = store.list_all()
    assert reloaded.telegram_notified is True
```

(Nếu `tests/test_store.py` chưa tồn tại, thêm dòng import `from service.store import SignalStore`
ở đầu file mới.)

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_store.py -v -k mark_notified`
Kỳ vọng: FAIL — `AttributeError` (chưa có cột/method).

- [ ] **Bước 3: Implement**

`service/models.py`, thêm vào `SignalRecord` (sau `outcome_rr`):
```python
telegram_notified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
```
(thêm `Boolean` vào import từ `sqlalchemy` ở đầu file).

`service/store.py`, thêm method:
```python
def mark_notified(self, signal_id: int, notified: bool) -> None:
    with Session(self._engine) as session:
        record = session.get(SignalRecord, signal_id)
        record.telegram_notified = notified
        session.commit()
```

`service/app.py`, trong `create_signal`, sau dòng tính `notified`:
```python
try:
    store.mark_notified(record.id, notified)
except Exception:
    logger.error("mark_notified thất bại cho signal id={}", record.id)
```
(import `logger` từ `loguru` nếu chưa có ở đầu file `app.py`.)

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_store.py -v -k mark_notified`
Kỳ vọng: PASS

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add service/models.py service/store.py service/app.py tests/test_store.py
git commit -m "feat: persist telegram_notified on signals — previously returned but never stored"
```

---

### Task 2: Bảng `agent_runs` — ghi `ACCEPTED`/`REJECTED` ngay trong `POST /signals`

**File:**
- Sửa: `service/models.py`, `service/store.py`, `service/app.py`
- Test: `tests/test_store.py`, `tests/test_app.py`

**Interface:**
- Thêm: `AgentRunRecord` (bảng `agent_runs`) — `id`, `symbol`, `method`, `outcome` (`"ACCEPTED"` |
  `"REJECTED"` | `"NO_SETUP"`), `signal_id: int | None`, `errors: list | None`, `summary: str | None`,
  `ran_at: datetime`.
- Thêm: `SignalStore.record_agent_run(symbol: str, method: str, outcome: str, signal_id: int | None = None, errors: list | None = None, summary: str | None = None) -> AgentRunRecord`.
- Thêm: `SignalStore.list_agent_runs() -> list[AgentRunRecord]` (chỉ để test đọc lại, chưa cần
  endpoint `GET` — xem Ràng buộc chung).

- [ ] **Bước 1: Viết test thất bại**

Thêm vào `tests/test_store.py`:

```python
def test_record_agent_run_accepted_and_rejected(tmp_path):
    store = SignalStore(f"sqlite:///{tmp_path}/test.db")
    store.record_agent_run("BTC/USDT:USDT", "trend-pullback", "ACCEPTED", signal_id=1)
    store.record_agent_run("ETH/USDT:USDT", "trend-pullback", "REJECTED", errors=["rr_below_min"])

    runs = store.list_agent_runs()
    assert len(runs) == 2
    accepted = next(r for r in runs if r.outcome == "ACCEPTED")
    rejected = next(r for r in runs if r.outcome == "REJECTED")
    assert accepted.signal_id == 1
    assert rejected.errors == ["rr_below_min"]
```

Thêm vào `tests/test_app.py` (xem `GOOD`/`AUTH` fixture đã có sẵn trong file):

```python
@respx.mock
def test_accepted_signal_creates_agent_run_record(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    response = client.post("/signals", json=GOOD, headers=AUTH)
    record_id = response.json()["id"]

    store = get_store()  # hoặc lấy từ app.dependency_overrides nếu client fixture dùng store riêng
    runs = store.list_agent_runs()
    assert len(runs) == 1
    assert runs[0].outcome == "ACCEPTED"
    assert runs[0].signal_id == record_id


@respx.mock
def test_rejected_signal_creates_agent_run_record_with_errors(client):
    bad = dict(GOOD, take_profits=[50100.0], rr=0.2)
    client.post("/signals", json=bad, headers=AUTH)

    store = get_store()
    runs = store.list_agent_runs()
    assert len(runs) == 1
    assert runs[0].outcome == "REJECTED"
    assert "rr_below_min" in runs[0].errors


@respx.mock
def test_duplicate_signal_does_not_create_a_second_agent_run(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    client.post("/signals", json=GOOD, headers=AUTH)
    client.post("/signals", json=GOOD, headers=AUTH)  # trùng candle_ts -> 200 duplicate

    store = get_store()
    assert len(store.list_agent_runs()) == 1
```

(Kiểm tra chữ ký thật của `get_store`/cách `client` fixture dựng `store` trong `tests/test_app.py`
trước khi viết — có thể cần lấy store qua `app.dependency_overrides[get_store]()` thay vì gọi
`get_store()` trần, tuỳ cách fixture hiện tại override. Sửa lại test cho khớp cách gọi đúng nếu
khác với phác thảo trên.)

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_store.py tests/test_app.py -v -k "agent_run"`
Kỳ vọng: FAIL — thiếu `AgentRunRecord`/`record_agent_run`/`list_agent_runs`.

- [ ] **Bước 3: Implement**

`service/models.py`, thêm model mới (sau `SignalRecord`):
```python
class AgentRunRecord(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    signal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    errors: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
    summary: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
```

`service/store.py`, thêm 2 method:
```python
def record_agent_run(
    self, symbol: str, method: str, outcome: str,
    signal_id: int | None = None, errors: list | None = None, summary: str | None = None,
) -> AgentRunRecord:
    record = AgentRunRecord(
        symbol=symbol, method=method, outcome=outcome,
        signal_id=signal_id, errors=errors, summary=summary,
    )
    with Session(self._engine) as session:
        session.add(record)
        session.commit()
        session.refresh(record)
        session.expunge(record)
    return record

def list_agent_runs(self) -> list[AgentRunRecord]:
    with Session(self._engine) as session:
        records = session.query(AgentRunRecord).all()
        session.expunge_all()
    return records
```
(import `AgentRunRecord` cùng `SignalRecord` ở đầu `store.py`.)

`service/app.py`, trong `create_signal`:
- Ngay sau khối `if not result.accepted:` (trước khi return 422), thêm:
  ```python
  store.record_agent_run(payload.symbol, payload.method, "REJECTED", errors=result.errors)
  ```
- Sau khi `store.save(payload)` thành công (sau khối `try/except` xử lý trùng), thêm:
  ```python
  store.record_agent_run(payload.symbol, payload.method, "ACCEPTED", signal_id=record.id)
  ```
  (Đặt **sau** nhánh xử lý trùng — nhánh `existing is not None: return duplicate` phải return
  trước khi chạm dòng này, để không log `agent_runs` cho trường hợp trùng.)

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_store.py tests/test_app.py -v -k "agent_run"`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add service/models.py service/store.py service/app.py tests/test_store.py tests/test_app.py
git commit -m "feat: agent_runs table — log every ACCEPTED/REJECTED signal proposal, not just accepted ones"
```

---

### Task 3: `POST /agent-runs` + agent tự báo cáo `NO_SETUP`

**File:**
- Sửa: `shared/schemas.py`, `service/app.py`, `scripts/agent_tools.py`, `scripts/local_run.py`
- Test: `tests/test_app.py`, `tests/test_agent_tools.py`, `tests/test_local_run.py`

**Interface:**
- Thêm: `shared/schemas.py::AgentRunPayload` — `symbol: str`, `method: str`, `summary: str`.
- Thêm route: `POST /agent-runs` (auth giống `/signals`).
- Thêm: `scripts/agent_tools.py::log_no_setup_tool(symbol: str, method: str, summary: str, base_url: str, token: str, client=None) -> dict` — không raise, trả `{"error": ...}` khi lỗi.
- Sửa: `_analyze_symbol` gọi `log_no_setup_tool` khi vòng lặp kết thúc **mà chưa từng gọi `emit_signal`** (cả 2 trường hợp: model không gọi tool nữa, và hết `MAX_TURNS`).

- [ ] **Bước 1: Viết test thất bại**

Thêm vào `shared/schemas.py`:
```python
class AgentRunPayload(BaseModel):
    symbol: str
    method: str
    summary: str
```

Thêm vào `tests/test_app.py`:
```python
def test_create_agent_run_requires_auth(client):
    response = client.post("/agent-runs", json={"symbol": "BTC/USDT:USDT", "method": "trend-pullback", "summary": "x"})
    assert response.status_code == 401


def test_create_agent_run_persists_no_setup_outcome(client):
    response = client.post(
        "/agent-runs",
        json={"symbol": "BTC/USDT:USDT", "method": "trend-pullback", "summary": "HTF không có xu hướng rõ"},
        headers=AUTH,
    )
    assert response.status_code == 201
    store = get_store()
    [run] = store.list_agent_runs()
    assert run.outcome == "NO_SETUP"
    assert run.summary == "HTF không có xu hướng rõ"
```

Thêm vào `tests/test_agent_tools.py`:
```python
@respx.mock
def test_log_no_setup_tool_posts_to_agent_runs():
    route = respx.post("https://signals.example.com/agent-runs").mock(
        return_value=httpx.Response(201, json={"id": 1})
    )
    result = log_no_setup_tool(
        "BTC/USDT:USDT", "trend-pullback", "không có setup", "https://signals.example.com", "tok"
    )
    assert route.called
    assert "error" not in result


@respx.mock
def test_log_no_setup_tool_returns_error_on_failure_without_raising():
    respx.post("https://signals.example.com/agent-runs").mock(side_effect=httpx.ConnectError("down"))
    result = log_no_setup_tool(
        "BTC/USDT:USDT", "trend-pullback", "không có setup", "https://signals.example.com", "tok"
    )
    assert "error" in result
```
(import thêm `log_no_setup_tool` vào dòng import ở đầu `tests/test_agent_tools.py`.)

Thêm vào `tests/test_local_run.py` (test qua `run()`, theo đúng cách monkeypatch đã dùng ở
`test_run_continues_to_next_symbol_after_one_analysis_fails`):
```python
def test_analyze_symbol_logs_no_setup_when_model_never_emits(monkeypatch):
    import scripts.local_run as local_run_module

    class _FakeMessage:
        content = "Không có setup."
        tool_calls = None

    class _FakeChoice:
        message = _FakeMessage()

    class _FakeResponse:
        choices = [_FakeChoice()]
        usage = None

    class _FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _FakeResponse()

    logged = []
    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool",
        lambda symbol, method, summary, base_url, token: logged.append((symbol, summary)) or {},
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", False, cfg, _FakeClient(), tool_fns={}, base_url="x", token="y",
    )
    assert logged == [("BTC/USDT:USDT", "Không có setup.")]


def test_analyze_symbol_does_not_log_no_setup_when_emit_signal_was_called(monkeypatch):
    import scripts.local_run as local_run_module

    # Lượt 1: model gọi emit_signal. Lượt 2: model không còn tool_call, kết thúc vòng lặp.
    class _FakeFunctionCall:
        name = "emit_signal"
        arguments = "{}"

    class _FakeToolCall:
        id = "call_1"
        function = _FakeFunctionCall()

    class _FakeMessageWithTool:
        content = None
        tool_calls = [_FakeToolCall()]

        def model_dump(self, **kwargs):
            return {"content": None, "tool_calls": []}

    class _FakeMessageNoTool:
        content = "Đã gửi tín hiệu."
        tool_calls = None

    responses = iter([_FakeMessageWithTool(), _FakeMessageNoTool()])

    class _FakeResponse:
        usage = None

        def __init__(self, message):
            self.choices = [type("C", (), {"message": message})()]

    class _FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _FakeResponse(next(responses))

    logged = []
    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool",
        lambda *a, **k: logged.append(a) or {},
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", True, cfg,
        _FakeClient(),
        tool_fns={"emit_signal": lambda **k: {"dry_run": True}},
        base_url="x", token="y",
    )
    assert logged == []
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_app.py tests/test_agent_tools.py tests/test_local_run.py -v -k "agent_run or no_setup"`
Kỳ vọng: FAIL — thiếu route, thiếu `log_no_setup_tool`, `_analyze_symbol` chưa nhận
`base_url`/`token`.

- [ ] **Bước 3: Implement**

`service/app.py`, thêm route (sau `create_signal`, trước `list_signals`):
```python
@app.post("/agent-runs", status_code=201, dependencies=[Depends(require_api_token)])
def create_agent_run(payload: AgentRunPayload, store: SignalStore = Depends(get_store)):
    record = store.record_agent_run(payload.symbol, payload.method, "NO_SETUP", summary=payload.summary)
    return {"id": record.id}
```
(import `AgentRunPayload` từ `shared.schemas` ở đầu file.)

`scripts/agent_tools.py`, thêm hàm (cạnh các tool khác, không thêm vào `TOOL_SCHEMAS` — đây không
phải tool model tự quyết định gọi):
```python
def log_no_setup_tool(
    symbol: str, method: str, summary: str, base_url: str, token: str, client: httpx.Client | None = None
) -> dict:
    try:
        http_client = client or httpx.Client(timeout=10)
        response = http_client.post(
            f"{base_url}/agent-runs",
            json={"symbol": symbol, "method": method, "summary": summary},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        return {"error": str(exc)}
```

`scripts/local_run.py`, sửa `_analyze_symbol` thêm 2 tham số `base_url`, `token`, theo dõi cờ
`emitted`, và gọi `log_no_setup_tool` ở cả 2 điểm vòng lặp kết thúc mà chưa emit:
```python
def _analyze_symbol(symbol, dry_run, cfg, client, tool_fns, base_url, token) -> None:
    messages = [...]
    emitted = False

    for turn in range(MAX_TURNS):
        ...
        if not message.tool_calls:
            print("(agent kết luận xong, không gọi thêm tool)")
            if not emitted:
                log_no_setup_tool(symbol, cfg.method.active, message.content or "(không có nội dung)", base_url, token)
            return

        messages.append({...})
        for call in message.tool_calls:
            if call.function.name == "emit_signal":
                emitted = True
            ...

    if not emitted:
        log_no_setup_tool(symbol, cfg.method.active, "Dừng ở giới hạn vòng lặp, chưa có kết luận rõ ràng.", base_url, token)
    print(f"(dừng: đã tới giới hạn {MAX_TURNS} vòng lặp)")
```
(import `log_no_setup_tool` vào dòng import từ `scripts.agent_tools`; sửa lời gọi `_analyze_symbol`
trong `run()` để truyền thêm `base_url, token`.)

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_app.py tests/test_agent_tools.py tests/test_local_run.py -v`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add shared/schemas.py service/app.py scripts/agent_tools.py scripts/local_run.py \
  tests/test_app.py tests/test_agent_tools.py tests/test_local_run.py
git commit -m "feat: POST /agent-runs — agent reports NO_SETUP conclusions, the only outcome the service never otherwise sees"
```

---

### Task 4: Docs + verify end-to-end bằng Docker

**File:**
- Sửa: `docs/api.md`, `CLAUDE.md`

- [ ] **Bước 1: Cập nhật `docs/api.md`**

Thêm mục `POST /agent-runs` (request/response, giống format các mục khác trong file), và thêm 1
dòng trong mục `POST /signals` nói rõ: server giờ tự ghi `agent_runs` (ACCEPTED/REJECTED) song song
với response, agent không cần biết hay làm gì thêm cho việc này.

- [ ] **Bước 2: Cập nhật `CLAUDE.md`**

Thêm 1-2 câu ngắn trong mục liên quan tới database/endpoint: bảng `agent_runs` ghi mọi kết luận
(chấp nhận/từ chối/không setup) — hiện chỉ để xem lại thủ công (`sqlite3`/`docker exec`), chưa có
`GET` endpoint, chưa dùng để feedback vào confidence.

- [ ] **Bước 3: Verify thủ công bằng Docker**

```bash
uv run pytest -v   # kỳ vọng pass toàn bộ

docker compose -f service/docker-compose.yml up -d --build
# POST 1 signal hợp lệ, 1 signal RR thấp (bị từ chối), rồi:
docker compose -f service/docker-compose.yml exec -T app \
  sqlite3 /app/data/signals.db "SELECT outcome, symbol, errors, signal_id FROM agent_runs;"
# Kỳ vọng: đúng 2 dòng — 1 ACCEPTED (signal_id khớp), 1 REJECTED (errors chứa mã lỗi thật).

curl -s -XPOST localhost:8000/agent-runs -H "Authorization: Bearer $SIGNAL_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"symbol":"BTC/USDT:USDT","method":"trend-pullback","summary":"test thủ công"}'
docker compose -f service/docker-compose.yml exec -T app \
  sqlite3 /app/data/signals.db "SELECT outcome, summary FROM agent_runs WHERE outcome='NO_SETUP';"
# Kỳ vọng: 1 dòng NO_SETUP với đúng summary vừa gửi.

docker compose -f service/docker-compose.yml down -v
```

- [ ] **Bước 4: Commit**

```bash
git add docs/api.md CLAUDE.md
git commit -m "docs: document POST /agent-runs and the agent_runs journal table"
```

---

## Tiêu chí hoàn thành của plan này

`uv run pytest` pass toàn bộ. `signals.telegram_notified` phản ánh đúng kết quả gửi Telegram thật.
Bảng `agent_runs` có dòng cho mọi lần `POST /signals` (chấp nhận hoặc từ chối, trừ trùng lặp) và
mọi lần agent tự kết luận không có setup qua `POST /agent-runs`. Agent vẫn không có đường nào ghi
DB trực tiếp. Chưa có `GET /agent-runs`, chưa dùng bảng này để feedback vào confidence — để dành.
