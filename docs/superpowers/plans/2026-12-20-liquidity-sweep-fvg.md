# Plan: vào lệnh liquidity-sweep bằng lệnh chờ ở FVG

> Trạng thái (22/12/2026): **bỏ**. Đã đo: lệnh chờ ở FVG khớp lệnh xấu, lỡ lệnh tốt (`docs/research/sweep-smc.md`).
>
> Trạng thái cũ (20/12/2026): để làm sau, chưa bắt đầu. Người dùng duyệt ý tưởng, gồm phương án F (chạm FVG rồi chờ 1 nến xác nhận).

**Ý tưởng:** sau cú quét và CHoCH M15, nhịp bật mạnh thường để lại FVG (khoảng trống 3 nến). Thay vì vào lệnh ở giá đóng nến CHoCH, đặt lệnh chờ ở FVG. SL giữ nguyên sau râu quét, nên SL ngắn hơn và RR cao hơn.

**Điều cần đo cho đúng:** RR cao chỉ có lợi nếu lệnh chờ không bị "chọn lọc ngược". Rủi ro là lệnh thắng chạy luôn mà không quay lại khớp, còn lệnh thua thì luôn quay về khớp. Mục 4 của docs/research/liquidity-sweep.md đã thấy điều này: lệnh chờ ở pool có winrate 8–11%. Vì vậy thước đo chính là **R trung bình trên mỗi setup**, setup không khớp tính 0R, chứ không phải R trên mỗi lệnh đã khớp. Phải so với cách vào hiện tại trên đúng cùng các setup đó.

## Bước 0: nguồn (~30')
- Tìm định nghĩa FVG/ICT và các backtest có cỡ mẫu, có trừ phí (tỷ lệ FVG được lấp, tỷ lệ khớp, R). Bỏ qua blog không có số liệu.
- Chốt trước 1 định nghĩa: FVG M15 trong nhịp từ đỉnh/đáy cú quét tới nến CHoCH, kích thước tối thiểu ≥ x ATR M15.

## Bước 1: fact trong toolkit (chỉ trả fact, không quyết định)
- `toolkit/liquidity.py::find_fvg(m15, start, end, side)`: trả các FVG (cận trên, cận dưới, điểm giữa, kích thước theo ATR, đã bị lấp chưa). Dùng chung cho replay và snapshot.
- Viết test với chuỗi nến biết trước.

## Bước 2: replay trên dev + validation (holdout đã dùng hết)
- Mở rộng `sweep_events` trong `scripts/research/review_replay.py`: cùng sự kiện, cùng SL/TP/quản lý lệnh, thêm các cách vào lệnh:
  - A. Hiện tại: giá đóng nến CHoCH (đối chứng).
  - B. Lệnh chờ ở cạnh gần của FVG. C. Ở điểm giữa FVG. D. Ở cạnh xa của FVG.
  - Thời hạn chờ 4 / 8 / 16 nến M15. Hủy lệnh nếu giá chạm TP1 trước khi khớp.
  - E. Lai: 50% vào ngay, 50% chờ ở FVG.
  - F. Chạm FVG rồi chờ 1 nến M15 xác nhận mới vào, ở giá đóng của nến đó. SL vẫn sau râu quét. Các kiểu nến xác nhận đem so:
    - F1. Nến đóng đúng hướng (nến đỏ với SHORT, nến xanh với LONG).
    - F2. Nến đóng lại ra khỏi FVG, về phía lệnh.
    - F3. Nến từ chối: râu vào FVG ≥ 50% thân, đóng ở 1/3 về phía lệnh.
    - F4. Nến nuốt > 50% nến trước, cùng luật `pullback_reaction` của trend-pullback.
    - Huỷ setup nếu có nến đóng vượt qua cạnh xa của FVG trước khi xác nhận.
- Mỗi biến thể chạy trên nhiều phương án (lưới): 3 vị trí FVG (gần / giữa / xa) × 3 thời hạn chờ (4 / 8 / 16 nến) × kích thước FVG tối thiểu (0 / 0.3 / 0.5 ATR M15) × 2 cách chọn FVG (gần giá nhất / to nhất). Báo cả lưới, không chỉ ô tốt nhất, để thấy kết quả có ổn định không hay chỉ là may.
- Mỗi biến thể báo: tỷ lệ khớp, winrate, RR TP1, R/lệnh khớp, **R/setup**, MFE/MAE. Tách riêng các setup "lỡ" (không khớp nhưng sau đó chạm TP) để thấy giá phải trả cho việc chờ.
- Với F: báo thêm bao nhiêu setup chạm FVG mà không có nến xác nhận, R của nhóm đó nếu vào luôn (tức là nến xác nhận cứu được bao nhiêu lệnh thua), và RR bị mất do vào muộn hơn.
- Nhiều phương án thì dễ có ô đẹp nhờ may: chỉ tin khi các ô gần nhau cùng tốt, và cùng chiều ở dev lẫn validation.
- Cổng chốt trước: R/setup của biến thể tốt nhất > A ở cả dev lẫn validation, với chênh lệch ít nhất 1 sai số chuẩn. Chọn biến thể đơn giản nhất trong khoảng 1 sai số chuẩn.
- Ghi kết quả vào `docs/research/liquidity-sweep-fvg.md`, kể cả khi thất bại.

## Bước 3: nếu qua cổng, cần sửa service (phần lớn nhất)
- Hiện mọi signal được coi là khớp ngay ở `entry`. Cần thêm trạng thái `PENDING`: tracker khớp lệnh khi nến chạm entry, hết hạn thì `NOT_FILLED`, chạm TP1 trước thì `MISSED`. Telegram báo "lệnh chờ", và báo khi khớp hoặc hủy.
- Nếu F thắng thì việc nhẹ hơn nhiều: không cần lệnh chờ. Mỗi lượt cron 15', snapshot thấy setup đã chạm FVG và có nến xác nhận vừa đóng thì gửi signal ở giá đóng của nến đó, như signal thường. Chỉ cần theo dõi setup "đang chờ FVG" giữa các lượt (fact do code tính lại từ nến, không cần lưu trạng thái).
- `validate.py`: kiểm độ lệch giá theo khoảng tới FVG, không theo giá live. Trần số lệnh mở tính cả lệnh chờ.
- `GET /stats` và Sheet: tỷ lệ khớp, R/setup.
- SKILL liquidity-sweep: chép `fvg` từ snapshot và ghi rõ là lệnh chờ. Agent không tự tính giá.

## Bước 4: nếu không qua cổng
- Chỉ thêm `fvg` làm fact trong snapshot và tin Telegram ("có FVG ở X–Y, có thể chờ vào"), để trader tự quyết. Không đổi entry.
- Shadow song song để đo trên dữ liệu forward sau 4–6 tuần.

Làm trên một branch riêng, chạy `uv run pytest`, không push hay deploy khi bạn chưa đồng ý.
