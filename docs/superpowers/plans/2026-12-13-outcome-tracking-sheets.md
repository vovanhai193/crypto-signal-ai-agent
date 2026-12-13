# Plan triển khai: Theo dõi outcome signal + đồng bộ Google Sheet

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** Đóng vòng đời một signal — hiện tại mọi signal mãi mãi là `ACTIVE` vì chưa có gì theo dõi TP/SL (giới hạn đã biết của Phase 0, ghi trong `CLAUDE.md`). Xây một tracker chạy định kỳ trên VPS, tự đóng signal thành `CLOSED_WIN`/`CLOSED_LOSS`/`EXPIRED`, tính thống kê (winrate, RR đạt được), lộ ra qua `GET /stats` để agent đọc lại, và đồng bộ một chiều toàn bộ dữ liệu sang Google Sheet để người dùng theo dõi dễ dàng. Việc này **thay thế** phần dashboard HTML đã định làm ở Phase 5 gốc.

**Kiến trúc:** `service/tracker.py` là một CLI chạy định kỳ (cron trên VPS, không nhúng scheduler vào FastAPI) — với mỗi signal `ACTIVE`, lấy nến LTF kể từ `candle_ts`, xác định signal đã chạm SL hay TP cuối cùng chưa, hoặc đã hết hạn theo dõi (`expire_after_bars`) mà chưa chạm gì. Nếu một nến chạm cả SL và TP, tính SL trước (giữ nguyên nguyên tắc conservative đã dùng ở backtest). `service/stats.py` tính thống kê thuần từ dữ liệu đã đóng — không gọi mạng. `GET /stats` (có auth, giống `GET /signals`) là nơi **agent** đọc lại hiệu quả quá khứ, qua domain VPS nó vốn đã được phép gọi — không qua Google Sheet. `service/sheets_sync.py` là bước cuối của cùng CLI tracker: ghi lại **toàn bộ** state hiện tại (mọi signal + summary) sang Google Sheet, một chiều, chỉ service ghi — agent không bao giờ chạm tới Sheet hay credential của nó.

**Công nghệ:** `gspread` (Google Sheets API qua service account) thêm vào stack Python 3.12 hiện có. Không có thư viện scheduler mới — dùng cron hệ điều hành.

**Spec:** buổi thảo luận ngay trong hội thoại này (chốt: bỏ dashboard, thay bằng Google Sheet một chiều do service ghi; agent đọc stats qua `GET /stats`, không qua Sheet) + `CLAUDE.md` của repo (mục "Giới hạn đã biết của Phase 0", sẽ được cập nhật lại khi plan này xong) + `/Users/mac/.claude/plans/init-d-n-crypto-imperative-micali.md` (ý tưởng gốc về memory/self-review ở Phase 4, được hiện thực hoá một phần qua `GET /stats`).

## Ràng buộc chung

- **Google Sheet chỉ được ghi bởi `service` (qua CLI tracker), không bao giờ bởi agent.** Agent đọc thống kê qua `GET /stats` trên chính service — domain nó vốn đã nằm trong `allowed_hosts`. Đừng cấp credential Google cho agent.
- **`expire_after_bars` đếm trên LTF** (khung agent dùng để xác nhận entry), không phải HTF.
- **Một nến chạm cả SL và TP → tính SL trước** (giữ nguyên nguyên tắc conservative đã có trong triết lý backtest của dự án — `CLAUDE.md` mục "Về backtest").
- **RR của một lệnh WIN = `record.rr` đã lưu** (không tính lại) — vì theo thiết kế, WIN nghĩa là giá chạm đúng `take_profits[-1]`, chính là mức RR đã được `validate.py` chấp nhận lúc tạo signal.
- **RR của một lệnh LOSS = chính xác `-1.0`** — theo định nghĩa, SL là điểm `-1R`.
- **RR của một lệnh EXPIRED = mark-to-market tại thời điểm hết hạn** (`(giá hiện tại - entry) / risk`, có dấu theo hướng lệnh) — không phải `0` hay `null`, để thống kê phản ánh đúng việc giá đang lời/lỗ bao nhiêu khi bị đóng vì hết thời gian.
- **Đồng bộ Sheet không được làm sập tracker.** Nếu `sheets.enabled: false`, thiếu `GOOGLE_SERVICE_ACCOUNT_JSON`, hoặc Google API lỗi tạm thời — log lại và bỏ qua bước sync, phần theo dõi outcome/ghi DB vẫn phải chạy xong bình thường. Phần lõi (đóng signal, tính RR) không được phụ thuộc vào một dịch vụ ngoài.
- **Không secret nào nằm trong `config/config.yaml`.** `spreadsheet_id` không phải secret (vô dụng nếu không có credential) nên nằm trong config; `GOOGLE_SERVICE_ACCOUNT_JSON` (nội dung JSON của service account, một dòng) nằm trong `.env`.
- Mọi logic xác định outcome phải là **hàm thuần** (nhận `SignalRecord` + DataFrame nến, trả về kết quả) — test được không cần network/DB, đúng pattern đã dùng cho `service/validate.py` ở Phase 0.
- **Chuẩn hoá datetime naive→aware tại đúng một chỗ, cho cả `created_at` lẫn `closed_at` mới thêm.** Đây là lớp lỗi SQLite-drops-tzinfo đã gặp hai lần (Task 12 và review cuối của Phase 0) — `closed_at` đi qua đúng cùng một helper, không viết lại logic chuẩn hoá ở nơi khác.

