# Skill bổ trợ `entry-timing`: chốt entry ở khung M15 sau khi có tín hiệu

> **Trạng thái (2026-12-15): ĐỂ LÀM SAU.** Chưa triển khai: chưa có code hay config nào thay đổi.
> Khi làm tiếp: bắt đầu từ Bước 0; đọc lại code trước, vì có thể đã thay đổi.

## Context

Hiện `POST /signals` nhận tín hiệu là `ACTIVE` ngay, và tracker coi như đã khớp tại giá đóng nến H1. Không có bước nào kiểm tra nhịp hồi đã cạn lực hay đang đảo trend, cũng không xem khung nhỏ hơn.

Cần một lớp dùng chung cho nhiều phương pháp (trước mắt là `trend-pullback`): tín hiệu thành **kế hoạch chờ (`PENDING`)**, rồi M15 quyết định VÀO / CHỜ / HỦY.

**Thước đo chính: tỉ lệ thắng.** Giữ nguyên SL/TP thì entry đẹp hơn gần như chỉ tăng số R. Thứ nâng tỉ lệ thắng là **lọc nhịp hồi đảo trend**, nên skill tập trung vào bộ lọc. R trung bình là điều kiện phụ: không được tệ hơn hiện nay.

### Đã chốt với người dùng
- Giá chạy thẳng: **vẫn vào** nếu M15 xác nhận đúng hướng và RR còn ≥ `risk.min_rr`.
- **Code lọc trước, AI quyết** theo SKILL.
- **Chạy song song trước**, sau đó bật thật bằng một dòng config.
- Khi bật thật, Telegram báo cả lúc chờ lẫn lúc vào/hủy.

### Không làm
- Không sửa `trend-pullback/SKILL.md`, screener hay ngưỡng `risk` (đang đóng băng tới ~19–21/12).
- Không đổi SL/TP của tín hiệu gốc, không chia nửa lệnh, không đặt lệnh lên sàn.
- Không thêm lọc theo trend BTC (ý tưởng đang gác lại). Không đụng `liquidity-sweep` (đã có trigger M15 riêng).

## Luồng

```
POST /signals pass validate
  ├─ parallel: signal ACTIVE như hiện nay (bản gốc) + entry_plan PENDING chạy ngầm
  └─ live:     signal PENDING + entry_plan PENDING + shadow "entry_baseline" chấm bản gốc

Cron phút 1,16,31,46 → scripts/entry_timing.py, với mỗi plan PENDING:
  code tính fact M15 → chưa có phản ứng giá? → CHỜ (không gọi AI)
                     → có dấu hiệu          → AI đọc SKILL → ENTER | WAIT | CANCEL
                                            → POST /entry-plans/{id}/decision
Service: tự lấy giá live làm entry, kiểm tra lại hết rồi mới ghi nhận
Tracker 15': tự hủy plan đã chạm SL / chạm TP đầu tiên / hết giờ (kể cả khi AI chết)
```

## Bước 0 — Spec và replay cơ học (làm trước, rồi dừng báo kết quả)

1. Lưu thiết kế này vào `docs/superpowers/specs/2026-12-15-entry-timing-design.md`, kèm mục Approaches (AI xem mọi nến / chỉ code / code lọc + AI).
2. Viết `scripts/research/entry_timing.py`, dựa trên `scripts/research/sl_geometry.py`:
   - Tải thêm nến 15m. Cùng điều kiện setup, SL `leg30+0.5`, swing HTF ±8, thêm `zone_gap_atr ≤ 0.1` qua `toolkit.market.pullback_zone_touch`.
   - Chấm bằng `service.tracker.scan_trade` trên nến 15m, để đúng luật TP1 hiện tại.
   - So bản gốc với từng fact M15 (nến từ chối, phá cấu trúc thuận/nghịch, lực hồi giảm) và thời gian chờ 4 / 8 / 12 / 16 nến.
   - Báo cáo: tỉ lệ thắng, R trung bình sau phí, số lệnh giữ lại, và **tỉ lệ thắng của bản gốc trong nhóm bị loại so với nhóm được vào**.
   - Chọn ngưỡng trên nửa đầu dữ liệu, kiểm lại trên nửa sau.
