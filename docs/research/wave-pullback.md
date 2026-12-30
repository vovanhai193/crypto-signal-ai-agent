# wave-pullback: nhịp hồi trong một sóng H4 chưa phá đáy cũ (30/12/2026)

Từ STRK: cả sóng H4 0.03745 (17/12) → 0.06845 (24/12) trend-pullback không ra tín hiệu nào. Trader định nghĩa lại nhịp hồi; luật mới chạy
**bên cạnh** trend-pullback, không thay nó. Tin SCANNER đủ entry/SL/TP từ 31/12 (trader yêu cầu); chỉ volume thấp / chưa qua EMA34 mới là THEO DÕI.

## Luật (LONG; SHORT ngược lại)

1. **Sóng H4**: đỉnh sau cao hơn đỉnh trước, nhịp hồi không phá đáy cũ (đáy H4 ±3 nến ngay trước đỉnh sóng). EMA34 trên EMA89 ≥ 0.3 ATR H4. Giá trên EMA34.
   Hai đường cách nhau > 1.5 ATR: chỉ cảnh báo. Không xét EMA H1.
2. **Vùng**, chạm ≥ 1 trong 5 loại (râu của 6 nến H1 gần nhất; bản đầu đòi 2, trader hạ xuống 1 cùng ngày vì điểm vùng đã nói mạnh yếu): OB H4 và breaker H4, cả hai phải để lại FVG ≥ 0.1 ATR (breaker: FVG của nhịp phá ngược qua nó); PoC của cả sóng (volume M15);
   đỉnh cũ nằm trong Fibo 0.5–0.618 kéo từ đáy cũ (HL H4 gần nhất, đáy đã tạo ra đỉnh mới) tới đỉnh sóng (một vùng, đứng riêng không tính); sát đáy cũ (≤ 0.25 ATR H4, không phá).
3. **Nến H1**: nhấn chìm (đóng vượt thân 3 nến trước, có ít nhất 1 nến ngược; hoặc nhấn chìm nến ngay trước), sao mai, hammer, dragonfly doji, piercing. Volume ≥ 1.4× trung vị 12 nến.
4. **SL** dưới đáy hồi 0.5 ATR H1. TP 3R, giữ 10 ngày.
5. Cùng nến mà volume thấp, hoặc chưa về trên EMA34 (vẫn trên EMA89): shadow + tin THEO DÕI.

STRK 22/12 (giờ VN): 20h sao mai, volume 0.9×, dưới EMA34 → theo dõi. 21h nhấn chìm, volume 1.6×, chạm 3 vùng (OB, BB, PoC: 8/10), vào 0.04766, SL 0.04492 → tín hiệu; sau đó chạy tới +7.6R.

## Độ mạnh của vùng

Điểm 0–10 đặt **theo ý nghĩa, trước khi xem kết quả**, không chỉnh theo replay: OB, breaker, PoC, đỉnh cũ + Fibo mỗi loại 2; đáy cũ 1; OB có FVG ≥ 0.5 ATR
+1; OB chưa bị chạm lại +1. < 3 YẾU, ≥ 3 VỪA, ≥ 5 MẠNH, ≥ 7 RẤT MẠNH. Không chặn. (Mức YẾU thêm khi hạ xuống 1 vùng.)

| Tín hiệu | Lệnh | Chạm 3R | R/lệnh |
|---|---|---|---|
| YẾU | 3.845 | 22.5% | +0.004 ± 0.038 |
| VỪA | 2.143 | 21.8% | −0.038 ± 0.049 |
| MẠNH | 716 | 21.6% | −0.010 ± 0.073 |
| RẤT MẠNH | 162 | 24.7% | +0.168 ± 0.136 |

Các mức chênh nhau trong sai số: điểm **chưa** báo trước được kết quả. RẤT MẠNH từng ra +0.20 rồi +0.04 qua các bản chỉ khác nhau một điểm nhỏ, nên con số này nhiễu nhiều.

Chỉ chạm một vùng: BB +0.08 ± 0.07, PoC +0.06 ± 0.07, đáy cũ +0.05 ± 0.13, OB −0.05 ± 0.06, đỉnh cũ + Fibo −0.06 ± 0.05 (2.032 lệnh, nhóm đông nhất).

Đã thử ngày 31/12: kéo Fibo từ đáy **đầu sóng** (không phải cách vẽ quen thuộc; bỏ), và cộng điểm khi hồi ≥ 0.618 (kéo từ đáy cũ thì 48% số lệnh đạt, −0.025 so với +0.007
của phần nông hơn; bỏ, quay về vùng "sát đáy cũ").

## Kết quả (sau phí, 6/2022–12/2026, code live)

