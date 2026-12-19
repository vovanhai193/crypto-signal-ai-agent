# trend-pullback: xác nhận trước khi vào lệnh (19/12/2026)

Câu hỏi: có nên chờ thêm xác nhận rồi mới vào lệnh trend-pullback? Replay trên đúng các setup của bộ
luật chốt 19/12 (`docs/research/strategies-review-replay.md`), cùng dữ liệu, phí, cách chia dev/validation
và quản lý lệnh (40% TP1 / 40% 2.5R / 20% trailing). SL giữ nguyên mức giá theo cấu trúc; vào muộn thì
rủi ro lớn hơn, RR nhỏ hơn. Script: `scripts/research/trend_confirmation.py`. Các cơ chế lấy từ
trading-skills (`trading-entry`, `trading-patterns`, `trading-chart`).

| Cách vào (R/lệnh sau phí) | Lệnh/tuần | Dev | Validation | Winrate |
|---|---|---|---|---|
| Vào khi nến phản ứng đóng (đang dùng) | 56–68 | −0.041 ± 0.054 | −0.011 ± 0.049 | 41–44% |
| Buy-stop tại đỉnh nến phản ứng (pivot), hiệu lực 1 giờ | 46–56 | −0.033 ± 0.054 | 0.000 ± 0.048 | 43–46% |
| Buy-stop tại đỉnh nến phản ứng, hiệu lực 3 giờ | 49–60 | −0.028 ± 0.053 | −0.008 ± 0.047 | 44–46% |
| Chờ nến H1 sau đóng tiếp theo hướng lệnh | 36–44 | −0.038 ± 0.053 | +0.025 ± 0.048 | 45–49% |
| Chờ tối đa 3 nến đóng xác nhận | 42–52 | −0.035 ± 0.049 | −0.007 ± 0.046 | 46–48% |
| Vào ngay, nến sau không xác nhận thì thoát | 61–74 | −0.033 ± 0.035 | −0.007 ± 0.032 | 24–26% |
| + volume pocket pivot | 24–30 | −0.038 ± 0.071 | +0.001 ± 0.062 | 40–43% |
| + ADX(14) H1 > 20 | 34–44 | −0.065 ± 0.064 | −0.017 ± 0.055 | 39–42% |
| + Supertrend(10,3) H1 cùng hướng | 20–22 | −0.059 ± 0.060 | −0.057 ± 0.079 | 41–42% |

Nến thứ hai **có** thông tin: trong các lệnh vào ngay, lệnh mà nến sau xác nhận được +0.20 / +0.26R,
lệnh mà nến sau không xác nhận −0.28 / −0.24R. Nhưng chờ nó đóng thì entry xấu đi, ăn hết phần lời.

Kết luận: không cơ chế nào cải thiện ngoài sai số; không đổi luật bắt buộc. Buy-stop tại đỉnh/đáy nến
phản ứng là cách vào **thận trọng mà không mất lời** (ít lệnh hơn ~18%, winrate +2 điểm, R ngang) —
hợp làm lựa chọn cho trader. ADX và Supertrend không giúp; Supertrend cùng hướng còn tệ hơn (setup
hồi thường đúng lúc Supertrend H1 vừa đảo).

Đã áp (19/12/2026): snapshot trend-pullback có `setup_geometry.stop_entry` (mức đỉnh/đáy nến phản ứng,
hiệu lực `setup_geometry.stop_entry_valid_bars` = 3 nến); SKILL chép nó thành ý thứ 6 của `reasons`
("Vào thận trọng: buy-stop …, hiệu lực 3 giờ"). Luật vào lệnh và `entry` của tín hiệu không đổi.
