# Plan triển khai: Volume gợi ý (1R = $ cố định, settable)

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** `risk.account_balance`/`risk_per_trade_pct` đã khai báo từ Phase 0 với mục đích "gợi ý size trong message" nhưng **chưa từng có code nào tính** — thay bằng một tính năng thật: 1R = một số tiền USD cố định, settable (`risk.risk_per_trade_usd`, mặc định $20), hệ thống tự tính volume gợi ý = `risk_per_trade_usd / |entry - stop_loss|`, hiện trong tin Telegram, `GET /signals`, và Google Sheet.

**Kiến trúc:** Công thức thuần, không cần phán đoán gì — đặt ở **service**, không đụng tới `.claude/skills/trend-pullback/SKILL.md` hay agent. Agent vẫn chỉ đề xuất `entry`/`stop_loss`/`take_profits`; service tính volume từ hai số đã có sẵn trong `SignalPayload` cộng một hằng số config, giữ đúng nguyên tắc "agent đề xuất giá, service làm hết phần số học" (CLAUDE.md quy tắc 1). Không lưu `volume` thành cột DB riêng — tính lại mỗi lần hiển thị từ `entry`/`stop_loss` đã lưu, để đổi `risk_per_trade_usd` sau này thì mọi nơi hiển thị tự cập nhật theo giá trị mới.

**Spec:** chốt trong hội thoại này — user muốn 1R = $20 (settable); đã xác nhận hướng "code tự tính", không phải agent tự tính.

## Ràng buộc chung

- `volume` chỉ là **gợi ý tham khảo**, không phải lệnh thật, không theo lot-size/step-size của sàn (hệ thống không có key để biết) — phải nói rõ điều này ở bất kỳ đâu volume xuất hiện.
- Thay hẳn 2 field cũ (`account_balance`, `risk_per_trade_pct`) bằng 1 field mới (`risk_per_trade_usd`) — không giữ cả 2 mô hình song song, tránh nhầm lẫn.
- Hàm tính volume phải **thuần** (không network, không DB) — test được độc lập, đúng pattern đã dùng cho `service/validate.py`/`service/stats.py`.
- Không sửa `SignalPayload`/`shared/schemas.py` — agent không cần biết gì về volume hay tiền bạc.

## Trọng tâm review

- **Risk bằng 0.** Nếu lỡ `entry == stop_loss` (không nên xảy ra với signal đã qua `validate_signal`, nhưng hàm thuần không nên giả định điều đó), phải trả về một giá trị an toàn, không chia-cho-0.
- **Đối xứng LONG/SHORT.** Dùng `abs(entry - stop_loss)` — công thức không được phụ thuộc hướng lệnh.
- **Đổi field name làm vỡ test cũ ở nơi khác.** `tests/test_validate.py` khởi tạo `RiskConfig(...)` trực tiếp với `account_balance`/`risk_per_trade_pct` — xoá 2 field này khỏi model sẽ làm test đó vỡ nếu không sửa cùng lúc.
- **Volume xuất hiện ở 3 nơi (Telegram, `GET /signals`, Sheet) — dễ quên 1 trong 3.** Mỗi nơi cần test riêng xác nhận có mặt và đúng số.

---

## Cấu trúc file

```
shared/config.py        # SỬA — RiskConfig: xoá account_balance/risk_per_trade_pct, thêm risk_per_trade_usd
config/config.yaml       # SỬA — risk block
service/sizing.py        # MỚI — suggested_volume() hàm thuần
service/telegram.py      # SỬA — format_signal_message() thêm volume vào tin
service/app.py           # SỬA — truyền risk_per_trade_usd cho telegram; thêm suggested_volume vào GET /signals
service/sheets_sync.py   # SỬA — thêm cột suggested_volume
service/tracker.py       # SỬA — truyền risk_per_trade_usd cho sync_to_sheet
CLAUDE.md                 # SỬA — cập nhật mô tả field risk mới
tests/test_config.py      # SỬA — _BASE_YAML theo field mới
tests/test_validate.py    # SỬA — RiskConfig(...) theo field mới
tests/test_sizing.py      # MỚI
tests/test_telegram.py    # SỬA
tests/test_app.py         # SỬA
tests/test_sheets_sync.py # SỬA
```