| | Lệnh | R/lệnh |
|---|---|---|
| **Tín hiệu** (~27/tuần) | 6.074 | **−0.021 ± 0.035** |
| Theo dõi (~45/tuần) | 10.208 | −0.048 ± 0.029 |
| LONG / SHORT | 2.620 / 3.454 | −0.141 ± 0.045 / +0.070 ± 0.053 |
| Bản đầu, ≥ 2 vùng (~5/tuần) | 1.069 | −0.003 ± 0.059 |

- **Hoà vốn.** Theo năm: 2022 −0.36, 2023 −0.01, 2024 −0.08, 2025 +0.06, 2026 +0.06.
- 1 vùng −0.015 ± 0.036, 2 vùng +0.008 ± 0.056, từ 3 vùng +0.028 ± 0.105.
- Theo nến: nhấn chìm +0.02 ± 0.04, sao hôm +0.11 ± 0.12, hammer −0.26 ± 0.07, sao mai −0.25 ± 0.11, dragonfly doji −0.17 ± 0.13.
  Xem nhiều nhóm cùng lúc: không dùng để chọn luật.
- SL cách đáy hồi 0.25–1 ATR gần như không khác nhau.

## Bối cảnh (31/12, trader yêu cầu; `toolkit/context.py`)

Hiện trong tin và lưu, không chặn, không cộng điểm. Mỗi yếu tố một định nghĩa, đặt trước khi đo (tín hiệu, R sau phí):

| | Thuận | Ngược |
|---|---|---|
| D1 so với EMA50 | −0.012 ± 0.038 | −0.030 ± 0.083 |
| BTC H4 EMA34/89 | −0.063 ± 0.041 | +0.157 ± 0.074 |
| ≥ 60% coin đi cùng hướng 24h | −0.030 ± 0.046 | +0.008 ± 0.055 |
| Mạnh hơn BTC 24h | −0.021 ± 0.040 | −0.024 ± 0.045 |

Coin 24h: volume < 0.7× trung bình 20 ngày +0.046 ± 0.055, 0.7–1.5× −0.048 ± 0.043, ≥ 1.5× −0.064 ± 0.065. Giá đã đi cùng hướng lệnh 5–15% −0.146 ± 0.063 (666)
nhưng > 15% +0.347 ± 0.251 (43), còn lại gần 0: không đủ nhất quán để cảnh báo, dòng này luôn là ➖.

Thứ tự gửi: Desk cho 2 lệnh cùng hướng / 45 phút. Chạy song song thì ~151 / 693 tín hiệu điểm ≥ 5 bị giữ lại, lần lượt vùng mạnh trước thì 30 → `max_parallel: 1`.

Funding quy ra năm vượt ±33%: −0.238 ± 0.085 (278 lệnh, cả bên trả lẫn bên nhận), còn lại +0.007 ± 0.052: ứng viên đầu tiên để thành luật nếu dữ liệu mới cũng vậy.
OI 4h tăng ≥ 2% +0.002, giảm ≥ 2% +0.058, ở giữa +0.042: không khác. BTC ngược chiều tốt hơn nhưng 2022 và 2026 không giữ được.

## Sửa sóng đẩy và SL (31/12, từ STRK 7–9/9/2026)

Trader xem lại 3 lệnh: sóng thật là 0.02542 → 0.03251 (+28%), code lấy 0.02944 → 0.03251 vì râu 0.03251 nhỉnh hơn đỉnh trước 0.03214 dù không nến H4 nào đóng vượt. Sửa:
(1) đáy cũ = đáy mà từ đó có nến H4 **đóng** vượt đỉnh trước, không thì lùi về đáy trước nữa; (2) hồi ≥ 0.382 của sóng; (3) SL dưới đáy 6 nến H1 gần nhất
thay cho đáy cả nhịp hồi (SL trung vị 4.0% → 3.2%).

Mọi coin: −0.017 ± 0.034R (7.047 tín hiệu, ~31/tuần), trước khi sửa −0.021 ± 0.035: không đổi lãi/lỗ. Sửa vì đúng với chart, không phải vì số tốt hơn.
LONG −0.119 ± 0.044, SHORT +0.059 ± 0.052; YẾU +0.015, VỪA −0.053, MẠNH −0.023, RẤT MẠNH +0.069 ± 0.131. Các bảng ở trên đo trước lần sửa này.
STRK 1/8 → 30/12: 9 lệnh, 6 TP, 3 SL, +14.8R (trước: 12 lệnh, +14.8R).

Dữ liệu cũ đã xem nhiều lần, không chỉnh thêm trên đó. Xem lại sau ~50 lệnh đã đóng: `GET /stats?method=wave-pullback` (`by_pattern`,
`by_zone_type`) cho tín hiệu, thêm `source=shadow` cho tin theo dõi.

Script: `scripts/research/wave_pullback.py events|report`, gọi thẳng `toolkit/wave.py`.
