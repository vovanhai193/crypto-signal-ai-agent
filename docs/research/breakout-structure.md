# breakout-volume: mốc cấu trúc thay đỉnh/đáy 55 nến (22/12/2026)

Trader yêu cầu sau lệnh WLD #56: đỉnh 55 nến báo quá muộn. Breakout phải tính từ **đỉnh thấp nhất của sóng
giảm**, hoặc **biên trên** nếu đang đi ngang. Quyết định của trader: thay luật cũ và chạy live, sau khi đã xem
số replay.

## Định nghĩa (LONG; SHORT ngược lại)

- Sóng giảm: 2 đỉnh và 2 đáy swing H1 gần nhất (±5 nến) đều thấp dần, và chưa nến nào đóng vượt đỉnh gần nhất → mốc = đỉnh
  đó. Mốc sóng đã bị phá thì không báo lại, và nến nối tiếp cú phá đó cũng không tính là phá đi ngang.
- Không phải sóng giảm, và 24 nến H1 gần nhất cao ≤ 6 ATR → đi ngang, mốc = biên trên.
- Còn lại: không có mốc, không có tín hiệu.
- Nến H1 đóng vượt mốc ≥ 0.5 ATR, volume ≥ 2× trung bình 50 nến, thuận xu hướng H4
  (LONG: giá > EMA20 > EMA50 của nến H4 đã đóng), thân nến ≥ 1.5 ATR và ≥ 50% chiều dài nến. SL 2 ATR, đóng hết ở 2R, giữ 24h.

## Replay

62 coin, phí 0.1%, cùng dữ liệu và cách chia với `breakout-volume.md`. R/lệnh sau phí:

| | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| Luật cũ (55 nến, ≥ 1 ATR) | 64–71 | +0.108 ± 0.083 | +0.111 ± 0.069 |
| Mốc cấu trúc, chưa lọc H4 | 108–126 | +0.036 ± 0.063 | +0.044 ± 0.052 |
| Mốc cấu trúc + thuận H4 | 62–68 | +0.033 ± 0.075 | +0.045 ± 0.071 |
| **+ thân nến mạnh (luật hiện tại)** | 41–45 | +0.044 ± 0.092 | +0.138 ± 0.089 |
| · phá sóng | 4 | +0.157 | −0.068 |
| · phá vùng đi ngang | 38–41 | +0.031 | +0.153 |
| · **không** phải phá 55 nến (tín hiệu sớm) | 5–6 | −0.066 ± 0.150 | −0.209 ± 0.110 |
| Bị loại: thân nến yếu | 27–30 | +0.012 | −0.077 |
| Bị loại: H4 lẫn lộn (chưa xét thân) | 34–43 | +0.134 | +0.031 |
| Bị loại: H4 ngược (chưa xét thân) | 14–17 | −0.172 | +0.117 |

Fact chỉ hiện trên Telegram, trên luật hiện tại:

| | Dev có / không | Validation có / không |
|---|---|---|
| Nén biên độ (nến 12h trước ngắn hơn ≥ 15% so với 60 nến trước đó) | +0.157 / +0.024 | −0.065 / +0.199 |
| Mốc chạm ≥ 2 lần | +0.075 / +0.032 | +0.124 / +0.122 |
| Đóng ở 30% cuối nến | +0.054 / −0.040 | +0.094 / +0.325 |

- Review 22/12: nến mạnh thứ hai ra khỏi vùng đi ngang (nối tiếp cú phá) **vẫn tính**. Bỏ chúng thì luật còn
  −0.017 / +0.129; service tự chặn nếu nến đầu đã được gửi (lệnh còn mở, trong 12h).
- Live (500 nến H1, 400 nến H4) và replay (toàn bộ lịch sử) chọn đúng cùng nến: 144/144 trên 8 coin, 3000 nến cuối.
- SL đáy nến − 0.5 ATR, SL dưới vùng tích lũy, time stop, 50% ở 2R + trailing 72h: đã đo (22/12, trước bản sửa
  review), trader quyết định tạm giữ SL 2 ATR + 2R. Đáng thử lại trước tiên: từ giờ thứ 4, nến H1 đóng lại trong mốc
  thì cắt (+0.018 ± 0.011 / +0.014 ± 0.008 trên cùng lệnh).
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

## Chờ giá về mốc vừa phá? (22/12/2026, thăm dò)

`breakout_structure.py retest`. 4385 setup theo luật live, cùng giá SL; lệnh chờ 4 giờ, bỏ khi 2R của lệnh vào ngay chạm trước; không khớp
= 0R. TP tính lại 2R theo entry mới (cột cuối: giữ nguyên giá TP). R mỗi setup, sau phí:

| Mốc cách entry | Tỷ lệ setup | Khớp | Vào ngay | Chờ về mốc | Chênh | Chênh, giữ giá TP |
|---|---|---|---|---|---|---|
| < 0.5R | 26% | 60% | +0.005 | +0.013 | +0.008 ± 0.050 | +0.025 ± 0.046 |
| 0.5–0.75R | 35% | 41% | +0.044 | +0.003 | −0.041 ± 0.064 | −0.000 ± 0.056 |
| 0.75–1R | 21% | 24% | +0.218 | −0.034 | −0.252 ± 0.097 | −0.033 ± 0.162 |
| ≥ 1R (mốc ở SL hoặc xa hơn) | 19% | – | +0.168 | không vào được | – | – |

- Chờ hồi một đoạn cố định, 4 giờ, mọi setup: 0.25R −0.002 ± 0.032 (giữ giá TP +0.039 ± 0.028); 0.5R −0.062 ± 0.048
  (+0.030 ± 0.040). Chờ 8 giờ không tốt hơn.
- Chọn lọc ngược: vào ngay thì nhóm có về mốc trong 4 giờ −0.513, nhóm không về +0.416.
- Kết luận: không thêm dòng gợi ý chờ hồi. Khác liquidity-sweep: mốc càng xa thì chờ càng thiệt.
