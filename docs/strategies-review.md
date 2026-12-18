**Review chuyên sâu 2 chiến lược: trend-pullback & liquidity-sweep**

Tài liệu mô tả khá rõ ràng, có logic, có replay cơ học và thừa nhận kết quả âm. Đây là điểm cộng lớn. Dưới đây là đánh giá thẳng thắn về **lỗ hổng thực tế**, tập trung vào vùng setup, xác nhận, entry, SL, TP — những chỗ dễ khiến expectancy âm dù ý tưởng đẹp.

### 1. Trend-pullback (thuận xu hướng + order block)

**Ý tưởng cốt lõi ổn**: Chờ giá hồi về vùng “cầu/cung gần nhất” trong xu hướng rõ rồi đi tiếp. Đây là cách tiếp cận phổ biến và hợp lý hơn so với đuổi giá.

**Lỗ hổng chính:**

- **Định nghĩa Order Block quá đơn giản và dễ nhiễu**  
  OB = nến đỏ cuối cùng trước cú phá lên (với LONG). Trên thực tế, OB chất lượng cần kết hợp thêm: khoảng cách so với swing trước đó, volume profile / POC gần đó, và mức độ “chưa bị test nhiều lần”. OB bị test 2–3 lần rồi thường yếu đi rất nhanh. Luật hiện tại không lọc yếu tố này → nhiều setup vào đúng vùng đã cạn lực.

- **Xác nhận phản ứng (reaction candle) còn yếu**  
  Chỉ cần nến xanh nuốt >50% thân nến hồi trước, hoặc 3 nến thân ngắn liên tiếp. Đây là điều kiện dễ thỏa mãn. Nhiều khi chỉ là bounce nhỏ trong nhịp hồi, sau đó giá vẫn tiếp tục xuống. Thiếu thêm filter:  
  - Đóng cửa trên EMA20 H1  
  - Volume tăng tương đối so với các nến hồi  
  - Hoặc đóng cửa vượt qua high của nến hồi trước đó rõ ràng hơn

- **Entry quá sớm / quá “đúng công thức”**  
  Entry = close nến xác nhận. Trong thị trường crypto futures biến động mạnh, nến xác nhận thường đóng gần high → entry dễ bị whipsaw ngay sau đó. Nhiều trader chuyên nghiệp sẽ chờ pullback nhỏ sau nến xác nhận (retest nhẹ) hoặc dùng limit quanh mid-body của nến xác nhận để cải thiện RR thực tế.

- **SL 0.5 ATR dưới đáy hồi**  
  0.5 ATR khá sát. Trong môi trường funding cao + liquidation cascade, giá hay quét thêm 0.7–1.2 ATR trước khi chạy. Replay cho thấy -0.05R sau phí là hợp lý với kiểu SL này. Nới SL thêm 0.3–0.5 ATR thường giảm “bị quét rồi chạy đúng”, nhưng lại làm RR xấu hơn → cần tối ưu theo volatility regime.

- **TP1 lấy đỉnh nơi nhịp hồi bắt đầu**  
  Đây là điểm yếu lớn. Nhiều khi đỉnh đó chỉ là local high yếu, giá dễ vượt rồi quay lại. TP2 lấy swing H4 tốt hơn, nhưng nếu TP1 quá gần thì phần lớn lệnh chỉ lấy được 0.5R rồi bị dời SL về entry.

**Tóm tắt trend-pullback**: Ý tưởng đúng hướng, nhưng filter xác nhận và định nghĩa OB còn lỏng → nhiều setup “đúng luật nhưng sai bản chất”. Kết quả gần hòa (-0.05R) là dấu hiệu hệ thống chưa có edge rõ.

### 2. Liquidity-sweep (quét thanh khoản + đảo chiều)

**Ý tưởng rất hấp dẫn**: Quét stop + đóng lại bên trong + CHoCH. Đây là một trong những pattern mạnh nhất trong ICT/SMC nếu filter tốt.

**Lỗ hổng nghiêm trọng hơn:**

