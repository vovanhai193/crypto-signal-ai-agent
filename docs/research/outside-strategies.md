# Chiến lược từ bên ngoài: Donut D0 và Minara (27/12/2026)

Trader gửi các chiến lược quảng cáo trên d0.getdonut.ai và minara.ai để học và áp dụng. Mỗi cái được dựng thành luật cơ học rồi replay, không LLM.
Dữ liệu: `older` + `hist` + `recent` (6/2022 → 15/12/2026, 40–64 coin mỗi giai đoạn). Phí 0.1% khứ hồi, **chưa tính funding**. ± = sai số chuẩn gom theo ngày.
"Ngẫu nhiên" = cùng coin, cùng chiều, cùng cỡ SL và cách thoát, vào ở thời điểm khác.

**Kết luận:** chỉ một luật đáng theo dõi: Volatility Breakout khung ngày trên BTC ([`daily-breakout.md`](./daily-breakout.md)). Phần còn lại không dùng.

## Mẫu đảo chiều (`scripts/research/outside_candles.py`)

| Luật | Lệnh | Thắng | R/lệnh | So với ngẫu nhiên |
|---|---|---|---|---|
| Engulfing Day D1, SL 2 ATR, thoát ở giá mở cửa có lãi đầu tiên | 9.501 | 79% | +0.003 ± 0.012 | −0.003 ± 0.012 |
| Bản gốc Larry Williams (nến bao đóng dưới đáy hôm trước → mua) | 3.524 | 80% | −0.008 ± 0.019 | +0.010 ± 0.019 |
| Three-Signal SHORT H4 (RSI ≥ 70, MACD yếu dần, nhấn chìm giảm) | 2.066 | 41% | −0.106 ± 0.041 | +0.019 ± 0.040 |
| Phân kỳ OBV H4 | 7.609 | 41% | −0.030 ± 0.023 | +0.003 ± 0.023 |
| Phân kỳ OBV H1 | 30.343 | 37% | −0.065 ± 0.013 | −0.015 ± 0.013 |

- Engulfing Day thắng 79% là do cách thoát: lãi trung bình 0.24R, lỗ 0.84R, cần ~78% mới hoà. Tỷ lệ thắng không nói gì nếu thiếu R trung bình.
- Thêm RSI + MACD làm SHORT tệ hơn 0.10 ± 0.04R so với chỉ nến nhấn chìm.
- Phân kỳ so với cùng kiểu đỉnh/đáy mới mà OBV không phân kỳ: +0.001 ± 0.024R (H4), +0.015 ± 0.015R (H1). Không thêm thông tin.
- Three-Signal không có định nghĩa công khai: ba điều kiện và TP/SL là cách hiểu của mình.

## Projected Price Move của Donut (`projected_move.py`, `projected_move_card.py`)

Luật không công bố. Bản dựng (sóng H4 → hồi 30–90% → phá trendline, TP = độ dài sóng trước): −0.020 ± 0.029R, thắng 28%, kém ngẫu nhiên 0.077 ± 0.029R.
Thẻ của họ ghi 47.85% thắng nên **không phải cùng luật**; con số này không bác bỏ họ.

- Thẻ (489 lệnh, +1.29%/lệnh, PF 1.38, +314.84%) khớp với lãi kép, vị thế 25% tài khoản (5% × 5): tự nhất quán.
- Nhưng cả 7 coin đều giảm 38–97% trong giai đoạn đó, và TRUMP, PUMP chưa có futures vào ngày bắt đầu, nên danh sách coin được chọn sau.
- Chọn coin quyết định kết quả: cùng luật của mình, 7 coin của họ +32%, 7 coin ngẫu nhiên −35% (trung vị), 7 coin đẹp nhất +521%.

## Minara Top Strategies (`minara_rules.py`)

Trang cần đăng nhập, đọc ngày 27/12/2026. Có luật bằng lời, danh sách khớp lệnh và lãi từ ngày công bố; giá khớp trùng giá Binance.

| Chiến lược | Trên trang | Replay |
|---|---|---|
| Volatility Breakout (BTC D1) | +62.3% | BTC +0.43 ± 0.22R → [`daily-breakout.md`](./daily-breakout.md) |
| Trend Momentum Swing (BTC H1) | +135.9% | −0.035 ± 0.015R; vị thế thật ~6–7 lần vốn; thiếu bộ lọc ATR, chỉ khớp 5/8 lệnh kiểm |
| BTC Compass 60 (giá so MA 60 ngày) | +55.5% | BTC Sharpe 0.80 từ 2022, từng sụt 57%; trung bình mọi coin Sharpe 0.28 |
| AI SuperTrend (BTC H4) | +58.1% | SuperTrend(10, 3) thường: BTC −26%, Sharpe 0.11; phần chấm điểm không dựng được |
| ETH KC, Version 27, HYPE Trend, Major Trend CTA, CoinFull Prime, Barren Wuffet | +55% … +8.050% | Chưa kiểm: luật thiếu hoặc không công bố |

BTC giảm 41.6% trong 90 ngày trước khi đọc, nên bảng xếp hạng 90 ngày ưu ái chiến lược có SHORT.

Đọc cả 414 chiến lược và đo từng yếu tố trên 3 method: [`minara-factors.md`](./minara-factors.md).
