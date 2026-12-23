# Real Signal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ghi lại, theo dõi và tính `net_r` cho lệnh trader tự đặt trên Binance, điều khiển bằng nút và tin nhắn Telegram.

**Architecture:** Container `bot` long-poll Telegram và chỉ gọi HTTP tới service. Service giữ mọi luật và lưu lệnh real ở bảng riêng, trỏ về `signals.id`. `service.real_tracker` chạy cron mỗi phút, chấm bằng cùng lõi `walk_r` với tín hiệu, trên nến 1 phút.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2 + SQLite, httpx, ccxt (dữ liệu công khai), pytest + respx. Không thêm dependency.

**Spec:** `docs/superpowers/specs/2026-12-23-real-signal-design.md`

## Global Constraints

- Không API key sàn, không code đặt/huỷ lệnh. Không dựng sẵn interface cho hướng B/C.
- Signal gốc không đổi entry/SL/TP/kết quả vì lệnh real; chỉ thêm `fee_r`, `funding_r`, `net_r` của chính nó.
- `walk_r` không có `overrides` phải cho kết quả y như trước. Không sửa assertion của test hiện có để cho qua.
- Phí: maker `0.02`%, taker `0.05`%. Chờ: `real.pending_hours: 4`, sweep và breakout `1`. `max_edit_distance_pct: 15`, `trail_notify_r: 0.25`. Rủi ro mặc định `risk.risk_per_trade_usd`.
- Tin nhắn tiếng Việt đơn giản, giữ nhãn Entry, SL, TP, Volume; giờ Việt Nam (UTC+7). Code và docstring tiếng Anh.
- Agent không có tool đọc dữ liệu real. Bot không mở DB, không gọi LLM.
- Mọi test không chạm mạng. Sau mỗi task chạy `uv run pytest -q`: tất cả phải qua. Commit kết thúc bằng `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- Làm trên nhánh `feat/real-signal`; không push, không deploy.

**Chi tiết chốt thêm so với spec** (không đổi hành vi trader thấy, trừ mục đầu):
- Ngưỡng 15% áp cho entry và SL; TP dùng `max_tp_distance_pct: 50`, vì TP của altcoin có thể xa hơn 15%.
- Bỏ endpoint `/keep`: mỗi lời nhắc chỉ gửi một lần, nên `Giữ tiếp` chỉ cần gỡ nút.
- Thêm `POST /telegram-messages` để bot đăng ký tin nó gửi; thêm cột `exits`, `exit_price`, `notified`.
- Nút chỉ hiện khi `real.enabled` **và** có `TELEGRAM_OWNER_ID`, tránh nút chết khi bot chưa chạy.

## Review Focus

1. Coin giá rất nhỏ (`entry 0.00001234`) phải đọc đúng; `entry 68,500` phải bị từ chối, không thành 68.5 (Task 7).
2. Trả lời tin bằng câu thường ("ok vào đi") phải nhận hướng dẫn, lệnh không đổi (Task 7).
3. VPS tắt nhiều giờ: lượt đầu phải tải nhiều trang nến và xử lý cả khớp lẫn đóng đúng thứ tự (Task 6).
4. Một coin lỗi dữ liệu hoặc bị huỷ niêm yết không được làm kẹt các lệnh real khác (Task 6).
5. Bấm nút trên tin rất cũ: Telegram từ chối `answerCallbackQuery`, nhưng thao tác vẫn chạy và vòng lặp bot không chết (Task 7).

## File Structure

| File | Trách nhiệm |
|---|---|
| `service/costs.py` (mới) | Phí, funding, `net_r`; CLI tính lại tín hiệu cũ |
| `service/real_models.py` (mới) | Bảng `real_trades`, `telegram_messages` |
| `service/real_store.py` (mới) | Đọc/ghi hai bảng đó, khoá `version` |
| `service/real_trades.py` (mới) | Luật trạng thái, hàm thuần |
| `service/real_messages.py` (mới) | Chữ và nút của tin real |
| `service/real_api.py` (mới) | `APIRouter`, để `app.py` không phình thêm |
| `service/real_tracker.py` (mới) | Khớp, huỷ, theo dõi, đóng |
| `service/real_stats.py` (mới) | Thống kê real và ba nhóm lựa chọn |
| `bot/{parse,api,handlers,main}.py` (mới) | Đọc tin, gọi service, xử lý update, vòng lặp |
| Sửa | `shared/config.py`, `config/config.yaml`, `toolkit/binance_client.py`, `service/{management,models,store,stats,tracker,telegram,app,sheets_sync}.py`, `scripts/monitor.py`, `service/docker-compose.yml`, `deploy/provision.sh`, `.env.example`, tài liệu |

---

### Task 1: `net_r` cho tín hiệu

**Files:**
- Create: `service/costs.py`
- Modify: `shared/config.py` (thêm `CostsConfig`), `config/config.yaml`, `service/models.py` (chỉ `SignalRecord`), `service/store.py`, `service/tracker.py` (`__main__`), `service/stats.py`, `service/sheets_sync.py`
- Test: `tests/test_costs.py`, `tests/test_store.py`, `tests/test_stats.py`

**Interfaces — Produces:**
```python
# shared/config.py
class CostsConfig(BaseModel): maker_pct: float = 0.02; taker_pct: float = 0.05   # ge=0; AppConfig.costs

