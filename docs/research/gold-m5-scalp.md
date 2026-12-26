# Scalping vàng M5: kiểm trên giá spot 2010–2025 (26/12/2026)

**Kết luận: không luật nào qua. Không xây tín hiệu vào lệnh từ các ý tưởng này**, kể cả khi trade sàn forex với phí 0.01% mỗi vòng.

Dữ liệu: XAUUSD M5 của một sàn MT (huggingface `emjeh/xauusddatam5`, giờ server = New York + 7h), khớp HistData ở 2021 và nửa đầu 2025
(tương quan M5 ≥ 0.99). R/lệnh, ± sai số theo ngày, SL xét trước. Phí = spread + commission + trượt giá, % giá mỗi vòng.

## 1. Luật A (hồi về EMA20/VWAP, SL ≥ 0.5%, TP 2R, 19h–24h VN): TRƯỢT

Script `scripts/research/gold_m5_scalp.py`, commit `1da3b36` trước khi chạy. Tiêu chí: ≥ 300 lệnh, R sau phí 0.02% > 0 toàn kỳ và cả hai nửa.

| Kỳ | Lệnh | Trước phí | Phí 0.01% | Phí 0.02% |
|---|---|---|---|---|
| Binance 12/2025–12/2026 (nơi tìm ra luật) | 390 | +0.129 ± 0.057 | +0.109 | +0.090 |
| **Spot 2015–2025** | 3.596 | **+0.014 ± 0.014** | −0.006 | −0.025 |
| Nửa đầu / nửa sau | 1.787 / 1.809 | +0.017 / +0.012 | −0.003 / −0.008 | −0.023 / −0.028 |
| Spot 2010–2014 | 1.687 | +0.001 ± 0.023 | −0.019 | −0.039 |

2025 (+0.119) và 2026 (+0.129) tốt, nhưng 2016–2023 gần 0 hoặc âm. Các năm biến động mạnh trước đây (2011, 2020) không tốt hơn, nên chưa có
cơ sở nói "luật chạy tốt khi vàng biến động mạnh".

## 2. Sáu ý tưởng còn lại

Chọn trên 2010–2018 (28 biến thể tính cả luật hồi giá; không biến thể nào dương ở phí 0.02%), rồi kiểm một lần trên 2019–11/2025. Tiêu chí chốt trước: R sau phí 0.01% > 0
toàn kỳ và cả hai nửa.

| Ý tưởng | 2010–2018, phí 0.01% | 2019–2025 trước phí | 2019–2025, phí 0.01% | |
|---|---|---|---|---|
| Phá vỡ M5 có volume, SL ≥ 0.2%, TP 3R | +0.039 | +0.007 ± 0.040 | −0.038 | TRƯỢT |
| Phá biên mở phiên London, SL ≥ 0.2%, TP 1.5R | +0.031 | −0.004 ± 0.024 | −0.046 | TRƯỢT |

Phá biên NY 8:20 / 9:30, quét phiên Á, đánh ngược về VWAP: âm sau phí 0.01% ngay ở 2010–2018.

## Giới hạn

- Tick volume của nguồn này bị bẹt từ 2024 (108 tín hiệu volume năm 2024, 1 năm 2025). Phép thử volume chỉ đáng tin ở 2019–2023, vẫn âm ở 3/5 năm.
- Thiếu dữ liệu giữa 9/2025 → 30/11/2025. Không có spread thật: chưa đo của sàn nào.
- Mọi năm tới 11/2025 đã bị nhìn. Luật mới cho vàng chỉ còn kiểm sạch được bằng chạy tiếp về phía trước.
- Hai tuần cuối 12/2025, giá Binance và spot lệch tới ±0.3% (5–95%): cỡ hơn nửa SL 0.5%. Tín hiệu cho sàn forex phải lấy giá forex.

Script nháp phần 2 ở `data/research/gold/ideas*.py` (không vào git).

## 3. Gộp trend-pullback + liquidity-sweep (5 bước của trader, 26/12/2026)

Xu hướng M15 → hồi về vùng → quét đáy/đỉnh M5 → M1 hoặc M5 xác nhận → SL theo cấu trúc. Luật chính xác ở đầu
`scripts/research/gold_sweep_pullback.py`. Giá spot M1 (HistData), **chỉ 2010–2018**, 14h–24h VN, SL ≥ 0.15%, giữ tối đa 4h. R/lệnh ở TP 2R:

| Luật | Lệnh/tuần | Trước phí | Phí 0.01% |
|---|---|---|---|
| Đủ 5 bước, M1 xác nhận | 3.2 | −0.002 ± 0.034 | −0.063 |
| Đủ 5 bước, M5 xác nhận | 3.0 | −0.012 ± 0.035 | −0.072 |
| Bỏ xu hướng M15 | 3.9 | −0.002 ± 0.031 | −0.063 |
| Bỏ vùng hồi | 8.6 | +0.003 ± 0.020 | −0.058 |
| Bỏ quét thanh khoản | 8.5 | −0.005 ± 0.021 | −0.066 |
| Bỏ xác nhận | 5.1 | −0.023 ± 0.027 | −0.088 |

TP 1.5R / 3R: −0.007 / +0.010 trước phí (M1). SL ≥ 0.3%: −0.042 / −0.022 / +0.003 (TP 1.5 / 2 / 3R). Không bản đủ 5 bước nào dương ở phí 0.005%.
Đã soi 3 lệnh mẫu năm 2018: đúng mẫu quét rồi đảo chiều. **Chưa chạy 2019–2025** cho luật này vì không có bản nào đáng mang đi kiểm.