## Trọng tâm review

- **Nến chạm cả SL và TP cùng lúc.** Phải chọn SL (lỗ), không phải TP (thắng) — nếu chọn nhầm, thống kê sẽ lạc quan giả y hệt lỗi lookahead mà Phase 0 đã cẩn thận tránh ở backtest.
- **Chỉ có TP1, không có TP2.** `take_profits` có thể chỉ có một phần tử — logic tracker lấy `take_profits[-1]` phải không vỡ khi list chỉ có 1 phần tử (khác với "không có TP nào", vốn đã bị `SignalPayload` chặn từ lúc nhận signal).
- **Không có signal nào đã đóng — thống kê trên DB rỗng.** `compute_stats` phải không chia cho 0 khi chưa có `CLOSED_WIN`/`CLOSED_LOSS` nào (DB mới tinh, hoặc mọi signal vẫn `ACTIVE`).
- **Tracker chạy chậm hơn dự kiến (cron trễ, VPS down một lúc).** Lấy nến bằng `since=candle_ts` (không phải chỉ N nến gần nhất) để không bỏ sót cây nến đã chạm SL/TP từ trước đó, bất kể tracker bị trễ bao lâu.
- **Đồng bộ Sheet thất bại giữa chừng (API lỗi, quota, mất mạng).** Không được làm tracker crash và bỏ lỡ việc cập nhật DB — DB phải luôn được cập nhật trước, Sheet sync là bước phụ, lỗi của nó chỉ được log.

---

## Cấu trúc file

```
shared/config.py              # SỬA — thêm SheetsConfig + validate
config/config.yaml             # SỬA — thêm block sheets:
.env.example                   # SỬA — thêm GOOGLE_SERVICE_ACCOUNT_JSON
pyproject.toml                 # SỬA — thêm dependency gspread
toolkit/binance_client.py      # SỬA — fetch_ohlcv thêm tham số since
service/models.py              # SỬA — SignalRecord thêm closed_at, outcome_rr
service/store.py               # SỬA — thêm close_signal(), list_all(); chuẩn hoá closed_at
service/tracker.py             # MỚI — check_signal() thuần + run_tracker() + CLI
service/stats.py               # MỚI — compute_stats() thuần
service/sheets_sync.py         # MỚI — sync_to_sheet()
service/app.py                 # SỬA — thêm GET /stats
tests/test_binance_client.py   # SỬA — thêm test cho since
tests/test_store.py            # SỬA — thêm test cho close_signal/list_all
tests/test_tracker.py          # MỚI
tests/test_stats.py            # MỚI
tests/test_sheets_sync.py      # MỚI
tests/test_app.py              # SỬA — thêm test cho GET /stats
CLAUDE.md                       # SỬA — cập nhật "Giới hạn đã biết", thêm command, ghi chú setup Google Cloud
```

---

### Task 1: Mở rộng config cho Google Sheet

**File:**
- Sửa: `shared/config.py`
- Sửa: `config/config.yaml`
- Sửa: `.env.example`
- Sửa: `pyproject.toml`
- Test: `tests/test_config.py`

**Interface:**
- Tạo ra: `shared.config.SheetsConfig{enabled: bool, spreadsheet_id: str}`, thêm field `sheets: SheetsConfig` vào `AppConfig`. Task 4 và 6 đọc `cfg.sheets.enabled`/`cfg.sheets.spreadsheet_id`.

- [ ] **Bước 1: Viết test thất bại**

```python
# thêm vào tests/test_config.py

def test_sheets_enabled_without_spreadsheet_id_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace(
        "service:\n  base_url:",
        "sheets:\n  enabled: true\n  spreadsheet_id: \"\"\nservice:\n  base_url:",
    ))
    with pytest.raises(ConfigError, match="spreadsheet_id"):
        load_config(bad)
```