# service/costs.py
@dataclass(frozen=True)
class Leg: price: float; fraction: float; at: datetime
@dataclass(frozen=True)
class FundingPoint: at: datetime; rate: float; mark_price: float | None
@dataclass(frozen=True)
class Costs: fee_r: float; funding_r: float; net_r: float
def fee_r(entry: float, risk: float, legs: list[Leg], entry_pct: float, exit_pct: float) -> float
def funding_r(direction: str, entry: float, risk: float, opened_at: datetime, legs: list[Leg], points: list[FundingPoint]) -> float
def final_leg(direction: str, entry: float, risk: float, taken: list[Leg], gross_r: float, closed_at: datetime) -> Leg | None
def costs(direction, entry, stop, opened_at, legs, gross_r, points, entry_pct, exit_pct) -> Costs
def fetch_funding(exchange, symbol: str, start: datetime, end: datetime) -> list[FundingPoint]
def fill_signal_costs(store: SignalStore, exchange, cfg, since: datetime | None, dry_run: bool = False) -> int
# service/store.py
SignalStore.list_missing_costs(since: datetime | None) -> list[SignalRecord]
SignalStore.set_costs(signal_id: int, fee_r: float, funding_r: float, net_r: float) -> None
```

- [ ] **Step 1: Viết test hỏng** trong `tests/test_costs.py`

```python
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
h = lambda n: T0 + timedelta(hours=n)

def test_fee_maker_in_taker_out():
    assert fee_r(100, 2, [Leg(104, 1.0, h(1))], 0.02, 0.05) == pytest.approx(0.036)

def test_fee_two_exits():
    legs = [Leg(104, 0.4, h(1)), Leg(108, 0.6, h(10))]
    assert fee_r(100, 2, legs, 0.05, 0.05) == pytest.approx(0.0516)

def test_funding_only_on_what_is_still_open_and_signed_by_side():
    legs = [Leg(104, 0.4, h(1)), Leg(108, 0.6, h(10))]
    pts = [FundingPoint(h(8), 0.0001, 105.0)]
    assert funding_r("LONG", 100, 2, T0, legs, pts) == pytest.approx(0.00315)
    assert funding_r("SHORT", 100, 2, T0, legs, pts) == pytest.approx(-0.00315)

def test_funding_outside_the_trade_or_without_mark_price():
    legs = [Leg(104, 1.0, h(10))]
    assert funding_r("LONG", 100, 2, T0, legs, [FundingPoint(T0, 0.0001, 100), FundingPoint(h(11), 0.0001, 100)]) == 0
    assert funding_r("LONG", 100, 2, T0, legs, [FundingPoint(h(8), 0.0001, None)]) == pytest.approx(0.005)  # entry price

def test_final_leg_comes_from_gross_r():
    leg = final_leg("LONG", 100, 2, [Leg(104, 0.4, h(1))], gross_r=0.8, closed_at=h(5))
    assert (leg.price, leg.fraction) == (pytest.approx(100), pytest.approx(0.6))
    assert final_leg("LONG", 100, 2, [Leg(104, 1.0, h(1))], 2.0, h(1)) is None

def test_net_is_gross_minus_costs():
    c = costs("LONG", 100, 98, T0, [Leg(104, 1.0, h(10))], 2.0, [FundingPoint(h(8), 0.0001, 100)], 0.02, 0.05)
    assert c.net_r == pytest.approx(2.0 - 0.036 - 0.005)

def test_failed_funding_leaves_net_empty_then_a_later_run_fills_it(store): ...
    # exchange.fetch_funding_rate_history raises -> fill_signal_costs returns 0, net_r is None, status/outcome_rr unchanged
    # exchange works -> returns 1, net_r set

def test_dry_run_writes_nothing(store): ...
    # returns 1, net_r still None