- **Pool H4 “hai đỉnh bằng nhau” quá cứng**  
  Chỉ lấy đỉnh gần bằng nhau. Thực tế liquidity pool mạnh thường nằm ở equal high/low, previous day high/low, hoặc vùng có volume profile dày. Luật hiện tại bỏ sót nhiều pool chất lượng và bắt nhiều pool yếu (chỉ là equal high ngẫu nhiên).

- **Xác nhận CHoCH trên M15 sau quét H1**  
  Đây là điểm then chốt nhưng cũng là điểm dễ fail nhất. CHoCH đến muộn (>4 nến) tốt hơn CHoCH tức thì — số liệu trong tài liệu đã chỉ ra điều này. Tuy nhiên:
  - CHoCH M15 sau khi đã quét H4 thường xảy ra trong bối cảnh giá đã di chuyển khá xa → entry 3016 trong ví dụ ETH đã cách pool khá nhiều → RR thực tế xấu hơn vẻ ngoài.
  - Không có filter về cấu trúc H1 sau khi quét. Nhiều khi giá chỉ sideway rồi tiếp tục breakout.

- **SL quá sát (râu xa nhất + 0.1 ATR)**  
  0.1 ATR gần như không có buffer. Crypto hay có wick săn stop rất sâu. Đây là lý do chính khiến nhóm “Sai từ đầu” và “Bị quét SL rồi mới chạy đúng” chiếm tỷ lệ cao (~40%+). Nới SL thêm 0.5–0.8 ATR sẽ giảm winrate ảo nhưng cải thiện expectancy nếu kết hợp với filter tốt hơn.

- **TP lấy pool H4 đối diện**  
  Hợp lý về mặt ý tưởng, nhưng khoảng cách thường lớn → nhiều lệnh đạt TP1 rồi bị đảo chiều trước khi đến TP2. Việc chốt 50% ở TP1 + dời SL về entry là đúng, nhưng nếu TP1 chỉ ~1.5R thì sau phí expectancy vẫn khó dương.

- **Độ tin cậy (0.5 + các điểm cộng)**  
  Cách chấm điểm khá thú vị (CHoCH muộn, taker absorbed, OI giảm…). Tuy nhiên:
  - Order flow / taker / OI chưa được kiểm chứng đầy đủ (tài liệu cũng thừa nhận).
  - Điểm cộng quá dễ đạt → nhiều setup 0.7–0.8 vẫn fail theo kiểu “breakout thật”.
  - Thiếu penalty mạnh cho các dấu hiệu breakout thật (volume cực lớn + OI tăng mạnh + funding cực đoan cùng hướng).

**Tóm tắt liquidity-sweep**: Pattern đẹp nhưng execution hiện tại dễ bị “fake sweep” và SL quá sát. Kết quả -0.1 đến -0.24R là phản ánh đúng thực tế của luật cơ học này.

### So sánh & nhận xét chung

| Tiêu chí              | Trend-pullback          | Liquidity-sweep              | Nhận xét |
|-----------------------|-------------------------|------------------------------|----------|
| Edge ý tưởng          | Trung bình – khá        | Cao                          | Sweep đẹp hơn nếu filter tốt |
| Chất lượng setup zone | Trung bình (OB đơn giản)| Trung bình – yếu (pool cứng) | Cả hai cần làm mịn hơn |
| Xác nhận              | Yếu                     | Trung bình (CHoCH muộn tốt)  | Cần thêm filter volume/structure |
| Entry                 | Hơi sớm                 | Hơi muộn + RR xấu           | Cả hai đều có vấn đề |
| SL                    | Hơi sát                 | Quá sát                      | Điểm yếu lớn nhất |
| TP                    | TP1 yếu                 | Hợp lý nhưng xa              | Cần tối ưu partial |
| Kết quả cơ học        | Gần hòa                 | Âm rõ                        | Đúng như tài liệu nói |

### Kết luận & hướng cải thiện thực tế

Hệ thống hiện tại đúng với triết lý “máy quét + người quyết định”. Replay cơ học âm là tín hiệu tốt — đừng cố biến chúng thành fully automated.