3. Ghi `docs/research/entry-timing.md`. **Dừng và báo người dùng trước Bước 1.** Nếu không fact nào tách được lệnh thắng/thua thì bàn lại thay vì xây tiếp.

## Bước 1 — Config và fact

**`shared/config.py`, `config/config.yaml`**: thêm `EntryTimingConfig`, mặc định `mode: off`.
```yaml
entry_timing:
  mode: parallel             # off | parallel | live
  skill: entry-timing
  methods: [trend-pullback]  # phương pháp không có trong danh sách chạy như cũ
  timeframe: 15m
  max_wait_bars: 12          # 3 giờ; chỉnh theo replay
  min_sl_distance_atr: 0.5   # theo ATR LTF, giống sàn của trend-pullback
```
`load_config` báo lỗi nếu `mode != off` mà thiếu SKILL.md.

**`toolkit/entry_timing.py`** (mới, hàm thuần, chỉ trả fact, dùng lại `toolkit/indicators.py`):
- `momentum`: độ dài và tốc độ nhịp hồi theo ATR so với nhịp đẩy trước đó; thân nến ngược hướng đang nhỏ dần hay lớn dần; volume nến hồi so với nến thuận trend.
- `reaction`: râu từ chối, vị trí đóng nến, nến nhấn chìm ở các nến M15 đã đóng gần nhất.
- `structure`: đỉnh/đáy swing M15 gần nhất; đã đóng cửa phá thuận hay nghịch hướng lệnh chưa.
- `now`: giá, RR tới TP cuối, khoảng cách SL theo ATR, entry tốt/xấu hơn bản gốc bao nhiêu R.

## Bước 2 — Service

- **`service/models.py`**: bảng `entry_plans` gồm `signal_id` (unique), `mode`, `state` (`PENDING|ENTERED|CANCELLED`), `expires_at`, `decided_at`, `reason_code`, `reasons`, `entry`, `rr`, `checks`, `model`, `arm_shadow_id`. Thêm `signals.entered_at` (nullable, `_ensure_columns` tự thêm cột).
- **Chấm nhánh đối chiếu bằng shadow có sẵn**, không viết bộ chấm mới. Thêm 2 `SkipReason` chỉ service được ghi:
  - `entry_refined`: lệnh M15 ở chế độ parallel.
  - `entry_baseline`: entry gốc ở chế độ live.
  - Loại cả hai khỏi enum tool của agent, `POST /shadow-setups`, `has_active_shadow`, tổng trong `compute_shadow_stats` và tab Shadow, để không làm bẩn số liệu shadow hiện có.
- **`service/entry_plans.py`** (mới): `plan_invalidation()` (hàm thuần: `sl_touched` / `target_reached` / `timeout`) và `validate_entry()`, dùng lại `geometry_errors`, `geometry_rr`. Kiểm: đúng phía SL/TP, `min_rr ≤ RR ≤ max_rr`, khoảng cách SL ≥ sàn.
- **`service/app.py`**:
  - `POST /signals`: tạo plan sau khi lưu signal. Parallel: lỗi tạo plan chỉ ghi log. Live: lỗi thì đưa signal về `ACTIVE` như cũ, không để kẹt.
  - `GET /entry-plans?state=`, `POST /entry-plans/{id}/decision`, `GET /entry-plans/stats`.
  - Payload quyết định **không có giá**: entry luôn là giá live service tự lấy. ENTER không đạt → 422 và plan vẫn `PENDING`.
- **`service/store.py`**: đổi trạng thái bằng `UPDATE ... WHERE state='PENDING'`, vì tracker và API là hai process. `list_open_info` tính cả `PENDING` vào trần và chặn trùng; `list_open` cho tracker vẫn chỉ `ACTIVE`. `_normalize_datetimes` xử lý `entered_at`.
- **`service/tracker.py`**: hủy plan hết hiệu lực trước khi chấm. `_evaluate` quét từ `entered_at or created_at`; hạn hết lệnh vẫn tính từ `candle_ts`, để hai nhánh có cùng thời điểm kết thúc.
- **`service/telegram.py`** (chỉ chế độ live): `⏳ Đang chờ entry`, rồi trả lời tin đó bằng `✅ Vào lệnh` (giá, RR, volume mới) hoặc `🚫 Hủy` (lý do). Chữ do AI viết phải escape HTML. Parallel không gửi gì thêm.
- **`service/sheets_sync.py`, `service/stats.py`**: tab `Entry Timing` (entry gốc/mới, quyết định, lý do, kết quả hai nhánh) và phần tổng hợp. Thêm màu cho `PENDING`, `CANCELLED`.