```
Hai test cuối dựng signal bằng `store.save` rồi `store.close_signal(..., "CLOSED_WIN", 2.0, ...)`. Trong `test_store.py`: DB cũ thiếu ba cột mới vẫn mở được và mọi datetime đọc ra (`created_at`, `closed_at`, `price_at`, `tp1_hit_at`, `be_hit_at`) đều có tz UTC. Trong `test_stats.py`: `total_net_r` cộng các `net_r` khác None và `net_count` là số lệnh có `net_r`.

- [ ] **Step 2: Chạy** `uv run pytest tests/test_costs.py -q` → FAIL, `No module named 'service.costs'`.
- [ ] **Step 3: Viết `service/costs.py`.** Khoảng tính funding là `(opened_at, leg.at]`; phần còn mở tại một mốc = tổng `fraction` của các leg có `at >=` mốc đó. `fetch_funding` đọc `markPrice` từ `info`, rỗng → `None`; tải tiếp theo trang nếu trả đủ `limit`.
- [ ] **Step 4: Cột, store, stats.** Ba cột Float cho phép trống trên `SignalRecord`. `_normalize_datetimes` áp cho mọi cột `DateTime` của record. Leg của tín hiệu: `plan.exits[:partials_hit]` (NULL → dùng luật của `telegram._taken`); lần chốt đầu tại `tp1_hit_at`, các lần sau tính tại `closed_at`; vào lệnh tính taker.
- [ ] **Step 5: Nối vào tracker.** Cuối `__main__` của `service/tracker.py`, sau shadow, trong `try` riêng: `fill_signal_costs(store, exchange, cfg, since=now − 7 ngày)`. Không nằm trong đường đóng lệnh. CLI: `python -m service.costs [--dry-run]` chạy với `since=None`.
- [ ] **Step 6: Sheet.** Thêm cột `net_r` vào `Signals` ngay sau cột outcome RR; `Summary` tự có `total_net_r`, `net_count`.
- [ ] **Step 7:** `uv run pytest -q` → qua hết. Commit `feat: net R after fees and funding for signals`.

---

### Task 2: Nến 1 phút theo trang và `walk_r` có thay đổi giữa chừng

**Files:** Modify `toolkit/binance_client.py`, `service/management.py` · Test `tests/test_binance_client.py`, `tests/test_management.py`

**Interfaces — Produces:**
```python
# toolkit/binance_client.py  ("1m" added to _TIMEFRAME_MS)
def fetch_ohlcv_range(exchange, symbol: str, timeframe: str, since_ms: int, until_ms: int, include_open: bool = False, now: datetime | None = None) -> pd.DataFrame
# service/management.py
@dataclass(frozen=True)
class Override: stop: float | None = None; exits: tuple[tuple[float, float], ...] | None = None; final: float | None = None  # R units
def walk_r(..., overrides: dict[int, Override] | None = None) -> PathResult
```

- [ ] **Step 1: Test hỏng**

```python
def test_range_pages_past_the_1000_row_cap():
    # fake exchange returns at most 1000 rows from `since`; ask for 2500 minutes
    df = fetch_ohlcv_range(ex, "SOL/USDT:USDT", "1m", 0, 2500 * 60_000, now=LATER)
    assert len(df) == 2500 and df["timestamp"].is_unique and df["timestamp"].is_monotonic_increasing

def test_range_stops_when_the_exchange_returns_nothing(): ...   # empty page -> returns, no endless loop

P = PlanR(exits=(), final=2.0, stop_to_entry=True, lock=None, trail=False, invalidation=None)
def test_override_moves_the_stop_from_its_bar_on():
    fav, adv, cl = [0.5, 0.6, 0.5], [0.0, 0.0, -0.2], [0.3, 0.4, 0.0]
    assert walk_r(P, fav, adv, cl).event is None
    res = walk_r(P, fav, adv, cl, overrides={2: Override(stop=0.1)})
    assert (res.event, res.at, res.r) == ("STOP", 2, pytest.approx(0.1))

def test_override_can_widen_the_stop():
    res = walk_r(P, [0.1, 0.1], [0.0, -1.2], [0, -1.1], overrides={1: Override(stop=-1.5)})
    assert res.event is None

def test_override_replaces_the_remaining_exits():
    # exits ((1.0, 0.4),), final 3.0; bar 0 fav 1.0; bar 1 override exits=(), final=2.0, fav 2.0
    assert res.r == pytest.approx(0.4 * 1.0 + 0.6 * 2.0)
```
- [ ] **Step 2:** chạy hai file test → FAIL (`fetch_ohlcv_range`, `Override` chưa có).
- [ ] **Step 3: Viết code.** Mỗi trang `limit=1000`, trang sau bắt đầu ở nến cuối + 1 khung; khoảng là `[since_ms, until_ms)`. Override áp ở **đầu** nến `j`, trước khi xét SL. `exits is not None` thay toàn bộ danh sách chờ và cả `final` (`final=None` = để chạy); `fraction` tính trên cả vị thế.
- [ ] **Step 4:** `uv run pytest -q` → qua hết. Commit `feat: paged candles and mid-trade edits in walk_r`.

---

### Task 3: Bảng và store

**Files:** Create `service/real_models.py`, `service/real_store.py` · Modify `service/store.py` · Test `tests/test_real_store.py`

**Interfaces — Produces:**
```python
class RealTradeRecord(Base): __tablename__ = "real_trades"
# id, signal_id, status, symbol, direction, method, ltf, entry, stop_loss, take_profits(JSON), risk_usd, qty,
# created_at, expires_at, fill_scan_from, filled_at, fill_price, fill_source, initial_stop, management(JSON),
# edits(JSON list), exits(JSON list of {price, fraction, at, label}), partials_hit, mfe_r, mae_r, closed_at,
# exit_price, close_reason, cancel_reason, gross_r, fee_r, funding_r, net_r, notified(JSON dict), version(Integer, default 1)
class TelegramMessageRecord(Base): __tablename__ = "telegram_messages"  # (chat_id, message_id) PK; signal_id, real_trade_id nullable

