# Plan: phương pháp thứ hai `liquidity-sweep` (H4 / H1 / M15)

> **Trạng thái (2026-12-15): CHƯA CODE GÌ.** Mới có bản nháp
> `.claude/skills/liquidity-sweep/SKILL.md`, chưa được bật: `method.active` vẫn là `trend-pullback`
> và toolkit chưa trả về các field mà skill cần. Khi làm tiếp: bắt đầu từ Bước 1, đọc lại code
> trước vì có thể đã thay đổi.

## Context

`trend-pullback` chỉ có việc khi H4 có trend rõ, và edge cơ học đo được rất mỏng
(+0.080 ± 0.043R, `docs/research/sl-geometry.md`). Cần một phương pháp bổ trợ, mạnh nhất lúc
sideway.

### Đã chốt với người dùng
- Không dùng EMA/SMA/RSI. Dựa trên thanh khoản, volume, momentum, nến đảo chiều, order book.
  ATR chỉ là đơn vị đo.
- Ba khung: H4 tìm pool và TP, H1 nhận diện cú quét, M15 xác nhận và lấy entry.
- Chạy song song với `trend-pullback`, không thay thế.
- Phải xử lý việc crypto quét một vùng vài lần rồi mới đảo chiều.
- SL đặt sau râu sâu nhất của cụm quét, không đặt ở swing H4 kế tiếp.

### Không làm
- Không sửa SKILL, screener hay ngưỡng của `trend-pullback` (đóng băng tới ~19–21/12).
- Không nới guardrail trong `service/validate.py`. Không có code đặt lệnh.

## Tóm tắt phương pháp

Giá đâm râu qua đỉnh/đáy H4 rồi đóng lại vào trong, kèm volume lớn; M15 đóng cửa đảo cấu trúc
(CHoCH) thì vào lệnh. Chi tiết nằm trong SKILL.md.

- **Tầng 1, bắt buộc**: pool H4 hợp lệ, cú quét H1 đúng hình dạng, volume đủ lớn, CHoCH M15,
  không ngược trend H4 mạnh.
- **Tầng 2, cần ít nhất 2**: quét lần 2+ có cạn lực, taker bị hấp thụ, OI giảm, funding, order
  book, pool mạnh, retest, thuận cấu trúc H4.

| Trạng thái H4 | Giả thuyết cần kiểm |
|---|---|
| Sideway | Tốt nhất |
| Quét thuận trend | Tốt, có thể trùng với `trend-pullback` |
| Cuối trend | Được, rủi ro cao hơn |
| Ngược trend mạnh | Loại |

## Bước 1 — Replay cơ học, rồi dừng báo kết quả

Viết `scripts/research/liquidity_sweep.py`, dựa trên `scripts/research/sl_geometry.py`.

**Dữ liệu**: ~35–40 coin `COIN`, ~167 ngày nến 4h, 1h, 15m. Lấy raw klines Binance để có volume mua
chủ động (`fetch_ohlcv` của ccxt bỏ cột này). Chỉ dùng nến đã đóng và swing đã được xác nhận tại
thời điểm t.

**Chấm điểm**: dùng `service.tracker.scan_trade` trên nến 15m để đúng luật TP1 hiện tại (chốt 50%,
dời SL về entry). Trừ phí 0.1% notional, quy ra R theo từng lệnh. SL hẹp thì phí ăn nhiều: SL 0.4%
tương đương khoảng 0.25R phí.

**So sánh**:
- Entry: chỉ H1 / CHoCH M15 / CHoCH + retest. Đây là câu trả lời cho việc có cần M15 không.
- Lần quét đầu / lần 2+ / lần 2+ có cạn lực.
- SL theo râu gần nhất / râu sâu nhất của cụm; sàn và trần khoảng cách SL.
- Từng bộ lọc replay được: volume, hấp thụ taker, pool mạnh, cấu trúc H4. Báo kết quả khi có và
  khi không có.
- Swing H4 ±3 / ±5 / ±8 nến; thời hạn lệnh 8h / 16h / 24h.

**Báo cáo** `docs/research/liquidity-sweep.md`: R trung bình sau phí ± sai số chuẩn, win rate, số
lệnh/ngày, phí theo R, phân phối khoảng cách SL, kết quả theo 4 trạng thái H4, tỉ lệ trùng với
`trend-pullback`.

**Tránh overfit**: chọn ngưỡng trên nửa đầu dữ liệu, kiểm lại trên nửa sau. Chọn biến thể đơn giản
nhất trong khoảng 1 sai số chuẩn so với biến thể tốt nhất.

