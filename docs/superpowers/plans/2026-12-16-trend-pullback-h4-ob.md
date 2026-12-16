# trend-pullback: vào trong nhịp hồi, gần OB H4 — kế hoạch

> Trạng thái: **mới ghi lại, chưa làm, chưa đo** (16/12/2026). Chỉ bắt đầu khi được yêu cầu.

## Ý chính

Vào lệnh **khi giá còn đang hồi** trên H1, gần order block (OB) H4, thay vì chờ giá quay lại dưới
EMA20 H1. Tín hiệu đủ điều kiện chỉ là **pending**: một đề xuất. Người dùng tự quyết định vào hay
không; lệnh đã quyết định vào sẽ nằm ở bảng riêng `real_signal` (làm sau).

## Luật đã chốt

SHORT (LONG là hình ảnh ngược lại):

| # | Điều kiện | SHORT | LONG |
|---|---|---|---|
| 1 | Xu hướng 4h (giữ nguyên) | giá < EMA20 < EMA50, cách nhau ≥ 0.5 ATR | giá > EMA20 > EMA50, cách nhau ≥ 0.5 ATR |
| 2 | Vị trí giá trên H1 | **EMA20 < giá < EMA50** | **EMA50 < giá < EMA20** |
| 3 | Gần OB H4 | râu cao nhất của nhịp hồi chạm hoặc **gần chạm** OB cung H4, đo bằng gap | râu thấp nhất chạm hoặc gần chạm OB cầu H4 |
| 4 | H1 phản ứng | nến đỏ nuốt > 50% nến xanh có thân thật gần nhất, hoặc 3 nến thân ngắn | nến xanh nuốt > 50% nến đỏ có thân thật gần nhất, hoặc 3 nến thân ngắn |
| 5 | Tuổi nhịp hồi | **≥ 5 nến H1** từ đáy | ≥ 5 nến H1 từ đỉnh |

Lý do mức 5: nhịp hồi được nhìn trên H4, nên cần kéo dài hơn một nến H4.

Đủ cả 5 → tính entry/SL/TP → ghi signal ở nghĩa **pending**.

**Gap** = khoảng cách từ râu nhịp hồi tới mép gần của OB H4, tính bằng ATR. Đã chạm thì gap = 0.

## Thay đổi so với code hiện có

- Bỏ "giá < EMA20 H1" và giới hạn cách EMA20 ≤ 1 ATR.
- Chỉ xét OB **H4**. Bản trên máy, chưa commit, đang nhận cả OB H1 và bắt buộc phải chạm.
- Thêm gap vào `toolkit/order_blocks.py` (hiện chỉ trả về OB đã chạm).
- `min_pullback_bars`: 3 → 5.
- Dùng lại được: cách tìm OB, `pullback_reaction`, phần sửa lỗi không ghi shadow.

## Pending và `real_signal`

- Signal hiện có giữ nguyên bảng `signals`, chỉ đổi cách hiểu: đề xuất, chưa phải lệnh đã vào.
- `real_signal` (làm sau): chỉ có dòng khi người dùng tự xác nhận vào, liên kết về signal gốc.
- Chỉ là ghi chép. **Không đặt lệnh, không có API key sàn.**

## Cần chốt trước khi làm

1. **Ngưỡng gap**, và tính theo ATR H4 hay H1.
2. **SL đặt ở đâu.** Công thức hiện tại là đỉnh hồi + 0.5 ATR H1. Khi râu mới *gần* chạm OB, SL dễ
   rơi vào trong OB và bị quét nếu giá lên lấy OB (trường hợp SOL #23). Phương án: đặt SL phía trên
   mép xa của OB, đổi lại SL rộng hơn và RR thấp hơn.
3. Giá đã vượt qua OB: râu vượt nhưng nến H1 đóng lại bên trong thì còn hợp lệ không?
4. Phản ứng H1 có phải nằm cách đỉnh hồi ≤ 1 ATR không?
5. Cách xác nhận vào lệnh (nút Telegram, lệnh CLI, hay sửa trên Sheet) và các cột của `real_signal`:
   giá vào thật, khối lượng, giờ vào, giờ thoát, kết quả.
6. Pending hết hiệu lực khi nào (số giờ, giá chạy quá xa, hay chạm SL/TP trước khi vào).

## Số liệu đã có

Replay 5 tháng, 40 coin, phí 0.1%, quản lý lệnh hiện tại. **Chưa đo đúng bộ luật này.** Các nhóm gần nhất:

| Nhóm | Số lệnh | Thắng | R mỗi lệnh |
|---|---|---|---|
| Giá giữa EMA20 và EMA50, đã chạm OB H1/H4, tuổi ≥ 3 | 623 | 42% | −0.021 ± 0.062 |
| Giá < EMA20, đã chạm OB H4, tuổi ≥ 3 | 364 | 43% | +0.034 ± 0.076 |
| Giá < EMA20, chạm OB H4 còn mới, tuổi ≥ 3 | 230 | 46% | +0.107 ± 0.095 |
| Giá < EMA20, SL nằm trong OB H4 chưa chạm | 200 | 40% | −0.099 ± 0.087 |

Dòng đầu là cảnh báo: vào khi giá còn trên EMA20 chưa cho thấy lãi. Điều cần kiểm là OB H4, gap và
tuổi ≥ 5 có đổi được kết quả đó không.

## Các bước khi bắt đầu

1. Chốt 6 điểm ở trên.
2. Đo đúng bộ luật bằng replay, LONG và SHORT, trên 5 tháng hiện có. Chốt ngưỡng **trước** khi xem
   kết quả của dữ liệu cũ hơn.
3. Kiểm chứng trên 2 năm trước 07/2026 (cần tải; là dữ liệu chưa dùng để chọn luật).
4. Nếu đạt: viết test → thêm gap vào toolkit → sửa SKILL, config, `SkipReason`, tài liệu.
5. Chạy thử AI bằng `--dry-run`, rồi hỏi trước khi commit, push và deploy.
6. Thiết kế `real_signal` riêng, sau khi luật vào lệnh đã ổn.
