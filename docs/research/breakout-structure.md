# breakout-volume: mốc cấu trúc thay đỉnh/đáy 55 nến (22/12/2026)

Trader yêu cầu sau lệnh WLD #56: đỉnh 55 nến báo quá muộn. Breakout phải tính từ **đỉnh thấp nhất của sóng
giảm**, hoặc **biên trên** nếu đang đi ngang. Quyết định của trader: thay luật cũ và chạy live, sau khi đã xem
số replay.

## Định nghĩa (LONG; SHORT ngược lại)

- Sóng giảm: 2 đỉnh và 2 đáy swing H1 gần nhất (±5 nến) đều thấp dần → mốc = đỉnh gần nhất.
- Không phải sóng giảm, và 24 nến H1 gần nhất cao ≤ 6 ATR → đi ngang, mốc = biên trên.
- Còn lại: không có mốc, không có tín hiệu.
- Nến H1 **đầu tiên** đóng vượt mốc ≥ 0.5 ATR, volume ≥ 2× trung bình 50 nến, thuận xu hướng H4
  (LONG: giá > EMA20 > EMA50 của nến H4 đã đóng), thân nến ≥ 1.5 ATR và ≥ 50% chiều dài nến. SL 2 ATR, đóng hết ở 2R, giữ 24h.

## Replay

62 coin, phí 0.1%, cùng dữ liệu và cách chia với `breakout-volume.md`. R/lệnh sau phí:

| | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| Luật cũ (55 nến, ≥ 1 ATR) | 64–71 | +0.108 ± 0.083 | +0.111 ± 0.069 |
| Mốc cấu trúc, chưa lọc H4 | 103–120 | +0.040 ± 0.063 | +0.048 ± 0.052 |
| Mốc cấu trúc + thuận H4 | 60–65 | +0.039 ± 0.075 | +0.050 ± 0.071 |
| **+ thân nến mạnh (luật hiện tại)** | 40–43 | +0.049 ± 0.093 | +0.150 ± 0.090 |
| · phá sóng | 4 | +0.117 | −0.041 |
| · phá vùng đi ngang | 36–38 | +0.039 | +0.169 |
| · **không** phải phá 55 nến (tín hiệu sớm) | 5–6 | −0.075 ± 0.143 | −0.184 ± 0.116 |
| Bị loại: thân nến yếu | 26–29 | +0.013 | −0.083 |
| Bị loại: H4 lẫn lộn (chưa xét thân) | 32–40 | +0.139 | +0.036 |
| Bị loại: H4 ngược (chưa xét thân) | 13–17 | −0.163 | +0.112 |

Fact chỉ hiện trên Telegram, trên luật hiện tại:

| | Dev có / không | Validation có / không |
|---|---|---|
| Nén biên độ (nến 12h trước ngắn hơn ≥ 15% so với 60 nến trước đó) | +0.162 / +0.027 | −0.060 / +0.214 |
| Mốc chạm ≥ 2 lần | +0.083 / +0.036 | +0.129 / +0.136 |
| Đóng ở 30% cuối nến | +0.058 / −0.028 | +0.106 / +0.335 |

- Trader yêu cầu lệnh phải thuận khung lớn (22/12/2026). Lọc H4 không đổi R/lệnh nhưng bỏ ~45% số lệnh.
- Bắt thuận D1 (EMA20/50 hoặc EMA50) không giúp: +0.00…+0.03 / +0.02…+0.03. Không dùng.
- Thân nến ≥ 1.5 ATR (ATR nến trước) và ≥ 50% chiều dài nến: chọn từ hơn 20 ngưỡng, xem cả hai phần dữ liệu.
- Ba fact trên không ổn định giữa hai phần nên không chặn; tính lại được từ nến theo `candle_ts`.
- Tín hiệu sớm (chưa phá đỉnh 55 nến) vẫn là phần kém nhất, dù là phần trader muốn thêm (WLD 16h).
- Không còn holdout sạch; swing 3/5 và ngưỡng đều đã xem trên cả hai phần.

## WLD 22/12

Mốc sóng giảm 0.2451 bị phá bởi nến đóng lúc 16h VN (0.2484, volume 2.4×): TP 0.2662 đã chạm. Luật cũ báo lúc
18h (đóng 0.2658, vào 0.26315) và dính SL. Một ca không chứng minh gì; bảng trên mới là thước đo.

Script: `scripts/research/breakout_structure.py`, dùng chung `toolkit.breakout.structure_break` với bản live.
