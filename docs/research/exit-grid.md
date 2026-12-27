# SL/TP: chốt gần hay để lệnh chạy xa? (27/12/2026)

**Trader yêu cầu:** chốt 1R không hay; lãi phải lớn hơn rủi ro nhiều lần, một lệnh thắng 10R bù được nhiều lệnh thua. Tìm cách đặt SL/TP tối ưu, tham khảo Minara và nơi khác.

> **Đã sửa số 28/12/2026.** Bản đầu cho SL trailing khớp đúng mức vừa dời tới, kể cả khi giá đã rơi qua mức đó lúc nến H1 đóng (5.3% lệnh breakout, một lệnh được cộng khống tới 21.75R). Sàn không nhận SL như vậy: giờ tính thoát ở
> giá đóng nến. Mọi số trailing dưới đây là số mới; phần hơn nhỏ đi nhiều, nhất là ở breakout-volume.

**Kết luận**

- **Để lệnh chạy tốt hơn chốt sớm, nhưng phải bằng trailing, không phải bằng TP xa.** Trailing 3 ATR H1 không có TP hơn luật live ở cả ba method, nhưng ít: +0.015 tới +0.039R/lệnh, từng method đều dưới 2 sai số.
- **TP cố định 10R không bù được lệnh thua.** Cần trúng ít nhất 1 trong 11 lệnh; thực tế trend-pullback trúng khoảng 1 trong 23, breakout-volume 1 trong 16.
- **trend-pullback thua không phải vì TP.** Ở mọi khoảng cách, tỷ lệ chạm mục tiêu trước SL không hơn tung đồng xu. Cách thoát tốt nhất chỉ đưa nó từ −0.05R lên khoảng −0.01R, vẫn chưa hoà vốn.
- **breakout-volume:** giá có đi tiếp sau cú phá, nhưng trailing chỉ đưa từ +0.006R lên +0.021R khi tính theo giới hạn của Desk (+0.015 ± 0.017): **chưa phân biệt được với TP 2R**, và không hơn TP 3–5R.
- **Chưa phải bằng chứng chắc chắn.** Cổng chốt trước chưa method nào qua trọn vẹn (xem dưới).

## Giá có đi xa không

Tỷ lệ lệnh chạm +kR trước −1R trong 10 ngày, SL như live. "Ngẫu nhiên" = 1/(1+k), cũng là mức hoà vốn trước phí.

| Mục tiêu | Ngẫu nhiên | trend-pullback | breakout-volume | liquidity-sweep |
|---|---|---|---|---|
| 1R | 50.0% | 49.9% | 53.6% | 47.9% |
| 2R | 33.3% | 33.1% | 36.5% | 31.8% |
| 3R | 25.0% | 24.0% | 27.5% | 23.5% |
| 5R | 16.7% | 13.9% | 17.1% | 13.7% |
| 10R | 9.1% | 4.3% | 6.1% | 4.4% |

- Đổi TP chỉ đổi giữa "thắng nhiều lần, mỗi lần ít" và "thắng ít lần, mỗi lần nhiều". Lãi chỉ đến khi tỷ lệ thật **cao hơn** cột ngẫu nhiên.
- Chỉ breakout-volume cao hơn, và tới khoảng 5R. Ở mức 7–10R một phần lệnh chưa chạm bên nào sau 10 ngày, nên cột này hơi thấp hơn thật; R trung bình của TP 10R (bảng dưới) đã tính cả các lệnh đó.

## Các cách thoát, SL như live, giữ tối đa 5 ngày

R trung bình sau phí và funding, mọi lệnh. Script `scripts/research/exit_grid.py`; lưới 6 độ rộng SL × 4 thời gian giữ × 21 cách thoát, chốt và commit trước khi chạy.