Các lỗ hổng lớn nhất nằm ở:
1. **SL quá sát** (đặc biệt sweep).
2. **Định nghĩa vùng setup còn thô** (OB và pool).
3. **Xác nhận chưa đủ mạnh** để loại bỏ các setup “đúng hình nhưng sai lực”.
4. **Entry chưa tối ưu RR thực tế**.

Nếu muốn nâng cấp:
- Thêm filter volatility regime (ATR% so với trung bình 20–50 phiên).
- Thêm điều kiện volume / delta / OI rõ ràng hơn và có backtest riêng.
- Cho phép SL động hơn (dựa trên structure + buffer ATR theo regime).
- Tách rõ hai chế độ: “high confidence only” vs “scanner rộng”.

**Đi sâu cải thiện: Order Block, SL/TP, filter mạnh & xác nhận chất lượng**

Dưới đây là các đề xuất cụ thể, có thể code và backtest được, dựa trên điểm yếu đã phân tích.

---

### 1. Cải thiện định nghĩa Order Block (Trend-pullback)

Định nghĩa hiện tại quá thô: “nến đỏ cuối cùng trước cú phá lên”. Đây là nguồn nhiễu lớn.

**Đề xuất OB chất lượng cao hơn (có thể kết hợp nhiều lớp):**

| Tiêu chí | Luật hiện tại | Luật đề xuất (ưu tiên) | Lý do |
|---------|---------------|------------------------|-------|
| Cấu trúc | Nến đỏ cuối trước phá | Nến đỏ cuối + thân nến ≥ 0.6 ATR H1 | Loại bỏ nến nhỏ, nhiễu |
| Vị trí | Bất kỳ | OB nằm trong vùng 20–40% dưới đỉnh nhịp tăng trước đó | Tránh OB quá cao (đã chạy xa) hoặc quá thấp (xa xu hướng) |
| Test | Không kiểm | OB chưa bị test (giá chưa đóng cửa bên dưới OB) trong 8–12 nến H1 gần nhất | OB bị test nhiều lần thường yếu |
| Volume | Không | Volume nến OB ≥ 1.3× trung vị 20 nến trước | Ưu tiên vùng có lực thật |
| Khoảng cách EMA | Không | Đáy OB cách EMA20 H1 ≤ 1.2 ATR | Giữ gần xu hướng |

**Cách dùng thực tế:**
- Chỉ chấp nhận OB thỏa ≥ 3/5 tiêu chí trên.
- Có thể cho điểm OB (0–5) và chỉ trade khi điểm ≥ 3.5.

Ngoài ra nên thêm **Mitigation Block / Breaker** (nếu giá đã phá qua OB rồi quay lại test từ phía kia) như một biến thể riêng, vì đây thường mạnh hơn OB thuần.

---

### 2. Tối ưu SL & TP

#### A. Stop Loss

**Vấn đề chung:** Cả hai chiến lược đều dùng SL quá sát → bị quét nhiều.

**Đề xuất SL động theo volatility + structure:**

**Trend-pullback:**
- Base: Đáy nhịp hồi − max(0.6 ATR H1, 0.35 × khoảng cách từ entry đến đáy hồi)
- Thêm buffer theo regime:
  - ATR% (ATR/H1 close) < 1.2% → dùng 0.6 ATR
  - ATR% 1.2–2.0% → dùng 0.8 ATR
  - ATR% > 2.0% → dùng 1.0–1.2 ATR
- Không bao giờ để SL < 0.7 ATR (tránh bị săn quá dễ).

**Liquidity-sweep:**
- Hiện tại: Râu xa nhất + 0.1 ATR → quá sát.
- Đề xuất:
  - Râu xa nhất + max(0.4 ATR H1, 0.25 × chiều dài râu quét)
  - Hoặc lấy high/low của cụm 2–3 nến quét + 0.35 ATR
  - Thêm điều kiện: Nếu râu quét > 1.5 ATR thì bắt buộc nới SL thêm 0.3 ATR (vì cú quét mạnh thường có follow-through wick).

#### B. Take Profit

