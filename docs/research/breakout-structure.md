# breakout-volume: mốc cấu trúc thay đỉnh/đáy 55 nến (22/12/2026)

Trader yêu cầu sau lệnh WLD #56: đỉnh 55 nến báo quá muộn. Breakout phải tính từ **đỉnh thấp nhất của sóng
giảm**, hoặc **biên trên** nếu đang đi ngang. Quyết định của trader: thay luật cũ và chạy live, sau khi đã xem
số replay.

## Định nghĩa (LONG; SHORT ngược lại)

- Sóng giảm: 2 đỉnh và 2 đáy swing H1 gần nhất (±5 nến) đều thấp dần → mốc = đỉnh gần nhất.
- Không phải sóng giảm, và 24 nến H1 gần nhất cao ≤ 6 ATR → đi ngang, mốc = biên trên.
- Còn lại: không có mốc, không có tín hiệu.
- Nến H1 **đầu tiên** đóng vượt mốc ≥ 0.5 ATR, volume ≥ 2× trung bình 50 nến, thuận xu hướng H4
  (LONG: giá > EMA20 > EMA50 của nến H4 đã đóng). SL 2 ATR, đóng hết ở 2R, giữ 24h.

## Replay

62 coin, phí 0.1%, cùng dữ liệu và cách chia với `breakout-volume.md`. R/lệnh sau phí:

| | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| Luật cũ (55 nến, ≥ 1 ATR) | 64–71 | +0.108 ± 0.083 | +0.111 ± 0.069 |
| Mốc cấu trúc, chưa lọc H4 | 103–120 | +0.040 ± 0.063 | +0.048 ± 0.052 |
| **Mốc cấu trúc + thuận H4 (luật hiện tại)** | 60–65 | +0.039 ± 0.075 | +0.050 ± 0.071 |
| · phá sóng | 6 | +0.089 | −0.147 |
| · phá vùng đi ngang | 55–59 | +0.033 | +0.070 |
| · **không** phải phá 55 nến (tín hiệu sớm) | 10 | −0.059 ± 0.119 | −0.207 ± 0.089 |
| Bị lọc: H4 lẫn lộn (mixed) | 32–40 | +0.139 | +0.036 |
| Bị lọc: H4 ngược | 13–17 | −0.163 | +0.112 |
| Luật hiện tại nhưng vượt ≥ 1 ATR | 36–39 | +0.090 | +0.111 |

- Trader yêu cầu lệnh phải thuận khung lớn (22/12/2026). Lọc H4 không đổi R/lệnh nhưng bỏ ~45% số lệnh.
- Bắt thuận D1 (EMA20/50 hoặc EMA50) kém hơn không lọc: +0.00…+0.03 / +0.02…+0.03. Không dùng.
- Luật gần hoà vốn; tín hiệu sớm (chưa phá đỉnh 55 nến) là phần kém nhất.
- `min_break_atr: 1.0` đưa kết quả về gần luật cũ, nhưng bỏ lỡ ca WLD 16h (vượt 0.74 ATR).
- Không còn holdout sạch; swing 3/5 và ngưỡng đều đã xem trên cả hai phần.

## WLD 22/12

Mốc sóng giảm 0.2451 bị phá bởi nến đóng lúc 16h VN (0.2484, volume 2.4×): TP 0.2662 đã chạm. Luật cũ báo lúc
18h (đóng 0.2658, vào 0.26315) và dính SL. Một ca không chứng minh gì; bảng trên mới là thước đo.

Script: `scripts/research/breakout_structure.py`, dùng chung `toolkit.breakout.structure_break` với bản live.