| Cách thoát | trend-pullback | breakout-volume | liquidity-sweep |
|---|---|---|---|
| **Luật live** | −0.052 | +0.040 | −0.064 |
| TP 1R | −0.040 | +0.036 | −0.087 |
| TP 2R | −0.050 | +0.054 | −0.081 |
| TP 3R | −0.049 | +0.065 | −0.065 |
| TP 5R | −0.061 | +0.068 | −0.047 |
| TP 10R | −0.085 | +0.056 | −0.032 |
| Không TP, chỉ SL gốc | −0.113 | +0.035 | −0.013 |
| Không TP, SL về entry ở 1R | −0.106 | +0.026 | −0.008 |
| Trailing 2 ATR | −0.012 | +0.042 | −0.057 |
| **Trailing 3 ATR** | −0.008 | +0.070 | −0.046 |
| Trailing 4 ATR | −0.015 | +0.075 | −0.038 |
| Trailing 6 ATR | −0.070 | +0.037 | −0.025 |
| 1/3 chốt ở 3R, còn lại trailing 3 ATR | −0.012 | +0.072 | −0.051 |

- **Trailing 2–4 ATR là vùng tốt ở trend**, không phải một con số may mắn. Ở breakout, trailing 3–4 ATR ngang TP 3–7R. Với trailing, giữ 24 giờ hay 10 ngày cho kết quả gần như nhau.
- **Dời SL về entry ở 1R hoặc 2R rồi thả** không giúp trend và breakout.
- **SL rộng hơn không giúp breakout; SL hẹp hơn (0.5–0.75 lần) có vẻ hơn**, nhưng lãi dồn vào ít ngày hơn và nhạy với trượt giá. Không đề nghị.
- liquidity-sweep: với SL live, chỉ "không TP, giữ 10 ngày" là dương (+0.018 ± 0.059, chưa đến một phần ba sai số). Vấn đề không nằm ở TP.

## Thử bác bỏ

**Một ngày làm đẹp số.** Ở breakout-volume, 125 trong 220R cải thiện đến từ vụ sập 10/10/2025: hàng loạt SHORT ra cùng lúc. Desk chỉ cho 2 lệnh cùng hướng trong 45 phút,
nên tính lại với tối đa 2 lệnh mỗi hướng mỗi giờ (`desk`). **Đây là bảng nên tin:**

| Trailing 3 ATR so với live | Live | Trailing | Thay đổi | old / dev / val / rec | Bỏ ngày 10/10/2025 |
|---|---|---|---|---|---|
| trend-pullback | −0.052 | −0.014 | +0.039 ± 0.023 | +0.06 / 0.00 / +0.04 / +0.05 | +0.035 |
| breakout-volume | +0.006 | +0.021 | +0.015 ± 0.017 | +0.02 / −0.01 / +0.03 / −0.01 | +0.013 |
| liquidity-sweep | −0.067 | −0.044 | +0.023 ± 0.016 | 0.00 / +0.05 / +0.04 / +0.02 | +0.016 |

- Gộp cả ba method: +0.023 ± 0.012R (t = 2.0), nhưng 3 ATR đã được thấy trước nên t này lạc quan.
- Không còn dương ở mọi giai đoạn: trend và sweep có một giai đoạn bằng 0, breakout có hai giai đoạn −0.01.
- Trượt giá thêm 0.1% mỗi lệnh: trend về −0.043R, breakout còn +0.037R (chưa giới hạn Desk). So với live thì phần hơn không đổi.
- Đợt sụt sâu nhất: trend giảm 241R → 183R, breakout **tăng** 184R → 209R (mọi lệnh). Chuỗi thua dài nhất vẫn là 30 và 53 lệnh; TP 10R là 82 và 70.
- Tỷ lệ lệnh có lãi giảm: trend 43% → 34%, breakout 39% → 36%. Lệnh ≥ 3R: 5–6%; lệnh ≥ 10R: 0.1–0.2%.

**Cổng chốt trước:** chọn ô tốt nhất trên nửa này, thử trên nửa kia, cả hai chiều phải hơn live, và |t| ≥ 2 trên mọi lệnh.

| | Chọn trên old + dev → thử val + rec | Chọn trên val + rec → thử old + dev | Qua? |
|---|---|---|---|
| trend-pullback | trailing 2 ATR, SL ×3: −0.010 ± 0.048 | trailing 3 ATR từ 2R, SL ×0.5: +0.018 ± 0.053 | Không |
| breakout-volume | TP 7R, SL ×0.75, 48h: +0.077 ± 0.108 | TP 15R, 240h: −0.072 ± 0.068 | Không |
| liquidity-sweep | trailing 6 ATR, SL ×0.5: +0.076 ± 0.082 | không TP, SL ×0.75: +0.022 ± 0.069 | Không: hai chiều đều hơn live, trên mọi lệnh t = 1.7 và 1.7 |