**Trend-pullback:**
- TP1: Không lấy cứng đỉnh nơi hồi bắt đầu. Thay bằng:
  - 1.5R cố định **hoặc** đỉnh gần nhất có volume cao (nếu gần hơn 2R thì lấy đỉnh đó).
- TP2: Swing H4 gần nhất **nhưng** phải cách entry ≥ 2.8R. Nếu không đủ xa thì chỉ lấy 1 TP và chốt 70% ở 2R, để 30% runner.
- Partial: 40% ở TP1, 40% ở 2.5R, 20% runner (hoặc trailing bằng swing H1).

**Liquidity-sweep:**
- TP1: Pool H4 đối diện **nhưng** nếu RR1 < 1.4 thì bỏ setup (không trade).
- Thêm TP trung gian: 1.8R cố định (chốt 30–40%).
- Khi giá đạt 1.5R → dời SL về entry + 0.2R (không chỉ về entry).

---

### 3. Luật Filter mới + Xác nhận mạnh

Đây là phần quan trọng nhất để nâng edge.

#### A. Filter chung cho cả hai chiến lược

1. **Volatility Filter**
   - ATR H1 / Close nằm trong khoảng 0.8% – 2.8%. Ngoài khoảng này bỏ (quá yên hoặc quá loạn).

2. **Trend Strength (chỉ cho trend-pullback)**
   - Khoảng cách EMA20 – EMA50 H4 ≥ 0.7 ATR H4.
   - Giá cách EMA20 H4 ≤ 2.2 ATR (tránh đuổi quá xa).

3. **Session / Time Filter**
   - Ưu tiên setup hình thành trong phiên London + New York overlap (khoảng 14:00–21:00 UTC+7).
   - Giảm độ tin cậy nếu setup xuất hiện 00:00–07:00 UTC+7 (thanh khoản thấp).

4. **Funding & OI Filter (quan trọng với futures)**
   - Không vào LONG nếu funding > +0.05% và OI đang tăng mạnh.
   - Không vào SHORT nếu funding < −0.04% và OI tăng.

#### B. Xác nhận mạnh riêng cho từng chiến lược

**Trend-pullback – Xác nhận phản ứng nâng cấp:**

Yêu cầu **ít nhất 2/3** điều kiện sau:
- Nến xác nhận đóng cửa **trên** EMA20 H1 và nuốt ≥ 60% thân nến hồi trước.
- Volume nến xác nhận ≥ 1.4× trung vị 12 nến gần nhất.
- Có engulging hoặc pinbar rõ (râu dưới dài ≥ 1.5 lần thân với LONG).
- (Tùy chọn mạnh) Delta dương rõ hoặc taker buy tăng trên nến xác nhận.

**Liquidity-sweep – Xác nhận mạnh hơn:**

Hiện tại chỉ cần CHoCH M15. Đề xuất bộ lọc chặt:

| Điều kiện | Điểm | Ghi chú |
|---------|------|--------|
| CHoCH xuất hiện sau ≥ 5 nến M15 | +0.12 | Đã có trong tài liệu, giữ |
| Nến quét H1 có volume ≥ 1.8× trung vị | +0.10 | Quan trọng |
| Nến quét đóng cửa trong 25% thân dưới (với SHORT) | +0.08 | Absorption tốt |
| OI giảm ≥ 0.8% trong 1–2 giờ sau quét | +0.10 | Xả vị thế |
| Sau CHoCH, giá không quay lại đóng cửa vượt pool trong 3 nến M15 | Bắt buộc | Fail cứng nếu vi phạm |
| Khoảng cách từ entry đến pool ≤ 1.8 ATR H1 | Bắt buộc | Tránh entry quá xa |

Chỉ gửi setup khi tổng điểm ≥ 0.70 và thỏa các điều kiện bắt buộc.

---

### 4. Đề xuất bộ luật “High Quality Only” (có thể test riêng)

Để giảm số lượng setup nhưng tăng chất lượng:

**Trend-pullback High-Q:**
- OB điểm ≥ 4/5
- Xác nhận thỏa ≥ 2 điều kiện mạnh
- RR1 ≥ 1.8
- ATR% trong vùng cho phép
- Không có funding cực đoan

