# Minara: đọc 414 chiến lược, chắt lọc yếu tố cho 3 method (27/12/2026)

**Vì sao làm:** trader muốn học từ các chiến lược trên minara.ai để cải thiện trend-pullback, breakout-volume, liquidity-sweep. Bài trước
([`outside-strategies.md`](./outside-strategies.md)) kiểm từng chiến lược; bài này lấy **yếu tố** trong đó và đo trên lệnh của 3 method.

**Kết luận**

- **Chưa có yếu tố nào đủ chắc để đổi luật.** 19 yếu tố + 3 cách thoát × 3 method = 66 phép thử; số yếu tố qua cổng không nhiều hơn may rủi.
- Hai ý đáng theo dõi tiếp, đều chưa chứng minh: **giá nén trước nến xác nhận** (trend-pullback) và **trailing 3 ATR thay cho TP cố định** (breakout-volume, trend-pullback).
- **liquidity-sweep: không yếu tố nào giúp.**
- Bài học lớn nhất: trên Minara, backtest đẹp **không** báo trước lãi sau khi công bố (tương quan −0.04).

## Đã đọc gì

Toàn bộ 414 chiến lược crypto trên Marketplace, mở từng trang chi tiết, chỉ đọc. 113 cái là rổ coin (mua coin mạnh, bán coin yếu), 301 cái chạy một coin.
Nhiều cái giấu luật hoặc chỉ ghi lần sửa cuối, nên đây là các **ý tưởng** của họ, không phải bản dựng lại chính xác.

### Backtest của họ có đáng tin không

"Lãi từ khi công bố" là phần chiến lược chưa được thấy khi chỉnh. Chỉ tính cái đã công bố ≥ 90 ngày và có giao dịch (269).

| Nhóm | Số | Có lãi | Trung vị |
|---|---|---|---|
| Tất cả | 269 | 45% | −0.8% |
| Rổ coin | 76 | 33% | −3.8% |
| Một coin, khung 15 phút | 17 | 24% | −10.1% |
| Một coin, khung 1 giờ | 103 | 47% | −0.4% |
| **Một coin, khung 4 giờ** | 47 | **70%** | **+6.9%** |
| Một coin, khung ngày | 16 | 56% | +0.4% |

- Sharpe backtest so với lãi sau công bố: tương quan hạng **−0.04** (255 cái). Nhóm Sharpe 2–2.5 có trung vị −6.2%, nhóm dưới 1 là −0.2%.
- Khung 4 giờ tốt hơn có thể do thị trường: BTC từ 78 nghìn (giữa tháng 9) xuống 45 nghìn (giữa tháng 12), hợp với chiến lược theo xu hướng có SHORT.
- Nhiều chiến lược là bản sao hoặc biến thể của nhau, nên số chiến lược độc lập ít hơn 269.
- Số trên trang do Minara tính, mình không kiểm lại; đòn bẩy khác nhau, nên chỉ so dấu và thứ hạng.

## Các ý lặp lại nhiều, và đã đo chưa

| Ý | Trạng thái |
|---|---|
| ADX, SuperTrend, volume lúc phá, FVG, Fibo, phiên, funding, retest, nến bao, lọc xu hướng khung lớn, giá đi thẳng (từng coin) | Đã đo trước đó, không đo lại ([`strategies-review-replay.md`](./strategies-review-replay.md), [`breakout-context.md`](./breakout-context.md), [`sweep-smc.md`](./sweep-smc.md)) |
| Độ rộng thị trường, coin mạnh/yếu so với coin khác, BTC so với MA 60 ngày, nghỉ sau chuỗi thua, giá nén, EMA200, không đuổi giá, RSI, ATR so với trung bình | **Đo ở đây** |
| Grid, martingale, DCA, đòn bẩy 8–20×, chỉnh cỡ vị thế | Bỏ: trái cách quản lý rủi ro 1R cố định |

## Cách đo

`scripts/research/minara_factors.py`. Lệnh theo luật live, 7/2022–12/2026, R sau phí 0.1%, chưa tính funding (phần cách thoát có tính), `±` = sai số chuẩn gộp theo ngày,
vào ở giá đóng nến. trend-pullback 3.285 lệnh (−0.043R), liquidity-sweep 10.072 (−0.055R), breakout-volume 7.334 (+0.045R).

Danh sách yếu tố và cổng được commit **trước** lần chạy đầu. Cổng: dev và val cùng dấu, |t| ≥ 2 trên dev + val, old cùng dấu, rồi xem rec một lần. Yếu tố dạng số: 1/3 lệnh
mà các chiến lược ưa thích so với phần còn lại. Mọi giai đoạn đều đã được các bài trước xem.

    uv run python -m scripts.research.minara_factors trades      # ~40 giây; rồi factors, exits
    uv run python -m scripts.research.minara_checks luck         # rồi squeeze, trailing

