# trend-pullback: vào lệnh khi H1 phản ứng tại order block — kế hoạch

> Trạng thái: **mới ghi lại, chưa làm, chưa replay** (cập nhật tối 16/12/2026). Chỉ bắt đầu khi được
> yêu cầu. Bản này thay bộ luật ghi sáng 16/12 (chỉ nhận OB H4), sau khi xem lại từng lệnh BCH, AVAX, ARB, FIL.

## Ý chính

Giá được **đẩy mạnh vào order block (OB)** rồi bị **từ chối ngay tại đó** trên H1 thì vào lệnh, không
chờ giá quay lại dưới EMA20. Phản ứng H1 ở ngoài vùng OB không có ý nghĩa. Tín hiệu đủ điều kiện chỉ là
**pending**: một đề xuất, người dùng tự quyết định vào hay không.

## Bộ luật (viết cho SHORT, LONG là hình ảnh ngược lại)

"Chốt" = người dùng đã đồng ý về ý. Mọi con số đều là ngưỡng khởi điểm, phải đo. ATR là ATR H1, trừ khi ghi khác.

| # | Luật | Ngưỡng khởi điểm | Trạng thái |
|---|---|---|---|
| 1 | Xu hướng 4h: giá < EMA20 < EMA50 | cách nhau ≥ 0.5 ATR H4 | giữ nguyên |
| 2 | **OB thật** (H1 hoặc H4): nến xanh **có thân rõ** cuối cùng trước cú đóng cửa phá đáy; vùng tính cả râu | thân ≥ 0.2 ATR của khung đó | chốt |
| 3 | **Đẩy vào vùng:** có nến xanh thân dài đi vào OB, chính là nến bị nhấn chìm ở luật 5 | thân ≥ 0.5 ATR | chốt |
| 4 | **Phản ứng tại OB (bắt buộc):** đỉnh của cụm nến phản ứng chạm OB, hoặc gần chạm với gap rất thấp | cụm = từ nến xanh thân dài tới nến đỏ nhấn chìm, gap ≤ 0.15 ATR | chốt |
| 5 | **Từ chối:** nến đỏ nhấn chìm nến xanh thân dài gần nhất; ở giữa có thể có 0–3 nến thân ngắn lưỡng lự | **giá thấp nhất** của nến đỏ (tính râu dưới) sâu hơn 60% **thân** nến xanh; nến đỏ chỉ cần đóng cửa đỏ; nến ở giữa thân ≤ 0.3 ATR | chốt 16/12, số ATR là đề xuất |
| 6 | Đủ 2–5 thì vào khi nến H1 đóng, **không chờ giá về dưới EMA20** | — | chốt |
| 7 | Entry không được xa OB; xa hơn là đã lỡ, bỏ | ≤ 1 ATR tới mép gần | chốt ý |
| 8 | Sideway thì bỏ: EMA20/50 H1 sát nhau **và** nhịp hồi già | < 0.2 ATR **và** > 24 nến H1 | chốt |
| 9 | Đáy xu hướng là đáy thật, không bị mất khi trôi khỏi cửa sổ 30 nến | tìm trong 60 nến H1 | chốt |
| 10 | SL và TP theo mục riêng bên dưới | đệm 0.5 ATR | chốt ý |

**Luật 5 chia hai trường hợp theo râu trên của nến xanh thân dài** (chốt ý 16/12, ngưỡng là đề xuất):

- **Râu trên dài** (≥ 30% chiều dài nến): nến xanh đã bị từ chối, không đòi nến sau có râu cao hơn.
- **Râu trên ngắn**: ít nhất một nến sau nó (nến ở giữa hoặc nến đỏ nhấn chìm) phải có đỉnh râu cao hơn đỉnh râu nến xanh.

Ví dụ BCH 13h 16/12: râu trên nến xanh chỉ 16% → cần đỉnh cao hơn; nến đỏ lên 183.06 > 182.37 → đạt.

**3 nến thân ngắn không còn là phản ứng**: chúng chỉ cho thấy giá đi ngang, chưa đảo chiều. Luật 3–5 sửa sau lần replay ở
cuối file, nên kết quả đó đo định nghĩa cũ (nuốt > 50% hoặc 3 nến thân ngắn); định nghĩa mới có
kết quả riêng ở mục cuối cùng.