---

### Task 1: Đổi field config — `risk_per_trade_usd` thay cho `account_balance`/`risk_per_trade_pct`

**File:**
- Sửa: `shared/config.py`
- Sửa: `config/config.yaml`
- Sửa: `tests/test_config.py`
- Sửa: `tests/test_validate.py`

**Interface:**
- Sửa: `RiskConfig` — xoá `account_balance: float`, `risk_per_trade_pct: float`; thêm `risk_per_trade_usd: float`. Task 2 (`service/sizing.py`), Task 3 (`service/telegram.py`), Task 4 (`service/app.py`, `service/sheets_sync.py`, `service/tracker.py`) đều đọc `cfg.risk.risk_per_trade_usd`.

- [ ] **Bước 1: Sửa field trong model và 2 nơi dùng field cũ**

Trong `shared/config.py`, `RiskConfig`:
```python
class RiskConfig(BaseModel):
    min_rr: float
    max_rr: float
    max_price_drift_pct: float
    require_sl_side_check: bool
    atr_period: int
    risk_per_trade_usd: float
```

Trong `config/config.yaml`, block `risk:`, thay 2 dòng cuối:
```yaml
  risk_per_trade_usd: 20       # 1R = số tiền này (USD) — chỉ để gợi ý volume, hệ thống không vào lệnh
```

Trong `tests/test_config.py`, `_BASE_YAML`, thay:
```yaml
  account_balance: 1000
  risk_per_trade_pct: 1.0
```
bằng:
```yaml
  risk_per_trade_usd: 20
```

Trong `tests/test_validate.py`, dòng `RISK = RiskConfig(...)`, thay `account_balance=1000, risk_per_trade_pct=1.0` bằng `risk_per_trade_usd=20.0`.

- [ ] **Bước 2: Chạy toàn bộ suite, xác nhận pass**

Chạy: `uv run pytest -v`
Kỳ vọng: PASS toàn bộ — đây không phải một test case mới, mà sửa field reference ở 2 chỗ test dùng `RiskConfig` trực tiếp (`test_config.py`, `test_validate.py`); không sửa đồng thời cả 3 file (model + 2 test) thì `test_validate.py` sẽ FAIL với `TypeError: unexpected keyword argument` — đây là cách tự kiểm tra đã sửa đủ chỗ.

- [ ] **Bước 3: Commit**

```bash
git add shared/config.py config/config.yaml tests/test_config.py tests/test_validate.py
git commit -m "feat: replace unused account_balance/risk_per_trade_pct with risk_per_trade_usd"
```

---

### Task 2: Hàm tính volume (thuần)

**File:**
- Tạo: `service/sizing.py`
- Test: `tests/test_sizing.py`

**Interface:**
- Tạo ra: `suggested_volume(entry: float, stop_loss: float, risk_per_trade_usd: float) -> float`. Task 3 và Task 4 import hàm này.

- [ ] **Bước 1: Viết test thất bại**

```python
# tests/test_sizing.py
import pytest
from service.sizing import suggested_volume

def test_volume_for_long():
    assert suggested_volume(entry=100.0, stop_loss=95.0, risk_per_trade_usd=20.0) == pytest.approx(4.0)

def test_volume_for_short_is_symmetric():
    # Trọng tâm review: công thức không được phụ thuộc hướng lệnh.
    assert suggested_volume(entry=100.0, stop_loss=105.0, risk_per_trade_usd=20.0) == pytest.approx(4.0)

def test_zero_risk_does_not_crash():
    # Trọng tâm review: entry == stop_loss không nên xảy ra với signal đã qua
    # validate_signal, nhưng hàm thuần không nên giả định điều đó.
    assert suggested_volume(entry=100.0, stop_loss=100.0, risk_per_trade_usd=20.0) == 0.0
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_sizing.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service.sizing'`

- [ ] **Bước 3: Implement**

