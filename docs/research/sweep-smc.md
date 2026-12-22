# liquidity-sweep: rà soát logic và đo các yếu tố SMC/ICT (22/12/2026)

**Kết luận**
1. Luật bắt buộc **CHoCH ≥ 5 nến không giúp gì** khi đã có luật volume. Bỏ nó: số setup gần gấp đôi, R/lệnh không đổi.
2. **Cuối tuần** (thứ 7, CN theo UTC) là yếu tố xấu rõ nhất: kém ngày thường ~0.10R, cùng chiều ở cả 4 giai đoạn.
3. Trong SMC/ICT chỉ **FVG ≥ 0.5 ATR** (displacement) giúp nhẹ. Killzone, premium/discount, H4/D1 FVG, H4 OB, SMT
   với BTC: không phân biệt được thắng/thua. Mô hình ICT ghép đủ là **tệ nhất**.
4. **Chờ giá hồi về FVG để vào là sai hướng**: lệnh khớp là lệnh xấu, lệnh bị lỡ mới là lệnh tốt.
5. Không bộ luật nào có lãi chắc chắn sau phí. Đây vẫn là scanner, không phải lợi thế.

## Cách đo

`scripts/research/sweep_smc.py`: fact, SL/TP, quản lý lệnh từ chính code live; phí 0.1%, giữ 24h; ± = sai số chuẩn gom
theo ngày. Không LLM, không funding/OI.

| Giai đoạn | Thời gian | Đã dùng trước đó? |
|---|---|---|
| dev | 7/2024 – 6/2025 | có |
| val | 7/2025 – 6/2026 | có |
| **old** | 7/2022 – 5/2024, 44 coin, mới tải | **chưa** |
| **rec** | 7 – 12/2026, 40 coin | chỉ cho câu hỏi tốc độ CHoCH |

Cổng chốt trước: yếu tố so với nhóm còn lại phải cùng chiều ở dev và val, gộp |t| ≥ 2, và cùng chiều ở old. Đo ~35 yếu
tố nên 1–2 cái qua cổng nhờ may là bình thường. Vì vậy ba yếu tố còn lại (cuối tuần, FVG ≥ 0.5, cấu trúc H4 ngược
lệnh) được kiểm thêm 1 lần trên rec. Cấu trúc H4 **không** qua cổng (t = 1.7), chỉ giữ lại vì old cho kết quả tốt.
Tách theo loại pool và theo thứ 7/CN là làm **sau** khi thấy kết quả.

## Yếu tố: chênh lệch R/lệnh so với nhóm còn lại (mọi cú quét có CHoCH)

| Yếu tố | dev | val | old | rec | gộp |
|---|---|---|---|---|---|
| Cuối tuần | −0.107 | −0.100 | −0.033 | −0.237 | **−0.096 ± 0.033** |
| Volume nến quét ≥ 1.7× (đang bắt buộc) | +0.103 | −0.009 | +0.026 | +0.232 | +0.061 ± 0.025 |
| Cấu trúc H4 ngược hướng lệnh | +0.093 | +0.076 | +0.087 | +0.027 | +0.077 ± 0.030 |
| FVG ≥ 0.5 ATR M15 trong nhịp tới CHoCH | +0.124 | +0.031 | +0.031 | +0.121 | +0.059 ± 0.026 |
| CHoCH ≥ 5, pool swing | +0.100 | +0.162 | −0.023 | +0.072 | +0.063 ± 0.032 |
| CHoCH ≥ 5, pool swing, đã có volume | +0.040 | +0.071 | +0.021 | −0.202 | +0.015 ± 0.044 |
| CHoCH ≥ 5, pool ngày/tuần | +0.006 | +0.001 | −0.064 | −0.010 | −0.025 ± 0.026 |

Trong cổng live, cấu trúc H4 ngược hướng đảo dấu ở rec (−0.197 ± 0.138): chưa đủ chắc để thành luật.

Vì sao luật CHoCH từng trông đúng: nghiên cứu 19/12 chỉ đo **pool swing**. Sau đó thêm pool ngày/tuần (khoảng 2/3 số
setup), nơi tốc độ CHoCH không có ý nghĩa. SL cũ quá sát **không** phải nguyên nhân (đã kiểm: đổi SL hiệu ứng vẫn vậy).

Không qua cổng:

| Yếu tố SMC/ICT | dev | val | old |
|---|---|---|---|
| Killzone London 7–10h UTC | −0.088 | −0.068 | −0.013 |
| Killzone New York 12–15h UTC | −0.057 | −0.014 | −0.027 |
| Premium/discount D1 20 ngày | +0.023 | −0.010 | +0.009 |
| Pool trong FVG H4 | −0.036 | +0.026 | +0.050 |
| Pool trong FVG D1 | −0.054 | +0.020 | +0.004 |
| Pool trong OB H4 | −0.036 | +0.008 | −0.082 |
| SMT: BTC không quét cùng (BTC dùng ETH) | +0.075 | +0.034 | −0.040 |
| Thuận cấu trúc D1 | −0.024 | +0.005 | +0.023 |
| Pool đối diện chưa chạm ≥ 2R (draw on liquidity) | −0.088 | +0.081 | −0.006 |
| Thân nến CHoCH ≥ 1 ATR | +0.056 | +0.064 | −0.009 |

## Loại sự kiện mới (đã áp luật CHoCH ≥ 5 + volume)

| | dev | val | old |
|---|---|---|---|
| Pool đỉnh/đáy phiên Á/Âu/Mỹ | −0.056 ± 0.044 | −0.030 ± 0.036 | −0.043 ± 0.030 |
| Quét nhiều nến (H1 đóng vượt rồi đóng lại trong ≤ 3 nến) | −0.107 ± 0.070 | −0.041 ± 0.059 | −0.099 ± 0.068 |

Pool phiên cho kết quả ngang pool hiện tại nhưng thêm ~30–40 setup/tuần: thừa so với nhu cầu.

## Vào lệnh ở FVG (kế hoạch 20/12)

R của **cùng cách vào ở giá thị trường**, tách theo việc giá có quay lại khớp FVG trong 8 nến M15 hay không:

| Lệnh chờ | Tỷ lệ khớp | Nhóm khớp (dev / val / old) | Nhóm lỡ (dev / val / old) |
|---|---|---|---|
| Cạnh gần | 45–50% | −0.389 / −0.283 / −0.269 | **+0.091 / +0.209 / +0.103** |
| Giữa FVG | 38–43% | −0.462 / −0.338 / −0.330 | **+0.078 / +0.191 / +0.100** |
| Chạm rồi chờ nến xác nhận | 26–28% | −0.241 / −0.109 / −0.121 | −0.101 / −0.005 / −0.045 |

R mỗi lệnh khớp khi vào ở FVG: −0.05 đến −0.21, trừ xác nhận ở val (0.00). "R/setup" trông tốt hơn vào thị trường chỉ
vì giao dịch ít đi trên một nền đang âm. Chỉ thử thời hạn 8 nến và FVG lớn nhất, chưa chạy cả lưới của kế hoạch.

## Bộ luật (R/lệnh sau phí; số lệnh/tuần của luật cơ học trên 40–62 coin)

| Bộ luật | Lệnh/tuần | dev | val | old | rec | chung |
|---|---|---|---|---|---|---|
| **Đang chạy**: CHoCH ≥ 5 + volume | 13–22 | −0.114 | −0.044 | −0.062 | +0.006 | −0.062 ± 0.024 |
| Chỉ volume | 24–41 | −0.120 | −0.050 | −0.050 | +0.028 | −0.060 ± 0.021 |
| Đang chạy + bỏ cuối tuần | 9–17 | −0.026 | −0.019 | −0.051 | +0.052 | −0.026 ± 0.029 |
| **Volume + bỏ cuối tuần** | 18–32 | −0.078 | −0.036 | −0.039 | +0.067 | −0.037 ± 0.024 |
| ICT ghép đủ (PD array + premium + FVG + killzone) | 3–6 | −0.324 | −0.140 | −0.050 | – | – |

## Live 19–22/12/2026

0 tín hiệu, 55 kết luận `NO_SETUP`, 23 shadow; 16 shadow có lý do đầu tiên là `choch_too_fast`. (Lý do đầu tiên: một
phần có thể cũng trượt volume.)

## Lỗi trong SKILL

- Mục "Đọc khung Context" ghi `pool_score` là **điều kiện bắt buộc**, trái với mục dữ liệu và code (chỉ là dữ kiện).
- `replay_note` và mục thống kê vẫn dạy "CHoCH nhanh là xấu" cho mọi loại pool.