class ActiveTradeExists(Exception): ...
class RealTradeStore:
    def __init__(self, engine)                       # SignalStore.engine property
    def create(self, **values) -> RealTradeRecord    # raises ActiveTradeExists
    def get(self, trade_id: int) -> RealTradeRecord | None
    def active_for(self, signal_id: int) -> RealTradeRecord | None
    def list(self, statuses: tuple[str, ...] | None = None) -> list[RealTradeRecord]
    def update(self, trade_id: int, expected_version: int, **values) -> RealTradeRecord | None  # None = changed meanwhile
    def link_message(self, chat_id: str, message_id: int, signal_id: int | None = None, real_trade_id: int | None = None) -> None
    def find_message(self, chat_id: str, message_id: int) -> tuple[int | None, int | None]  # (signal_id, real_trade_id)
```
`status`: `SKIPPED | PENDING | OPEN | CLOSED | CANCELLED`. `cancel_reason`: `TIMEOUT | TP_BEFORE_FILL | USER`. `close_reason`: `STOP | TP | USER`.

- [ ] **Step 1: Test hỏng**: `test_second_active_trade_on_a_signal_is_refused`; `test_new_trade_allowed_after_cancel` (hai dòng cùng `signal_id`); `test_reopening_a_cancelled_trade_while_another_is_active_is_refused` (`update` ném `ActiveTradeExists`); `test_stale_version_writes_nothing` (update lần hai với version cũ → `None`, giá trị không đổi); `test_version_increments`; `test_datetimes_come_back_aware`; `test_find_message_falls_back_to_the_signal_message_id`; `test_wal_is_on` (`PRAGMA journal_mode` == `wal`); `test_old_database_gains_the_new_tables`.
- [ ] **Step 2:** `uv run pytest tests/test_real_store.py -q` → FAIL.
- [ ] **Step 3: Viết code.** Index: `Index("uq_real_active_signal", "signal_id", unique=True, sqlite_where=text("status IN ('PENDING','OPEN')"))`. `update` là một câu `UPDATE ... WHERE id AND version`, tăng `version`. `store.py` import `real_models` để `create_all` thấy bảng. WAL bật bằng event `connect` của engine, chỉ với SQLite; `busy_timeout` giữ 5000.
- [ ] **Step 4:** `uv run pytest -q` → qua hết. Commit `feat: tables for real trades`.

---

### Task 4: Luật của lệnh real

**Files:** Create `service/real_trades.py` · Modify `shared/config.py`, `config/config.yaml` · Test `tests/test_real_trades.py`, `tests/test_config.py`

**Interfaces — Consumes:** Task 1 `costs`, Task 2 `Override`, Task 3 record. **Produces:** hàm thuần, trả về dict giá trị cần ghi.
```python
# shared/config.py
class RealConfig(BaseModel): enabled: bool = False; pending_hours: float = 4; max_edit_distance_pct: float = 15; max_tp_distance_pct: float = 50; trail_notify_r: float = 0.25
MethodSettings.real_pending_hours: float | None = None ; ResolvedMethod.real_pending_hours: float

# service/real_trades.py
class RealTradeError(Exception): code: str; message: str      # message: Vietnamese, shown to the trader
@dataclass(frozen=True)
class Edit: entry=None; stop_loss=None; take_profits=None; risk_usd=None; fill_price=None; exit_price=None
def new_trade(signal, edit: Edit, price: float, cfg, now: datetime) -> dict
def skipped(signal, now: datetime) -> dict
def confirm_fill(trade, price: float, at: datetime, source: str, cfg, signal) -> dict
def unfill(trade, now: datetime) -> dict
def cancel(trade, reason: str, now: datetime) -> dict
def edit_trade(trade, edit: Edit, price: float, cfg, signal, now: datetime) -> dict
def close(trade, exit_price: float, reason: str, at: datetime) -> dict      # gross_r; clears fee_r/funding_r/net_r
def warnings(trade, cfg) -> list[str]
```
Mã lỗi: `signal_closed`, `wrong_state`, `invalid_sl_side`, `invalid_take_profit_side`, `too_far_from_price`, `nothing_to_change`.

- [ ] **Step 1: Test hỏng.** Tín hiệu mẫu LONG 100 / SL 98 / TP [104, 108], method `trend-pullback`, giá 101, rủi ro $20.

```python
def test_enter_copies_the_signal_and_waits():
    v = new_trade(sig, Edit(), 101, cfg, NOW)
    assert v["status"] == "PENDING" and v["qty"] == 10 and v["expires_at"] == NOW + timedelta(hours=4)