Thêm block `sheets:` (với `enabled: false`) vào `_BASE_YAML` ở đầu file test, để các test khác không bị vỡ vì thiếu field bắt buộc.

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_config.py -v`
Kỳ vọng: FAIL — `pydantic.ValidationError` (thiếu field `sheets`) hoặc `AttributeError` (chưa có `SheetsConfig`).

- [ ] **Bước 3: Implement**

Trong `shared/config.py`: thêm `SheetsConfig(BaseModel): enabled: bool; spreadsheet_id: str = ""`, thêm `sheets: SheetsConfig` vào `AppConfig`. Trong `load_config()`, thêm validate: nếu `cfg.sheets.enabled and not cfg.sheets.spreadsheet_id` → `raise ConfigError("sheets.enabled=true nhưng sheets.spreadsheet_id rỗng")`.

Trong `config/config.yaml`, thêm block mới (sau `service:`):

```yaml
sheets:                         # ===== đồng bộ Google Sheet một chiều — CHỈ service ghi, agent không đụng tới =====
  enabled: false                 # bật sau khi đã tạo service account + share Sheet (xem CLAUDE.md)
  spreadsheet_id: ""             # lấy từ URL của Google Sheet, ví dụ .../d/<ĐÂY>/edit
```

Trong `.env.example`, thêm dòng:

```
GOOGLE_SERVICE_ACCOUNT_JSON=
```

Trong `pyproject.toml`, thêm `"gspread>=6.0",` vào mảng `dependencies`. Chạy `uv sync`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_config.py -v`
Kỳ vọng: PASS (toàn bộ test cũ + test mới)

- [ ] **Bước 5: Commit**

```bash
git add shared/config.py config/config.yaml .env.example pyproject.toml uv.lock tests/test_config.py
git commit -m "feat: add Google Sheets config (enabled flag + spreadsheet_id)"
```

---

### Task 2: `fetch_ohlcv` hỗ trợ `since`

**File:**
- Sửa: `toolkit/binance_client.py`
- Test: `tests/test_binance_client.py`

**Interface:**
- Sửa: `fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int, since: int | None = None, now: datetime | None = None) -> pd.DataFrame`. Task 4 (`service/tracker.py`) gọi với `since=candle_ts*1000` để không bỏ sót nến nào kể từ lúc signal được tạo, bất kể tracker chạy trễ bao lâu.

- [ ] **Bước 1: Viết test thất bại**

```python
# thêm vào tests/test_binance_client.py

def test_fetch_ohlcv_passes_since_through_to_exchange():
    class RecordingExchange:
        def __init__(self):
            self.last_call = None
        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.last_call = {"symbol": symbol, "timeframe": timeframe, "since": since, "limit": limit}
            return []
    exchange = RecordingExchange()
    fetch_ohlcv(exchange, "BTC/USDT:USDT", "1h", limit=10, since=1_700_000_000_000)
    assert exchange.last_call["since"] == 1_700_000_000_000
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_binance_client.py -v`
Kỳ vọng: FAIL — `TypeError: fetch_ohlcv() got an unexpected keyword argument 'since'` (hàm thật chưa nhận tham số này), hoặc `AssertionError` nếu tham số bị bỏ qua không truyền tiếp.

- [ ] **Bước 3: Implement**

Thêm tham số `since: int | None = None` vào `fetch_ohlcv`, truyền tiếp: `exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=limit)`. Giữ nguyên toàn bộ logic lọc nến chưa đóng ở dưới — tham số mới chỉ ảnh hưởng tới nến nào được lấy về, không ảnh hưởng tới việc lọc nến chưa đóng.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_binance_client.py -v`
Kỳ vọng: PASS (toàn bộ test cũ + test mới — các lệnh gọi cũ không truyền `since` vẫn chạy đúng như trước vì có default `None`)

- [ ] **Bước 5: Commit**

```bash
git add toolkit/binance_client.py tests/test_binance_client.py
git commit -m "feat: fetch_ohlcv accepts since, so tracker never misses candles on a delayed run"
```

---

### Task 3: Mở rộng model + store để đóng signal

**File:**
- Sửa: `service/models.py`
- Sửa: `service/store.py`
- Test: `tests/test_store.py`

**Interface:**
- Sửa: `SignalRecord` thêm 2 cột `closed_at: datetime | None`, `outcome_rr: float | None`.
- Tạo ra: `SignalStore.close_signal(signal_id: int, status: str, outcome_rr: float, closed_at: datetime) -> None`; `SignalStore.list_all(status: str | None = None) -> list[SignalRecord]`. Task 4 gọi `close_signal`; Task 5 (`compute_stats`) và Task 6 (`sync_to_sheet`) gọi `list_all()`.

- [ ] **Bước 1: Viết test thất bại**

```python
# thêm vào tests/test_store.py

def test_close_signal_updates_status_rr_and_closed_at(store):
    saved = store.save(_payload())
    closed_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    store.close_signal(saved.id, "CLOSED_WIN", 1.5, closed_at)
    [record] = store.list_all()
    assert record.status == "CLOSED_WIN"
    assert record.outcome_rr == 1.5
    assert record.closed_at == closed_at

