# trend-pullback: cải thiện điểm vào lệnh (27/12/2026)

**Trader hỏi:** thua có thể do điểm vào, có cách nào cải thiện không? Ghi chú này gom những gì đã đo, hai phép thử nhanh mới, và các đề nghị. **Chưa đổi luật nào.**

## Vì sao điểm vào là vấn đề

- Ở mọi khoảng cách 1R–10R, tỷ lệ chạm mục tiêu trước SL không hơn tung đồng xu ([`exit-grid.md`](./exit-grid.md)). Đổi TP không sửa được.
- Bản thân xu hướng EMA20/50 H4 không báo trước hướng giá: 24 giờ sau, giá đi đúng hướng 47.5% số lần (đo 16/12/2026). Vì vậy chỉnh nến xác nhận nhiều lần vẫn quanh hoà vốn.

## Đã đo, không giúp (đừng đo lại)

| Cách | Kết quả |
|---|---|
| Chờ thêm 1–3 nến, buy-stop trên đỉnh nến, ADX, Supertrend H1 | Trong sai số ([`trend-confirmation.md`](./trend-confirmation.md)) |
| Lệnh chờ ngay tại vùng, chờ hồi 38–62% nến xác nhận | Không hơn vào ngay ([`pause-engulf.md`](./pause-engulf.md)) |
| Bỏ điều kiện đóng qua EMA50, bỏ volume | Không hơn; bỏ volume thì tệ hơn ([`trend-ema50.md`](./trend-ema50.md)) |
| Đổi ngưỡng xu hướng, Fibo 0.5–0.618 | Trong sai số ([`trend-fib.md`](./trend-fib.md)) |
| Xu hướng D1 với điểm vào H4, chặn vùng D1 | Không hơn ([`d1-zone.md`](./d1-zone.md)) |
| Độ rộng thị trường, coin mạnh/yếu, EMA200, RSI | Không tách được lệnh ([`minara-factors.md`](./minara-factors.md)) |

## Hai phép thử nhanh mới

`uv run python -m scripts.research.trend_entry_ideas`, định nghĩa và cổng commit trước khi chạy. Tối đa 2 lệnh mỗi hướng mỗi giờ như Desk. Chênh lệch R/lệnh so với phần còn lại:

| Nhóm | Lệnh | R, luật live | Chênh, luật live | Chênh, cách thoát đề nghị | old / dev / val / rec (live) |
|---|---|---|---|---|---|
| Giá nén trước nến xác nhận | 1.070 | +0.028 | +0.121 ± 0.050 | +0.063 ± 0.058 | +0.10 / +0.02 / +0.14 / +0.46 |
| ...chỉ SHORT | 671 | +0.105 | +0.197 ± 0.064 | +0.131 ± 0.075 | +0.23 / −0.04 / +0.21 / +0.58 |
| ...chỉ LONG | 399 | −0.088 | −0.041 ± 0.070 | −0.062 ± 0.076 | −0.07 / +0.08 / −0.09 / −0.04 |
| SHORT so với LONG | 1.956 | +0.001 | +0.126 ± 0.059 | +0.136 ± 0.068 | +0.12 / −0.02 / +0.22 / +0.11 |
| Coin vừa có cú phá breakout-volume cùng chiều trong 72 giờ | 1.352 | −0.099 | −0.079 ± 0.045 | −0.117 ± 0.052 | −0.10 / −0.19 / +0.02 / +0.02 |

- **Giá nén** qua cổng với luật live, không qua với cách thoát mới (dev −0.09). Nó đã được thấy trước ở bài Minara nên đây không phải bằng chứng mới. Chỉ có ở SHORT.
- **LONG lỗ −0.125R/lệnh, SHORT hoà vốn.** Có thể chỉ do altcoin giảm phần lớn giai đoạn này; dev không có chênh lệch.
- **Hồi về sau cú phá mạnh lại kém hơn**, trái với dự đoán, và chỉ ở old và dev. Bỏ ý này.
- Nhóm "cú phá ngược chiều trong 72 giờ" không có lệnh nào (H4 không kịp đảo), không đo được.

## Đề nghị, theo thứ tự

1. **Vào bằng M15 tại vùng H1/H4, SL ngắn hơn. ĐÃ ĐO, KHÔNG DÙNG** (−0.162R so với −0.087R của luật live, [`trend-m15-entry.md`](./trend-m15-entry.md)). Ý ban đầu: Giá chạm vùng setup như luật hiện tại, nhưng thay vì đợi nến H1 đóng qua EMA50 thì đợi M15 đổi cấu trúc (CHoCH, dùng lại code của
   liquidity-sweep), SL dưới đáy M15 vừa tạo. Vào sớm hơn và SL gần hơn, nên cùng một nhịp giá cho nhiều R hơn: đúng ý "lãi lớn hơn rủi ro". Rủi ro: phí và trượt giá tính theo R tăng, dễ bị quét SL, nhiều tín
   hiệu hơn. Dấu hiệu tham khảo: giữ điểm vào cũ mà SL còn một nửa thì không tệ hơn (+0.020 so với −0.008R khi trailing 3 ATR), nhưng thêm trượt giá 0.1% thì phần hơn gần như mất.
   Đo bằng replay, chốt trước: cả bốn giai đoạn hơn luật live, |t| ≥ 2, tính cả trượt giá. Không đạt thì bỏ.
2. **Nhãn "giá nén" (fact, không chặn).** Ghi vào signal/shadow như `fib_zone`, 120 nến / 12 nến, mốc ~0.1. Xem riêng SHORT và LONG sau ~50 lệnh đóng.
3. **Theo dõi LONG và SHORT riêng** trên lệnh live. Chưa chặn LONG: có thể chỉ do giai đoạn thị trường.
4. **Nhận ra "nhịp hồi cuối" của xu hướng** (trader đã chọn để dành). Cần thống nhất cách định nghĩa trước khi đo.

Ý 1 đã không đạt: các cách vào quanh xu hướng EMA H4 coi như đã thử hết. Lúc đó nên xem lại chính cách chọn xu hướng, hoặc đưa method về shadow, dựa trên kết quả live cuối tháng.

## Các đề nghị đang chờ, chưa làm

| Đề nghị | Method | Ghi chú |
|---|---|---|
| Bỏ TP 2R, trailing 3 ATR H1 từ lúc vào (đã viết code 27/12/2026, chưa deploy) | breakout-volume (shadow) | [`exit-grid.md`](./exit-grid.md); sau khi sửa số chỉ còn +0.013 ± 0.016R, chưa chắc hơn TP 2R |
| Chốt 1/3 ở 3R, còn lại trailing 3 ATR, thay chốt 1R ở TP1 | trend-pullback (live) | như trên; sau khi sửa số vẫn dưới hoà vốn một chút (−0.017R) |
| Giữ nguyên SL/TP | liquidity-sweep | như trên |
| Nhãn "giá nén" | trend-pullback | ý 2 ở trên |