def test_enter_at_a_better_market_price_fills_now():
    v = new_trade(sig, Edit(), 99.5, cfg, NOW)
    assert (v["status"], v["fill_price"], v["fill_source"]) == ("OPEN", 99.5, "market")

def test_price_already_past_the_stop_is_refused():        # price 97.9
    assert err.code == "invalid_sl_side"

def test_one_r_is_fixed_at_the_fill_stop():
    # fill 100, move stop to 101 with price 103, close 104 -> gross_r == 2.0, initial_stop == 98

def test_open_stop_may_lock_profit_but_not_cross_price():
    # price 103: stop 101 accepted; stop 103.5 -> invalid_sl_side

def test_new_targets_keep_banked_part_and_split_the_rest():
    # 40% taken at 104; edit tp [110] -> stored exits + final fractions sum to 0.6

def test_edits_do_not_touch_the_signal():
    before = snapshot(sig); edit_trade(...); assert snapshot(sig) == before
```
Thêm: SHORT đối xứng; `method_real_pending_hours` cho sweep và breakout là 1; signal đã đóng → `signal_closed`; SL cách giá 20% → `too_far_from_price`, TP cách 40% được nhận; sửa entry khi `OPEN` → `wrong_state`; `fill_price` sửa khi `OPEN` tính lại plan, giữ `filled_at`; huỷ lệnh `OPEN` → `wrong_state`; `CANCELLED` → `confirm_fill` được; `unfill` giữ `expires_at` cũ và đặt `fill_scan_from=now`; `close` trên `CLOSED` sửa lại kết quả, giữ phần đã chốt; `invalidation_level` ngoài (SL, entry) bị bỏ khỏi plan; RR TP1 dưới `min_rr` → có cảnh báo nhưng vẫn lưu.
- [ ] **Step 2:** `uv run pytest tests/test_real_trades.py -q` → FAIL.
- [ ] **Step 3: Viết code.** Kiểm phía bằng `validate.geometry_errors` khi `PENDING`, so với giá hiện tại khi `OPEN`. Mỗi lần sửa khi `OPEN` thêm vào `edits`: `{"at", "stop_loss", "exits": [[price, fraction, label]], "final"}`, chỉ gồm phần thay đổi. Chia lại TP: `management.resolve(direction, fill_price, initial_stop, tps, rules)`, nhân `fraction` với phần còn mở, bỏ mức chốt mà giá đã vượt (phần đó dồn vào phần còn lại).
- [ ] **Step 4: Config** thêm khối `real:` (`enabled: true`) và `real_pending_hours: 1` cho `liquidity-sweep`, `breakout-volume`.
- [ ] **Step 5:** `uv run pytest -q` → qua hết. Commit `feat: rules of a real trade`.

---

### Task 5: Tin nhắn, nút và API

**Files:** Create `service/real_messages.py`, `service/real_api.py` · Modify `service/telegram.py`, `service/app.py`, `shared/schemas.py` · Test `tests/test_real_api.py`, `tests/test_real_messages.py`, `tests/test_telegram.py`

**Interfaces — Produces:**
```python
# service/telegram.py
def send_telegram(..., reply_markup: dict | None = None) -> int | None
# service/real_messages.py  -> Message = dict(text=str, reply_markup=dict | None)
def signal_keyboard(signal_id: int) -> dict
def trade_message(trade, warnings: list[str] = ()) -> Message        # by status
def edit_prompt(target, risk_usd: float) -> Message                  # ForceReply, current numbers ready to copy
def stop_moved_message(trade, stop: float) -> Message
def reminder_message(trade, kind: Literal["invalidation", "expiry"]) -> Message
```
`callback_data`: `s:<signal_id>:<enter|skip|edit>`, `r:<trade_id>:<fill|unfill|cancel|edit|close|keep|fix>`.

| Route | Body | Trả về |
|---|---|---|
| `POST /signals/{id}/real` | `{action: "enter"\|"skip", ...Edit}` | `{trade, message}`; 201 mới, 200 đã có |
| `PATCH /real-trades/{id}` | `Edit` | `{trade, message}` |
| `POST /real-trades/{id}/{fill\|close}` | `{price?: float}` | `{trade, message}` |
| `POST /real-trades/{id}/{unfill\|cancel}` | — | `{trade, message}` |
| `GET /real-trades?status=` | — | danh sách |
| `GET /signals/{id}/edit-prompt`, `GET /real-trades/{id}/edit-prompt` | — | `{message}` |
| `POST /telegram-messages` | `{message_id, signal_id?, real_trade_id?}` | 201 |
| `GET /telegram-messages/{message_id}` | — | `{signal_id, real_trade_id}` hoặc 404 |

Lỗi: `{"errors": [code], "message": str}`; 404 không có, 409 `signal_closed`/`wrong_state`/đang có lệnh khác, 422 số sai, 503 `live_price_unavailable`.

- [ ] **Step 1: Test hỏng.** `test_real_api.py` dùng fixture kiểu `tests/test_app.py`: vào lệnh → 201 và signal không đổi một field nào; bấm hai lần → 200, một dòng; bỏ qua rồi vào được; `fill` không gửi giá dùng `entry`; `close` không gửi giá dùng giá hiện tại; lấy giá lỗi → 503, không ghi; thiếu token → 401 ở mọi route; hai lần sửa đua nhau cùng được áp (thử lại tối đa 3 lần khi `update` trả `None`).
  `test_real_messages.py`: so nguyên văn bốn mẫu ở mục "Tin nhắn" của spec (chờ khớp, đã khớp, đã huỷ, đã đóng) với chữ và nút; giờ là UTC+7; symbol được escape HTML; `net_r` trống thì tin đóng ghi "phí đang tính".
  `test_telegram.py`: có `reply_markup` thì nằm trong body; Telegram trả 400 → gửi lại **một** lần không kèm nút và trả `message_id`; không có `reply_markup` thì 400 vẫn không gửi lại.
- [ ] **Step 2:** chạy ba file → FAIL.
- [ ] **Step 3: Viết code.** `real_api.router` dùng lại `require_api_token`, `get_store`, `get_price_fetcher`; để tránh import vòng, chuyển ba dependency này sang `service/deps.py` và import lại trong `app.py` (test cũ override qua `service.app` vẫn phải chạy). `create_signal` gửi `signal_keyboard` chỉ khi `cfg.real.enabled` và có `TELEGRAM_OWNER_ID`.
- [ ] **Step 4:** `uv run pytest -q` → qua hết. Commit `feat: real trade API and messages`.

---

### Task 6: `real_tracker`

**Files:** Create `service/real_tracker.py` · Modify `deploy/provision.sh` · Test `tests/test_real_tracker.py`

**Interfaces — Consumes:** `fetch_ohlcv_range`, `walk_r(overrides=)`, `trail_levels`, `RealTradeStore`, hàm Task 4, tin Task 5, `costs`. **Produces:**
```python
@dataclass(frozen=True)
class PendingEvent: kind: Literal["FILL", "TIMEOUT", "TP_BEFORE_FILL"]; at: datetime
def check_pending(trade, m1: pd.DataFrame, now: datetime) -> PendingEvent | None
def check_open(trade, m1: pd.DataFrame, ltf: pd.DataFrame, now: datetime) -> PathResult
def invalidated(trade, tracker_tf_closed: pd.DataFrame, bars: int) -> bool
def run_real_tracker(cfg, store: SignalStore, real: RealTradeStore, exchange, send, now: datetime | None = None) -> dict[str, int]
# send(message, reply_to: int | None) -> int | None
```

- [ ] **Step 1: Test hỏng** (nến 1 phút giả, LONG 100/98/[104, 108])

```python
def test_bar_already_running_when_pressed_does_not_fill(): ...      # pressed 10:00:30, bar 10:00 low 99 -> None
def test_touch_fills_at_entry(): ...                                # kind FILL, at == bar open
def test_touch_after_the_deadline_does_not_fill_a_late_run(): ...   # touch at +4h05, now +6h -> TIMEOUT
def test_missing_candles_never_time_out(): ...                      # candles stop 30 min before deadline -> None
def test_target_before_entry_cancels(): ...                         # TP_BEFORE_FILL
def test_entry_and_target_in_one_bar_is_a_fill(): ...
def test_fill_bar_can_stop_but_not_win():
    # fill bar low 97.9 high 104 -> STOP, r == -1, mfe == 0
