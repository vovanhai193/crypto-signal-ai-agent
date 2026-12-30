# wave-pullback: nhịp hồi trong một sóng H4 chưa phá đáy cũ (30/12/2026)

Từ STRK: cả sóng H4 0.03745 (17/12) → 0.06845 (24/12) trend-pullback không ra tín hiệu nào. Trader định nghĩa lại nhịp hồi; luật mới chạy thử
(shadow) **bên cạnh** trend-pullback, không thay nó.

## Luật (LONG; SHORT ngược lại)

1. **Sóng H4**: đỉnh sau cao hơn đỉnh trước, nhịp hồi không phá đáy cũ (đáy H4 ±3 nến ngay trước đỉnh sóng). EMA34 trên EMA89 ≥ 0.3 ATR H4. Giá trên EMA34.
   Hai đường cách nhau > 1.5 ATR: chỉ cảnh báo. Không xét EMA H1.
2. **Vùng**, chạm ≥ 2 trong 5 loại (râu của 6 nến H1 gần nhất): OB H4 có để lại FVG ≥ 0.1 ATR; breaker H4; PoC của cả sóng (volume M15);
   đỉnh cũ nằm trong Fibo 0.5–0.618 (một vùng, đứng riêng không tính); sát đáy cũ (≤ 0.25 ATR H4, không phá).
3. **Nến H1**: nhấn chìm (đóng vượt thân 3 nến trước, có ít nhất 1 nến ngược; hoặc nhấn chìm nến ngay trước), sao mai, hammer, dragonfly doji, piercing. Volume ≥ 1.4× trung vị 12 nến.
4. **SL** dưới đáy hồi 0.5 ATR H1. TP 3R, giữ 10 ngày.
5. Cùng nến mà volume thấp, hoặc chưa về trên EMA34 (vẫn trên EMA89): shadow + tin THEO DÕI.

STRK 22/12 (giờ VN): 20h sao mai, volume 0.9×, dưới EMA34 → theo dõi. 21h nhấn chìm, volume 1.6×, chạm 4 vùng, vào 0.04766, SL 0.04492 → tín hiệu; sau đó chạy tới +7.6R.

## Độ mạnh của vùng

Điểm 0–10 đặt **theo ý nghĩa, trước khi xem kết quả**, không chỉnh theo replay: OB, breaker, PoC, đỉnh cũ + Fibo mỗi loại 2; đáy cũ 1; OB có FVG ≥ 0.5 ATR
+1; OB chưa bị chạm lại +1. ≥ 5 MẠNH, ≥ 7 RẤT MẠNH, còn lại VỪA. Không chặn.

| Tín hiệu | Lệnh | Chạm 3R | R/lệnh |
|---|---|---|---|
| VỪA | 481 | 21.8% | −0.059 ± 0.083 |
| MẠNH | 542 | 22.0% | +0.010 ± 0.079 |
| RẤT MẠNH | 118 | 26.3% | +0.205 ± 0.156 |

Đúng thứ tự (gộp cả nến volume thấp cũng vậy: −0.051 / −0.034 / +0.098), nhưng khoảng cách còn trong sai số: **chưa chứng minh**.

## Kết quả (sau phí, 6/2022–12/2026, code live)

| | Lệnh | R/lệnh |
|---|---|---|
| **Tín hiệu** (~5/tuần) | 1.101 | **−0.006 ± 0.059** |
| Theo dõi (~10/tuần) | 2.322 | −0.046 ± 0.044 |
| LONG / SHORT | 531 / 570 | −0.148 ± 0.078 / +0.126 ± 0.093 |

- **Hoà vốn.** Theo năm: 2022 −0.42, 2023 −0.21, 2024 −0.16, 2025 +0.16, 2026 +0.24.
- Theo nến: nhấn chìm +0.005, hammer −0.26 ± 0.16, dark cloud +0.53 ± 0.26 (65 lệnh). Theo vùng: đỉnh cũ + Fibo +0.13 ± 0.10, đáy cũ −0.16 ± 0.12.
  Các nhóm nhỏ, xem nhiều nhóm cùng lúc: không dùng để chọn luật.
- SL cách đáy hồi 0.25–1 ATR gần như không khác nhau.

Dữ liệu cũ đã xem nhiều lần, không chỉnh thêm trên đó. Xem lại sau ~50 lệnh shadow đã đóng: `GET /stats?source=shadow&method=wave-pullback` (`by_skip_reason`,
`by_pattern`, `by_zone_type`) và nhóm `setup_score` ở tab Shadow Summary.

Script: `scripts/research/wave_pullback.py events|report`, gọi thẳng `toolkit/wave.py`.