**Liquidity-sweep High-Q:**
- Điểm tin cậy ≥ 0.75
- CHoCH ≥ 6 nến
- Volume quét ≥ 2.0×
- RR1 ≥ 1.6
- Không đóng cửa lại vượt pool trong 4 nến M15 sau entry

---

### Tóm tắt ưu tiên triển khai

1. **Ngắn hạn (dễ làm nhất, impact cao):**  
   - Nới SL theo ATR regime  
   - Thêm điều kiện volume trên nến xác nhận / nến quét  
   - Bắt buộc RR1 tối thiểu

2. **Trung hạn:**  
   - Viết lại định nghĩa OB có điểm số  
   - Thêm filter funding + OI  
   - Tối ưu partial TP

3. **Dài hạn:**  
   - Backtest A/B giữa luật cũ và luật mới trên cùng dataset  
   - Theo dõi forward theo từng mức độ tin cậy

**Tập trung sâu vào Liquidity-Sweep + Pseudo-code OB Scoring + Bảng Expectancy giả định**

Vì liquidity-sweep có tiềm năng edge cao hơn nếu filter tốt (ý tưởng bắt “false breakout + absorption” vốn mạnh), tôi sẽ đi sâu phần này trước, sau đó đưa pseudo-code OB scoring và bảng so sánh giả định.

---

### 1. Deep Dive: Liquidity-Sweep – Nâng cấp toàn diện

#### A. Vấn đề cốt lõi hiện tại
- Pool định nghĩa quá cứng (chỉ equal high/low gần bằng nhau).
- SL quá sát → bị săn stop nhiều.
- Entry sau CHoCH thường đã cách pool khá xa → RR xấu.
- Thiếu filter mạnh về **absorption** và **follow-through giả**.

#### B. Đề xuất cải tiến theo từng lớp

**1. Định nghĩa Pool mạnh hơn**

Thay vì chỉ lấy 2 đỉnh gần bằng nhau, dùng điểm số pool:

```text
Pool Score = 0
+ Nếu 2 đỉnh/đáy trong khoảng ≤ 0.25 ATR H4          → +1
+ Nếu có ≥ 3 lần test vùng đó trong 20 nến H4        → +1
+ Nếu vùng đó trùng với PDH/PDL hoặc PWH/PWL         → +1.5
+ Nếu volume profile (nếu có) cho thấy POC gần đó    → +1
+ Nếu khoảng cách giữa 2 đỉnh ≤ 0.15 ATR             → +0.5

Chỉ chấp nhận pool khi Score ≥ 2.5
```

**2. Điều kiện quét (Sweep) chất lượng**

Yêu cầu đồng thời:
- Râu vượt pool ≥ 0.35 ATR H1
- Nến quét đóng cửa **bên trong** pool (với SHORT: đóng < low của pool)
- Volume nến quét ≥ 1.7× trung vị 20 nến H1
- (Ưu tiên) Taker buy/sell bị hấp thụ rõ (nến đóng sát đáy dù taker buy cao)

**3. CHoCH + Timing**

- CHoCH phải xuất hiện sau **tối thiểu 5 nến M15** (giữ nguyên điểm mạnh từ số liệu của bạn).
- Sau CHoCH, giá không được đóng cửa trở lại vượt pool trong 4 nến M15 tiếp theo → nếu xảy ra thì **hủy setup** (đây là fail cứng quan trọng nhất).

**4. Entry tối ưu hơn**

Thay vì entry ngay close nến CHoCH, xét 2 lựa chọn:
- **Aggressive**: Close nến CHoCH (như hiện tại)
- **Conservative** (đề xuất test): Chờ nến M15 tiếp theo không phá high/low của nến CHoCH, rồi vào limit quanh 50% thân nến CHoCH.

Conservative thường cải thiện RR và giảm bị whipsaw ngay sau entry.

**5. SL & TP nâng cấp**

- **SL**: Râu xa nhất của cụm quét + `max(0.45 ATR H1, 0.3 × chiều dài râu quét)`
- **TP1**: 1.6R – 1.8R cố định (chốt 40%)
- **TP2**: Pool H4 đối diện (chỉ lấy nếu RR ≥ 2.4)
- Khi đạt 1.3R → dời SL về entry + 0.15R