def test_list_all_includes_closed_and_active(store):
    a = store.save(_payload(candle_ts=1))
    b = store.save(_payload(candle_ts=2, symbol="ETH/USDT:USDT"))
    store.close_signal(a.id, "CLOSED_LOSS", -1.0, datetime(2026, 1, 1, tzinfo=timezone.utc))
    all_records = store.list_all()
    assert {r.id for r in all_records} == {a.id, b.id}
    assert len(store.list_all(status="ACTIVE")) == 1

def test_closed_at_is_timezone_aware_after_round_trip(store):
    # Cùng lớp lỗi với Task 12 của Phase 0 (SQLite làm mất tzinfo) — lần này
    # phải đúng ngay từ đầu cho cột closed_at mới thêm, không lặp lại lỗi.
    saved = store.save(_payload())
    store.close_signal(saved.id, "CLOSED_WIN", 1.0, datetime(2026, 1, 1, tzinfo=timezone.utc))
    [record] = store.list_all()
    assert record.closed_at.tzinfo is not None
```

Thêm `from datetime import datetime, timezone` vào đầu file test nếu chưa có.

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_store.py -v`
Kỳ vọng: FAIL — `AttributeError: 'SignalStore' object has no attribute 'close_signal'`

- [ ] **Bước 3: Implement**

Trong `service/models.py`, thêm vào `SignalRecord`: `closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)`, `outcome_rr: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)`.

Trong `service/store.py`: đổi tên `_normalize_created_at` thành `_normalize_datetimes` (chuẩn hoá cả hai field nếu có mặt và khác `None`), áp dụng ở mọi nơi đang gọi hàm cũ (`list_open`, `find_by_candle`). Thêm:

```python
def close_signal(self, signal_id: int, status: str, outcome_rr: float, closed_at: datetime) -> None:
    with Session(self._engine) as session:
        record = session.get(SignalRecord, signal_id)
        record.status = status
        record.outcome_rr = outcome_rr
        record.closed_at = closed_at
        session.commit()

def list_all(self, status: str | None = None) -> list[SignalRecord]:
    with Session(self._engine) as session:
        query = session.query(SignalRecord)
        if status is not None:
            query = query.filter(SignalRecord.status == status)
        records = query.all()
        session.expunge_all()
    return [self._normalize_datetimes(record) for record in records]
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_store.py -v`
Kỳ vọng: PASS (toàn bộ test cũ + test mới)

- [ ] **Bước 5: Commit**

```bash
git add service/models.py service/store.py tests/test_store.py
git commit -m "feat: close_signal + list_all, closed_at/outcome_rr columns"
```

---

### Task 4: Logic tracker (thuần) + CLI

**File:**
- Tạo: `service/tracker.py`
- Test: `tests/test_tracker.py`

**Interface:**
- Tiêu thụ: `service.store.{SignalStore, SignalRecord}` (Task 3); `toolkit.binance_client.fetch_ohlcv` (Task 2); `shared.config.AppConfig` (Task 1).
- Tạo ra: `Outcome` (dataclass frozen: `status: str, outcome_rr: float, closed_at: datetime`); `check_signal(record: SignalRecord, candles: pd.DataFrame, expire_after_bars: int) -> Outcome | None` (hàm thuần, không network/DB); `run_tracker(cfg: AppConfig, store: SignalStore, exchange) -> list[int]` (glue, trả về id các signal vừa đóng trong lần chạy này). Task 6 gọi `run_tracker` từ CLI của chính module này.

- [ ] **Bước 1: Viết test thất bại**

