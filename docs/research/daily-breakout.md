# Phá biên độ ngày kèm volume, BTC (27/12/2026)

Nguồn: "Volatility Breakout" trên Minara ([`outside-strategies.md`](./outside-strategies.md)). Thiết kế method shadow:
[`2026-12-27-daily-breakout-design.md`](../superpowers/specs/2026-12-27-daily-breakout-design.md).

## Luật

- Nến ngày (UTC) đóng cách giá đóng hôm trước > **0.4 × biên độ (high − low) hôm trước**, volume > **1.2 × trung bình 20 ngày** (tính cả nến đó).
- Vào ở giá mở cửa ngày kế, theo chiều phá. SL 1.5%. Đóng sau 5 ngày. Không TP.

Trang chỉ nói hệ số 0.4. SL và 5 ngày đọc ra từ danh sách 69 lệnh. Điều kiện volume là **mình suy ra**: không có nó khớp 39 lệnh (dựng ra 135),
có nó khớp **60/69** (dựng ra 65); lệnh của họ khớp luật giá có volume nhỏ nhất là 1.20×. 7 lệnh của họ không giải thích được.

## Kết quả, BTC

| | Lệnh | Thắng | R/lệnh |
|---|---|---|---|
| Trước năm họ backtest (6/2022–7/2025) | 144 | 23% | +0.357 ± 0.269 |
| Năm họ backtest | 46 | 35% | +0.448 ± 0.370 |
| Sau ngày công bố (18/7/2026) | 19 | 37% | +0.925 ± 0.832 |
| **Tổng** | 209 | 27% | **+0.428 ± 0.216** |
| Ngẫu nhiên | 1.037 | 22% | −0.043 ± 0.087 |

Tổng % theo năm: 2022 −9, 2023 +62, 2024 +28, 2025 +4, 2026 +50.

Biến thể (BTC, R/lệnh): hệ số 0.3 / 0.5 / 0.6: +0.36 / +0.44 / +0.54. Volume > 1.0 / 1.5 / 2.0×: +0.16 / +0.75 (114 lệnh) / +1.53 (33 lệnh).
SL 1 / 2 / 3%: +0.58 / +0.29 / +0.15. Giữ 3 / 10 ngày: +0.23 / +0.62. Tất cả dương, volume càng lớn càng tốt.

## Coin khác

- ETH +0.45 ± 0.24, SOL +0.16 ± 0.30, BNB +0.11 ± 0.20. Ba coin gộp +0.246 ± 0.168 (ngẫu nhiên +0.057).
- Mọi coin trừ BTC: −0.052 ± 0.086 (8.297 lệnh). SL 0.5 ATR D1: +0.062 ± 0.066, ngẫu nhiên +0.061. **Không dùng cho altcoin.**

## Khi chạy như hệ thống thật (`daily_breakout live`)

| | BTC | ETH |
|---|---|---|
| Replay | +0.428 | +0.451 |
| Vào trễ 15 phút | +0.395 | +0.266 |
| Vào trễ 60 phút | +0.289 | +0.274 |
| Mỗi chiều 1 lệnh (như bảng shadow) | +0.379 | +0.409 |
| ...và TP 10R | **+0.450 ± 0.205** | **+0.415 ± 0.210** |
| ...và TP 9.5R (đang dùng) | +0.431 | +0.381 |
| ...và TP 6R | +0.290 | +0.158 |

TP xa sát `risk.max_rr` (10) không làm hỏng luật; 9.5R chừa chỗ cho giá bị làm tròn. TP gần hơn thì hỏng: lãi nằm ở vài lệnh chạy xa.

## Vì sao chưa tin hẳn

- ~2 sai số chuẩn, sau khi xem khoảng 15 biến thể và nhiều chiến lược khác. ETH được chú ý sau khi đã xem số.
- Thắng 27%: chuỗi thua dài là bình thường. Từ 7/2025, 3 lệnh lớn nhất chiếm 44.5 trong tổng +57.3%.
- Chưa tính funding (giữ tới 5 ngày). Dữ liệu cũ đã xem hết; chỉ còn dữ liệu mới.

Script: `daily_breakout_fit.py` (tìm điều kiện volume), `daily_breakout.py report|live`.
