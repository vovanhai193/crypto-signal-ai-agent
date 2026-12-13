# Plan triển khai: Lọc `GET /stats` theo setup + lịch sử gần đây (bước đầu của memory/feedback loop)

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** Agent (khi có agent loop thật) cần đọc lại "setup giống setup đang xét đã thắng/thua ra sao" trước khi ra tín hiệu mới (Bước 5 trong playbook gốc), nhưng `GET /stats` hiện tại chỉ trả thống kê trên **toàn bộ** lịch sử, không lọc được theo method/symbol/direction cụ thể, và không cho thấy pattern gần đây (chỉ số trung bình dài hạn). Mở rộng `GET /stats` để hỗ trợ cả hai.

**Kiến trúc:** Đây là phần **fact-cung-cấp** (deterministic, thuộc `service/`), không phải phần "agent tự quyết" — đúng quy tắc 3 trong CLAUDE.md (`toolkit`/`service` chỉ trả fact, `SKILL.md` quyết định dùng fact đó thế nào). Lọc theo `method`/`symbol`/`direction` thực hiện ở route layer (`service/app.py`) bằng so sánh string thuần trên `store.list_all()`, trước khi gọi `compute_stats` — `compute_stats` giữ nguyên tính chất thuần (không DB/network) như hiện tại, chỉ thêm field `recent_outcomes` vào kết quả trả về. Không tạo `agent/prompts/run_playbook.md` trong plan này — file đó mô tả cho một agent loop thật (cloud hoặc `scripts/local_run.py`), cả hai chưa tồn tại; phần `SKILL.md` sẽ mô tả cách dùng field mới bằng lời, sẵn sàng dùng khi agent loop được xây.

**Spec:** chốt trong hội thoại này — user chọn "hướng 1" (xây phần fact-cung-cấp trước, không chờ agent loop thật), xác nhận thiết kế cụ thể (mở rộng `GET /stats` với 3 query param tùy chọn + field `recent_outcomes`, không tạo endpoint mới, không tạo `run_playbook.md`).

## Ràng buộc chung

- Không truyền query param nào → `GET /stats` phải trả về **y hệt** hành vi hiện tại (backward compatible) — test cũ của `test_app.py`/`test_stats.py` không được vỡ.
- `compute_stats` vẫn **thuần** (không network, không DB) — filter theo method/symbol/direction nằm ở `service/app.py`, không nằm trong `compute_stats`.
- Lọc bằng so sánh string thô (giống cách `by_method` đã làm) — không parse `direction` qua `Direction` enum, để một giá trị gõ sai chỉ cho kết quả rỗng thay vì FastAPI trả 422 (triết lý "tolerant filtering" nhất quán với cách `method`/`symbol` vốn đã là string tự do, không có danh sách hợp lệ cố định).
- `recent_outcomes` phải phản ánh **mọi** signal đã resolved (CLOSED_WIN + CLOSED_LOSS + EXPIRED), không chỉ WIN/LOSS — khác với `win_rate`/`expectancy_rr` vốn chỉ tính WIN/LOSS theo thiết kế đã có.
- Không sửa `SignalPayload`/`shared/schemas.py`, không sửa `service/validate.py` — plan này chỉ thêm khả năng **đọc**, không đổi khả năng **ghi/validate**.

## Trọng tâm review

- **Filter không khớp signal nào.** Ví dụ `symbol` lạ hoặc sai chính tả → phải trả về stats rỗng hợp lệ (giống `compute_stats([])` hiện tại), không crash, không 500.
- **Số signal đã đóng ít hơn `recent_limit`.** `recent_outcomes` phải trả đúng số lượng thực tế có, không pad giá trị giả, không crash khi rỗng.
- **ACTIVE record không có `closed_at`.** Phải bị loại khỏi `recent_outcomes` (không phải lỗi `None` không so sánh được khi sort).
- **Chỉ có EXPIRED, không có WIN/LOSS nào.** `recent_outcomes` vẫn phải show các EXPIRED đó, dù `win_rate` lúc này là `None` (vì `win_rate` chỉ tính trên `closed` = WIN+LOSS).
- **Kết hợp nhiều filter cùng lúc** (`method` + `symbol` + `direction`) — phải là AND, không phải OR; test phải phủ ít nhất 1 trường hợp 2 signal chỉ khác nhau đúng 1 field filter để xác nhận cái sai bị loại.

---

## Cấu trúc file