Ở trend, cả hai nửa đều chọn **trailing**, dù lưới có 9 mức TP. Ở breakout (sau khi sửa số) cả hai nửa lại chọn TP xa, và không giữ được khi thử nửa kia.

## Chấm lại lệnh thật của hệ thống

Entry và SL thật, nến Binance tới 27/12 (`real`). Lệnh mới có ít hơn 24 giờ nến thì bỏ. Tổng R sau phí:

| | Số lệnh | Live | TP 3R | TP 10R | Trailing 2 ATR | Trailing 3 ATR | 1/3 ở 3R + trailing |
|---|---|---|---|---|---|---|---|
| trend-pullback | 45 | +7.6 | +9.0 | −26.0 | +9.5 | +8.6 | +12.4 |
| breakout-volume | 20 | −9.6 | −18.2 | −18.2 | −4.5 | −10.7 | −10.7 |
| liquidity-sweep | 13 | +1.5 | +1.4 | +1.4 | +2.3 | 0.0 | 0.0 |
| trend-pullback, shadow | 197 | −64.9 | −95.6 | −118.9 | −65.8 | −72.8 | −72.8 |
| liquidity-sweep, shadow | 57 | +7.3 | −1.3 | −6.3 | 0.0 | +1.8 | +1.9 |

Quá ít lệnh và chỉ 2 tuần nên không phân biệt được các cách trailing. Nhưng TP 10R kém hẳn ở mọi nhóm có nhiều lệnh. breakout-volume shadow mới có 1 lệnh đủ dữ liệu, chưa so được.

## Tham khảo bên ngoài

- **Minara** (chiến lược một coin, công bố ≥ 60 ngày): chỉ ghi trailing 18 cái, 83% có lãi, trung vị +7.2%; chỉ ghi TP cố định 31 cái, 35% có lãi, trung vị −8.4%. Cùng hướng với kết quả trên, nhưng nhóm trailing
  phần lớn là theo xu hướng khung 4 giờ và nhóm TP nhiều kiểu bắt đảo chiều, nên không tách được riêng tác dụng của cách thoát.