def test_edited_stop_applies_from_its_minute(): ...
def test_sweep_invalidation_counts_m15_closes_not_minutes():
    # close beyond the pool on the 3rd M15 bar -> True; on the 5th -> False; 1m closes alone -> False
def test_backlog_of_several_pages_fills_then_closes_in_one_run(): ...  # 30h offline: messages sent fill, then close
def test_one_broken_symbol_does_not_stop_the_others(): ...
def test_edit_during_the_run_discards_that_evaluation(): ...        # update returns None -> no message sent
def test_reminders_go_out_once_and_do_not_close(): ...
def test_trail_note_only_after_a_quarter_r(): ...
def test_funding_failure_still_closes_and_a_later_run_fills_net(): ...
def test_no_active_trades_makes_no_exchange_call(): ...
```
- [ ] **Step 2:** `uv run pytest tests/test_real_tracker.py -q` → FAIL.
- [ ] **Step 3: Viết code.**
  - `check_pending` chỉ xét nến mở trong `[fill_scan_from, expires_at)`. `TIMEOUT` chỉ khi `now >= expires_at` **và** nến đã phủ tới phút cuối trước hạn.
  - `check_open`: khớp bằng nến → quét từ nến khớp, đặt `fav[0] = -inf`; khớp bởi trader hoặc giá thị trường → quét từ phút kế. Bỏ `invalidation` khỏi `PlanR`. Mốc sửa = nến đầu tiên mở từ lúc sửa trở đi. R theo `fill_price` và `initial_stop`.
  - `invalidated`: các nến `signals.tracker_timeframe` đã đóng, bắt đầu từ nến chứa lúc khớp, tối đa `bars` nến.
  - Ghi DB trước (theo `version`), ghi được mới gửi tin; `notified` lưu cùng lần ghi đó để không gửi lặp. Một lượt có nhiều mốc: khớp và đóng đều gửi, mốc ở giữa chỉ gửi cái mới nhất.
  - Khi đóng: phí vào là maker nếu `fill_source == "candle"` hoặc `"user"`, taker nếu `"market"`. Lệnh `CLOSED` thiếu `net_r` được tính lại ở lượt sau.
- [ ] **Step 4: `__main__`**: thoát ngay **trước khi** import ccxt nếu `real.enabled` tắt hoặc không có việc; luôn in một dòng `<UTC>Z real tracker: pending=.. open=.. closed=.. errors=..`.
- [ ] **Step 5: Cron** trong `provision.sh`: `* * * * *`, exec vào container `app`, `flock -n -E 0 /tmp/real_tracker.lock`, log `real_tracker.log`, thêm vào logrotate. Kiểm: `bash -n deploy/provision.sh` → không lỗi.
- [ ] **Step 6:** `uv run pytest -q` → qua hết. Commit `feat: track real trades every minute`.

---

### Task 7: Container bot

**Files:** Create `bot/__init__.py`, `bot/parse.py`, `bot/api.py`, `bot/handlers.py`, `bot/main.py` · Modify `service/docker-compose.yml`, `.env.example` · Test `tests/test_bot_parse.py`, `tests/test_bot_handlers.py`

**Interfaces — Produces:**
```python
def parse_edit(text: str) -> dict          # keys of Edit; raises ParseError(message)
class ServiceApi: def __init__(self, base_url: str, token: str, client: httpx.Client); def call(self, method: str, path: str, json: dict | None = None) -> tuple[int, dict]
class Telegram: send(message, reply_to=None) -> int | None; answer(callback_id, text=""); clear_buttons(message_id)
def handle_update(update: dict, api: ServiceApi, tg: Telegram, owner_id: int, chat_id: str) -> None
def main() -> int
```
Từ khoá không phân biệt hoa thường: `entry`, `sl`, `tp`, `risk`, `khớp`/`khop`, `đóng`/`dong`.

- [ ] **Step 1: Test hỏng**

```python
@pytest.mark.parametrize("text, want", [
    ("entry 181.5 sl 178.5 tp 188,194 risk 40", {"entry": 181.5, "stop_loss": 178.5, "take_profits": [188, 194], "risk_usd": 40}),
    ("SL: 178.5", {"stop_loss": 178.5}),
    ("tp 188, 194.5", {"take_profits": [188, 194.5]}),
    ("tp 188 194", {"take_profits": [188, 194]}),
    ("entry 0.00001234", {"entry": 0.00001234}),
    ("khớp 181.6", {"fill_price": 181.6}),
    ("đóng 190", {"exit_price": 190}),
])
def test_parse(text, want): assert parse_edit(text) == want