```
service/stats.py        # SỬA — compute_stats(records, recent_limit=5) thêm field recent_outcomes
service/app.py          # SỬA — GET /stats nhận query param method/symbol/direction, lọc trước khi gọi compute_stats
.claude/skills/trend-pullback/SKILL.md   # SỬA — thêm đoạn mô tả cách dùng recent_outcomes
docs/api.md              # SỬA — document query param + field mới
CLAUDE.md                # SỬA — câu mô tả GET /stats cập nhật theo khả năng lọc mới
tests/test_stats.py      # SỬA — test recent_outcomes
tests/test_app.py        # SỬA — test filter query param
```

---

### Task 1: `compute_stats` trả thêm `recent_outcomes`

**File:**
- Sửa: `service/stats.py`
- Test: `tests/test_stats.py`

**Interface:**
- Sửa: `compute_stats(records: list, recent_limit: int = 5) -> dict` (thêm tham số `recent_limit`, mặc định 5 — không breaking vì có default).
- Thêm key `recent_outcomes: list[dict]` vào dict trả về, mỗi phần tử `{"symbol": str, "status": str, "outcome_rr": float, "closed_at": str (ISO)}`, sắp xếp mới nhất trước.
- `_FakeRecord` (test fixture) cần thêm field `symbol: str = "BTC/USDT:USDT"` và `closed_at: datetime | None = None`.

- [ ] **Bước 1: Viết test thất bại**

Thêm vào `tests/test_stats.py` (cần `from datetime import datetime, timedelta, timezone` ở đầu file):

```python
def test_recent_outcomes_returns_resolved_sorted_newest_first():
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0, closed_at=base),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, closed_at=base + timedelta(hours=1)),
        _FakeRecord(status="EXPIRED", outcome_rr=0.3, closed_at=base + timedelta(hours=2)),
        _FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None),  # phải bị loại
    ]
    stats = compute_stats(records)
    outcomes = stats["recent_outcomes"]
    assert len(outcomes) == 3  # ACTIVE bị loại
    assert outcomes[0]["status"] == "EXPIRED"  # mới nhất trước
    assert outcomes[0]["outcome_rr"] == pytest.approx(0.3)
    assert outcomes[-1]["status"] == "CLOSED_WIN"  # cũ nhất cuối


def test_recent_outcomes_respects_recent_limit():
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=1.0, closed_at=base + timedelta(hours=i))
        for i in range(7)
    ]
    stats = compute_stats(records, recent_limit=3)
    assert len(stats["recent_outcomes"]) == 3


def test_recent_outcomes_empty_when_nothing_resolved():
    stats = compute_stats([_FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None)])
    assert stats["recent_outcomes"] == []
```

Sửa `_FakeRecord` trong cùng file:
```python
@dataclass
class _FakeRecord:
    status: str
    outcome_rr: float | None
    method: str = "trend-pullback"
    symbol: str = "BTC/USDT:USDT"
    closed_at: datetime | None = None
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_stats.py -v`
Kỳ vọng: FAIL — `KeyError: 'recent_outcomes'`

- [ ] **Bước 3: Implement**

Trong `service/stats.py`, sửa signature thành `compute_stats(records: list, recent_limit: int = 5) -> dict`. Sau khi đã có biến `resolved` (đã tồn tại = `wins + losses + expired`), thêm:

```python
recent = sorted(
    (r for r in resolved if r.closed_at is not None),
    key=lambda r: r.closed_at,
    reverse=True,
)[:recent_limit]
recent_outcomes = [
    {
        "symbol": r.symbol,
        "status": r.status,
        "outcome_rr": r.outcome_rr,
        "closed_at": r.closed_at.isoformat(),
    }
    for r in recent
]
```

Thêm `"recent_outcomes": recent_outcomes,` vào dict trả về cuối hàm.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_stats.py -v`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add service/stats.py tests/test_stats.py
git commit -m "feat: compute_stats returns recent_outcomes (last N resolved signals)"
```

---

### Task 2: `GET /stats` nhận query param `method`/`symbol`/`direction`

**File:**
- Sửa: `service/app.py`
- Test: `tests/test_app.py`

**Interface:**
- Consumes: `compute_stats(records, recent_limit=5)` từ Task 1 — không đổi gì thêm, route chỉ lọc `records` trước khi gọi.
- `get_stats` route thêm 3 param FastAPI query tùy chọn: `method: str | None = None`, `symbol: str | None = None`, `direction: str | None = None`.