Gần đỉnh hồi mà không có OB thì **không đủ**: lúc vào lệnh chỉ biết đó là đỉnh tới lúc này.

Hai luật trong bản sáng 16/12 cần đo lại chứ không mặc nhiên giữ: giá H1 < EMA50, và tuổi nhịp hồi ≥ 5 nến.

## SL và TP (người dùng chốt ý 16/12)

**Một lần quay lại OB** = đỉnh nến H1 chạm/gần chạm OB (luật 4). Chỉ tính là lần mới khi trước đó giá đã rời đi: có
nến H1 đóng cửa cách mép gần ≥ 1 ATR (định nghĩa này là đề xuất).

| Tình huống (SHORT) | SL |
|---|---|
| Quay lại OB **lần đầu**, có phản ứng | trên **max(mép xa OB, râu đỉnh hồi)** + đệm. Râu quét qua OB mà nến đóng lại trong OB thì setup vẫn hợp lệ |
| Quay lại **nhiều lần**, tiếp tục bị từ chối | trên **đỉnh cao nhất của cả nhịp hồi** + đệm: lực hồi đã chứng tỏ không phá được OB |
| Quay lại **quá nhiều lần** | thận trọng, OB có thể sắp bị phá; xem cơ chế dưới |

- **TP1** = **giá đóng cửa của nến H1 tạo đáy**, không lấy râu.
- **TP2** = **giá đóng cửa của nến H4 tạo swing**, không lấy râu. Vẫn phải ≥ `min_rr_tp2` (2R).
- **TP2 vượt 10R (`max_rr`) thì bỏ TP2, vẫn giữ lệnh** với TP1 là TP duy nhất. Không có mức H4 nào làm TP2 thì xử lý
  giống vậy (suy ra từ ý trên, chưa hỏi lại).

### Tránh đảo chiều khi OB bị thử nhiều lần (đã chốt ý)

1. **Mỗi OB chỉ có 1 lệnh đang mở, và chỉ được thua 1 lần.** Đã chạm SL tại OB nào thì bỏ OB đó, chờ OB kế tiếp phía
   trên. Không đoán được lúc đảo chiều, nhưng giới hạn mất tối đa 1R mỗi OB. BCH #17 và #28 đang là 2 lệnh cùng một OB.
2. **Nến H1 đóng cửa trên mép xa → OB chết** (code đã có).
3. **Trần số lần quay lại:** tối đa 3, từ lần thứ 4 bỏ. Con số cần đo.

4. **OB H1 yếu dần thì lùi lên OB H4** (chốt ý, ngưỡng là phỏng đoán cần đo). Độ sâu = quãng rơi sau một lần chạm ÷
   quãng từ đáy gốc tới đỉnh hồi. Từ lần chạm thứ 2, OB H1 không an toàn nếu lần rơi gần nhất **< 50%**, hoặc **nông hơn
   lần trước ≥ 20 điểm %**. Khi đó chỉ nhận OB H4 phía trên, có phản ứng H1 tại đó; không có thì đứng ngoài. OB H1 nằm
   trong OB H4 vẫn dùng được, SL theo mép xa của OB H4. Nếu replay không thấy khác biệt thì bỏ luật này.

   Không dùng "đáy cao hơn" trực tiếp: ở lần chạm thứ 2 đáy giữa luôn cao hơn đáy gốc, nên mọi OB H1 sẽ bị bỏ.
   Độ sâu thật: BCH 75% → 78%, LINK 68% → 83%, SUI #5 90%, DOGE #25 89%, INJ #18 65%.

### Thử trên lệnh thật

BCH 13h: lần quay lại **thứ 3** (19h ngày 15, 03h và 12h ngày 16), đáy giữa các lần là 178.33 rồi 178.15, không cao
dần → hợp lệ. SL = 183.30 + đệm = 184.25; TP1 = 177.60 (râu đáy 176.68), RR 1.24. Giá đã xuống 176.93 tối 16/12: TP1
mới đã chạm, TP1 cũ thì chưa.