## Kết quả theo yếu tố

Chênh lệch R/lệnh (nhóm được ưa thích trừ phần còn lại), mọi giai đoạn. **Đậm** = qua cổng.

| Yếu tố | trend-pullback | liquidity-sweep | breakout-volume |
|---|---|---|---|
| Nhiều coin cùng phía với lệnh (MA 20 ngày) | −0.119 ± 0.076 | +0.017 ± 0.045 | −0.080 ± 0.092 |
| Thị trường đi thẳng, ít giằng co | −0.031 ± 0.074 | +0.006 ± 0.040 | −0.042 ± 0.092 |
| Các coin phân hoá mạnh | −0.021 ± 0.072 | +0.012 ± 0.038 | −0.091 ± 0.081 |
| BTC cùng phía so với MA 60 ngày | +0.113 ± 0.074 | −0.016 ± 0.046 | −0.064 ± 0.091 |
| BTC ít biến động | −0.126 ± 0.073 | −0.019 ± 0.040 | +0.071 ± 0.085 |
| Coin mạnh nhất (LONG) / yếu nhất (SHORT), 30 ngày | −0.037 ± 0.043 | −0.021 ± 0.022 | −0.033 ± 0.034 |
| Như trên, 7 ngày | +0.020 ± 0.047 | 0.000 ± 0.023 | −0.048 ± 0.040 |
| Coin ít biến động hơn coin khác | −0.059 ± 0.045 | +0.011 ± 0.023 | +0.031 ± 0.035 |
| Giá so với 14 ngày trước cùng phía | +0.084 ± 0.090 | +0.038 ± 0.036 | −0.013 ± 0.076 |
| EMA50 / EMA200 H4 cùng phía | +0.008 ± 0.068 | +0.014 ± 0.038 | −0.115 ± 0.069 |
| Chưa chạy xa EMA50 H4 | −0.022 ± 0.050 | +0.011 ± 0.039 | −0.062 ± 0.053 |
| RSI H1 mạnh về phía lệnh | +0.019 ± 0.048 | +0.015 ± 0.029 | +0.014 ± 0.064 |
| RSI H1 vừa hạ sâu trong 24 giờ | −0.016 ± 0.052 | −0.035 ± 0.034 | **−0.110 ± 0.063** (ngược ý họ) |
| ATR H1 thấp hơn trung bình 100 nến | +0.116 ± 0.069 | +0.026 ± 0.032 | −0.057 ± 0.073 |
| **Giá nén trước nến vào lệnh** | **+0.172 ± 0.058** | +0.030 ± 0.029 | +0.016 ± 0.063 |
| Lực mua/bán theo vị trí đóng nến, 20 nến | +0.075 ± 0.057 | +0.034 ± 0.032 | +0.039 ± 0.066 |
| Volume cao cả nến trước đó | +0.016 ± 0.059 | +0.012 ± 0.029 | +0.061 ± 0.064 |
| Tránh vào sau 3 lệnh thua liền | +0.040 ± 0.068 | −0.003 ± 0.040 | +0.006 ± 0.092 |
| Tránh coin vừa thua trong 24 giờ | +0.104 ± 0.117 | +0.017 ± 0.040 | **+0.200 ± 0.104** |

**Có phải may rủi không?** Xáo kết quả theo thời gian 400 lần (`luck`): bảng toàn nhiễu vẫn cho trung bình 1.8 yếu tố qua cổng; được ≥ 3 như ở đây trong 26% số lần, và |t| lớn nhất ≥ 2.95
trong 33% số lần. Nghĩa là **bảng này không khác nhiễu**.

"Không thấy" không có nghĩa là "không có": với yếu tố chung của thị trường, sai số 0.07–0.09R nên hiệu ứng dưới khoảng 0.15–0.2R không nhìn ra được.
Riêng liquidity-sweep có nhiều lệnh, nên kết quả "không giúp" chắc hơn.

## Hai ý đáng theo dõi

### 1. trend-pullback: giá nén trước nến xác nhận

Độ rộng dải Bollinger(20) H1 xếp hạng trong 120 nến gần nhất, lấy mức thấp nhất của 12 nến **trước** nến xác nhận. Nhóm nén nhất (mức ≤ ~0.1) được +0.072R, còn lại −0.100R.