- [ ] **Bước 1: Viết test thất bại**

Thêm vào `tests/test_app.py` (cần import `datetime`, `timezone` nếu chưa có):

```python
@respx.mock
def test_get_stats_filters_by_method_symbol_direction(client):
    respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    # Hai signal khác nhau đúng 1 field (symbol) để xác nhận filter là AND,
    # không phải OR — lọc theo symbol của GOOD phải loại signal kia.
    other_symbol = dict(GOOD, symbol="ETH/USDT:USDT", candle_ts=GOOD["candle_ts"] + 1)
    client.post("/signals", json=GOOD, headers=AUTH)
    client.post("/signals", json=other_symbol, headers=AUTH)

    response = client.get(
        "/stats", params={"symbol": GOOD["symbol"], "direction": GOOD["direction"], "method": GOOD["method"]},
        headers=AUTH,
    )
    assert response.json()["active"] == 1  # chỉ signal khớp cả 3 filter


def test_get_stats_without_filters_returns_full_stats_shape(client):
    # Không truyền filter nào -> tương đương store.list_all() đầy đủ (hành vi
    # cũ), và response có field recent_outcomes mới.
    response = client.get("/stats", headers=AUTH)
    assert response.status_code == 200
    assert "recent_outcomes" in response.json()


def test_get_stats_filter_matching_nothing_returns_valid_empty_stats(client):
    # Trọng tâm review: symbol lạ/gõ sai không được crash — phải trả 200
    # với stats rỗng hợp lệ, giống compute_stats([]).
    response = client.get("/stats", params={"symbol": "DOES-NOT-EXIST"}, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["closed"] == 0
    assert response.json()["recent_outcomes"] == []
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_app.py -v -k "test_get_stats"`
Kỳ vọng: `test_get_stats_filters_by_method_symbol_direction` FAIL vì `active == 2` (chưa lọc);
`test_get_stats_without_filters_returns_full_stats_shape` FAIL vì thiếu `recent_outcomes` (phụ
thuộc Task 1, đã xong); `test_get_stats_filter_matching_nothing_returns_valid_empty_stats` có thể
PASS ngay cả trước khi implement (không có signal nào tên "DOES-NOT-EXIST" nên không phân biệt
được lọc hay không) — vẫn giữ lại vì nó test đúng hành vi "trọng tâm review", không phải vì nó RED.
Các test `get_stats` khác (đã có từ trước) vẫn PASS.

- [ ] **Bước 3: Implement**

Trong `service/app.py`, sửa `get_stats`:

