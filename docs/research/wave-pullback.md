# wave-pullback: nhịp hồi trong một sóng H4 chưa phá đáy cũ (30/12/2026)

Từ STRK: cả sóng H4 0.03745 (17/12) → 0.06845 (24/12) trend-pullback không ra tín hiệu nào. Trader định nghĩa lại nhịp hồi; luật mới chạy
**bên cạnh** trend-pullback, không thay nó. Tin SCANNER đủ entry/SL/TP từ 31/12 (trader yêu cầu); volume thấp, chưa qua EMA34, hoặc chỉ sai ADX D1 là THEO DÕI.

## Bản 2 (31/12/2026, đang chạy)

Phần này thay cho mọi mục phía dưới (bản 1), giữ lại để tra cứu. Luật:

1. **30 coin** trader chọn (`wave.symbols`): 20 coin đầu, và 10 coin thêm cùng ngày (xem "Thêm 10 coin").
2. **Sóng**: đáy cũ là đáy của một nhịp hồi ≥ 0.382, rồi có nến H4 đóng vượt đỉnh ngay trước nó. Từ lệnh SHORT BTC 25/10/2026: sóng thật là 84,875 → 79,178, không phải từ nhịp nhún 82,035.
3. **ADX(14) D1 ≤ 30** (nến ngày đã đóng).
4. **Nến H1**: ≥ 55% volume là mua chủ động (SHORT: bán), volume ≥ 1.4× trung vị 12 nến. Mẫu nến không bắt buộc, có thì ⭐.
5. **Vùng**: vẫn cần ≥ 1 trong 5 loại. Bỏ điểm vùng.
6. **SL**: cách entry 3 × ATR(14) H1; +1.5R → +0.5R; từ +3.5R bám sau đỉnh 3R. Không TP, tối đa 10 ngày.

Đo từng phần (phí 0.07%, ADX ≤ 30, mỗi coin + hướng một lệnh một lúc, 2023–2026):

| Cách vào | Mọi coin, R/lệnh | BTC |
|---|---|---|
| Mẫu nến + volume (bản 1) | +0.075 ± 0.046 | 89 lệnh, +55.5R |
| **Delta ≥ 55% + volume** | **+0.131 ± 0.054** | 66, +40.9R |
| Một trong hai | +0.069 | 102, +48.4R |
| Cả hai | +0.166 ± 0.064 | 40, +26.5R |

| Sóng (vào bằng delta) | Mọi coin | BTC |
|---|---|---|
| Bản 1 | +0.131 ± 0.054 | 66, +40.9R |
| **Nhịp hồi ≥ 0.382** | **+0.149 ± 0.054** | 75, +52.3R |
| Cửa sổ 30 nến | +0.135 ± 0.060 | 63, +36.6R |

Điểm vùng (bản 1) không xếp hạng được lệnh: YẾU +0.11R, VỪA +0.02, MẠNH −0.01, RẤT MẠNH −0.01. Khoá +0.5R ở +1.5R: BTC thua 68% → 53%, tổng +49.5 → +55.5R; mọi coin như nhau.

**Code live, 6/2022–12/2026** (`scripts/research/wave_pullback.py`; SL 3 × ATR):

| | Lệnh | R/lệnh |
|---|---|---|
| **20 coin** | 924 | **+0.289 ± 0.087** |
| có ⭐ / không ⭐ (đo riêng từng nhóm) | 597 / 601 | +0.238 ± 0.099 / +0.346 ± 0.102: ⭐ không tốt hơn |
| LONG / SHORT | 301 / 623 | +0.509 ± 0.157 / +0.182 ± 0.110 |
| Mọi coin | 2.635 | +0.177 ± 0.055 |
| Mọi coin, chỉ sai ADX (> 30) | 1.218 | −0.039 ± 0.070 |

Thắng ~19%, hoà ~23%, thua ~57%; lãi nằm ở vài lệnh chạy rất xa. Sụt sâu nhất 27R, chuỗi thua dài nhất 14.

**Thêm 10 coin** (31/12/2026, trader yêu cầu vì 20 coin ra quá ít lệnh để chạy thử). Code live, 1/1/2023–31/12/2026, đủ 20 coin cũ, mỗi coin + hướng một lệnh một lúc:

| | Lệnh | R/lệnh | Tổng | 2023 / 24 / 25 / 26 |
|---|---|---|---|---|
| 20 coin đầu | 1.078 | +0.267 ± 0.079 | +288 | +67 / +62 / +75 / +84 |
| 10 coin thêm | 535 | +0.007 ± 0.088 | +4 | −7 / +5 / +22 / −16 |
| Cả 30 | 1.613 | +0.181 ± 0.066 | +292 | +61 / +67 / +97 / +68 |

Từng coin (lệnh, tổng R): WLD 49 +20; UNI 69 +13; ARB 63 +9; ONDO 52 +4; XAU 10 +3; PENGU 26 −2; XMR 87 −3; XRP 61 −11; BCH 69 −13; 1000PEPE 49 −15. Không chọn lọc theo bảng này: mỗi coin
quá ít lệnh. Nhóm thêm chỉ hoà vốn, nên một phần lãi của 20 coin đầu có thể là may khi chọn coin; lúc review live phải tính riêng hai nhóm. Vàng dùng XAU (~2 tỷ USD/ngày) thay PAXG (~50 triệu)
vì luật dựa vào volume và lực chủ động; XAU chỉ có dữ liệu từ 12/2025.