```python
# tests/test_tracker.py
from datetime import datetime, timezone
import pandas as pd
import pytest
from shared.schemas import Direction, SignalPayload
from service.store import SignalStore
from service.tracker import check_signal

def _record(store, **overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=100.0, stop_loss=95.0,
        take_profits=[110.0], rr=2.0, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return store.save(SignalPayload(**base))

def _candles(rows):
    # rows: list of (timestamp, high, low, close)
    return pd.DataFrame(rows, columns=["timestamp", "high", "low", "close"])

@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")

def test_tp_hit_closes_as_win(store):
    record = _record(store)
    candles = _candles([(1, 105.0, 99.0, 104.0), (2, 112.0, 103.0, 111.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN"
    assert outcome.outcome_rr == record.rr

def test_sl_hit_closes_as_loss(store):
    record = _record(store)
    candles = _candles([(1, 101.0, 94.0, 96.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_LOSS"
    assert outcome.outcome_rr == -1.0

def test_candle_touching_both_sl_and_tp_counts_as_loss(store):
    # Trọng tâm review: conservative — SL thắng khi cùng một nến chạm cả hai.
    record = _record(store)
    candles = _candles([(1, 115.0, 90.0, 100.0)])  # high vượt TP, low vượt SL, cùng 1 nến
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_LOSS"

def test_neither_hit_and_window_not_elapsed_stays_active(store):
    record = _record(store)
    candles = _candles([(1, 102.0, 98.0, 101.0)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome is None

def test_neither_hit_after_window_expires_with_mark_to_market_rr(store):
    record = _record(store)  # entry=100, stop_loss=95 -> risk=5
    candles = _candles([(i, 102.0, 98.0, 100.0) for i in range(1, 6)])  # 5 nến, giá đứng yên ở 100
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "EXPIRED"
    assert outcome.outcome_rr == pytest.approx(0.0)  # (100-100)/5 = 0

def test_single_take_profit_does_not_crash(store):
    # Trọng tâm review: take_profits chỉ có 1 phần tử (không có TP2).
    record = _record(store, take_profits=[108.0])
    candles = _candles([(1, 109.0, 99.0, 108.5)])
    outcome = check_signal(record, candles, expire_after_bars=5)
    assert outcome.status == "CLOSED_WIN"


def test_run_tracker_fetches_since_candle_ts_and_closes_in_store(store):
    # Trọng tâm review: tracker chạy trễ (cron trễ, VPS down một lúc) không
    # được bỏ sót nến — run_tracker phải gọi fetch_ohlcv với since đúng bằng
    # candle_ts (tính bằng mili-giây), không phải chỉ lấy N nến gần nhất kể
    # từ "bây giờ". Test này cũng là test duy nhất cho run_tracker — check_signal
    # ở các test trên chỉ test logic thuần, không test đường dây glue thật.
    from service.tracker import run_tracker
    from shared.config import load_config

    record = _record(store, candle_ts=1_700_000_000, stop_loss=95.0, take_profits=[110.0])

    class RecordingExchange:
        def __init__(self):
            self.last_call = None

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.last_call = {"symbol": symbol, "timeframe": timeframe, "since": since, "limit": limit}
            # Một nến chạm SL (low=94 <= stop_loss=95), timestamp (ms) >= since.
            # Cột đúng thứ tự [timestamp, open, high, low, close, volume].
            return [[since + 3_600_000, 101.0, 101.0, 94.0, 96.0, 10.0]]

    exchange = RecordingExchange()
    cfg = load_config("config/config.yaml")
    closed_ids = run_tracker(cfg, store, exchange)

    assert exchange.last_call["since"] == 1_700_000_000 * 1000
    assert closed_ids == [record.id]
    [updated] = store.list_all()
    assert updated.status == "CLOSED_LOSS"
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_tracker.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service.tracker'`

- [ ] **Bước 3: Implement `check_signal` và `run_tracker`**

`check_signal`: `risk = abs(record.entry - record.stop_loss)`; `final_tp = record.take_profits[-1]`; duyệt `candles` theo đúng thứ tự (đã sắp xếp theo thời gian tăng dần — caller đảm bảo điều này qua `fetch_ohlcv`), với mỗi nến: `LONG`: `sl_hit = low <= stop_loss`, `tp_hit = high >= final_tp`; `SHORT`: đối xứng (`sl_hit = high >= stop_loss`, `tp_hit = low <= final_tp`). Nếu `sl_hit` → trả `Outcome("CLOSED_LOSS", -1.0, candle.timestamp)` ngay (kiểm `sl_hit` **trước** `tp_hit` trong cùng một nến — đây là điểm conservative). Nếu không `sl_hit` nhưng `tp_hit` → trả `Outcome("CLOSED_WIN", record.rr, candle.timestamp)`. Nếu duyệt hết mà không nến nào khớp: nếu `len(candles) >= expire_after_bars` → tính `mtm_rr = (candles.iloc[-1].close - record.entry) / risk` (LONG) hoặc đối xứng (SHORT), trả `Outcome("EXPIRED", mtm_rr, candles.iloc[-1].timestamp)`; ngược lại trả `None` (còn ACTIVE, chưa đủ nến).

`run_tracker(cfg, store, exchange)`: với mỗi `record` trong `store.list_open()`, lấy preset đang chạy (`cfg.timeframes.presets[cfg.timeframes.active]`), gọi `fetch_ohlcv(exchange, record.symbol, preset.ltf, limit=cfg.signals.expire_after_bars + 5, since=record.candle_ts * 1000)`. Kết quả `candles["timestamp"]` là `pandas.Timestamp` có tzinfo (do `fetch_ohlcv` tự convert), còn `record.candle_ts` là số nguyên epoch-giây — **so sánh khác kiểu sẽ luôn sai**, nên lọc bằng một mốc cùng kiểu: `candle_ts_aware = pd.Timestamp(record.candle_ts, unit="s", tz="UTC")`, rồi `candles = candles[candles["timestamp"] >= candle_ts_aware]` (phòng trường hợp sàn trả thêm vài nến trước `since`). Gọi `check_signal(record, candles, cfg.signals.expire_after_bars)`. Nếu kết quả khác `None`, gọi `store.close_signal(record.id, outcome.status, outcome.outcome_rr, outcome.closed_at)`. Trả về danh sách id các signal vừa đóng.