**Điều kiện đi tiếp**: R sau phí > 0 ở cả hai nửa và ≥ 300 lệnh. Không đạt thì bàn lại, không xây
Bước 2–5. Nếu entry H1 ngang M15 thì bỏ M15: ít nhiễu hơn và rẻ hơn.

**Không replay được**: order book (không có lịch sử) và OI (Binance chỉ giữ ~30 ngày). Funding có
lịch sử nên có thể thêm vào replay. Phần phán đoán của AI cũng không nằm trong kết quả replay.

## Bước 2 — Nhiều phương pháp chạy song song

Phụ thuộc mục "Plugin theo phương pháp" trong `2026-12-15-codebase-review-roadmap.md`. Nên làm
cấu trúc `methods/<tên>/` đó trước, thay vì thêm nhánh `if method` vào `toolkit/market.py`.

- **Config**: `method.active` nhận một tên hoặc danh sách. Mỗi phương pháp có khung giờ, số
  candidate tối đa, `expire_after_bars` và khung chấm riêng. Không khai thì dùng giá trị toàn cục,
  nên `trend-pullback` không đổi.
- **Screener**: mỗi phương pháp một bộ lọc. Bộ lọc sweep giữ coin có cú quét pool H4 gần đây; chỉ
  được loại, không kết luận.
- **Agent** (`scripts/local_run.py`): thêm `--method`; prompt, snapshot và `NO_SETUP` theo đúng
  phương pháp.
- **Service**: `get_ltf_atr` và `service/tracker.py` đang dùng LTF của preset toàn cục. Đổi sang
  khung của từng phương pháp; từ chối payload có khung không khớp phương pháp.
- **Shadow**: `has_active_shadow` tách theo (symbol, direction, method).
- **Cron**: M15 chạy phút `1,16,31,46`. Mỗi phương pháp một file khoá (`AGENT_LOCK_FILE` đã có sẵn)
  và một log, để lượt này không chặn lượt kia. Cập nhật `deploy/provision.sh` và
  `scripts/monitor.py`.

## Bước 3 — Fact cho snapshot

Đúng hợp đồng dữ liệu trong SKILL.md: `context_4h`, `setup_1h`, `trigger_15m`, `orderbook_depth`,
`open_interest_change`, `sweep_geometry`. Code tính SL/RR, agent dùng thẳng. Snapshot này không có
EMA/RSI. Replay và live dùng chung hàm tìm pool, cú quét và CHoCH.

## Bước 4 — Sửa bản nháp SKILL.md

- Thay các ngưỡng *(tạm)* bằng số từ Bước 1; bỏ yếu tố không giúp ích.
- `first_sweep_no_confluence` chưa có trong `SkipReason` (`shared/schemas.py`) và enum của tool:
  thêm vào, nếu không service sẽ từ chối shadow này.
- Mục "Cách hệ thống chấm" viết theo luật cũ. Cập nhật luật TP1: chốt 50%, SL về entry.
- `reasons` đang yêu cầu quá dài. Viết ngắn như `trend-pullback` hiện nay; lập luận đầy đủ để ở
  câu trả lời cuối.
- OI phải đo quanh **nến quét**, không phải 1h gần nhất: cú quét có thể đã cách đó tới 6 giờ.

## Bước 5 — Chạy shadow trước, rồi mới bật thật

Chặn trùng và trần số lệnh áp chung theo (symbol, direction). Nếu bật thật ngay, tín hiệu sweep có
thể làm tín hiệu `trend-pullback` bị từ chối và làm lệch dữ liệu forward test đang gom.

Đề xuất: thêm chế độ `shadow` cho từng phương pháp. Setup vẫn được chấm đầy đủ nhưng không gửi
Telegram và không chiếm chỗ. Chuyển sang `live` khi số liệu đủ tốt; người dùng quyết.

## Kiểm tra

- Test trên chuỗi nến biết trước, cả LONG và SHORT: pool, cụm quét, cạn lực, CHoCH, SL/RR, và không
  dùng nến chưa đóng.
- Regression: `trend-pullback` cho screener, snapshot và prompt y hệt trước.
- Service: ATR và hết hạn theo đúng phương pháp; chế độ `shadow` không gửi Telegram, không chiếm trần.
- `uv run pytest`, rồi `local_run <symbol> --method liquidity-sweep --dry-run` (tốn ít credit).
- Deploy VPS là bước riêng, hỏi người dùng trước.

## Cần người dùng quyết

1. Bước 5: chạy shadow trước (đề xuất) hay bật thật ngay?
2. Bước 2: làm cấu trúc `methods/` trước (đề xuất) hay thêm thẳng vào cấu trúc hiện tại?