## Chạy lại

    uv run python -m scripts.research.sweep_smc events   # ~25 giây
    uv run python -m scripts.research.sweep_smc report
    uv run python -m scripts.research.sweep_smc recent
    uv run python -m scripts.research.sweep_smc pools

`data/research/older/raw`: klines 15m theo tháng từ data.binance.vision, 2022-06 → 2024-06.

## Quyết định (22/12/2026, trader chọn)

- Bỏ luật CHoCH ≥ 5 nến khỏi điều kiện bắt buộc, High-Q và điểm tin cậy; số nến CHoCH chỉ còn là dữ kiện.
- Cú quét thứ 7/CN (UTC) chỉ ghi shadow, mã `weekend`, xét **cuối cùng**: shadow `weekend` là setup đạt mọi luật khác, nên
  so thẳng được với tín hiệu ngày thường. Công tắc `liquidity.weekdays_only`.
- `confidence`: +0.10 khi FVG ≥ 0.5 ATR M15 (`toolkit/liquidity.py::leg_fvg`), thay cho +0.12 của CHoCH.
- Các bảng "Đang chạy" ở trên là luật **trước** quyết định này.

## Pool, cú quét và khung thời gian có đúng không? (22/12/2026)

`scripts/research/sweep_structure.py`: luật live (volume, ngày thường, SL/TP, quản lý lệnh), mỗi lần đổi một phần. Bốn giai
đoạn đều đã xem trước đó nên đây là **thăm dò**, không đủ để chọn luật. R/lệnh sau phí, gộp 4 giai đoạn.

| Biến thể | R/lệnh | Sai ngay từ đầu |
|---|---|---|
| **Live** (swing H4 ±5 + ngày + tuần, quét H1) | −0.038 ± 0.024 | 29% |
| Pool giả (dời mức 0.5–1.5 ATR H4 ngẫu nhiên), 3 lần | −0.069 / −0.058 / −0.051 (± 0.021) | 27–28% |
| Chỉ pool ngày (~3/4 số setup) | −0.043 ± 0.026 | 29% |
| Chỉ swing H4 ±3 / ±5 / ±10 | −0.033 / −0.014 / −0.000 (± 0.025–0.043) | 28–29% |
| Chỉ pool tuần | +0.034 ± 0.052 | 26% |
| Chỉ swing D1 ±2 | −0.086 ± 0.046 | 31% |
| Nến quét M15 / M30 / H4 | −0.072 / −0.058 / −0.022 (± 0.024–0.027) | 31 / 30 / 25% |
| CHoCH phá swing M15 ±4 / ±8 (live ±2) | −0.039 / −0.027 (± 0.029–0.035) | 27 / 26% |

- Live hơn pool giả **+0.022 ± 0.021R**: vị trí pool gần như không thêm thông tin.
- Không có bằng chứng: râu quá nông (< 0.05 ATR: +0.086 ± 0.053), pool bị quét lại lần ≥ 2 (−0.009 ± 0.035), SL > 2.5 ATR.
- Pool đối diện cách < 0.5R (30% số lệnh): kém phần còn lại −0.077 ± 0.034, cùng chiều ở 3/4 giai đoạn.

## Chuỗi ICT đầy đủ: pool H1/H4 → quét M15 → CHoCH + displacement → chờ hồi về FVG/OB (22/12/2026)

`scripts/research/sweep_ict.py`. Vùng vào = FVG hoặc OB gần giá nhất nằm sau mức cấu trúc vừa phá; lệnh chờ 4 giờ, bỏ khi
giá đi 1.7R mà chưa khớp. Displacement = thân nến CHoCH ≥ 1 ATR và FVG ≥ 0.5 ATR. R/lệnh sau phí, quản lý lệnh như live.
Thăm dò: mọi giai đoạn đều đã xem trước. M5 chỉ có 7–12/2026.

