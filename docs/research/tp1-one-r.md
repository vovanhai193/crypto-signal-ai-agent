# Chốt ở TP1 phải lời ≥ 1R, TP2 ≥ 3R (26/12/2026)

**Trader yêu cầu:** lệnh nào chốt ở TP1 cũng phải lời ít nhất 1R; TP2 phải ≥ 3R, không có thì chốt hết ở TP1.

**Trước đó:** TP1 đã cách entry ≥ 1R nhưng chỉ chốt 40% ở đó, nên lời thực nhận là 0.4–0.8R (trend-pullback) và 0.68R
(liquidity-sweep). breakout-volume đóng hết ở 2R, không đổi.

**Luật mới** (`management.tp1_bank_r`, `setup_geometry.one_tp_r`/`two_tp_min_rr1`, `tp2_min_r`, `min_rr_tp2`):
- Tỷ lệ chốt ở TP1 = 1 / R của TP1, làm tròn lên tới 1%. Phần còn lại tới TP2, SL về entry.
- Không có mức H4 nào ≥ 3R: đóng hết ở TP1. trend-pullback trước đây đặt 1 TP ở 2R và để 30% chạy tiếp; bỏ cả hai.
- trend-pullback: TP1 gần hơn 1.1R thì cũng chỉ đặt 1 TP (chốt đủ 1R là đã gần hết lệnh).
- 1R là trước phí; phí trung vị khoảng 0.03R. Chỉ áp cho lệnh mới.

## Các cách chốt đủ 1R

`uv run python -m scripts.research.tp1_one_r run|report trend|sweep` (config ngày 25/12). Cùng lệnh, cùng SL, R sau phí:

| Cách | trend (1.817 lệnh) | so với cũ | sweep (10.073 lệnh) | so với cũ |
|---|---|---|---|---|
| Luật cũ | −0.026 | – | −0.055 | – |
| **Giữ TP1, chốt 1/R** | −0.023 | +0.003 ± 0.004 | −0.057 | −0.001 ± 0.001 |
| TP1 ở 2R, chốt 50% | −0.038 | −0.013 ± 0.005 | −0.055 | +0.001 ± 0.001 |
| TP1 ở 2.5R, chốt 40% | −0.042 | −0.016 ± 0.006 | −0.052 | +0.003 ± 0.003 |
| Đóng hết ở TP1 | −0.023 | +0.003 ± 0.009 | −0.059 | −0.004 ± 0.004 |

## Luật được chọn, chạy bằng code live

`uv run python -m scripts.research.tp1_one_r final`:

| | R sau phí | so với luật cũ | dev / val | Chạm TP1 | Thắng / hoà / thua |
|---|---|---|---|---|---|
| trend, luật cũ | −0.026 ± 0.053 | – | – | 21% | 31 / 13 / 56% |
| **trend, luật mới** | −0.046 ± 0.044 | −0.020 ± 0.018 | −0.009 / −0.029 | 30% | 36 / 10 / 54% |
| trend, như trên nhưng 1 TP vẫn ở 2R | −0.036 ± 0.050 | −0.010 ± 0.008 | −0.003 / −0.016 | 20% | 32 / 12 / 57% |
| sweep, luật cũ | −0.055 ± 0.019 | – | – | 19% | 30 / 15 / 56% |
| **sweep, luật mới** | −0.056 ± 0.019 | −0.001 ± 0.002 | +0.001 / −0.003 | 19% | 30 / 15 / 56% |

**Kết luận:** mọi lệnh chạm TP1 đều lời ≥ 1R (trước: 81%). Đây là đổi hình dạng thắng/thua, không phải cải thiện lãi:
liquidity-sweep như cũ; trend-pullback thắng thường xuyên hơn nhưng R trung bình có vẻ thấp hơn một chút (hơn 1 sai số chuẩn,
cả hai giai đoạn cùng dấu âm). 77% lệnh trend-pullback giờ chỉ có 1 TP.

**Kèm theo:** ⭐ High-Q của trend-pullback đòi TP1 ≥ 1.8R; với luật mới chỉ 4% số lệnh đạt điều kiện này (trước: 71%), nên hạ xuống
1.5R (42%). ⭐ trước và sau 26/12 vì vậy không so trực tiếp được.

## Bỏ khoá +0.15R ở 1.3R của liquidity-sweep (31/12/2026, trader yêu cầu)

Trước đó chạm 1.3R thì SL lên entry + 0.15R. Từ nay SL đứng yên tới TP1 (1.7R), chốt 59% rồi SL về entry. Replay cơ học, luật vào lệnh đang chạy,
chênh lệch R sau phí mỗi lệnh khi bỏ khoá (± sai số gộp theo ngày):

| Dữ liệu | Số lệnh | Có khoá | Bỏ khoá | Chênh |
|---|---|---|---|---|
| Mọi coin, mọi giai đoạn | 7262 | −0.048 | −0.046 | +0.002 ± 0.003 |
| 7/2024 – 6/2025 | 1666 | −0.090 | −0.097 | −0.007 ± 0.007 |
| 7/2025 – 6/2026 | 2198 | −0.051 | −0.051 | +0.001 ± 0.004 |
| 7/2022 – 5/2024 | 2780 | −0.032 | −0.031 | +0.002 ± 0.004 |
| 7/2026 – 12/2026 | 618 | +0.010 | +0.038 | +0.028 ± 0.011 |

Lệnh lãi > 0.5R: 30.4% → 31.8%; lệnh âm: 54.9% → 56.6%. Riêng BTC 4 năm (189 lệnh, 13 lệnh đổi kết quả): +6.3R → +11.4R.
Tức là trung tính, không phải cải thiện đã chứng minh. Lệnh mở trước khi đổi giữ kế hoạch đã lưu.
