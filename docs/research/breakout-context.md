# breakout-volume: thêm bối cảnh (đường tới TP, BTC, đỉnh 55 nến) — không đạt (26/12/2026)

Từ 20 lệnh live lỗ −8.8R (2 TP, 14 SL). Trader chọn "phương án A": chuyển sang shadow, thêm 3 điều kiện, kiểm **một lần** trên
`data/research/recent` (40 coin, 7/2026 → 15/12/2026). Tiêu chí commit trước khi chạy (a6fd0ca): R sau phí > 0 **và** hơn luật live.

- **room**: không có đỉnh swing H4 (±3 nến, 120 nến H4) giữa entry và TP 2R.
- **btc**: BTC H4 không ở xu hướng ngược lệnh (giá / EMA20 / EMA50).
- **bar55**: nến H1 cũng đóng vượt đỉnh 55 nến.

R/lệnh sau phí, SE theo ngày (`uv run python -m scripts.research.breakout_context`):

| | dev | val | **7–12/2026** |
|---|---|---|---|
| Luật live | +0.044 ± 0.092 | +0.137 ± 0.089 | −0.074 ± 0.072 (785 lệnh) |
| **Thêm cả 3** | +0.048 ± 0.122 | +0.266 ± 0.119 | **−0.233 ± 0.104** (384 lệnh) |
| Bị 3 điều kiện loại | +0.035 | +0.021 | +0.071 ± 0.084 |
| Chênh so với live | +0.004 ± 0.059 | +0.129 ± 0.058 | −0.158 ± 0.071 |
| room có / không | +0.037 / +0.045 | +0.222 / +0.037 | −0.188 / +0.043 |
| btc có / không | +0.065 / −0.264 | +0.147 / +0.041 | −0.135 / +0.295 |
| bar55 có / không | +0.071 / −0.066 | +0.178 / −0.209 | −0.077 / −0.032 |

**Không đạt cả hai tiêu chí.** Không thêm điều kiện nào; không chỉnh ngưỡng trên giai đoạn này. Luật live cũng âm ở 7–12/2026, nên
breakout-volume giữ `mode: shadow`. Giai đoạn 7–12/2026 giờ đã dùng cho breakout; dữ liệu mới chỉ còn từ forward (shadow).

## Đo thăm dò trước đó (dev / val, không có tiêu chí chốt trước)

- Volume 12 nến trước cạn (< 0.8× 50 nến trước đó): có +0.149 / −0.010, không +0.009 / +0.205. Cạn + nén: +0.177 / −0.104.
- OI 4h tăng, CVD 24h thuận, D1 thuận, taker nến phá ≥ 55%: không giúp. Điểm 10 yếu tố: 8–10 điểm +0.155 / −0.129.
- TP 1R / 1.5R / 3R, SL sau nến phá, SL sau mốc: khác biệt trong sai số.
- Ghép với trend-pullback: trend-pullback trong 72h sau breakout mạnh −0.176 / −0.010 (không có: +0.017 / +0.011); breakout trong 12h sau
  khi hồi chạm vùng −0.145 / +0.023 (không có trong 24h: +0.066 / +0.150).
- Chuỗi 20 lệnh liên tiếp ≤ −8.8R: 23% số chuỗi trong replay.