```python
def suggested_volume(entry: float, stop_loss: float, risk_per_trade_usd: float) -> float:
    risk_per_unit = abs(entry - stop_loss)
    if risk_per_unit <= 0:
        return 0.0
    return risk_per_trade_usd / risk_per_unit
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_sizing.py -v`
Kỳ vọng: PASS (3 test)

- [ ] **Bước 5: Commit**

```bash
git add service/sizing.py tests/test_sizing.py
git commit -m "feat: suggested_volume — pure 1R-in-USD position-sizing formula"
```

---

### Task 3: Hiện volume trong tin Telegram

**File:**
- Sửa: `service/telegram.py`
- Sửa: `service/app.py`
- Test: `tests/test_telegram.py`

**Interface:**
- Sửa: `format_signal_message(payload: SignalPayload, risk_per_trade_usd: float) -> str` (thêm tham số).

- [ ] **Bước 1: Sửa test hiện có + viết test mới**

Trong `tests/test_telegram.py`, sửa lời gọi cũ:
```python
def test_format_includes_all_key_fields():
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    ...
```

Thêm test mới:
```python
def test_format_includes_suggested_volume():
    # PAYLOAD: entry=50000.0, stop_loss=49000.0 -> risk_per_unit=1000
    # risk_per_trade_usd=20 -> volume = 20/1000 = 0.02
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "0.02" in text
    assert "20" in text  # số tiền rủi ro cũng phải xuất hiện, không chỉ volume
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_telegram.py -v`
Kỳ vọng: FAIL — `TypeError: format_signal_message() missing 1 required positional argument`

- [ ] **Bước 3: Implement**

Trong `service/telegram.py`: import `suggested_volume` từ `service.sizing`; thêm tham số `risk_per_trade_usd: float` vào `format_signal_message`; chèn một dòng vào message (giữa `RR` và `Method`):
```python
f"Volume gợi ý: {suggested_volume(payload.entry, payload.stop_loss, risk_per_trade_usd):.6g} "
f"(rủi ro ${risk_per_trade_usd:g}/lệnh — chỉ tham khảo, không phải lệnh thật)\n"
```

Trong `service/app.py`, sửa lời gọi trong `create_signal`:
```python
send_telegram_message(
    format_signal_message(payload, cfg.risk.risk_per_trade_usd),
    ...
)
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_telegram.py -v`
Kỳ vọng: PASS (toàn bộ test cũ + 1 test mới)

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ (xác nhận `service/app.py` gọi đúng chữ ký mới, không vỡ test hiện có của `test_app.py`).

```bash
git add service/telegram.py service/app.py tests/test_telegram.py
git commit -m "feat: show suggested volume in the Telegram message"
```

---

### Task 4: Hiện volume trong `GET /signals` và Google Sheet

**File:**
- Sửa: `service/app.py`
- Sửa: `service/sheets_sync.py`
- Sửa: `service/tracker.py`
- Test: `tests/test_app.py`
- Test: `tests/test_sheets_sync.py`

**Interface:**
- Sửa: `sync_to_sheet(spreadsheet_id: str, records: list, stats: dict, risk_per_trade_usd: float, client=None) -> None` (thêm tham số).

- [ ] **Bước 1: Viết test thất bại**

Thêm vào `tests/test_app.py`:
```python
def test_get_signals_includes_suggested_volume(client):
    client.post("/signals", json=GOOD, headers=AUTH)
    response = client.get("/signals", headers=AUTH)
    [signal] = response.json()
    # GOOD: entry=50000.0, stop_loss=49000.0 -> risk=1000; config/config.yaml
    # thật có risk_per_trade_usd=20 -> volume kỳ vọng 0.02.
    assert signal["suggested_volume"] == pytest.approx(0.02)
```

(Cần `import pytest` ở đầu `tests/test_app.py` nếu chưa có — kiểm tra trước khi thêm trùng.)

