# Plan: thống kê theo tuần / tháng (Summary trên Google Sheet)

**Trạng thái:** để làm sau (ghi lại 2026-12-15). Chưa code gì.

## Vấn đề

Tab `Summary` (và `Shadow Summary`) chỉ có **một con số tổng từ đầu tới giờ**
(`compute_stats` trên toàn bộ records). Không thấy được:
- hiệu quả đang tốt lên hay xấu đi theo thời gian;
- tuần/tháng nào thị trường hợp với phương pháp, tuần nào không;
- tác động của một lần sửa SKILL.md (so trước và sau ngày sửa). Đây là việc sắp
  làm sau đợt freeze ~2026-12-19..21.

## Đề xuất

### 1. Hàm thuần `compute_period_stats(records, period, tz)` trong `service/stats.py`
- `period`: `"week"` (tuần ISO, bắt đầu thứ Hai) hoặc `"month"`.
- Múi giờ **ICT (+7)**, giống các cột thời gian trên Sheet (`_ICT` trong
  `sheets_sync.py`). Ranh giới tuần/tháng là theo giờ VN, không theo UTC.
- **Gán kỳ theo `closed_at`** cho các chỉ số kết quả: R được ghi nhận vào lúc lệnh đóng.
  Thêm cột đếm "mở trong kỳ" theo `created_at` để thấy tần suất ra tín hiệu.
- Mỗi kỳ là một dòng, tái dùng đúng công thức của `compute_stats` (tách phần tính từ một
  list closed ra helper dùng chung, không viết lại công thức):
  `period`, `opened`, `closed`, `wins`, `losses`, `expired`, `win_rate`,
  `avg_win_rr`, `avg_loss_rr`, `expectancy_rr`, `overall_avg_rr`,
  **`sum_rr`** (tổng R trong kỳ, nhân $20/R ra tiền giả định),
  **`cum_rr`** (R cộng dồn tới hết kỳ, để thấy đường vốn),
  `avg_mfe_r` / `avg_mae_r` (dữ liệu để chỉnh TP/SL).
- Kỳ không có lệnh đóng vẫn có dòng (số đếm 0, tỉ lệ để trống), để chuỗi thời gian
  không bị đứt.
- Test với records biết trước: lệnh đóng đúng ranh giới tuần theo giờ VN (Chủ nhật
  23:30 UTC là thứ Hai theo giờ VN), lệnh EXPIRED, kỳ rỗng, `cum_rr`.

### 2. Sheet
- Tab mới **`Weekly`** và **`Monthly`**: mỗi kỳ một dòng, kỳ mới nhất ở trên. Làm tròn
  như hiện tại (`_round_stat`: tỉ lệ 3 chữ số, R 2 chữ số). Giữ tab `Summary` tổng như cũ.
- Shadow: thêm cột `source` (`live`/`shadow`) vào cùng tab, hoặc dùng tab riêng
  `Shadow Weekly`. Chọn lúc làm; nghiêng về tab riêng để không lẫn với tín hiệu thật,
  theo nguyên tắc hiện tại.
- Tô màu theo `sum_rr` (dương xanh, âm đỏ), dùng `batch_format` một lần như
  `_color_rows_by_status`.
- Ghi trong `sync_all`, trong `try` riêng, để lỗi tab mới không ảnh hưởng các tab cũ.

### 3. (Tuỳ chọn) API
- `GET /stats?group_by=week|month`, chỉ thêm nếu cần cho dashboard sau này. **Agent
  không cần** dữ liệu này: nó đọc `/stats` theo symbol/direction để quyết định, còn
  số theo kỳ chỉ để người đọc.

## Ngoài phạm vi / để sau
- **R sau phí** (`net_rr`): nên làm cùng hoặc ngay trước plan này. Không có thì
  `sum_rr` theo tuần sẽ đẹp hơn thực tế khoảng 0.04–0.07R mỗi lệnh. Xem mục A2 trong buổi
  brainstorm ngày 2026-12-14.
- Tách theo `model`, `direction`, `symbol` trong từng kỳ: chỉ làm khi đủ mẫu. Với vài lệnh
  một tuần, chia nhỏ thêm chỉ ra nhiễu.
- Báo cáo tuần qua Telegram (ví dụ sáng thứ Hai): có thể gắn vào `scripts/monitor.py`
  hoặc một cron riêng, sau khi có hàm ở bước 1.

## Lưu ý
- Cỡ mẫu nhỏ: một tuần vài lệnh thì `win_rate` theo tuần dao động rất mạnh. Nên đọc
  `cum_rr` và số theo tháng là chính, số theo tuần chỉ để thấy xu hướng.
- Sheet đã ghi đè toàn bộ ở mỗi lần sync. Số dòng theo kỳ rất ít (52 tuần/năm), nên không
  cần áp `max_rows`.