## Bước 3 — Skill và vòng chạy AI

**`.claude/skills/entry-timing/SKILL.md`** (tiếng Việt, kiểu dạy trader). Không tự tính số, không đổi SL/TP. Nội dung:
- **Câu hỏi chính**: đây là nhịp hồi đã cạn lực, hay bắt đầu đảo trend?
- **ENTER**: lực hồi yếu dần **và** có phản ứng giá M15 đúng hướng (nến từ chối/nhấn chìm hoặc phá cấu trúc thuận). Giá chạy thẳng vẫn vào nếu có xác nhận; không đòi giá phải đẹp hơn.
- **CANCEL**: `momentum_against` (nến ngược hướng lớn dần kèm volume tăng) hoặc `structure_broken` (M15 phá nghịch và không lấy lại được).
- **WAIT**: tín hiệu lẫn lộn. Không chắc thì chờ, không vào.
- Mục riêng ngắn cho từng phương pháp; hiện chỉ có `trend-pullback`.

**`scripts/entry_timing.py`**: lấy plan → fact → bộ lọc code → một lượt gọi AI với một tool `submit_entry_decision(decision, reason_code, reasons)`.
- Bộ lọc code chỉ được **hoãn**, không được kết luận. Gọi AI khi nến M15 vừa đóng có phản ứng thuận hoặc phá nghịch.
- Dùng lại `_completion_kwargs`, `_call_tool`, `_is_daily_rate_limit` và `make_exchange` riêng từng thread. Có `--dry-run`.
- AI lỗi hoặc trả lời hỏng → coi như CHỜ. Plan hết giờ mà `checks = 0` được thống kê riêng, để lỗi hệ thống không bị hiểu là AI lọc đúng.

**Deploy**: `deploy/run_entry_timing.sh` (flock riêng, như `run_agent.sh`); thêm cron `1-59/15` và logrotate trong `deploy/provision.sh`; `scripts/monitor.py` kiểm tra log còn mới.

**Tài liệu**: cập nhật `CLAUDE.md`, `docs/api.md`, `deploy/README.md`.

## Khi nào chuyển `parallel` → `live`

Đề xuất của tôi, người dùng quyết: có ≥ 50 tín hiệu gốc đã đóng và đã có quyết định, đồng thời:
1. Bản gốc trong nhóm **bị hủy** thắng ít hơn rõ so với nhóm **được vào**.
2. Tỉ lệ thắng nhánh M15 cao hơn bản gốc.
3. R trung bình mỗi tín hiệu (lệnh hủy tính 0R) không tệ hơn bản gốc.

50 mẫu chỉ cho thấy hướng, chưa phải bằng chứng chắc chắn.

## Kiểm tra

- Viết test trước cho từng phần:
  - Fact trên chuỗi nến biết trước, cả LONG và SHORT.
  - `plan_invalidation`, `validate_entry` (RR dưới min, SL quá sát, giá đã qua TP).
  - Tracker và API cùng quyết định một plan: chỉ một bên thắng.
  - `mode: off` và `parallel`: signal, Telegram, trần lệnh và `/stats` **y hệt hiện nay**.
  - Live: PENDING → ACTIVE chấm từ `entered_at`; PENDING → CANCELLED không tính thắng/thua.
  - Mở DB cũ không lỗi.
- `uv run pytest` toàn bộ.
- Chạy thử trên máy với DB tạm: `POST /signals` mẫu → `uv run python -m scripts.entry_timing --dry-run` → chạy thật → `python -m service.tracker` → xem `GET /entry-plans/stats`. Lượt gọi AI thật tốn một ít credit.
- Đưa lên VPS với `mode: parallel` là bước riêng, hỏi người dùng trước khi push/deploy.