Thêm CLI: `if __name__ == "__main__":` — load `AppConfig`, tạo `SignalStore(os.environ["DATABASE_URL"])`, tạo exchange qua `toolkit.binance_client.make_exchange()`, gọi `run_tracker`, in ra số signal vừa đóng. (Phần gọi `sheets_sync` sẽ thêm ở Task 6 — chưa thêm ở bước này.)

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_tracker.py -v`
Kỳ vọng: PASS (6 test)

- [ ] **Bước 5: Commit**

```bash
git add service/tracker.py tests/test_tracker.py
git commit -m "feat: outcome tracker (CLOSED_WIN/CLOSED_LOSS/EXPIRED, conservative tie-break)"
```

---

### Task 5: Tính thống kê + `GET /stats`

**File:**
- Tạo: `service/stats.py`
- Sửa: `service/app.py`
- Test: `tests/test_stats.py`
- Sửa: `tests/test_app.py`

**Interface:**
- Tiêu thụ: `service.store.SignalRecord` (Task 3, chỉ đọc field).
- Tạo ra: `compute_stats(records: list[SignalRecord]) -> dict` (hàm thuần). `service/app.py` thêm route `GET /stats` (có `require_api_token`) gọi `compute_stats(store.list_all())`. Đây là nơi agent đọc lại hiệu quả quá khứ ở các phase sau.

- [ ] **Bước 1: Viết test thất bại**

```python
# tests/test_stats.py
from dataclasses import dataclass
from service.stats import compute_stats

@dataclass
class _FakeRecord:
    status: str
    outcome_rr: float | None
    method: str = "trend-pullback"

def test_empty_records_does_not_crash():
    stats = compute_stats([])
    assert stats["closed"] == 0
    assert stats["win_rate"] is None

def test_all_active_no_closed_yet():
    records = [_FakeRecord(status="ACTIVE", outcome_rr=None) for _ in range(3)]
    stats = compute_stats(records)
    assert stats["active"] == 3
    assert stats["closed"] == 0
    assert stats["win_rate"] is None

def test_win_rate_and_rr_averages():
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0),
        _FakeRecord(status="CLOSED_WIN", outcome_rr=1.5),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0),
    ]
    stats = compute_stats(records)
    assert stats["wins"] == 2
    assert stats["losses"] == 1
    assert stats["win_rate"] == pytest.approx(2 / 3)
    assert stats["avg_win_rr"] == pytest.approx(1.75)
    assert stats["avg_loss_rr"] == pytest.approx(-1.0)

def test_breakdown_by_method():
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0, method="trend-pullback"),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, method="trend-pullback"),
        _FakeRecord(status="CLOSED_WIN", outcome_rr=1.5, method="breakout-retest"),
    ]
    stats = compute_stats(records)
    assert stats["by_method"]["trend-pullback"]["win_rate"] == pytest.approx(0.5)
    assert stats["by_method"]["breakout-retest"]["win_rate"] == pytest.approx(1.0)
```

Thêm `import pytest` ở đầu file (cho `pytest.approx`).

```python
# thêm vào tests/test_app.py

def test_get_stats_requires_auth(client):
    response = client.get("/stats")
    assert response.status_code == 401

def test_get_stats_with_valid_auth_succeeds(client):
    response = client.get("/stats", headers=AUTH)
    assert response.status_code == 200
    assert "win_rate" in response.json()
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_stats.py tests/test_app.py -v`
Kỳ vọng: FAIL — `ModuleNotFoundError: No module named 'service.stats'` (và/hoặc `404` cho `/stats` chưa tồn tại)

- [ ] **Bước 3: Implement**

`service/stats.py::compute_stats`: chia `records` thành `active` (`status == "ACTIVE"`), `closed` (`status in ("CLOSED_WIN", "CLOSED_LOSS")`), `wins`, `losses`, `expired` (`status == "EXPIRED"`). `win_rate = len(wins) / len(closed) if closed else None`. `avg_win_rr`/`avg_loss_rr` tương tự, `None` nếu rỗng. `expectancy_rr = win_rate * avg_win_rr + (1 - win_rate) * avg_loss_rr` nếu cả ba giá trị đều có, ngược lại `None`. `by_method`: dict từ `method` → `{wins, losses, win_rate}`, duyệt qua `closed` records, `win_rate` trong mỗi method `None` nếu method đó chưa có closed nào.

`service/app.py`: import `compute_stats` từ `service.stats`, thêm route:

```python
@app.get("/stats", dependencies=[Depends(require_api_token)])
def get_stats(store: SignalStore = Depends(get_store)):
    return compute_stats(store.list_all())
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_stats.py tests/test_app.py -v`
Kỳ vọng: PASS (toàn bộ)

- [ ] **Bước 5: Commit**

```bash
git add service/stats.py service/app.py tests/test_stats.py tests/test_app.py
git commit -m "feat: compute_stats + GET /stats endpoint for the agent to read back performance"
```

---

### Task 6: Đồng bộ Google Sheet

**File:**
- Tạo: `service/sheets_sync.py`
- Sửa: `service/tracker.py` (gọi sync ở cuối CLI)
- Test: `tests/test_sheets_sync.py`

**Interface:**
- Tiêu thụ: `service.store.SignalRecord` (Task 3); kết quả của `service.stats.compute_stats` (Task 5).
- Tạo ra: `sync_to_sheet(spreadsheet_id: str, records: list[SignalRecord], stats: dict, client=None) -> None`. CLI của `service/tracker.py` gọi hàm này sau khi `run_tracker` xong, chỉ khi `cfg.sheets.enabled`.

- [ ] **Bước 1: Viết test thất bại**

```python
# tests/test_sheets_sync.py
from dataclasses import dataclass, field
from service.sheets_sync import sync_to_sheet

