# CHoCH sớm: swing M15 theo thân nến (24/12/2026)

Từ lệnh #59 TRUMP SHORT (23/12): code báo ở nến 21:45 (giờ VN), trader đã thấy cấu trúc M15 bị phá từ nến 21:00.

- **Luật cũ**: swing M15 cuối cùng **trước** khi giờ quét kết thúc, tính theo **râu**; đóng vượt bao nhiêu cũng tính.
- **Luật mới** (`liquidity.choch_break_atr: 0.1`): swing tính theo **thân nến**, lấy cái **mới nhất** kể cả sau cú quét, nến phải đóng qua
  ≥ 0.1 ATR M15. SL, TP, quản lý lệnh giữ nguyên. Mức 0.1 là cách hiểu câu "phá qua hẳn": không có nó thì TRUMP báo ở nến 20:30, chỉ qua 0.0005.

Replay `scripts/research/sweep_choch_body.py` (volume quét ≥ 1.7×, ngày thường, SL 0.5–3.5 ATR). R sau phí; mọi giai đoạn đã xem trước đó:

| | dev | val | old | 2026-07..12 | Tất cả | Số setup |
|---|---|---|---|---|---|---|
| Luật cũ | −0.078 | −0.036 | −0.040 | +0.067 | −0.038 ± 0.024 | 5057 |
| Luật mới | −0.092 | −0.052 | −0.051 | −0.006 | −0.056 ± 0.019 | 10073 |

- Cú quét cả hai luật cùng báo: luật mới sớm hơn ở 41%, trung vị 30 phút; nhóm sớm hơn được +0.27R/lệnh.
- Setup chỉ luật mới báo (6146): −0.141R/lệnh. Phần này lấy hết phần được.
- Đòi phá sâu hơn (0.25, 0.5 ATR) không khá hơn.

**Tiêu chí đặt trước (không kém luật cũ ở dev và val) không đạt.** Vẫn áp dụng vì trader chọn: method là scanner, cần thấy setup sớm nhất rồi tự
quyết. Quay lại luật cũ: để trống `choch_break_atr`. Các script replay cũ vẫn dùng luật cũ (`find_choch` không truyền `break_atr`).