@pytest.mark.parametrize("text", ["entry 181,5", "entry 68,500", "ok vào đi", "entry", "sl abc", "entry 1 entry 2", "entry -5", "entry 181.5 nhé"])
def test_unclear_text_is_refused(text):
    with pytest.raises(ParseError) as e: parse_edit(text)
    assert "entry 181.5 sl 178.5 tp 188,194" in e.value.message
```
  `test_bot_handlers.py`: nút `enter` gọi đúng `POST /signals/57/real`, gửi `message` service trả và đăng ký `message_id`; trả lời tin signal bằng số → `enter` kèm số; trả lời tin real → `PATCH`; `khớp` → `/fill`, `đóng` → `/close`; `Giữ tiếp` chỉ gỡ nút; người lạ hoặc chat khác → không gọi service, không trả lời; tin không trả lời tin nào → im lặng; trả lời tin không thuộc hệ thống → im lặng; service lỗi 409/422 → gửi `message` của lỗi; service không kết nối được → "Hệ thống chưa phản hồi, thử lại sau ít phút"; `answerCallbackQuery` trả 400 → thao tác vẫn chạy; cùng update gửi lại → không tạo lệnh thứ hai; `handle_update` ném lỗi → vòng lặp ghi log và vẫn tăng `offset`.
- [ ] **Step 2:** chạy hai file → FAIL.
- [ ] **Step 3: Viết code.** Long poll `timeout=50`, `allowed_updates=["message","callback_query"]`; `answer` gọi trước khi gọi service. Lỗi mạng: chờ 1 → 30 giây rồi thử lại. 409 của Telegram: log rõ "có tiến trình khác đang dùng token này". Sau mỗi lần poll thành công ghi `/tmp/bot.alive`. Thiếu `TELEGRAM_OWNER_ID` → in lỗi, thoát mã 1. Không log token (URL Telegram chứa token, nên tắt log INFO của httpx).
- [ ] **Step 4: Compose.** Service `bot`: cùng build, `command: uv run python -m bot.main`, `env_file`, `SERVICE_URL=http://app:8000`, `restart: unless-stopped`, `depends_on: app`, cùng giới hạn log, không `ports`, không `volumes`; healthcheck fail khi `/tmp/bot.alive` cũ hơn 120 giây. Kiểm: `docker compose -f service/docker-compose.yml config -q` → không lỗi.
- [ ] **Step 5:** `uv run pytest -q` → qua hết. Commit `feat: telegram bot for real trades`.