@dataclass
class _FakeRecord:
    id: int = 1
    symbol: str = "BTC/USDT:USDT"
    direction: str = "LONG"
    entry: float = 100.0
    stop_loss: float = 95.0
    take_profits: list = field(default_factory=lambda: [110.0])
    rr: float = 2.0
    confidence: float = 0.7
    method: str = "trend-pullback"
    status: str = "CLOSED_WIN"
    outcome_rr: float | None = 2.0

class _FakeWorksheet:
    def __init__(self):
        self.updated_rows = None
    def clear(self):
        self.updated_rows = None
    def update(self, rows):
        self.updated_rows = rows

class _FakeSpreadsheet:
    def __init__(self):
        self.worksheets = {"Signals": _FakeWorksheet(), "Summary": _FakeWorksheet()}
    def worksheet(self, title):
        return self.worksheets[title]

class _FakeClient:
    def __init__(self):
        self.opened = _FakeSpreadsheet()
    def open_by_key(self, spreadsheet_id):
        self.spreadsheet_id = spreadsheet_id
        return self.opened

def test_sync_writes_signals_and_summary_tabs():
    client = _FakeClient()
    stats = {"win_rate": 0.5, "closed": 2, "wins": 1, "losses": 1}
    sync_to_sheet("sheet-123", [_FakeRecord()], stats, client=client)
    assert client.spreadsheet_id == "sheet-123"
    signals_rows = client.opened.worksheets["Signals"].updated_rows
    assert signals_rows[0][0] == "id"  # header row
    assert "BTC/USDT:USDT" in signals_rows[1]
    summary_rows = client.opened.worksheets["Summary"].updated_rows
    assert any(row[0] == "win_rate" for row in summary_rows)
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_sheets_sync.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service.sheets_sync'`

- [ ] **Bước 3: Implement**

`sync_to_sheet(spreadsheet_id, records, stats, client=None)`: nếu `client is None`, tạo qua `gspread.service_account_from_dict(json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]))`. Mở sheet: `sh = client.open_by_key(spreadsheet_id)`. Lấy tab `"Signals"` (nếu không tồn tại thì tạo bằng `sh.add_worksheet(title="Signals", rows=1000, cols=20)` — bọc trong `try/except gspread.WorksheetNotFound` quanh `sh.worksheet("Signals")`), `.clear()`, rồi `.update([header] + rows)` với `header = ["id", "symbol", "direction", "entry", "stop_loss", "take_profits", "rr", "confidence", "method", "status", "outcome_rr"]` và mỗi dòng lấy đúng field đó từ từng record (ép kiểu string cho `take_profits` vì nó là list). Lấy tab `"Summary"` tương tự, `.update()` với mỗi dòng là `[key, value]` cho các key không phải dict trong `stats` (bỏ qua `by_method` — phần dict lồng nhau, không ghi phẳng ra Sheet ở bước này).

Trong `service/tracker.py`, cuối khối `if __name__ == "__main__":`, thêm:

```python
if app_cfg.sheets.enabled:
    try:
        from service.sheets_sync import sync_to_sheet
        from service.stats import compute_stats
        all_records = store.list_all()
        sync_to_sheet(app_cfg.sheets.spreadsheet_id, all_records, compute_stats(all_records))
    except Exception as exc:
        logger.error("Google Sheets sync failed: {}", exc)
```

