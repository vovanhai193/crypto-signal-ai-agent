# wave-pullback: nhịp hồi trong một sóng H4 chưa phá đáy cũ (30/12/2026)

Từ STRK: cả sóng H4 0.03745 (17/12) → 0.06845 (24/12) trend-pullback không ra tín hiệu nào. Trader định nghĩa lại nhịp hồi; luật mới chạy thử
(shadow) **bên cạnh** trend-pullback, không thay nó.

## Luật (LONG; SHORT ngược lại)

1. **Sóng H4**: đỉnh sau cao hơn đỉnh trước, nhịp hồi không phá đáy cũ (đáy H4 ±3 nến ngay trước đỉnh sóng). EMA34 trên EMA89 ≥ 0.3 ATR H4. Giá trên EMA34.
   Hai đường cách nhau > 1.5 ATR: chỉ cảnh báo. Không xét EMA H1.
2. **Vùng**, chạm ≥ 2 trong 5 loại (râu của 6 nến H1 gần nhất): OB H4 và breaker H4, cả hai phải để lại FVG ≥ 0.1 ATR (breaker: FVG của nhịp phá ngược qua nó); PoC của cả sóng (volume M15);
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
| VỪA | 456 | 21.7% | −0.059 ± 0.082 |
| MẠNH | 535 | 22.1% | +0.014 ± 0.080 |
| RẤT MẠNH | 115 | 26.1% | +0.202 ± 0.157 |

Đúng thứ tự (gộp cả nến volume thấp cũng vậy: −0.056 / −0.038 / +0.095), nhưng khoảng cách còn trong sai số: **chưa chứng minh**.

## Kết quả (sau phí, 6/2022–12/2026, code live)

| | Lệnh | R/lệnh |
|---|---|---|
| **Tín hiệu** (~5/tuần) | 1.069 | **−0.003 ± 0.059** |
| Theo dõi (~10/tuần) | 2.250 | −0.054 ± 0.044 |
| LONG / SHORT | 518 / 551 | −0.144 ± 0.079 / +0.130 ± 0.092 |

- **Hoà vốn.** Theo năm: 2022 −0.39, 2023 −0.19, 2024 −0.17, 2025 +0.15, 2026 +0.25.
- Theo nến: nhấn chìm +0.009, hammer −0.27 ± 0.16, dark cloud +0.55 ± 0.26 (64 lệnh). Theo vùng: đỉnh cũ + Fibo +0.14 ± 0.10, đáy cũ −0.16 ± 0.12.
  Các nhóm nhỏ, xem nhiều nhóm cùng lúc: không dùng để chọn luật.
- Bắt breaker phải có FVG bỏ đi ~3% số lệnh, kết quả không đổi.
- SL cách đáy hồi 0.25–1 ATR gần như không khác nhau.

Dữ liệu cũ đã xem nhiều lần, không chỉnh thêm trên đó. Xem lại sau ~50 lệnh shadow đã đóng: `GET /stats?source=shadow&method=wave-pullback` (`by_skip_reason`,
`by_pattern`, `by_zone_type`) và nhóm `setup_score` ở tab Shadow Summary.

Script: `scripts/research/wave_pullback.py events|report`, gọi thẳng `toolkit/wave.py`.