**Vấn đề RR:** TP1 gần hơn và SL lần đầu rộng hơn làm RR tới TP1 thường dưới `risk.min_rr` = 1:

| Lệnh | Lần thứ | SL cách entry (ATR) | RR tới TP1 mới |
|---|---|---|---|
| BTC #26 | 1 | 2.30 | 1.26 |
| BCH 13h | 3 | 1.57 | 1.24 |
| SUI #16 | 1 | 1.67 | 0.95 |
| BNB #21 | 1 | 2.47 | 0.70 |
| SOL #15 (thua) | 1 | 2.16 | 0.54 |
| BTC #8 (thắng) | 1 | 1.76 | 0.50 |
| WLD #29 | 1 | 3.54 | 0.31 |

Các entry này theo luật cũ, thường trễ; vào sớm tại OB sẽ khá hơn. Trường hợp nến đáy đóng cửa cao hơn entry
(SUI #5: 0.5782 so với 0.5763) thì không có TP1 hợp lệ.

## Vì sao: các lệnh đã xem lại (giờ VN)

| Lệnh | Chuyện gì xảy ra | Luật |
|---|---|---|
| BCH #28 | Nến 12h chạm OB H1 182.81–184.33 rồi bị từ chối. Vào 13h được 181.28, nhưng giá còn trên EMA20 nên 14h mới vào, ở 180.65 | 6, 7 |
| AVAX #19 (thua) | Code lấy nến 04h gần như doji (thân 0.07 ATR) làm OB. OB thật là nến 01h, 5.648–5.707; đỉnh hồi còn cách 0.34 ATR. SL 5.657 bị quét khi giá lên lấy OB | 2, 4, 10 |
| ARB #32 | EMA20/50 H1 cách nhau 0.09 ATR, 37 nến từ đáy thật 0.09437. Code quên đáy này nên báo tuổi 11. Phản ứng cách OB 0.65 ATR, entry cách 1.45 ATR | 4, 7, 8, 9 |
| FIL #30 | Cùng lỗi doji 04h. OB thật: H1 0.3909–0.3967, H4 0.4001–0.4102. Đỉnh hồi 0.3903 gần chạm lúc 10h, nhưng 17h mới vào, cách OB 1.7 ATR; SL 0.3933 nằm trong OB | 2, 3, 4, 7, 10 |

Vị trí nến phản ứng, theo ATR H1:

| Lệnh | Cách đỉnh hồi | Cách OB thật | Thân xanh dài nhất trước đó | Theo luật 3 + 4 |
|---|---|---|---|---|
| BCH nếu vào 13h | 0.13 | 0 | 0.76 | đạt |
| AVAX #19 | 0.61 | 0.95 | 1.25 | loại |
| ARB #32 | 1.42 | 0.65 | 0.67 | loại |
| FIL #30 | 0.32 | 0.41 | 0.25 | loại |
| ETH #20 (thua) | 0.37 | 1.65 | 0.90 | loại |
| ASTER #22 (thua) | 0.29 | 0.19 | 1.24 | loại, sát ngưỡng |

**Đây không phải bằng chứng có lãi.** Luật được rút ra từ chính các lệnh này. Trong 8 lệnh đã đóng có phản
ứng H1, luật 3 + 4 giữ 2 lệnh (SUI +2.53R, LINK +2.09R), loại 4 lệnh thua, 1 lệnh hết hạn lỗ (BTW −0.71R)
và 1 lệnh thắng (DOGE +2.01R).

## Thay đổi so với code hiện có

- `toolkit/order_blocks.py::find_order_blocks`: bỏ qua nến OB thân quá nhỏ; trả về khoảng cách tới OB, không
  chỉ OB đã chạm.
- `toolkit/market.py::pullback_reaction`: thêm **vị trí** phản ứng so với OB và nến thân dài trước đó. Hiện chạm
  OB và phản ứng là hai điều kiện rời nhau, có thể cách nhau nhiều giờ.
- `toolkit/market.py::pullback_leg`: sửa cách tìm đáy/đỉnh thật (`leg_lookback_bars: 30`).
- `screener.require_ltf_alignment` và "Điều kiện bắt buộc 1" trong SKILL: cùng chặn giá trên EMA20, phải bỏ cả hai.
- "Điều kiện bắt buộc 2" (cách EMA20 ≤ 1 ATR): thay bằng khoảng cách tới OB.
- `take_profit_plan`: lệnh BCH 13h vẫn bị loại dù bỏ luật EMA20, vì mức H4 đầu tiên đạt `min_rr` là 148.92 có RR
  10.9 > `max_rr` 10. Sửa thành bỏ TP2, giữ TP1. Đồng thời đổi TP1 từ râu sang giá đóng cửa của nến tạo đáy.
- `setup_geometry`: SL theo số lần quay lại OB, thay vì luôn là đỉnh hồi + 0.5 ATR.
- Mức swing H4 cho TP2: lấy giá đóng cửa của nến tạo swing thay cho râu (`_swing_levels`).
- `service/validate.py`: chặn "1 lệnh mở mỗi OB, thua 1 lần là bỏ OB" ở đây, không để trong prompt. Signal phải lưu
  thêm vùng OB và khung của nó.

## Pending và `real_signal`

- Signal hiện có giữ nguyên bảng `signals`, chỉ đổi cách hiểu: đề xuất, chưa phải lệnh đã vào.
- `real_signal` (làm sau): chỉ có dòng khi người dùng tự xác nhận vào, liên kết về signal gốc.
- Chỉ là ghi chép. **Không đặt lệnh, không có API key sàn.**

## Cần chốt trước khi làm

1. **RR tối thiểu của TP1.** Giữ `min_rr` = 1 (ít lệnh hơn) hay hạ riêng cho TP1. Đo cả hai, mặc định giữ 1. Cũng
   giữ trần SL 2.5 ATR cho tới khi có số liệu.
2. (đã chốt: ngưỡng sideway, luật 8)
3. (đã chốt: cửa sổ tìm đáy, luật 9)
4. Gap cho OB H4: tạm dùng cùng 0.15 ATR H1.
5. Lệnh chỉ có TP1: ý đã chốt là giữ. Nghiên cứu cũ (`docs/research/trade-management.md`) cho thấy các setup thêm
   kiểu này lỗ, nên replay phải báo riêng nhóm này.
6. Định nghĩa "một lần quay lại OB" (rời đi ≥ 1 ATR).
7. Cách xác nhận vào lệnh (nút Telegram, CLI hay Sheet) và các cột của `real_signal`.
8. Pending hết hiệu lực khi nào.

## Số liệu đã có

Replay 5 tháng, 40 coin, phí 0.1%, quản lý lệnh hiện tại. **Chưa đo đúng bộ luật này.** Các nhóm gần nhất:

| Nhóm | Số lệnh | Thắng | R mỗi lệnh |
|---|---|---|---|
| Giá giữa EMA20 và EMA50, đã chạm OB H1/H4, tuổi ≥ 3 | 623 | 42% | −0.021 ± 0.062 |
| Giá < EMA20, đã chạm OB H4, tuổi ≥ 3 | 364 | 43% | +0.034 ± 0.076 |
| Giá < EMA20, chạm OB H4 còn mới, tuổi ≥ 3 | 230 | 46% | +0.107 ± 0.095 |
| Giá < EMA20, SL nằm trong OB H4 chưa chạm | 200 | 40% | −0.099 ± 0.087 |

Dòng đầu là cảnh báo: vào khi giá còn trên EMA20 chưa cho thấy lãi. Các nhóm này dùng **cách lấy OB cũ** (nhận cả
nến doji) và không xét vị trí phản ứng. Điều cần kiểm là OB thật + phản ứng tại OB có đổi được kết quả đó không.

## Các bước khi bắt đầu

1. Chốt các điểm ảnh hưởng tới replay ở trên (1–6).
2. Replay đúng bộ luật, LONG và SHORT, 5 tháng, 40 coin, phí 0.1%, so với luật đang chạy. Khoá ngưỡng **trước** khi
   xem kết quả; báo thêm kết quả khi bỏ từng luật và khi xê dịch ngưỡng, để biết luật nào thật sự có ích.
3. Kiểm chứng trên 2 năm trước 07/2026 (cần tải; là dữ liệu chưa dùng để chọn luật).
4. Nếu đạt: viết test (dùng nến thật của BCH, AVAX, ARB, FIL làm ca mẫu) → sửa toolkit → sửa SKILL, config,
   `SkipReason`, tài liệu.
5. Chạy thử AI bằng `--dry-run`, rồi hỏi trước khi commit, push và deploy.
6. Thiết kế `real_signal` riêng, sau khi luật vào lệnh đã ổn.

## Kết quả replay (2026-12-16): KHÔNG triển khai bộ luật này

`scripts/research/ob_reaction.py`, ngưỡng khoá trước khi chạy. 40 coin, 2026-07 → 2026-12-15, kết quả chấm trên
nến 15m trong 24h, phí 0.1%, quản lý lệnh hiện tại. `±` là sai số chuẩn gộp theo ngày.

| Bộ luật | n | Win | Net R/lệnh | Nửa đầu / nửa sau | Tổng R | Sụt giảm lớn nhất |
|---|---|---|---|---|---|---|
| Đang chạy (f6c52f6) | 1022 | 45% | +0.081 ± 0.064 | −0.020 / +0.166 | +82.7 | 39.3 |
| Mới | 521 | 43% | −0.035 ± 0.070 | −0.072 / −0.007 | −18.0 | 43.5 |

- Mới: SHORT +0.036 ± 0.099, LONG −0.148 ± 0.094; OB H1 +0.013, OB H4 −0.108.
- Chỉ xét điểm vào (giá đi thuận sau 24h, ATR H1, chưa lọc TP): đang chạy +0.292 ± 0.167, mới +0.154 ± 0.165.
- Bỏ từng luật một: net R từ −0.107 tới +0.039; đổi ngưỡng: −0.048 tới −0.005. Không biến thể nào hơn luật đang chạy.
- Bỏ OB yếu (ý 3): 32 lệnh bị loại có net +0.192 ± 0.217. Không có bằng chứng luật này giúp ích.
- Bỏ sideway: 39 lệnh bị loại có net −0.087 ± 0.175. Đúng hướng nhưng quá ít để kết luận.
- TP ở giá đóng cửa so với râu, trên cùng 440 lệnh: râu hơn +0.026 ± 0.029. Biến thể TP ở râu: net +0.039 ± 0.068.

Giới hạn: luật đang chạy đã được chọn trên chính dữ liệu này nên số của nó bị đẹp lên; danh sách 40 coin lấy theo
volume cuối kỳ; chưa đo ngoài mẫu. Chênh lệch giữa hai bộ chưa vượt xa sai số, nhưng không có gì ủng hộ bộ mới.
Kiểm chứng: nến phản ứng và OB khớp code thật (0 lệch); BCH 13h có lệnh, các lệnh AVAX, ARB, FIL đã xem đều bị loại.

## Replay lần 2: luật phản ứng nhấn chìm (tối 16/12/2026): vẫn KHÔNG triển khai

Cùng dữ liệu và cách chấm như trên, chỉ thay luật 3–5 bằng định nghĩa mới.

| Bộ luật | n | Win | Net R/lệnh | Nửa đầu / nửa sau | Tổng R | Sụt giảm lớn nhất |
|---|---|---|---|---|---|---|
| Đang chạy (f6c52f6) | 1022 | 45% | +0.081 ± 0.064 | −0.020 / +0.166 | +82.7 | 39.3 |
| Plan, phản ứng cũ | 521 | 43% | −0.035 ± 0.070 | −0.072 / −0.007 | −18.0 | 43.5 |
| Plan, phản ứng nhấn chìm | 237 | 43% | −0.028 ± 0.087 | −0.038 / −0.021 | −6.7 | 17.7 |

| Nhóm trong luật nhấn chìm | n | Net R/lệnh |
|---|---|---|
| Chỉ râu nến đỏ qua 60% | 163 | +0.029 ± 0.104 |
| Đóng cửa cũng qua 60% | 74 | −0.156 ± 0.139 |
| Nến xanh có râu trên dài | 101 | +0.076 ± 0.142 |
| Râu ngắn, nến sau có đỉnh cao hơn | 136 | −0.106 ± 0.107 |
| Không bắt buộc OB | 539 | −0.142 ± 0.072 |
| Bỏ điều kiện râu dài / đỉnh cao hơn | 320 | +0.019 ± 0.079 |
| Thân nến xanh ≥ 0.3 / ≥ 0.7 ATR | 392 / 132 | +0.010 ± 0.076 / −0.153 ± 0.110 |
| Nuốt 50% / 70% | 274 / 201 | +0.014 ± 0.090 / −0.053 ± 0.102 |

Mọi chênh lệch giữa các nhóm đều trong khoảng sai số. Siết hình dạng nến không cải thiện điểm vào; điều kiện OB là phần
duy nhất mà bỏ đi thì kết quả xấu rõ.

## Kiểm tra ngoài mẫu 07/2024 – 06/2026 (chạy tối 16/12/2026)

62 coin, hai luật khoá trước khi chạy, không chỉnh sau khi xem số. Chi tiết từng lệnh: `data/research/backtest_2024-07_2026-06.xlsx`
(không nằm trong git).

| Bộ luật | n | Win | R chưa phí | R sau phí | Năm đầu / năm sau | Tổng R | Sụt giảm lớn nhất |
|---|---|---|---|---|---|---|---|
| Đang chạy (f6c52f6) | 7187 | 41% | −0.005 | −0.049 ± 0.032 | −0.076 / −0.024 | −349.7 | 515.1 |
| Plan, nhấn chìm | 1871 | 43% | +0.039 | −0.005 ± 0.047 | −0.068 / +0.058 | −8.5 | 143.2 |

- Luật đang chạy: trước phí gần đúng bằng 0, sau phí âm. +0.081R của 5 tháng cuối không lặp lại.
- Luật nhấn chìm: quanh hòa vốn, chưa có bằng chứng có lãi. Chênh lệch với luật đang chạy nằm trong sai số.
- Nhánh "râu dài" và "đỉnh cao hơn" đảo thứ hạng so với mẫu 5 tháng (−0.042 và +0.012): khác biệt cũ là nhiễu.
- Không nhóm coin nào dương vượt 2 lần sai số ở cả hai luật.

### Chia theo vốn hoá (2 năm, lọc sau khi chạy, mốc chốt trước)

Vốn hoá lúc vào lệnh ước tính = nguồn cung hiện nay × giá lúc đó.

| Nhóm | Đang chạy: n, net R | Nhấn chìm: n, net R |
|---|---|---|
| Lớn ≥ $10 tỷ | 1075, −0.030 ± 0.051 | 304, +0.017 ± 0.089 |
| Vừa $1–10 tỷ | 3958, −0.068 ± 0.036 | 1095, −0.017 ± 0.056 |
| Nhỏ < $1 tỷ | 2154, −0.022 ± 0.040 | 472, +0.010 ± 0.061 |
| **Bỏ nhóm nhỏ** | 5033, −0.060 ± 0.036 | 1399, −0.010 ± 0.054 |

Bỏ coin nhỏ không cải thiện kết quả; nếu áp dụng thì lý do là tránh thao túng, không phải lợi nhuận.

## SL trên OB, một TP 2R (người dùng yêu cầu 16/12/2026)

SL = mép xa của OB đang dùng + 0.5 ATR H1 (không tính râu đỉnh hồi); một TP ở 2R, không chốt nửa, không dời SL; hết hạn 24h.
Điều kiện vào lệnh giữ nguyên. 07/2024 – 06/2026, vốn hoá lúc vào ≥ $1 tỷ:

| SL/TP | n | Win | Net R/lệnh | Năm đầu / năm sau | Tổng R | Sụt giảm lớn nhất |
|---|---|---|---|---|---|---|
| Cũ | 1399 | 42% | −0.010 ± 0.054 | −0.053 / +0.051 | −13.4 | 126.9 |
| **Mới** | 2849 | 40% | +0.014 ± 0.044 | +0.018 / +0.007 | +39.0 | 212.1 |

- Cùng 1128 điểm vào: mới − cũ = −0.016 ± 0.021. SL/TP mới không làm từng lệnh tốt hơn; nhiều lệnh hơn vì không còn đòi TP1 ≥ 1R.
- Mới, mọi coin: n=3894, +0.006 ± 0.039. Mới, 07–12/2026: n=554, −0.006 ± 0.085.
- SHORT +0.079 ± 0.067, LONG −0.058 ± 0.056. Đỉnh hồi đã vượt mức SL từ trước: 167 lệnh, −0.111 ± 0.118.
- Kết cục: SL 51.5%, TP 24.5%, hết hạn 24.1%. Dữ liệu này đã xem nhiều lần nên không còn là ngoài mẫu thuần.

**Biến thể TP 1R** (cùng SL, cùng bộ lọc vốn hoá): n=2880, win 49.8%, net −0.029 ± 0.031, tổng −83.1R, sụt giảm 198.0R. Cần thắng
khoảng 51.4% mới hòa vốn sau phí. Cùng 2846 điểm vào: 1R kém 2R 0.044R/lệnh. Không chọn 1R.

**Biến thể TP 3R** (cùng SL, cùng bộ lọc vốn hoá): giữ nguyên SL: n=2839, win 37.5%, net +0.023 ± 0.050, tổng +65.7R, sụt giảm 201.4R;
dời SL về entry ở 2R: n=2848, win 36%, net +0.030 ± 0.049, tổng +84.8R, sụt giảm 193.4R. Cùng 2838 điểm vào: 3R hơn 2R +0.011 ± 0.016.
Kết cục (giữ SL): SL 53.1%, TP 12.9%, hết hạn 24h 34.0% (trung bình +0.61R trước phí).

**Vào bằng limit thay vì vào ngay** (cùng 2839 tín hiệu, SL trên OB, TP 3R từ giá limit, chờ 12h, vốn hoá ≥ $1 tỷ):

| Cách vào | Khớp | Win | Net R/lệnh | Tổng R | Sụt giảm |
|---|---|---|---|---|---|
| Vào ngay khi nến đóng | 100% | 37.5% | +0.023 ± 0.050 | +65.7 | 201.4 |
| Limit ở mép gần OB | 89.1% | 34.9% | −0.001 ± 0.051 | −1.7 | 235.4 |
| Limit ở giữa OB | 72.0% | 30.2% | −0.026 ± 0.055 | −53.9 | 245.0 |

Limit bỏ lỡ lệnh tốt: các lệnh không khớp nếu vào ngay lãi trung bình +1.056R (mép, n=310) và +0.878R (giữa, n=796).

**Bộ lọc sideway H1 (luật 8), 2 năm, SL trên OB, TP 3R, vốn hoá ≥ $1 tỷ: GIỮ.**

| Bản | n | Win | Net R/lệnh | Tổng R | Sụt giảm |
|---|---|---|---|---|---|
| Hiện tại (EMA < 0.2 ATR và hồi > 24 nến) | 2839 | 37.5% | +0.023 ± 0.050 | +65.7 | 201.4 |
| Không lọc | 2948 | 37% | +0.005 ± 0.048 | +13.8 | 218.2 |
| Chặt (chỉ cần EMA < 0.2 ATR) | 2740 | 37% | +0.023 ± 0.051 | +63.2 | 196.4 |

Nhóm bị luật 8 loại: n=110, win 25%, −0.482 ± 0.088, âm ở cả hai năm (−0.427 / −0.556). EMA sát nhưng hồi ≤ 24 nến:
n=101, +0.004 ± 0.143, nên không cần lọc chặt hơn.

**Khung OB, 2 năm, SL trên OB, TP 3R, vốn hoá ≥ $1 tỷ: không có lý do chỉ dùng H4.**

| OB | n | Win | Net R/lệnh | Năm đầu / năm sau | Tổng R | Sụt giảm |
|---|---|---|---|---|---|---|
| H1 + H4 | 2839 | 38% | +0.023 ± 0.050 | +0.021 / +0.026 | +65.7 | 201.4 |
| Chỉ H1 | 2797 | 37% | +0.010 ± 0.049 | +0.004 / +0.018 | +28.7 | 212.9 |
| Chỉ H4 | 850 | 38% | −0.030 ± 0.068 | −0.108 / +0.068 | −25.5 | 105.5 |
| Chỉ H4, SL tới 4 ATR | 1589 | 40% | −0.020 ± 0.053 | −0.065 / +0.040 | −32.2 | 143.5 |

Chỉ H4 (SL ≤ 2.5 ATR): 8.9% chạm TP 3R, 39.3% hết hạn 24h. Chưa đo giữ lệnh lâu hơn 24h.
Chỉ H4 với TP 2R (SL ≤ 2.5 ATR): n=852, win 38%, −0.052 ± 0.062 (năm đầu −0.114, năm sau +0.025), tổng −44.3R, sụt giảm 103.2R.

## Phép thử cuối: riêng xu hướng H4 theo EMA (16/12/2026): KHÔNG ĐẠT

Tiêu chí chốt trước: sau 24h giá đi thuận > 2 sai số, lớn hơn phí, dương cả hai năm. Không OB, không phản ứng, không SL/TP.
2 năm, vốn hoá ≥ $1 tỷ, đơn vị ATR H4, phí 0.1% ≈ 0.036 ATR H4:

| Trạng thái | n (nến H4) | 24h | 3 ngày | 7 ngày | Đúng hướng sau 24h |
|---|---|---|---|---|---|
| Có xu hướng | 81277 | +0.021 ± 0.045 | −0.040 ± 0.127 | −0.127 ± 0.289 | 47.5% |
| Đang hồi về vùng EMA20–50 | 19347 | −0.059 ± 0.055 | −0.112 ± 0.149 | −0.179 ± 0.252 | 49.3% |

Đề xuất: ngừng phát triển trend-pullback. Người dùng chưa quyết định.

## Lần chạy cuối: D1 xu hướng, H4 vào lệnh: KHÔNG ĐẠT

Cùng luật, mọi số nến và hệ số ATR giữ nguyên (giữ lệnh tối đa 24 nến H4 = 4 ngày; lọc ATR H4 1.6–16%). 07/2024 – 12/2026, vốn hoá ≥ $1 tỷ.
Bản chính và tiêu chí chốt trước: luật plan, SL trên OB, TP 3R; net > 2 sai số (gộp theo tuần) và dương cả hai nửa (mốc 22/09/2025).

| Bản | n | Win | Net R/lệnh | Nửa đầu / nửa sau | Tổng R | Sụt giảm |
|---|---|---|---|---|---|---|
| **Plan, TP 3R (bản chính)** | 659 | 38.4% | +0.062 ± 0.103 | −0.056 / +0.247 | +40.6 | 58.2 |
| Plan, TP 2R | 660 | 40.0% | +0.011 ± 0.092 | −0.085 / +0.162 | +7.1 | 61.1 |
| Plan, TP 1R | 666 | 50.8% | −0.007 ± 0.058 | −0.066 / +0.088 | −4.6 | 42.5 |
| Luật VPS | 1383 | 40.1% | −0.036 ± 0.079 | −0.127 / +0.083 | −50.1 | 144.5 |

Riêng quý 4/2025 lãi +72.8R (97 lệnh); bỏ quý đó thì phần còn lại lỗ −32.2R. SHORT +0.189 ± 0.137, LONG −0.123 ± 0.143.
Xu hướng EMA D1 đứng riêng: sau 4 ngày +0.037 ± 0.061 ATR D1, đúng hướng 50.2%. Script: `data/research/tools/d1_h4.py`.

**D1–H4, TP 3R, bỏ giới hạn 4 ngày** (cùng 659 tín hiệu, giữ tới SL hoặc TP): 169 TP, 486 SL, 4 còn mở. Chạm TP 25.8% (hòa vốn cần
khoảng 25.5%). Net +0.016 ± 0.127, nửa đầu −0.145, nửa sau +0.269, tổng +10.4R, sụt giảm 84.1R. So với có giới hạn: −0.046 ± 0.066 mỗi
lệnh. LONG chạm TP 20.4%, SHORT 29.5%. Giữ trung bình 4.8 ngày, dài nhất 73.6. Script: `data/research/tools/d1_h4_noexpiry.py`.
