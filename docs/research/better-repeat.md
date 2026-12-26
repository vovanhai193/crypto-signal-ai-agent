# Tín hiệu lặp lại khi lệnh trước còn mở (26/12/2026)

**Trader yêu cầu:** không chặn, nhưng chỉ gửi khi tín hiệu mới tốt hơn lệnh đang mở; không tốt hơn thì vào shadow.

Vì sao có chuyện này: `signals.dedupe_hours` chỉ chặn 12h, lệnh trend-pullback giữ tới 48h. 7 trong 47 tín hiệu trend-pullback live ra khi lệnh cùng coin + hướng còn mở.

**Đo gì là "tốt hơn"** (replay trend-pullback 2 năm, luật giữ 48h, 113 tín hiệu lặp lại sau 12h, R sau phí và funding, ± sai số theo ngày):

| So với lệnh đang mở | Số lệnh | R/lệnh |
|---|---|---|
| Số vùng trùng nhau (`confluence`) cao hơn | 38 | +0.141 ± 0.179 |
| bằng nhau | 38 | +0.078 ± 0.179 |
| thấp hơn | 37 | −0.287 ± 0.183 |
| Giá vào tốt hơn / xấu hơn | 36 / 77 | +0.004 / −0.032 |
| Volume xác nhận cao hơn / thấp hơn | 58 / 55 | −0.005 / −0.037 |
| RR của TP1 cao hơn / thấp hơn | 46 / 61 | −0.086 / −0.027 |
| Đủ 0 / 1 / 2 / 3 trong 4 dấu hiệu trên | 15 / 39 / 41 / 15 | −0.41 / +0.27 / −0.28 / +0.40 |

Chỉ số vùng trùng nhau xếp đúng thứ tự ở cả hai giai đoạn. Mẫu nhỏ, 9 dấu hiệu được thử: đây là gợi ý, chưa phải bằng chứng.

**Luật:** hơn hẳn (không tính bằng) mọi lệnh đang mở cùng method + coin + hướng. liquidity-sweep so bằng độ tin cậy do code chấm, **chưa kiểm được** vì replay không lưu điểm đó.

**Đọc lại sau:** shadow `repeat_not_better` trên `Shadow Summary`. Nếu nhóm này lãi hơn các lệnh lặp được gửi thì bỏ `repeat_by`.

## Chặn bao nhiêu giờ đầu (26/12/2026)

Trader hỏi 12h có chặt không, vì vùng hồi chính xác có thể tới sau vài giờ. Lệnh trước đã đóng thì không bị chặn; luật chỉ tính khi nó còn mở. trend-pullback, cùng replay:

| Ra sau lệnh trước | Nhiều vùng hơn | Giá vào tốt hơn (hồi sâu thêm) |
|---|---|---|
| 1–3h | 2 lệnh | −0.52 ± 0.18 (34) |
| 3–6h | −1.04 (11, thua cả 11) | −0.27 ± 0.22 (24) |
| 6–12h | +0.44 ± 0.30 (13) | −0.42 ± 0.23 (19) |
| 12–48h | +0.23 ± 0.18 (37) | −0.06 ± 0.20 (34) |

Lệnh đầu tiên: −0.04. **trend-pullback 12h → 6h** (thêm ~13 lệnh / 2 năm, mẫu rất nhỏ). liquidity-sweep giữ 12h: lặp lại sau 6–12h −0.02 ± 0.14 (58 lệnh, không xét độ tin cậy).
Trong giờ bị chặn, tín hiệu tốt hơn được lưu shadow `repeat_too_soon`: nhóm này lãi thì rút ngắn tiếp, lỗ thì giữ.
