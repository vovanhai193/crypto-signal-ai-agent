# Nhấn chìm cách nến + tin phá đỉnh hồi (27/12/2026)

**Vì sao:** PUMP LONG, nến H1 đóng lúc 2h ngày 27/12 (giờ VN) đạt 8/9 điều kiện của trend-pullback, chỉ hụt mẫu nến:
giữa nến đỏ và nến xanh bao trọn nó có một nến xanh nhỏ. Trader muốn thấy trường hợp này.

**Đã duyệt trong trao đổi:**
1. *Nhấn chìm cách 1–2 nến nghỉ* là mẫu nến xác nhận → tín hiệu, khi mọi điều kiện khác đạt. Nến nghỉ: thân ≤ `small_body_atr`,
   màu nào cũng được. Nến xác nhận có thân thật, bao trọn các nến nghỉ và chuỗi nến ngược chiều (≤ `engulf_max_bars`).
   Tin có dòng "chờ hồi về 38–50% nến xác nhận". Entry vẫn là giá live.
2. *Phá đỉnh hồi H1 gần nhất* (SHORT: đáy hồi) mà không có mẫu nến → tin THEO DÕI, không entry/SL/TP. Đỉnh hồi = swing ±1 nến
   mới nhất sau đỉnh xu hướng; phá = nến H1 đầu tiên đóng vượt **thân** của nó. Mọi điều kiện khác như luật vào lệnh.
3. Có cả hai → chỉ tín hiệu, kèm dòng "Phá đỉnh hồi H1".
4. Mọi tin THEO DÕI có nút mở coin trên Binance.
5. Không có câu "replay chưa có lãi" trong tin.

**Không làm:** không chặn LONG dù replay yếu hơn; không đặt lệnh; không đổi SL/TP; không tính cách 3 nến (kém hơn).

**Các cách đã cân nhắc:** chỉ THEO DÕI cho cả hai (bỏ: trader muốn tín hiệu, replay của cách 1–2 nến không kém luật cũ);
"nến mạnh vượt đỉnh 3 nến" làm mẫu (bỏ: −0.045R, đổi dấu giữa các giai đoạn); một loại chung (bỏ: hai loại khác độ tin cậy).

**Lựa chọn của tôi:** công tắc `setup_geometry.engulf_max_pause` (0 = tắt) và `trend_watch.pullback_break`; nhãn
`zone_type` thêm đuôi `+after_pause` để thống kê riêng; tin phá đỉnh nhớ riêng với tin đảo chiều cũ (mỗi loại 1 tin / 12h);
tin THEO DÕI không kiểm funding/OI (như tin cũ).

Số liệu: `docs/research/pause-engulf.md`.