- [AdaptiveTrend](https://arxiv.org/html/2602.11708v1) (bản thảo, chưa bình duyệt): crypto khung 6 giờ, trailing ATR, không TP; tốt nhất trong khoảng 2–3.5 ATR. Bỏ trailing thì Sharpe giảm 2.41 → 1.68. Trùng vùng 2–4 ATR ở đây.
- [Kaminski và Lo](https://ideas.repec.org/p/hhs/sifrwp/0063.html) (chỉ đọc tóm tắt): giá ngẫu nhiên thì stop-loss làm giảm lãi; có đà thì stop mới thêm giá trị. Khớp với việc breakout hợp trailing hơn trend-pullback.

## Đề nghị (27/12/2026: trader đồng ý ghi lại, chưa làm; danh sách chung ở [`trend-entry-ideas.md`](./trend-entry-ideas.md))

| Method | SL | Thoát lệnh | Vì sao |
|---|---|---|---|
| breakout-volume (**đã viết code 27/12/2026**, xem dưới) | giữ 2 ATR | bỏ TP 2R; trailing 3 ATR H1 từ lúc vào | Có đà thật, nhưng phần hơn chưa rõ (+0.013 ± 0.016 ở 48h); đang shadow nên không rủi ro |
| trend-pullback | giữ như live | 1/3 chốt ở 3R, còn lại trailing 3 ATR (+0.036 ± 0.021, dao động thấp hơn trailing hoàn toàn) | Đúng ý "lãi lớn hơn rủi ro"; bỏ chốt 1R ở TP1. Kỳ vọng vẫn dưới hoà vốn một chút (−0.017R) |
| liquidity-sweep | giữ | giữ | Đổi cách thoát vẫn chưa đưa lên trên 0 rõ rệt |

Muốn trend-pullback có lãi thì phải cải thiện **chỗ vào lệnh**, không phải TP.

Khi làm: `service/management.py` cần thêm trailing theo ATR (hiện chỉ theo swing, và chỉ sau lần chốt đầu); `validate.py` đang đòi TP nên breakout cần một mức TP rất xa; lệnh real cũng phải nhắc dời SL.

## Giới hạn

- 504 ô mỗi method, chọn 3 ATR vì đã thấy ở [`minara-factors.md`](./minara-factors.md) trước đó; mọi giai đoạn đều đã được bài trước xem. `robust`, `desk`, `real` viết sau lần chạy đầu.
- Trong một nến M15, SL được xét trước TP. Trailing chỉ dời khi nến H1 đóng. SL khớp đúng giá đặt (SL trailing đặt sau giá thì khớp ở giá đóng nến), nên ngày sập mạnh sẽ tệ hơn thế.
- Danh sách lệnh lấy từ luật live; lệnh giữ lâu hơn có thể chiếm chỗ lệnh sau, chưa tính.

## Đã làm cho breakout-volume (27/12/2026)

`management`: `one_tp_runner: true`, `trail: distance`, `trail_r: 1.5` (SL ban đầu 2 ATR nên 1.5R = 3 ATR). TP 2R vẫn có trong tín hiệu vì `validate.py` đòi TP, nhưng chỉ là mốc tham khảo. Không đặt TP thật xa như daily-breakout: SHORT ở coin ATR > 5% sẽ có TP âm.

`scripts/research/breakout_live_exit.py` cho chính `service/management.py` chấm lại 7.278 lệnh: khớp bảng trên từng lệnh.

| Giữ tối đa | R/lệnh (giới hạn Desk) | So với TP 2R trong 24h |
|---|---|---|
| 24h | +0.011 | +0.005 ± 0.014 |
| **48h (chọn)** | +0.019 | +0.013 ± 0.016 |
| 120h (số của đề nghị) | +0.021 | +0.015 ± 0.017 |

48h chọn sau khi thấy số (bản cũ, chưa sửa): gần như đủ phần hơn mà mỗi lệnh không chiếm chỗ lâu. **Cách mới chưa chứng minh hơn cách cũ**; giữ vì method đang shadow. 37% lệnh có lãi, chỉ 27% lãi ≥ 0.5R nên winrate trên Sheet sẽ thấp hơn trước; hãy đọc tổng R. Trượt giá 0.1% nữa thì R/lệnh khoảng −0.012R, luật cũ −0.027R (giữ 120h, `big-coins.md`).
So cũ/mới bằng lệnh thật: shadow tạo trước và sau khi deploy, plan lưu theo từng lệnh.

**Rà lại code (27/12/2026):** cho tracker thật chấm lại 20 lệnh breakout live cũ trên nến Binance và đếm lại bằng nến 1 phút. 19 lệnh khớp, 1 lệnh tracker ghi thấp hơn 0.08R: giá tốt nhất trong nến 15 phút mà tín hiệu ra đời không được tính,
vì có thể nó có trước tín hiệu (bản đầu tính cả, làm 2 lệnh −1R thành −0.61 và −0.85R). Trên 20 lệnh này cách mới −10.0R, cách cũ −8.8R (chưa trừ phí): quá ít để kết luận.

**Sửa tracker (28/12/2026):** shadow PUMP #282 bị ghi −1R vì đáy lúc 16:00, còn tín hiệu ra lúc 16:04; thật ra lệnh chạm 2R. Nến 15 phút chứa lúc ra tín hiệu giờ chỉ tính từ phút kế tiếp, cho cả SL, TP, khoá, trailing và MFE/MAE.
Chấm lại 365 bản ghi (mọi method) bằng tracker cũ và mới trên cùng bộ nến: chỉ kết quả của #282 đổi, 44 bản ghi khác đổi MFE/MAE. Tracker lệnh real không có lỗi này.

**Trước khi bật live lại:** (1) `/review` cho lệnh real đang mở vẫn hỏi "% chạm TP" với mốc 2R, vô nghĩa khi giá đã qua 2R; (2) scanner không nhắn mỗi lần SL dời, chỉ lệnh real mới có tin (giống trailing của trend-pullback).