**Xếp loại 30 coin** (31/12/2026, trader yêu cầu; chốt trước để kiểm bằng lệnh live, **chưa dùng để chặn gì**). A: tính mỗi lệnh lãi tối đa 5R thì vẫn ≥ ~+0.2R/lệnh; C: R/lệnh âm; B: còn lại.

| Loại | Coin | Lệnh | R/lệnh | Tổng |
|---|---|---|---|---|
| A | BTC ZEC LINK AVAX ETH WLD VVV STRK ENA | 472 | +0.52 | +247 |
| B | BNB LTC UNI DOGE SOL ARB HYPE SUI NEAR ONDO PUMP XAU | 657 | +0.16 | +103 |
| C | PENGU TAO ADA XMR JUP LIT XRP BCH 1000PEPE | 484 | −0.12 | −57 |

Khoảng cách này phần lớn do xếp loại bằng chính kết quả: trộn ngẫu nhiên lệnh giữa các coin cũng ra mức chênh như vậy (p = 0.62). Xếp hạng bằng quá khứ rồi xem đoạn sau (tốt / vừa / yếu, R/lệnh):
từ 7/2024 +0.25 / +0.07 / +0.15; từ 2025 +0.24 / +0.18 / +0.02; từ 7/2025 +0.14 / +0.15 / +0.09; từ 2026 +0.08 / +0.23 / +0.12; từ 7/2026 −0.15 / −0.17 / +0.03. Sai số mỗi số ~0.15R. Xếp theo biên độ ngày
(ít / vừa / mạnh): +0.24 / +0.08 / +0.23, không có chiều.

**Chọn SL** (20 coin, cùng điểm vào). "Quét oan" = lệnh thua mà sau khi chạm SL giá vẫn đi thuận ≥ 6 ATR từ entry:

| SL | Lệnh | R/lệnh | Tổng | Sụt sâu nhất | Thua | Quét oan |
|---|---|---|---|---|---|---|
| Dưới đáy 6 nến H1 0.5 ATR (cũ) | 995 | +0.244 ± 0.085 | +242R | 29R | 59% | 39% |
| 2 × ATR | 1.131 | +0.197 ± 0.083 | +223R | 41R | 58% | 44% |
| **3 × ATR** (trader chọn) | 924 | +0.289 ± 0.087 | +267R | 27R | 57% | 36% |
| 4 × ATR | 822 | +0.213 ± 0.075 | +175R | 25R | 56% | 30% |

Trên cùng 995 lệnh, 3 × ATR chỉ hơn +0.013 ± 0.046R: gần như bằng nhau.

**H4 đi ngang / doji trước khi vào** (ý của trader, chỉ đo, chưa thành luật; nến H4 đã đóng gần nhất, SL 3 × ATR):

| 20 coin | Có | Không |
|---|---|---|
| Doji (thân ≤ 10%) | 90 lệnh, +0.11 ± 0.28, thua 57% | 834, +0.31 ± 0.09, thua 57% |
| 2 nến đi ngang (thân ≤ 0.3 ATR, cả cụm ≤ 1.5 ATR) | 172, +0.13 ± 0.16, thua 60% | 752, +0.33 ± 0.10, thua 57% |
| 3 nến trong ≤ 1.5 ATR | 438, +0.13 ± 0.10, thua 60% | 486, +0.43 ± 0.13, thua 55% |

Mọi coin: doji thì ngược lại (+0.28 so với +0.17), đi ngang cùng chiều (2 nến +0.08 / +0.20; 3 nến +0.12 / +0.24). Đi ngang có vẻ kém hơn nhưng hầu như không đổi tỉ lệ thua;
định nghĩa 3 nến là một trong 9 cách đã xem, cần lệnh live xác nhận.

Đã thử thêm ngày 31/12, 20 coin, **còn dùng SL cũ**; trader chọn giữ luật hiện tại:

| Vùng | Hồi | Volume | Lệnh | R/lệnh | Tổng | Sụt sâu nhất |
|---|---|---|---|---|---|---|
| **có** | **≥ 0.382** | **1.4×** | 995 | +0.244 ± 0.085 | +242R | 29R |
| có | ≥ 0.5 | 1.4× | 789 | +0.278 ± 0.097 | +219R | 39R |
| không | ≥ 0.5 | 1.4× | 1.387 | +0.168 ± 0.070 | +232R | 46R |
| không | ≥ 0.5 | 2× | 932 | +0.246 ± 0.094 | +230R | 29R |
| có | ≥ 0.382 | 2× | 613 | +0.332 ± 0.112 | +204R | 23R |
| có | ≥ 0.5 | 2× | 488 | +0.405 ± 0.128 | +197R | 19R |

**Chưa chứng minh có lãi**: luật và danh sách coin được chọn trên chính dữ liệu này, sau khi thử nhiều cách. Thước đo là lệnh live từ 31/12.
STRK 22/12 (lệnh trader thích, +7.6R) có ADX D1 35 nên luật mới bỏ qua.

---

# Bản 1 (30/12/2026, đã thay)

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
