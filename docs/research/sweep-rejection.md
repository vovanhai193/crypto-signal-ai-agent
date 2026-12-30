# Cú quét phải để lại râu, CHoCH phải phá cả râu và để lại FVG (30/12/2026)

Từ lệnh #102 STRK SHORT (−0.76R). Hai điểm trader chỉ ra:

- **Nến quét** H1 19h (giờ VN) có râu trên chỉ 25% chiều dài nến và đóng ở 75% biên độ: phe LONG chưa yếu, giống sắp breakout.
- **CHoCH**: nến M15 đóng 0.06643, dưới đáy thân 0.06661, nhưng râu 0.06625 chưa phá râu 0.06605.

Luật mới (trader yêu cầu):

- `liquidity.choch_break_wick`: **thân phá thân, râu phá râu**. Râu của nến phá phải vượt râu xa nhất trong 5 nến của swing; giá đóng không cần vượt râu.
- `liquidity.min_wick_ratio: 0.33`: râu từ chối của nến quét ≥ 33% chiều dài nến. **Chỉ cảnh báo** (dòng ⚠️, không có ⭐), không chặn: replay và 20 lệnh live đều không cho thấy có ích (trader chọn 30/12). Trader không cho con số;
  33% là mức nhẹ nhất trong các mức đã thử mà vẫn loại STRK.

Replay `scripts/research/sweep_rejection.py` (R sau phí, vào ở giá đóng; mọi giai đoạn đã xem trước đó):

| CHoCH | Râu nến quét | Số setup | Tất cả | dev | val | old | 2026-07..12 |
|---|---|---|---|---|---|---|---|
| cũ | không cần | 10072 | −0.056 ± 0.019 | −0.091 | −0.053 | −0.049 | −0.013 |
| phá cả râu | không cần | 9400 | −0.058 ± 0.019 | −0.104 | −0.051 | −0.043 | −0.028 |
| cũ | ≥ 1/3 nến | 8192 | −0.063 ± 0.021 | −0.096 | −0.084 | −0.048 | +0.024 |
| **phá cả râu** | **≥ 1/3 nến** | 7651 | −0.062 ± 0.021 | −0.106 | −0.077 | −0.044 | +0.019 |
| phá cả râu | ≥ 1/2 nến | 5251 | −0.080 ± 0.025 | −0.110 | −0.106 | −0.069 | +0.030 |

**Hai luật này không làm tăng lãi**: mọi chênh lệch nằm trong sai số, đòi râu dài hơn (1/2 nến) còn hơi kém. Áp dụng để tín hiệu khớp cách trader
đọc chart, bớt ~24% số setup. Setup không đạt CHoCH mới thì không có shadow (chưa có setup).

## CHoCH phải để lại internal FVG

`liquidity.choch_min_fvg_atr: 0.1`: nhịp từ râu quét tới CHoCH phải có FVG ≥ 0.1 ATR M15. FVG do chính nến CHoCH tạo chỉ biết khi nến kế tiếp
đóng, nên những setup đó báo trễ 15 phút. Replay, đã áp hai luật trên (`sweep_rejection fvg`):

| | Số setup | Tất cả | dev | val | old | 2026-07..12 |
|---|---|---|---|---|---|---|
| Không đòi FVG | 7688 | −0.063 ± 0.021 | −0.106 | −0.081 | −0.044 | +0.023 |
| **Không có FVG nào (bị loại)** | 1429 | **−0.194 ± 0.036** | −0.241 | −0.196 | −0.205 | −0.027 |
| Có sẵn lúc CHoCH, ≥ 0.1 | 4447 | −0.038 ± 0.025 | −0.057 | −0.054 | −0.030 | +0.029 |
| Chỉ có sau 1 nến, ≥ 0.1 | 1625 | −0.068 ± 0.032 | −0.178 | −0.099 | −0.033 | +0.152 |
| **Có sẵn hoặc sau 1 nến, ≥ 0.1 (đang dùng)** | 5865 | −0.048 ± 0.023 | −0.084 | −0.073 | −0.031 | +0.059 |

Nhóm không có FVG kém nhất ở cả 4 giai đoạn: loại nó có ích. Phần còn lại vẫn hơi lỗ sau phí. FVG to hơn (0.25, 0.5 ATR) không tốt hơn rõ.
Đọc `Shadow Summary`: một phần shadow `no_internal_fvg` là setup được gửi thật ở lượt kế, khi FVG đã hiện.
Volume nến CHoCH (≥ 1×, ≥ 1.5×) đo cùng ngày: không phân biệt được thắng/thua, không dùng.

Replay ở bảng này còn đòi râu ≥ 33%. 20 lệnh live đã đóng (24–30/12): 5 lệnh thiếu FVG được +0.70R, 15 lệnh có FVG +0.10R — ngược với replay nhưng quá ít
để kết luận; xem lại `no_internal_fvg` ở `Shadow Summary` sau ~30 lệnh.
