# wave-pullback: nhịp hồi trong một sóng H4 chưa phá đáy cũ (30/12/2026)

Từ STRK: cả sóng H4 0.03745 (17/12) → 0.06845 (24/12) trend-pullback không ra tín hiệu nào. Trader định nghĩa lại nhịp hồi; luật mới chạy thử
(shadow) **bên cạnh** trend-pullback, không thay nó.

## Luật (LONG; SHORT ngược lại)

1. **Sóng H4**: đỉnh sau cao hơn đỉnh trước, nhịp hồi không phá đáy cũ (đáy H4 ±3 nến ngay trước đỉnh sóng). EMA34 trên EMA89 ≥ 0.3 ATR H4. Giá trên EMA34.
   Hai đường cách nhau > 1.5 ATR: chỉ cảnh báo. Không xét EMA H1.
2. **Vùng**, chạm ≥ 1 trong 4 loại (râu của 6 nến H1 gần nhất; bản đầu đòi 2, trader hạ xuống 1 cùng ngày vì điểm vùng đã nói mạnh yếu): OB H4 và breaker H4, cả hai phải để lại FVG ≥ 0.1 ATR (breaker: FVG của nhịp phá ngược qua nó); PoC của cả sóng (volume M15);
   đỉnh cũ nằm trong Fibo 0.5–0.618 (một vùng, đứng riêng không tính). "Sát đáy cũ" (≤ 0.25 ATR H4) từng là loại thứ 5; 31/12 trader thay bằng độ sâu nhịp hồi, chỉ cộng điểm.
3. **Nến H1**: nhấn chìm (đóng vượt thân 3 nến trước, có ít nhất 1 nến ngược; hoặc nhấn chìm nến ngay trước), sao mai, hammer, dragonfly doji, piercing. Volume ≥ 1.4× trung vị 12 nến.
4. **SL** dưới đáy hồi 0.5 ATR H1. TP 3R, giữ 10 ngày.
5. Cùng nến mà volume thấp, hoặc chưa về trên EMA34 (vẫn trên EMA89): shadow + tin THEO DÕI.

STRK 22/12 (giờ VN): 20h sao mai, volume 0.9×, dưới EMA34 → theo dõi. 21h nhấn chìm, volume 1.6×, chạm 4 vùng, vào 0.04766, SL 0.04492 → tín hiệu; sau đó chạy tới +7.6R.

## Độ mạnh của vùng

Điểm 0–10 đặt **theo ý nghĩa, trước khi xem kết quả**, không chỉnh theo replay: OB, breaker, PoC, đỉnh cũ + Fibo mỗi loại 2; OB có FVG ≥ 0.5 ATR
+1; OB chưa bị chạm lại +1; phản ứng từ Fibo ≥ 0.618 của cả sóng (discount, SHORT: premium) +1, đứng một mình không phải vùng. < 3 YẾU, ≥ 3 VỪA, ≥ 5 MẠNH, ≥ 7 RẤT MẠNH. Không chặn. (Mức YẾU thêm khi hạ xuống 1 vùng.)

| Tín hiệu | Lệnh | Chạm 3R | R/lệnh |
|---|---|---|---|
| YẾU | 2.418 | 22.7% | +0.018 ± 0.044 |
| VỪA | 2.042 | 21.2% | −0.044 ± 0.049 |
| MẠNH | 535 | 23.6% | +0.067 ± 0.081 |
| RẤT MẠNH | 122 | 21.3% | +0.040 ± 0.149 |

Các mức chênh nhau trong sai số: điểm **chưa** báo trước được kết quả. RẤT MẠNH từng là +0.20 khi đáy cũ còn được 1 điểm: đổi một điểm nhỏ mà mất, tức là con số đó
chỉ là nhiễu của ~120 lệnh.

Độ sâu (tín hiệu): Fibo cả sóng ≥ 0.618 +0.271 ± 0.114 (236 lệnh, ~4%), nông hơn −0.019 ± 0.038. Đo từ đỉnh về **đáy cũ** thay vì cả sóng: 48% số lệnh ≥ 0.618 và không
hơn (−0.025 so với +0.007), nên không dùng. Đã xem nhiều nhóm, chênh lệch này cần dữ liệu mới xác nhận.
VỪA thấp vì phần lớn là OB đứng một mình (chỉ có OB: −0.05 ± 0.05; chỉ BB +0.06 ± 0.06; chỉ PoC +0.05 ± 0.06).

## Kết quả (sau phí, 6/2022–12/2026, code live)

| | Lệnh | R/lệnh |
|---|---|---|
| **Tín hiệu** (~20/tuần) | 4.672 | **−0.006 ± 0.038** |
| Theo dõi (~36/tuần) | 8.158 | −0.034 ± 0.030 |
| LONG / SHORT | 2.099 / 2.573 | −0.137 ± 0.048 / +0.102 ± 0.058 |
| Bản đầu, ≥ 2 vùng (~5/tuần) | 1.069 | −0.003 ± 0.059 |

- **Hoà vốn.** Theo năm: 2022 −0.39, 2023 −0.04, 2024 −0.08, 2025 +0.08, 2026 +0.11.
- Theo số vùng (lúc đáy cũ còn là vùng): 1 vùng 0.00 ± 0.04, 2 vùng −0.01 ± 0.06, 3 vùng +0.10 ± 0.14, không vùng nào −0.01 ± 0.03: đòi 2 vùng bỏ ~4/5 số lệnh mà không tốt hơn.
- Theo nến: nhấn chìm +0.03 ± 0.04, sao hôm +0.23 ± 0.13, hammer −0.24 ± 0.08, sao mai −0.27 ± 0.12, dragonfly doji −0.32 ± 0.14.
  Xem nhiều nhóm cùng lúc: không dùng để chọn luật.
- SL cách đáy hồi 0.25–1 ATR gần như không khác nhau.

Dữ liệu cũ đã xem nhiều lần, không chỉnh thêm trên đó. Xem lại sau ~50 lệnh shadow đã đóng: `GET /stats?source=shadow&method=wave-pullback` (`by_skip_reason`,
`by_pattern`, `by_zone_type`) và nhóm `setup_score` ở tab Shadow Summary.

Script: `scripts/research/wave_pullback.py events|report`, gọi thẳng `toolkit/wave.py`.
