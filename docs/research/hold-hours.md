# Giữ lệnh tối đa bao lâu: 24h hay 48h (26/12/2026)

**Trader yêu cầu** nâng 24h lên 48h. Replay `uv run python -m scripts.research.hold_hours trend|sweep`: cùng lệnh, SL, TP và cách quản lý như live, chỉ đổi giờ
giữ. R sau phí và funding ước tính (0.01% mỗi 8h), ± sai số theo ngày.

| Giữ tối đa | trend-pullback (1.799 lệnh) | so với 24h | liquidity-sweep (9.993 lệnh) | so với 24h |
|---|---|---|---|---|
| 12h | −0.049 | −0.002 ± 0.018 | −0.077 | −0.013 ± 0.010 |
| 24h | −0.047 | – | −0.064 | – |
| 36h | −0.051 | −0.004 ± 0.017 | −0.071 | −0.007 ± 0.006 |
| **48h** | −0.033 | +0.015 ± 0.021 (dev +0.004, val +0.024) | −0.070 | −0.006 ± 0.008 |
| 72h | −0.022 | +0.025 ± 0.024 | −0.072 | −0.009 ± 0.010 |

Từ 24h lên 48h: trend-pullback thắng 36% → 42%, giữ trung bình 13.5h → 17.7h; liquidity-sweep thắng 30% → 31%, 15.1h → 22.3h.

**Quyết định:** trend-pullback 48h; liquidity-sweep giữ 24h (không được gì, chiếm 5 chỗ của nó lâu hơn gần 50%); breakout-volume (shadow) giữ 24h.
Mọi chênh lệch đều trong sai số: đây là cho lệnh theo xu hướng thêm thời gian, không phải cải thiện lãi đã chứng minh.

**Lưu ý khi đọc số live:** lệnh trend-pullback đóng trước 26/12/2026 theo luật 24h. `EXPIRED` trước và sau ngày này không so trực tiếp được.