(dùng `from loguru import logger`, đã có sẵn trong dependency — import thêm ở đầu file nếu chưa có). Khối `try/except` này đúng tinh thần Ràng buộc chung: lỗi Sheet không được làm tracker thất bại sau khi DB đã cập nhật xong.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_sheets_sync.py -v`
Kỳ vọng: PASS

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add service/sheets_sync.py service/tracker.py tests/test_sheets_sync.py
git commit -m "feat: one-way sync of signals + stats to Google Sheets, sync failure never blocks the tracker"
```

---

### Task 7: Cập nhật tài liệu + verify end-to-end

**File:**
- Sửa: `CLAUDE.md`

**Interface:**
- Không có — Task này chỉ cập nhật tài liệu và chạy verify thủ công, không tạo interface nào cho Task khác.

- [ ] **Bước 1: Cập nhật mục "Giới hạn đã biết của Phase 0" trong `CLAUDE.md`**

Xoá gạch đầu dòng "Signal không bao giờ tự đóng..." (không còn đúng — `service/tracker.py` giờ đã đóng signal). Nếu mục này chỉ còn lại gạch đầu dòng về 3 config field bị chặn (`require_htf_trend`, `universe.mode`, `require_sl_side_check`), đổi tiêu đề mục cho khớp (ví dụ "Config field chưa triển khai" thay vì nhắc tới "Phase 0" như một giới hạn tổng quát, vì phase này đã vượt qua Phase 0).

- [ ] **Bước 2: Thêm command mới vào mục "Commands"**

```bash
uv run python -m service.tracker     # chạy 1 lần: đóng signal đã chạm SL/TP/hết hạn, sync Sheet nếu bật
# Trên VPS thật, đặt cron: */5 * * * * cd /path/to/repo && uv run python -m service.tracker >> tracker.log 2>&1
```

Và nêu `GET /stats` cạnh `GET /signals` trong phần mô tả API.

- [ ] **Bước 3: Thêm ghi chú setup Google Sheet (việc thủ công, không tự động hoá được)**

Thêm một đoạn ngắn: để bật đồng bộ Sheet, cần (1) tạo một Google Cloud service account, tải file JSON key; (2) dán nội dung JSON đó (một dòng) vào `GOOGLE_SERVICE_ACCOUNT_JSON` trong `.env`; (3) tạo một Google Sheet, share quyền Editor cho email của service account (dạng `...@...iam.gserviceaccount.com`, có trong file JSON); (4) lấy `spreadsheet_id` từ URL của Sheet, điền vào `config/config.yaml` và đặt `sheets.enabled: true`.

- [ ] **Bước 4: Verify end-to-end bằng tay (không cần Google Sheet thật)**

```bash
uv run pytest -v
# Kỳ vọng: toàn bộ test pass (suite Phase 0 cũ + mọi test mới của plan này).

uv run python -c "
from service.store import SignalStore
from shared.schemas import Direction, SignalPayload
from datetime import datetime, timezone
store = SignalStore('sqlite:///tmp_verify.db')
store.save(SignalPayload(symbol='BTC/USDT:USDT', direction=Direction.LONG, entry=100.0,
    stop_loss=95.0, take_profits=[110.0], rr=2.0, confidence=0.7, reasons=['verify'],
    method='trend-pullback', htf='4h', ltf='1h', candle_ts=int(datetime.now(timezone.utc).timestamp())))
print('đã tạo 1 signal ACTIVE để verify thủ công')
"
DATABASE_URL=sqlite:///tmp_verify.db uv run python -m service.tracker
# Kỳ vọng: chạy xong không lỗi, in ra "closed 0 signal(s)" (vì nến signal_vừa tạo chưa đủ
# expire_after_bars và giá thật trên Binance khó chạm đúng SL/TP giả định ở trên — đây là
# kiểm tra tracker CHẠY ĐƯỢC qua mạng thật, không phải kiểm tra logic đóng signal, logic đó
# đã có test ở Task 4).
rm tmp_verify.db
```

- [ ] **Bước 5: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: document tracker cron + Google Sheets manual setup, remove stale Phase 0 limitation note"
```

---

## Tiêu chí hoàn thành của plan này

`uv run pytest` pass toàn bộ (suite cũ + test mới của Task 1-6). Một signal `ACTIVE` chạm SL hoặc TP (hoặc hết hạn theo `expire_after_bars`) được `service/tracker.py` tự động đóng đúng trạng thái, đúng `outcome_rr`, dùng quy tắc conservative khi một nến chạm cả hai. `GET /stats` trả về winrate/RR trung bình/breakdown theo method, có auth như `GET /signals`. Đồng bộ Google Sheet chạy một chiều từ service, lỗi của nó không làm tracker thất bại; agent không có đường nào chạm tới credential hay API của Sheet — nó đọc lại hiệu quả qua `GET /stats`. `CLAUDE.md` không còn nói sai rằng signal không bao giờ tự đóng.

Việc dashboard HTML ở Phase 5 gốc được coi là thay thế xong bởi Google Sheet — không cần làm lại.