---

### 2. Pseudo-code: OB Scoring (cho Trend-pullback)

```python
def score_order_block(candle_ob, candles_h1, ema20, atr_h1):
    score = 0.0
    
    # 1. Thân nến đủ lớn
    body = abs(candle_ob['close'] - candle_ob['open'])
    if body >= 0.6 * atr_h1:
        score += 1.0
    elif body >= 0.4 * atr_h1:
        score += 0.5
        
    # 2. Volume
    vol_median = median([c['volume'] for c in candles_h1[-20:]])
    if candle_ob['volume'] >= 1.4 * vol_median:
        score += 1.0
    elif candle_ob['volume'] >= 1.2 * vol_median:
        score += 0.5
        
    # 3. Vị trí so với đỉnh nhịp tăng trước
    swing_high = max([c['high'] for c in candles_h1[-15:]])  # đơn giản hóa
    distance_from_high = (swing_high - candle_ob['low']) / atr_h1
    if 0.8 <= distance_from_high <= 2.2:
        score += 1.0
    elif 0.5 <= distance_from_high <= 2.8:
        score += 0.5
        
    # 4. Chưa bị test gần đây
    tested = False
    for c in candles_h1[-10:]:
        if c['close'] < candle_ob['low']:
            tested = True
            break
    if not tested:
        score += 1.5
        
    # 5. Gần EMA20
    dist_ema = abs(candle_ob['low'] - ema20) / atr_h1
    if dist_ema <= 1.0:
        score += 1.0
    elif dist_ema <= 1.5:
        score += 0.5
        
    return score  # ngưỡng khuyến nghị: >= 3.5
```

---

### 3. Bảng Expectancy giả định khi áp dụng từng filter

Giả định dựa trên số liệu gốc của bạn (liquidity-sweep ~ −0.15R trung bình, winrate ~35%) và kinh nghiệm thực tế khi thêm filter chất lượng. Đây là **ước tính có cơ sở**, không phải kết quả backtest thật.

| Bộ lọc / Thay đổi                        | Winrate ước tính | Avg R/lệnh (sau phí) | Ghi chú |
|------------------------------------------|------------------|----------------------|--------|
| Luật gốc                                 | 35%              | −0.15R               | Baseline |
| + CHoCH ≥ 5 nến (đã có điểm cộng)        | 38%              | −0.08R               | Cải thiện nhẹ |
| + Volume quét ≥ 1.7×                     | 39%              | −0.05R               | Lọc nhiễu tốt |
| + SL nới theo công thức mới              | 36%              | −0.02R               | Giảm bị săn, winrate hơi giảm |
| + Fail cứng nếu đóng lại vượt pool       | 41%              | +0.03R               | Rất quan trọng |
| + RR1 tối thiểu 1.6                      | 40%              | +0.06R               | Bỏ setup xấu |
| **Kết hợp 4 filter trên (High-Q)**       | **43–46%**       | **+0.12 ~ +0.18R**   | Mục tiêu hợp lý |
| Thêm Conservative Entry                  | 45–48%           | +0.15 ~ +0.22R       | Ít lệnh hơn nhưng sạch hơn |

**Lưu ý quan trọng:**
- Khi filter chặt, số lượng setup giảm mạnh (có thể còn 30–40% so với luật gốc). Đây là điều bình thường và cần thiết.
- Expectancy dương giả định chỉ xuất hiện khi kết hợp nhiều filter, không phải từng cái riêng lẻ.

---

### 4. Đề xuất lộ trình test thực tế

1. **Phase 1**: Chỉ thêm 2 thứ dễ nhất  
   - Fail cứng khi M15 đóng lại vượt pool  
   - SL nới theo công thức mới  

2. **Phase 2**: Thêm Volume quét + RR1 tối thiểu  

3. **Phase 3**: Áp dụng Pool Score + Conservative Entry  

4. Theo dõi riêng tab “High-Q only” trong 3–4 tuần forward test.