| Bộ luật | Vào ngay ở giá đóng nến CHoCH | Chờ hồi, mỗi lệnh khớp | Vào ngay: nhóm có hồi / nhóm không hồi |
|---|---|---|---|
| Pool H1, mọi CHoCH | −0.088 ± 0.013 | −0.111 ± 0.015 | −0.299 / +0.422 |
| Pool H1 + displacement | −0.050 ± 0.035 | −0.133 ± 0.045 | −0.360 / +0.356 |
| Pool H4, mọi CHoCH | −0.106 ± 0.024 | −0.134 ± 0.029 | −0.302 / +0.330 |
| Pool H4 + displacement | −0.058 ± 0.056 | −0.093 ± 0.083 | −0.318 / +0.284 |
| Pool H1 + displacement + volume + ngày thường | −0.072 ± 0.044 | −0.170 ± 0.061 | −0.392 / +0.326 |
| Pool H4 + displacement + volume + ngày thường | −0.086 ± 0.070 | −0.076 ± 0.102 | −0.299 / +0.206 |
| 7–12/2026, CHoCH M15 + displacement | −0.026 ± 0.109 | −0.201 ± 0.124 | −0.357 / +0.379 |
| 7–12/2026, CHoCH M5 + displacement | −0.049 ± 0.056 | −0.104 ± 0.067 | −0.287 / +0.684 |

SL sát (0.1 ATR H1 sau râu) hay một TP 3R không quản lý lệnh: kết luận không đổi (−0.05 đến −0.18 khi chờ hồi).
Displacement giúp cả hai loại pool khoảng +0.04R, vẫn trong sai số; phần còn lại của chuỗi không tốt hơn luật live
(−0.038 ± 0.024).

## FVG làm pool (22/12/2026, thăm dò)

`sweep_structure.py`, biến thể `FVG ...`: FVG ≥ 0.3 ATR khung của nó, sống 10 ngày; râu H1 đi vào mức, đóng lại ra ngoài, rồi
như luật live. R/lệnh sau phí (live −0.038 ± 0.024, pool giả −0.051 đến −0.069):

| Mức | FVG H4 | FVG H1 |
|---|---|---|
| Mép gần | −0.041 ± 0.036 | −0.035 ± 0.021 |
| Giữa | −0.055 ± 0.037 | −0.046 ± 0.021 |
| Mép xa | −0.063 ± 0.034 | −0.061 ± 0.021 |

## Quyết định tiếp (22/12/2026)

- Pool H4 đối diện cách < 0.5R: −0.10 `confidence` + dòng ⚠️ trên Telegram, vẫn gửi (`liquidity.conf_room_*`).
- Lưu loại pool vào `zone_type` của signal và shadow (`pool_day` / `pool_week` / `pool_swing`) để quyết định có giữ pool ngày
  không bằng số live, xem `by_zone_type` ở `GET /stats` và tab Shadow Summary.
- Giữ nguyên: pool H4/ngày/tuần, quét H1, CHoCH M15, vào ngay ở giá đóng nến. Không dùng FVG làm pool hay vùng chờ.

## Vào ở đỉnh/đáy M15 vừa bị phá (retest mức CHoCH, 22/12/2026)

`sweep_structure.py retest`. Đúng bộ setup live (5057), cùng SL, TP tính lại theo entry mới; bỏ khi TP1 của lệnh vào ngay chạm trước
hoặc M15 đóng vượt pool. Mức này cách giá đóng nến CHoCH trung vị chỉ 0.07R. Thăm dò, mọi giai đoạn đã xem trước. R sau phí:

| Cách vào | Khớp | Mỗi lệnh khớp | Mỗi setup (không khớp = 0R) | So với vào ngay, mỗi setup |
|---|---|---|---|---|
| Vào ngay (live) | 100% | −0.038 ± 0.024 | −0.038 | |
| Lệnh chờ 2 giờ | 81% | −0.045 ± 0.026 | −0.036 | +0.001 ± 0.009 |
| Lệnh chờ 4 giờ | 86% | −0.031 ± 0.026 | −0.027 | +0.011 ± 0.008 |
| Chạm rồi M15 đóng lại đúng phía (≤ 4 giờ) | 72% | −0.026 ± 0.027 | −0.019 | +0.019 ± 0.011 |

- Theo giai đoạn, chờ 4 giờ: dev +0.034, val −0.014, old +0.033, rec −0.043; chạm + đóng lại: +0.036, −0.013, +0.045, −0.012.
- Mức cách ≥ 0.2R (640 setup, 13%): vào ngay −0.088, chờ 4 giờ −0.019 mỗi setup, chênh +0.069 ± 0.033; cách < 0.2R: +0.002 ± 0.007.
- Vẫn có chọn lọc ngược với lệnh chờ 4 giờ: vào ngay thì nhóm có retest −0.112, nhóm không retest +0.423.
- Quyết định: entry giữ nguyên; khi mức cách entry ≥ 0.2R (`liquidity.retest_hint_r`), tin Telegram có thêm dòng gợi ý chờ giá về đó.