Sửa `tests/test_sheets_sync.py`:
```python
def test_sync_writes_signals_and_summary_tabs():
    client = _FakeClient()
    stats = {"win_rate": 0.5, "closed": 2, "wins": 1, "losses": 1}
    sync_to_sheet("sheet-123", [_FakeRecord()], stats, risk_per_trade_usd=20.0, client=client)
    assert client.spreadsheet_id == "sheet-123"
    signals_rows = client.opened.worksheets["Signals"].updated_rows
    assert signals_rows[0][0] == "id"  # header row
    assert "suggested_volume" in signals_rows[0]
    assert "BTC/USDT:USDT" in signals_rows[1]
    summary_rows = client.opened.worksheets["Summary"].updated_rows
    assert any(row[0] == "win_rate" for row in summary_rows)
```

(`_FakeRecord` có sẵn `entry=100.0`, `stop_loss=95.0` — không cần sửa fixture, chỉ cần `sync_to_sheet` tính và thêm cột.)

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_app.py tests/test_sheets_sync.py -v`
Kỳ vọng: FAIL — `KeyError: 'suggested_volume'` (test_app) và `TypeError: sync_to_sheet() missing 1 required positional argument` (test_sheets_sync)

- [ ] **Bước 3: Implement**

Trong `service/app.py`, `list_signals()`, thêm field vào mỗi dict:
```python
"suggested_volume": suggested_volume(r.entry, r.stop_loss, cfg.risk.risk_per_trade_usd),
```
(import `suggested_volume` từ `service.sizing` ở đầu file)

Trong `service/sheets_sync.py`: thêm tham số `risk_per_trade_usd: float` vào `sync_to_sheet` (trước `client=None`); thêm `"suggested_volume"` vào cuối `_SIGNALS_HEADER`; trong vòng lặp dựng `rows`, thêm `suggested_volume(r.entry, r.stop_loss, risk_per_trade_usd)` vào cuối mỗi row (import hàm từ `service.sizing`).

Trong `service/tracker.py`, sửa lời gọi trong `__main__`:
```python
sync_to_sheet(
    app_cfg.sheets.spreadsheet_id, all_records, compute_stats(all_records),
    risk_per_trade_usd=app_cfg.risk.risk_per_trade_usd,
)
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_app.py tests/test_sheets_sync.py -v`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add service/app.py service/sheets_sync.py service/tracker.py tests/test_app.py tests/test_sheets_sync.py
git commit -m "feat: show suggested volume in GET /signals and the Google Sheet"
```

---

### Task 5: Cập nhật tài liệu + verify end-to-end

**File:**
- Sửa: `CLAUDE.md`

**Interface:**
- Không có — chỉ cập nhật tài liệu và verify thủ công.

- [ ] **Bước 1: Cập nhật `CLAUDE.md`**

Thay dòng hiện có (`risk.account_balance / risk_per_trade_pct chỉ để gợi ý size...`) bằng:

```markdown
`risk.risk_per_trade_usd` (mặc định $20): 1R = số tiền này. Hệ thống tự tính volume gợi ý
= `risk_per_trade_usd / |entry - stop_loss|`, hiện trong tin Telegram, `GET /signals`, và
Google Sheet — chỉ là tham khảo, không theo lot-size/step-size của sàn, hệ thống không vào lệnh.
```

- [ ] **Bước 2: Verify end-to-end bằng tay qua Docker**

```bash
uv run pytest -v   # kỳ vọng pass toàn bộ

docker compose -f service/docker-compose.yml down -v
docker compose -f service/docker-compose.yml up -d --build

# Lấy giá BTC live, dựng 1 payload hợp lệ quanh giá đó rồi POST (tương tự các lần verify trước),
# sau đó:
curl -s localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN"
# Kỳ vọng: field "suggested_volume" có mặt, bằng đúng 20 / |entry - stop_loss| đã gửi.

docker compose -f service/docker-compose.yml down -v
```

- [ ] **Bước 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: document risk_per_trade_usd and the suggested-volume feature"
```

---

## Tiêu chí hoàn thành của plan này

`uv run pytest` pass toàn bộ. Tin Telegram, `GET /signals`, và cột trong Google Sheet đều hiện đúng volume gợi ý tính từ `risk_per_trade_usd` (settable trong `config/config.yaml`) và `|entry - stop_loss|` của từng signal — không lưu thành cột DB riêng, luôn tính lại từ dữ liệu đã có. Agent và `SignalPayload` không đổi gì cả.