---

### Task 8: Thống kê, Sheet, monitor, tài liệu

**Files:** Create `service/real_stats.py` · Modify `service/{app,sheets_sync}.py`, `scripts/monitor.py`, `CLAUDE.md`, `docs/api.md`, `deploy/README.md` · Test `tests/test_real_stats.py`, `tests/test_sheets_sync.py`, `tests/test_monitor.py`

**Interfaces — Produces:**
```python
def compute_real_stats(trades: list) -> dict     # total, filled, fill_rate, win_rate, total_net_r, avg_net_r, total_net_usd, by_method
def choice_stats(signals: list, trades: list) -> dict[str, dict]   # "entered" | "skipped" | "no_answer" -> {count, closed, win_rate, total_net_r, avg_net_r}
def evaluate_bot(state: str | None, health: str | None) -> Check
def evaluate_real_tracker_log(text: str, now: datetime, cfg) -> Check   # stale after 10 minutes
```

- [ ] **Step 1: Test hỏng.** `fill_rate` = đã khớp / (đã khớp + `CANCELLED`), không tính `SKIPPED`; thắng/thua theo dấu `net_r`; USD = `net_r × |fill_price − initial_stop| × qty`. `choice_stats` dùng `net_r` của **signal**: có bất kỳ dòng nào khác `SKIPPED` → `entered`; chỉ `SKIPPED` → `skipped`; không dòng nào → `no_answer`; chỉ xét signal tạo từ lệnh real đầu tiên trở đi, để tín hiệu cũ không dồn vào `no_answer`. `GET /stats?source=real` trả cả hai khối; `GET /stats` mặc định không có dữ liệu real; `TOOL_SCHEMAS` của agent không nhắc `real`. Sheet: tab `Real` có `signal_id`, số gốc và số đã sửa cạnh nhau; lỗi tab Real không ảnh hưởng tab khác. Monitor: bot không chạy hoặc `unhealthy` → fail; `real.enabled: false` → không có hai check này.
- [ ] **Step 2:** chạy ba file → FAIL.
- [ ] **Step 3: Viết code.** Tab `Real`, `Real Summary` trong `try` riêng của `sync_all`. `_container_state` nhận thêm tên service.
- [ ] **Step 4: Tài liệu.** `CLAUDE.md`: mục "Lệnh real", cập nhật quy tắc 2 (bot nhận lệnh từ trader, tin real do service tạo), ghi rõ vẫn không đặt lệnh; bảng config thêm `real`, `costs`. `docs/api.md`: route Task 5. `deploy/README.md`: thêm `TELEGRAM_OWNER_ID` (cách lấy id), chạy lại `provision.sh`, `python -m service.costs --dry-run` rồi chạy thật, cách tắt bằng `real.enabled`, cảnh báo không chạy bot ở máy cá nhân bằng token thật.
- [ ] **Step 5: Kiểm tra cuối.** `uv run pytest -q` → qua hết. Chạy thử trong Docker ở máy với DB tạm và **bot Telegram thử**: vào lệnh → sửa → khớp → đóng → sửa kết quả. Chưa có token bot thử thì ghi rõ bước này chưa chạy. `git grep -nE "create_order|cancel_order|apiKey" -- '*.py'` → không có kết quả.
- [ ] **Step 6:** Commit `feat: real trade stats, sheet tabs, monitoring and docs`.
