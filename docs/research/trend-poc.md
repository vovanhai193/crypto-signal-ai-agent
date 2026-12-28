# trend-pullback: PoC của sóng đẩy (28/12/2026)

Ý của trader: EMA chỉ là trung bình giá quá khứ; nên nhìn phản ứng nến tại đúng vùng PoC.

**Kết luận: làm nhãn để theo dõi, chưa thành luật.** Lệnh có nến xác nhận phản ứng tại PoC khá hơn các lệnh còn lại,
nhưng tự nó chưa chứng minh được là có lãi (+0.044 ± 0.047R).

## Định nghĩa

- Sóng đẩy: như `ob_fib`, từ đáy (SHORT: đỉnh) của 48 nến H1 trước đỉnh/đáy xu hướng tới đỉnh/đáy đó.
- PoC: chia giá thành ô 0.1 ATR H1, rải đều volume từng nến M15 của sóng đẩy vào các ô nó đi qua, lấy giữa ô nhiều nhất.
- Trùng PoC: một trong 2 nến H1 cuối có râu cách PoC ≤ 0.25 ATR (hoặc xuyên qua), và entry đã vượt PoC, không quá 1 ATR.

## Kết quả

Các lệnh đúng luật live, R sau phí 0.1%, chưa tính trượt giá, funding, OI; sai số gom theo tuần. Hàm đo chính là hàm live.

| | Lệnh | R/lệnh | trước 7/2024 | 7/24–6/25 | 7/25–6/26 | 7–12/26 | LONG | SHORT |
|---|---|---|---|---|---|---|---|---|
| Trùng PoC | 825 | +0.044 ± 0.047 | +0.01 | +0.01 | +0.07 | +0.14 | +0.012 | +0.064 |
| Không trùng | 2.543 | −0.081 ± 0.033 | −0.12 | −0.13 | −0.00 | −0.07 | −0.132 | −0.049 |

Chênh lệch **+0.125 ± 0.047R** (2.6 lần sai số), dương ở cả 4 giai đoạn. Thắng 44% so với 39%; tỷ lệ lệnh thua mà chưa từng được
+0.25R như nhau (21%).

## Đọc kết quả này cẩn thận

- Đây là yếu tố duy nhất đạt tiêu chí trong nhiều yếu tố đã thử cùng đợt. Thử nhiều thì dễ có một cái đẹp do may mắn.
- Trượt giá thêm 0.1% là phần lãi gần như hết (+0.011R). Chỉ 36/62 coin có lệnh trùng PoC là lãi; riêng 10 coin volume lớn nhất: −0.105R.
- Khoảng 16 lệnh/tháng trên toàn bộ coin của replay; live ít hơn.

Thử cùng đợt, không đạt: volume cạn dần khi hồi (−0.063 ± 0.058), hai đáy/đỉnh (−0.049 ± 0.051), xu hướng H4 bằng cấu trúc hoặc EMA50/200
(đoán đúng hướng ~48–50%, như EMA20/50), D1/H4, H1/M15 (tệ hơn), chỉ chạy coin top (tệ hơn).

## Đưa vào nhãn ⭐ High-Q (29/12/2026, trader yêu cầu)

High-Q của trend-pullback cần thêm `at_poc` (`review.high_q.poc`; không đo được = không có ⭐). Không chặn lệnh nào. Chưa đo riêng nhóm
"đủ điều kiện ⭐ cũ + trùng PoC". Lúc đổi, live có 4 lệnh ⭐ đã đóng, thua cả 4 (−4.2R): quá ít để kết luận, và là ⭐ theo luật cũ,
nên khi xem `by_quality_tier` phải tách trước/sau ngày deploy.

## Theo dõi

`GET /stats` → `by_poc_zone`; Sheet: cột `poc_zone`, cột Summary `PoC ✓` / `PoC ✗`, nhóm `poc_zone` ở Shadow Summary. Tín hiệu cũ không có nhãn.
Xem lại khi có ~50 lệnh đã đóng mang nhãn; không chỉnh 0.1 / 0.25 ATR giữa chừng.

Chạy lại: `uv run python -m scripts.research.trend_poc run`, rồi `report` (~10 giây, cần `data/research/`).