- **Ủng hộ:** dương ở cả bốn giai đoạn (+0.09 / +0.25 / +0.12 / +0.33). Hợp lý: nhịp hồi lặng dần rồi mới bật.
- **Phản đối:** phụ thuộc cách đo. Xếp hạng trong 60–120 nến: t = 1.8–3.4; 240 nến: 0.9–2.1; 480 nến: 0.2–1.0. Đo bằng ATR hoặc biên độ 12 nến: t = 1.1 và 0.2.
- Chủ yếu ở SHORT (+0.25 ± 0.08); LONG +0.04 ± 0.07.
- Kể cả nhóm tốt, lãi tuyệt đối cũng khoảng một sai số trên 0.

### 2. Trailing thay cho TP cố định

SL gốc, bỏ TP, dời SL theo đỉnh/đáy trừ 3 ATR H1, giữ tối đa 5 ngày. Đã trừ phí và funding.

> **28/12/2026: cột trailing trong bảng này quá đẹp.** Script cho SL khớp ở mức vừa dời tới dù giá đã qua mức đó. Số đã sửa ở [`exit-grid.md`](./exit-grid.md): breakout +0.070 (không phải +0.149), trend −0.008, sweep −0.046.

| Method | Live | Trailing 3 ATR | Thay đổi | dev / val / old / rec | Lệnh ≥ 0.5R |
|---|---|---|---|---|---|
| breakout-volume | +0.040 | +0.149 | +0.110 ± 0.061 | +0.06 / +0.23 / +0.07 / 0.00 | 34% → 27% |
| trend-pullback | −0.053 | +0.007 | +0.059 ± 0.029 | +0.02 / +0.07 / +0.09 / +0.08 | 41% → 24% |
| liquidity-sweep | −0.063 | −0.032 | +0.032 ± 0.019 | +0.06 / +0.06 / 0.00 / +0.02 | 30% → 23% |

- Không qua cổng (t trên dev + val: 1.4 / 1.1 / 1.8). Nhưng ở breakout và trend, 2–4 ATR và 24–120 giờ đều cho kết quả gần nhau: không phải một con số may mắn.
- **Cái giá:** thắng ít hơn hẳn, lãi dồn vào vài lệnh lớn. Bỏ 1% lệnh tốt nhất thì breakout còn +0.03R, trend −0.07R.
- Trái với luật "chốt ≥ 1R ở TP1" trader đã chọn ([`tp1-one-r.md`](./tp1-one-r.md)). Bài đó và [`breakout-volume.md`](./breakout-volume.md) thử trailing theo swing hoặc chốt một nửa, không phải bỏ hẳn TP.
- Lưới SL/TP đầy đủ, có giới hạn của Desk (vụ sập 10/10/2025 chiếm một nửa phần hơn ở breakout): [`exit-grid.md`](./exit-grid.md).
- Hai cách thoát kia (đóng khi H1 cắt giữa kênh 20 nến; đóng sau 3 nến nếu chưa lãi): không khác live.

### Hai yếu tố qua cổng ở breakout-volume nhưng không dùng

- **Coin vừa thua trong 24 giờ:** 298 lệnh, −0.147R, phần còn lại +0.053R. Chỉ 4% số lệnh, old gần như bằng 0 (+0.01).
- **RSI vừa hạ sâu:** phá lên ngay sau khi giá vừa giảm mạnh thì kém hơn. Đổi dấu ở rec (+0.106), nên loại.

## Đề nghị cho từng method (chưa làm gì, chờ trader quyết định)

| Method | Đề nghị |
|---|---|
| trend-pullback | Nếu muốn theo dõi: ghi "giá nén" thành một fact như `fib_zone`, không chặn lệnh, xem lại sau ~50 lệnh đóng. Giữ đúng 120 / 12 nến, không dò thêm |
| breakout-volume | Đang shadow nên thử không tốn gì: chấm lại các shadow đã đóng bằng trailing 3 ATR rồi so với TP 2R. Không cần đổi code live |
| liquidity-sweep | Không thêm gì từ Minara |

Không nên: thêm bộ lọc độ rộng thị trường, sức mạnh tương đối, EMA200 hay nghỉ sau chuỗi thua. Đây là các ý phổ biến nhất trên Minara và không cái nào tách được lệnh tốt ở đây.

## Giới hạn

- Danh sách coin là các coin còn giao dịch tới nay; độ rộng và thứ hạng chỉ tính trên các coin có dữ liệu.
- Lệnh trailing giữ lâu hơn nhưng vẫn dùng danh sách lệnh của luật live, chưa tính việc chiếm chỗ lệnh sau. Chưa có trượt giá.
- `minara_checks.py` viết **sau** khi thấy kết quả: dùng để bác bỏ, không dùng để chứng minh.