```python
@app.get("/stats", dependencies=[Depends(require_api_token)])
def get_stats(
    method: str | None = None,
    symbol: str | None = None,
    direction: str | None = None,
    store: SignalStore = Depends(get_store),
):
    records = store.list_all()
    if method is not None:
        records = [r for r in records if r.method == method]
    if symbol is not None:
        records = [r for r in records if r.symbol == symbol]
    if direction is not None:
        records = [r for r in records if r.direction == direction]
    return compute_stats(records)
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_app.py -v -k "test_get_stats"`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add service/app.py tests/test_app.py
git commit -m "feat: GET /stats accepts method/symbol/direction filters"
```

---

### Task 3: Cập nhật `SKILL.md` — cách dùng `recent_outcomes`

**File:**
- Sửa: `.claude/skills/trend-pullback/SKILL.md`

**Interface:**
- Không có (docs-only, không đụng code).

- [ ] **Bước 1: Thêm đoạn mới vào `SKILL.md`**

Thêm một đoạn ngắn (vị trí: ngay sau phần "Yếu tố phụ" / trước "Bắt buộc trong mỗi tín hiệu" — đặt ở chỗ nói về việc chấm `confidence`), mô tả **bằng lời**, không if-else cứng:

Nội dung cần truyền đạt (viết lại cho khớp văn phong phần còn lại của SKILL.md):
- Trước khi chốt confidence, nếu có thể, gọi `GET /stats?method=trend-pullback&symbol=<symbol>&direction=<direction>` để xem các lần trước đúng setup này (cùng coin, cùng hướng, cùng phương pháp) đã ra sao.
- Nhìn vào `recent_outcomes` (vài lần gần nhất) nhiều hơn là `win_rate` tổng — một chuỗi thua liên tiếp gần đây trên đúng coin + hướng này là tín hiệu đáng cân nhắc hạ confidence hoặc bỏ qua, kể cả khi `win_rate` dài hạn vẫn ổn.
- Đây là thông tin tham khảo thêm, không phải điều kiện bắt buộc (hệ thống không có đủ lịch sử lúc mới bắt đầu) — không block việc ra tín hiệu chỉ vì gọi được `/stats` hay không.

- [ ] **Bước 2: Review tính nhất quán văn phong**

Đọc lại toàn bộ `SKILL.md` sau khi sửa, xác nhận đoạn mới dùng tiếng Việt, giọng điệu giống các đoạn xung quanh (không đột ngột chuyển sang văn phong kỹ thuật/code).

- [ ] **Bước 3: Commit**

```bash
git add .claude/skills/trend-pullback/SKILL.md
git commit -m "docs: trend-pullback SKILL.md — hướng dẫn dùng GET /stats filter để đọc setup tương tự"
```

---

### Task 4: Cập nhật tài liệu (`docs/api.md`, `CLAUDE.md`) + verify end-to-end bằng Docker

**File:**
- Sửa: `docs/api.md`
- Sửa: `CLAUDE.md`

**Interface:**
- Không có — chỉ cập nhật tài liệu và verify thủ công.

- [ ] **Bước 1: Cập nhật `docs/api.md`**

Trong phần `GET /stats`, thêm:
- Bảng/đoạn mô tả 3 query param tùy chọn `method`, `symbol`, `direction` (lọc AND, so sánh string thô, không truyền gì = toàn bộ lịch sử — y hệt hành vi trước đây).
- Field mới `recent_outcomes` trong response: list tối đa 5 phần tử (`recent_limit` mặc định 5, không settable qua query param ở bản này), mỗi phần tử `{symbol, status, outcome_rr, closed_at}`, sắp xếp mới nhất trước, bao gồm cả `EXPIRED` chứ không chỉ WIN/LOSS.
- 1 ví dụ `curl` dùng filter: `curl -s "localhost:8000/stats?method=trend-pullback&symbol=BTC/USDT:USDT&direction=LONG" -H "Authorization: Bearer $SIGNAL_API_TOKEN"`.

- [ ] **Bước 2: Cập nhật `CLAUDE.md`**

Sửa câu mô tả `GET /stats` hiện có (dòng nhắc "đây là chỗ agent đọc lại hiệu quả quá khứ") để thêm 1 câu ngắn: giờ lọc được theo method/symbol/direction, và có `recent_outcomes` để thấy pattern gần đây — trỏ sang `docs/api.md` để biết chi tiết (giữ `CLAUDE.md` ngắn gọn, không lặp lại toàn bộ).

- [ ] **Bước 3: Verify end-to-end bằng tay qua Docker**

```bash
uv run pytest -v   # kỳ vọng pass toàn bộ

docker compose -f service/docker-compose.yml down -v
docker compose -f service/docker-compose.yml up -d --build

# POST 2 signal khác symbol (tương tự cách verify ở plan position-sizing),
# rồi:
curl -s "localhost:8000/stats?symbol=BTC/USDT:USDT" -H "Authorization: Bearer $SIGNAL_API_TOKEN"
# Kỳ vọng: "active": 1 (chỉ đếm đúng symbol lọc), có field "recent_outcomes": []
# (chưa có signal nào đóng).

curl -s "localhost:8000/stats" -H "Authorization: Bearer $SIGNAL_API_TOKEN"
# Kỳ vọng: "active": 2 (không filter = toàn bộ).

docker compose -f service/docker-compose.yml down -v
```

- [ ] **Bước 4: Commit**

```bash
git add docs/api.md CLAUDE.md
git commit -m "docs: document GET /stats filters and recent_outcomes"
```

---

## Tiêu chí hoàn thành của plan này

`uv run pytest` pass toàn bộ. `GET /stats` không filter vẫn trả đúng y hệt hành vi cũ (backward compatible), có filter thì chỉ tính trên tập đã lọc (AND giữa các filter), và luôn có field `recent_outcomes` (tối đa 5 signal đã resolved gần nhất, gồm cả EXPIRED). `SKILL.md` đã mô tả cách dùng field này để điều chỉnh confidence, sẵn sàng cho agent loop thật dùng sau này (không cần sửa gì thêm ở phía service khi agent loop được xây). Không tạo `agent/prompts/run_playbook.md`, không đổi `SignalPayload`/`validate.py`.
