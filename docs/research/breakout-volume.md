# Replay: volume breakout trên H1 (19/12/2026)

> Mốc 55 nến đã bị thay bằng mốc cấu trúc ngày 22/12/2026: [`breakout-structure.md`](./breakout-structure.md).

Luật `breakout-volume` của trading-skills chuyển sang crypto futures H1, chạy cơ học (không LLM):
nến H1 đóng vượt đỉnh N nến trước (SHORT: thủng đáy) với volume ≥ V × trung bình 50 nến. Vào lệnh ở
giá đóng. Script: `scripts/research/breakout_replay.py` (`events`, `report`). Cùng dữ liệu, cách chia
và thống kê với `review_replay`: 62 coin, dev 7/2024–6/2025, validation 7/2025–6/2026, phí 0.1%
notional, SE theo ngày, 1 lệnh mở mỗi (coin, hướng), ATR% H1 trong khoảng của screener. Holdout
`data/research/recent` đã dùng hết (19/12), không đọc.

Tiêu chí chốt trước: R/lệnh sau phí > 0 ở cả dev và validation, ≥ 300 lệnh mỗi phần, biến thể chọn
trên dev.

## Luật gốc (đỉnh 20 nến, volume ≥ 1.5×, SL 2 ATR H1)

| Quản lý | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| Đóng hết ở 2R, giữ 24h | 239–267 | +0.017 ± 0.048 | −0.003 ± 0.040 |
| 50% ở 1.5R, trailing swing H1 tới 4R | 209–238 | +0.009 ± 0.046 | −0.011 ± 0.040 |
| 50% ở 2R, phần còn lại trailing, giữ 72h | 170–196 | +0.042 ± 0.056 | −0.001 ± 0.048 |

Hoà vốn — đã tốt hơn trend-pullback (−0.04 / −0.01) và liquidity-sweep (−0.10 / −0.04) — nhưng
quá nhiều lệnh. SL dưới nến phá (thay 2 ATR) tệ hơn một chút.

## Cú phá mạnh thì tốt hơn (chọn trên dev, 144 tổ hợp, mỗi phần ≥ 300 lệnh)

| Biến thể | Quản lý | Lệnh/tuần | Dev | Validation |
|---|---|---|---|---|
| **Đơn giản**: volume ≥ 1.5× + giá cách EMA20 H1 > 2.5 ATR | 2R, 24h | 113–123 | +0.092 ± 0.070 | +0.051 ± 0.054 |
| | runner 72h | 82–95 | +0.141 ± 0.090 | +0.044 ± 0.071 |
| **Phá mạnh**: volume ≥ 2× + phá đỉnh 55 nến + vượt ≥ 1 ATR | 2R, 24h | 64–71 | +0.108 ± 0.083 | **+0.111 ± 0.069** |
| | runner 72h (tốt nhất trên dev) | 52–60 | +0.162 ± 0.096 | +0.078 ± 0.087 |

Từng yếu tố (luật gốc, quản lý 50% / trailing): volume ≥ 3× +0.062 / +0.036; phá đỉnh 55 nến +0.071 /
+0.015; nến phá vượt > 1 ATR +0.051 / +0.076; giá cách EMA20 H1 > 2.5 ATR +0.087 / +0.043 (≤ 2.5 ATR:
−0.024 / −0.035). Xu hướng H4 cùng hay ngược hướng không khác nhau; nến đóng sát đỉnh không giúp.
Phiên giờ không ổn định giữa hai phần.

## Độ vững (cả hai phần gộp, runner 72h)

- Dương ở 7/9 quý trọn vẹn (âm: 2024Q2 lẻ, 2026Q2); LONG và SHORT như nhau.
- ~2/3 số coin dương; bỏ 5 coin lời nhất vẫn dương (+0.07 / +0.09).
- Dương với mọi kiểu quản lý, kể cả đóng hết ở 2R — không chỉ nhờ vài lệnh chạy xa. Bỏ 5% lệnh
  lời nhất thì âm (đặc trưng của đánh theo đà).
- Phí ≈ 0.033R/lệnh (SL 2 ATR khá rộng nên phí nhẹ).

## Kết luận

Lần đầu tiên một luật cơ học dương ở cả dev lẫn validation sau phí: kiểu **đánh theo đà** (cú phá có
volume, giá đã chạy xa EMA) chứ không phải chờ hồi. Nhưng: (1) chưa có ý nghĩa thống kê chắc chắn
(validation +0.11 ≈ 1.6 SE); (2) chọn từ 144 tổ hợp trên dev, và validation được xem cho 12 tổ hợp
đứng đầu — có thiên lệch chọn; (3) không còn holdout sạch. Thước đo thật là forward test ở chế độ
shadow. Số lệnh 50–120/tuần trên 62 coin: cần trần/xếp hạng để trader chỉ nhận vài setup mạnh nhất.

Ví dụ PUMP 17/12: luật đơn giản ra LONG lúc 10:00 và 11:00 (UTC+7, volume 1.5–1.6×, cách EMA20
2.8–3.7 ATR) khi EMA20 H4 còn dưới EMA50 — nhịp mà trend-pullback và liquidity-sweep đều bỏ lỡ.

## Đã xây (19/12/2026)

Method `breakout-volume` (`toolkit/breakout.py`, `.claude/skills/breakout-volume/SKILL.md`), `live`,
đúng biến thể "phá mạnh" + đóng hết ở 2R trong 24h. Độ vượt ≥ 1 ATR đo từ đỉnh/đáy **20** nến (đúng
cách replay đo), giá đóng phải vượt đỉnh/đáy 55 nến. Đã kiểm trên SOL, ENA, DOGE: code live chọn
đúng từng nến như replay (151 / 145 / 188, không lệch). Trần riêng 5 lệnh, tối đa 3 coin phân tích
mỗi lượt (xếp theo volume, chỉ để cắt — không có xếp hạng nào giữ được qua replay).

