# Replay: kiểm vùng cản D1 (21/12/2026)

Luật đang thử (`toolkit/htf_zones.py::d1_zone_facts`, spec
`docs/superpowers/specs/2026-12-21-d1-zone-check-design.md`): **D1 đang đi ngược hướng lệnh** và **entry đã ở
trong hoặc sát một vùng cản mạnh của D1** → không vào, ghi shadow `d1_zone`. Script:
`scripts/research/d1_zone_replay.py` (`fetch`, `report`, `forward`).

## Kết luận trước

**Không biến thể nào đạt tiêu chí, ở cả hai method.** Nhóm bị chặn thường có expectancy **cao hơn** nhóm
giữ lại, không phải thấp hơn. Bật luật với cấu hình mặc định (`any / 0.3 / all`) làm mất khoảng 38R
(trend-pullback) và 103R (breakout-volume) trên 2 năm replay.

| Method | Không kiểm D1: dev | val | Mặc định, nhóm giữ: dev | val | Mặc định, nhóm chặn: dev | val |
|---|---|---|---|---|---|---|
| trend-pullback | −0.043 ± 0.054 (2799) | −0.011 ± 0.049 (3559) | −0.050 ± 0.055 (2537) | −0.022 ± 0.051 (3270) | +0.010 ± 0.078 (331) | +0.095 ± 0.098 (370) |
| breakout-volume | +0.103 ± 0.079 (2899) | +0.108 ± 0.073 (3328) | +0.084 ± 0.081 (2443) | +0.124 ± 0.080 (2805) | +0.197 ± 0.110 (542) | +0.039 ± 0.076 (656) |

R/lệnh sau phí ± SE theo ngày, (số lệnh). **Khuyến nghị: `d1_zone_check: false` cho cả hai method**; vẫn
giữ fact `d1_zone` trong snapshot và dòng D1 trên Telegram làm thông tin cho trader. Trader quyết định có vẫn
bật như luật forward-test hay không (spec mục 5: replay không phải cửa chặn tự động).

## Vì sao làm

Từ ID 40 tới 47: 8 lệnh LONG thua liên tiếp (4 trend-pullback, 4 breakout-volume) trong lúc BTC D1 downtrend
sâu. Trader: long ăn nhịp hồi của downtrend D1 thì được, lỗi là long khi giá **đã chạm vùng cản mạnh của D1**
(ADA #40 ở đỉnh thấp hơn + các đáy cũ đã bị phá, AAVE #46 cách đỉnh thấp hơn 0.07 ATR D1, VET #48 trong vùng
đáy cũ đã bị phá + EMA50 D1). Mẫu forward chỉ có vài lệnh nên phải replay trước khi chọn ngưỡng.

## Cách làm

- **Tập lệnh = luật live của từng method, chạy cơ học** (không LLM), event đã cache từ các replay trước:
  - trend-pullback: mask "CHOSEN rules (2026-12-19)" của `review_replay.report_trend` (chạm OB/breaker, đủ
    các check trừ điểm OB, SL ≤ 3.5 ATR), chấm bằng `new_review` (SL/TP + quản lý lệnh của bản rà soát).
    Cache có trước luật vùng setup + nến xác nhận 20/12, nên đây là **gần đúng** luật live hiện tại.
  - breakout-volume: phá đỉnh/đáy 55 nến + vượt đỉnh/đáy 20 nến ≥ 1 ATR + volume ≥ 2× + ATR% H1 trong khoảng
    của screener, chấm bằng `atr_fixed24` (SL 2 ATR, đóng hết ở 2R, giữ 24h). Ra +0.103 / +0.108, khớp gần
    với +0.108 / +0.111 trong `breakout-volume.md` (lệnh/tuần 58–64, ở đó 64–71).
- **Thời điểm và entry**: `ts` của event = giờ đóng của nến H1 quyết định (`open + 1h`, cả hai replay);
  entry = giá đóng nến đó. D1 = các nến D1 đã đóng tại `ts` (đóng ≤ `ts`), lấy 149 nến cuối như live
  (`bars` 150, bỏ nến đang chạy). Nến D1 lấy từ API public Binance (ccxt `binanceusdm`, không key) từ
  1/6/2023, nên EMA50 và lookback 90 ngày có đủ ngay từ nến 15m đầu tiên (6/2024). D1 có cho 100% event
  trend, 98% event breakout (coin niêm yết muộn: thiếu dữ liệu thì không chặn, như live).
- **Biến thể** (36 mỗi method): định nghĩa "D1 ngược hướng" `ema50` (đóng dưới EMA50 D1) / `structure` (đỉnh
  thấp hơn + đáy thấp hơn) / `any`; tol hai phía 0.2 / 0.3 / 0.5 ATR D1; loại vùng `all` / từng loại riêng.
  Fact tính một lần mỗi (event, tol), biến thể suy ra từ đó; đã so với gọi thẳng `d1_zone_facts` cho 40 event
  × 36 biến thể mỗi method: 0 lệch.
- **Nhóm giữ** = những lệnh method sẽ vào khi bật luật (dedupe riêng: lệnh bị chặn không chiếm chỗ); **nhóm
  chặn** = những lệnh shadow sẽ chấm (cũng dedupe riêng). 1 lệnh mở mỗi (coin, hướng), chặn lại 12h
  (`signals.dedupe_hours`). Phí 0.1% notional. SE gom theo ngày. Replay breakout ở đây dedupe theo luật live 12h
  (`signals.dedupe_hours`) còn `breakout_replay.report` dùng hours=0, nên lệch nhỏ (+0.103 so với +0.108,
  58–64 so với 64–71 lệnh/tuần).
- Chia dev 7/2024–6/2025, validation 7/2025–6/2026. Holdout `data/research/recent` đã dùng hết, không đọc.
- **Tiêu chí** (spec, đặt trước khi chạy): nhóm chặn có expectancy thấp hơn rõ nhóm giữ (lý tưởng âm) ở cả
  dev **và** validation, và nhóm giữ không tệ hơn luật hiện tại.

## Kết quả theo method

Mỗi ô: số lệnh · winrate (gross) · R/lệnh sau phí ± SE. Tổng R = cả 2 năm.


### trend-pullback (không kiểm D1: dev −0.043 ± 0.054 (2799), val −0.011 ± 0.049 (3559), tổng −159R)
| Biến thể | Dev giữ | Dev chặn | Val giữ | Val chặn | Tổng R giữ / chặn |
|---|---|---|---|---|---|
| ema50 / 0.2 / all | 2728 · 41% · -0.051 ± 0.053 | 112 · 51% · +0.110 ± 0.120 | 3472 · 44% · -0.011 ± 0.050 | 137 · 49% · +0.035 ± 0.126 | -176 / +17 |
| ema50 / 0.2 / lower_high | 2783 · 41% · -0.047 ± 0.053 | 31 · 61% · +0.410 ± 0.226 | 3537 · 44% · -0.011 ± 0.049 | 33 · 52% · +0.188 ± 0.236 | -172 / +19 |
| ema50 / 0.2 / broken_support | 2774 · 41% · -0.044 ± 0.054 | 34 · 44% · -0.020 ± 0.225 | 3519 · 44% · -0.011 ± 0.049 | 49 · 55% · +0.165 ± 0.183 | -161 / +7 |
| ema50 / 0.2 / ema50 | 2764 · 41% · -0.045 ± 0.054 | 60 · 52% · +0.058 ± 0.140 | 3522 · 44% · -0.011 ± 0.049 | 76 · 45% · -0.061 ± 0.155 | -164 / -1 |
| ema50 / 0.3 / all | 2687 · 41% · -0.050 ± 0.054 | 143 · 51% · +0.100 ± 0.112 | 3426 · 43% · -0.015 ± 0.050 | 184 · 45% · -0.004 ± 0.114 | -185 / +13 |
| ema50 / 0.3 / lower_high | 2759 · 41% · -0.048 ± 0.054 | 47 · 62% · +0.339 ± 0.184 | 3513 · 44% · -0.014 ± 0.049 | 58 · 45% · +0.035 ± 0.154 | -181 / +18 |
| ema50 / 0.3 / broken_support | 2756 · 41% · -0.044 ± 0.054 | 54 · 44% · +0.026 ± 0.158 | 3505 · 44% · -0.012 ± 0.049 | 71 · 49% · +0.100 ± 0.175 | -165 / +8 |
| ema50 / 0.3 / ema50 | 2755 · 41% · -0.046 ± 0.054 | 72 · 51% · +0.008 ± 0.128 | 3498 · 44% · -0.009 ± 0.049 | 103 · 41% · -0.149 ± 0.141 | -157 / -15 |
| ema50 / 0.5 / all | 2606 · 41% · -0.053 ± 0.055 | 231 · 49% · +0.091 ± 0.111 | 3351 · 43% · -0.011 ± 0.050 | 241 · 43% · -0.055 ± 0.100 | -175 / +8 |
| ema50 / 0.5 / lower_high | 2724 · 41% · -0.048 ± 0.054 | 83 · 47% · +0.049 ± 0.161 | 3479 · 44% · -0.012 ± 0.050 | 87 · 45% · +0.063 ± 0.137 | -173 / +10 |
| ema50 / 0.5 / broken_support | 2707 · 41% · -0.047 ± 0.054 | 104 · 49% · +0.103 ± 0.132 | 3456 · 44% · -0.012 ± 0.050 | 119 · 45% · -0.025 ± 0.133 | -169 / +8 |
| ema50 / 0.5 / ema50 | 2713 · 41% · -0.046 ± 0.054 | 125 · 49% · +0.025 ± 0.132 | 3456 · 44% · -0.005 ± 0.049 | 140 · 39% · -0.171 ± 0.125 | -143 / -21 |
| structure / 0.2 / all | 2683 · 41% · -0.051 ± 0.054 | 169 · 43% · +0.011 ± 0.099 | 3431 · 44% · -0.013 ± 0.050 | 186 · 49% · +0.126 ± 0.116 | -180 / +25 |
| structure / 0.2 / lower_high | 2719 · 41% · -0.049 ± 0.054 | 123 · 46% · +0.060 ± 0.118 | 3476 · 44% · -0.015 ± 0.050 | 118 · 50% · +0.178 ± 0.156 | -188 / +28 |
| structure / 0.2 / broken_support | 2773 · 41% · -0.044 ± 0.054 | 41 · 44% · -0.013 ± 0.167 | 3524 · 44% · -0.011 ± 0.049 | 49 · 55% · +0.253 ± 0.189 | -162 / +12 |
| structure / 0.2 / ema50 | 2783 · 41% · -0.043 ± 0.054 | 24 · 38% · -0.061 ± 0.223 | 3537 · 44% · -0.010 ± 0.049 | 39 · 51% · +0.140 ± 0.225 | -156 / +4 |
| structure / 0.3 / all | 2609 · 41% · -0.044 ± 0.055 | 240 · 42% · -0.047 ± 0.088 | 3343 · 43% · -0.017 ± 0.050 | 266 · 48% · +0.105 ± 0.111 | -170 / +17 |
| structure / 0.3 / lower_high | 2659 · 41% · -0.047 ± 0.055 | 180 · 44% · -0.018 ± 0.096 | 3412 · 43% · -0.020 ± 0.050 | 177 · 52% · +0.200 ± 0.138 | -195 / +32 |
| structure / 0.3 / broken_support | 2751 · 41% · -0.041 ± 0.054 | 64 · 42% · -0.057 ± 0.145 | 3501 · 44% · -0.009 ± 0.049 | 75 · 44% · +0.027 ± 0.172 | -146 / -2 |
| structure / 0.3 / ema50 | 2779 · 41% · -0.043 ± 0.054 | 28 · 39% · -0.132 ± 0.206 | 3525 · 44% · -0.009 ± 0.049 | 50 · 46% · +0.039 ± 0.204 | -150 / -2 |
| structure / 0.5 / all | 2465 · 41% · -0.038 ± 0.056 | 375 · 40% · -0.071 ± 0.079 | 3210 · 44% · -0.015 ± 0.051 | 384 · 46% · +0.047 ± 0.085 | -142 / -9 |
| structure / 0.5 / lower_high | 2550 · 41% · -0.040 ± 0.056 | 281 · 39% · -0.115 ± 0.082 | 3319 · 44% · -0.019 ± 0.050 | 265 · 46% · +0.083 ± 0.099 | -163 / -10 |
| structure / 0.5 / broken_support | 2682 · 41% · -0.042 ± 0.054 | 137 · 39% · -0.019 ± 0.113 | 3436 · 44% · -0.009 ± 0.049 | 137 · 42% · -0.036 ± 0.135 | -142 / -7 |
| structure / 0.5 / ema50 | 2768 · 41% · -0.039 ± 0.054 | 48 · 44% · -0.051 ± 0.200 | 3507 · 44% · -0.007 ± 0.049 | 65 · 45% · -0.023 ± 0.181 | -134 / -4 |
| any / 0.2 / all | 2640 · 41% · -0.055 ± 0.054 | 239 · 46% · +0.051 ± 0.087 | 3382 · 43% · -0.013 ± 0.050 | 268 · 50% · +0.116 ± 0.102 | -191 / +43 |
| any / 0.2 / lower_high | 2711 · 41% · -0.051 ± 0.054 | 138 · 47% · +0.105 ± 0.114 | 3468 · 44% · -0.015 ± 0.050 | 133 · 50% · +0.189 ± 0.145 | -189 / +40 |
| any / 0.2 / broken_support | 2755 · 41% · -0.044 ± 0.054 | 63 · 41% · -0.044 ± 0.152 | 3498 · 44% · -0.011 ± 0.049 | 80 · 54% · +0.161 ± 0.152 | -159 / +10 |
| any / 0.2 / ema50 | 2762 · 41% · -0.046 ± 0.054 | 63 · 52% · +0.108 ± 0.140 | 3518 · 44% · -0.011 ± 0.049 | 84 · 49% · +0.072 ± 0.166 | -167 / +13 |
| **any / 0.3 / all (mặc định)** | 2537 · 41% · -0.050 ± 0.055 | 331 · 45% · +0.010 ± 0.078 | 3270 · 43% · -0.022 ± 0.051 | 370 · 48% · +0.095 ± 0.098 | -197 / +38 |
| any / 0.3 / lower_high | 2637 · 41% · -0.050 ± 0.055 | 204 · 46% · +0.044 ± 0.094 | 3393 · 43% · -0.022 ± 0.050 | 202 · 51% · +0.175 ± 0.125 | -207 / +44 |
| any / 0.3 / broken_support | 2721 · 41% · -0.041 ± 0.054 | 101 · 42% · -0.058 ± 0.118 | 3467 · 44% · -0.011 ± 0.049 | 116 · 47% · +0.061 ± 0.144 | -149 / +1 |
| any / 0.3 / ema50 | 2752 · 41% · -0.046 ± 0.054 | 76 · 51% · +0.038 ± 0.129 | 3492 · 44% · -0.010 ± 0.049 | 113 · 44% · -0.022 ± 0.154 | -160 / +0 |
| any / 0.5 / all | 2343 · 41% · -0.047 ± 0.058 | 525 · 43% · -0.020 ± 0.074 | 3098 · 43% · -0.019 ± 0.051 | 521 · 46% · +0.037 ± 0.078 | -169 / +9 |
| any / 0.5 / lower_high | 2511 · 41% · -0.048 ± 0.056 | 323 · 41% · -0.052 ± 0.081 | 3286 · 43% · -0.022 ± 0.051 | 301 · 47% · +0.102 ± 0.094 | -190 / +14 |
| any / 0.5 / broken_support | 2618 · 42% · -0.040 ± 0.055 | 210 · 40% · -0.033 ± 0.097 | 3378 · 44% · -0.012 ± 0.050 | 207 · 45% · -0.003 ± 0.115 | -144 / -8 |
| any / 0.5 / ema50 | 2710 · 41% · -0.047 ± 0.054 | 129 · 49% · +0.042 ± 0.130 | 3449 · 44% · -0.006 ± 0.049 | 151 · 42% · -0.076 ± 0.135 | -146 / -6 |

### breakout-volume (không kiểm D1: dev +0.103 ± 0.079 (2899), val +0.108 ± 0.073 (3328), tổng +656R)
| Biến thể | Dev giữ | Dev chặn | Val giữ | Val chặn | Tổng R giữ / chặn |
|---|---|---|---|---|---|
| ema50 / 0.2 / all | 2655 · 41% · +0.081 ± 0.080 | 313 · 51% · +0.296 ± 0.122 | 3021 · 44% · +0.115 ± 0.077 | 395 · 41% · +0.055 ± 0.091 | +562 / +114 |
| ema50 / 0.2 / lower_high | 2820 · 41% · +0.090 ± 0.080 | 115 · 57% · +0.401 ± 0.181 | 3235 · 44% · +0.110 ± 0.075 | 138 · 38% · +0.073 ± 0.151 | +608 / +56 |
| ema50 / 0.2 / broken_support | 2782 · 41% · +0.094 ± 0.080 | 152 · 48% · +0.237 ± 0.141 | 3176 · 43% · +0.109 ± 0.075 | 192 · 43% · +0.057 ± 0.105 | +605 / +47 |
| ema50 / 0.2 / ema50 | 2827 · 41% · +0.095 ± 0.079 | 104 · 54% · +0.352 ± 0.146 | 3253 · 44% · +0.108 ± 0.074 | 113 · 43% · +0.106 ± 0.156 | +622 / +49 |
| ema50 / 0.3 / all | 2514 · 41% · +0.079 ± 0.080 | 462 · 49% · +0.260 ± 0.119 | 2885 · 44% · +0.114 ± 0.080 | 561 · 41% · +0.076 ± 0.082 | +526 / +163 |
| ema50 / 0.3 / lower_high | 2765 · 41% · +0.083 ± 0.080 | 172 · 56% · +0.422 ± 0.160 | 3181 · 44% · +0.109 ± 0.075 | 207 · 42% · +0.118 ± 0.125 | +576 / +97 |
| ema50 / 0.3 / broken_support | 2698 · 41% · +0.098 ± 0.079 | 244 · 45% · +0.166 ± 0.141 | 3090 · 44% · +0.111 ± 0.076 | 301 · 42% · +0.062 ± 0.092 | +608 / +59 |
| ema50 / 0.3 / ema50 | 2792 · 41% · +0.092 ± 0.079 | 148 · 55% · +0.361 ± 0.156 | 3225 · 44% · +0.109 ± 0.074 | 158 · 44% · +0.131 ± 0.134 | +607 / +74 |
| ema50 / 0.5 / all | 2313 · 41% · +0.082 ± 0.082 | 661 · 46% · +0.200 ± 0.112 | 2631 · 44% · +0.112 ± 0.083 | 824 · 42% · +0.107 ± 0.085 | +485 / +220 |
| ema50 / 0.5 / lower_high | 2679 · 41% · +0.081 ± 0.080 | 261 · 51% · +0.325 ± 0.153 | 3095 · 44% · +0.101 ± 0.075 | 303 · 43% · +0.159 ± 0.121 | +531 / +133 |
| ema50 / 0.5 / broken_support | 2526 · 42% · +0.106 ± 0.081 | 424 · 43% · +0.082 ± 0.118 | 2881 · 44% · +0.104 ± 0.078 | 527 · 42% · +0.123 ± 0.090 | +568 / +99 |
| ema50 / 0.5 / ema50 | 2735 · 41% · +0.082 ± 0.079 | 221 · 53% · +0.398 ± 0.137 | 3144 · 44% · +0.109 ± 0.075 | 261 · 43% · +0.108 ± 0.109 | +567 / +116 |
| structure / 0.2 / all | 2713 · 41% · +0.098 ± 0.080 | 230 · 44% · +0.135 ± 0.131 | 3126 · 44% · +0.116 ± 0.075 | 257 · 37% · -0.026 ± 0.100 | +630 / +25 |
| structure / 0.2 / lower_high | 2807 · 41% · +0.100 ± 0.080 | 128 · 45% · +0.086 ± 0.142 | 3228 · 44% · +0.114 ± 0.074 | 129 · 31% · -0.181 ± 0.124 | +649 / -12 |
| structure / 0.2 / broken_support | 2823 · 42% · +0.099 ± 0.080 | 98 · 46% · +0.194 ± 0.183 | 3241 · 44% · +0.108 ± 0.074 | 116 · 44% · +0.126 ± 0.149 | +630 / +34 |
| structure / 0.2 / ema50 | 2864 · 42% · +0.099 ± 0.079 | 49 · 51% · +0.319 ± 0.217 | 3301 · 44% · +0.108 ± 0.073 | 43 · 40% · +0.096 ± 0.214 | +641 / +20 |
| structure / 0.3 / all | 2617 · 42% · +0.105 ± 0.081 | 329 · 43% · +0.104 ± 0.130 | 3039 · 44% · +0.118 ± 0.077 | 369 · 38% · -0.002 ± 0.085 | +634 / +34 |
| structure / 0.3 / lower_high | 2753 · 41% · +0.101 ± 0.080 | 181 · 44% · +0.114 ± 0.132 | 3177 · 44% · +0.116 ± 0.075 | 199 · 36% · -0.084 ± 0.102 | +644 / +4 |
| structure / 0.3 / broken_support | 2769 · 42% · +0.102 ± 0.080 | 157 · 45% · +0.133 ± 0.181 | 3200 · 44% · +0.108 ± 0.075 | 173 · 43% · +0.083 ± 0.121 | +628 / +35 |
| structure / 0.3 / ema50 | 2845 · 41% · +0.099 ± 0.079 | 74 · 50% · +0.275 ± 0.216 | 3292 · 44% · +0.109 ± 0.073 | 62 · 40% · +0.100 ± 0.189 | +640 / +27 |
| structure / 0.5 / all | 2471 · 42% · +0.119 ± 0.083 | 475 · 40% · +0.038 ± 0.119 | 2877 · 44% · +0.109 ± 0.078 | 536 · 41% · +0.062 ± 0.088 | +609 / +51 |
| structure / 0.5 / lower_high | 2658 · 42% · +0.106 ± 0.081 | 280 · 41% · +0.053 ± 0.140 | 3090 · 44% · +0.109 ± 0.075 | 292 · 40% · +0.039 ± 0.111 | +619 / +26 |
| structure / 0.5 / broken_support | 2659 · 42% · +0.112 ± 0.081 | 273 · 39% · -0.002 ± 0.140 | 3085 · 44% · +0.103 ± 0.076 | 296 · 41% · +0.106 ± 0.105 | +618 / +31 |
| structure / 0.5 / ema50 | 2819 · 41% · +0.094 ± 0.079 | 112 · 53% · +0.406 ± 0.194 | 3261 · 44% · +0.107 ± 0.073 | 104 · 43% · +0.153 ± 0.139 | +612 / +61 |
| any / 0.2 / all | 2607 · 41% · +0.084 ± 0.080 | 372 · 48% · +0.221 ± 0.112 | 2968 · 44% · +0.121 ± 0.077 | 460 · 40% · +0.027 ± 0.085 | +576 / +95 |
| any / 0.2 / lower_high | 2783 · 41% · +0.093 ± 0.080 | 162 · 50% · +0.213 ± 0.141 | 3195 · 44% · +0.115 ± 0.075 | 186 · 36% · -0.023 ± 0.133 | +626 / +30 |
| any / 0.2 / broken_support | 2771 · 41% · +0.093 ± 0.080 | 164 · 48% · +0.229 ± 0.139 | 3160 · 43% · +0.109 ± 0.075 | 212 · 43% · +0.076 ± 0.102 | +601 / +54 |
| any / 0.2 / ema50 | 2827 · 41% · +0.095 ± 0.079 | 104 · 54% · +0.352 ± 0.146 | 3253 · 44% · +0.108 ± 0.074 | 113 · 43% · +0.106 ± 0.156 | +622 / +49 |
| **any / 0.3 / all (mặc định)** | 2443 · 41% · +0.084 ± 0.081 | 542 · 47% · +0.197 ± 0.110 | 2805 · 44% · +0.124 ± 0.080 | 656 · 40% · +0.039 ± 0.076 | +553 / +132 |
| any / 0.3 / lower_high | 2712 · 41% · +0.090 ± 0.080 | 233 · 49% · +0.249 ± 0.130 | 3118 · 44% · +0.116 ± 0.076 | 281 · 39% · +0.025 ± 0.110 | +607 / +65 |
| any / 0.3 / broken_support | 2675 · 41% · +0.096 ± 0.080 | 269 · 46% · +0.160 ± 0.133 | 3069 · 44% · +0.112 ± 0.077 | 330 · 42% · +0.066 ± 0.088 | +601 / +65 |
| any / 0.3 / ema50 | 2792 · 41% · +0.092 ± 0.079 | 148 · 55% · +0.361 ± 0.156 | 3225 · 44% · +0.109 ± 0.074 | 158 · 44% · +0.131 ± 0.134 | +607 / +74 |
| any / 0.5 / all | 2192 · 41% · +0.100 ± 0.084 | 787 · 44% · +0.123 ± 0.103 | 2505 · 44% · +0.117 ± 0.084 | 965 · 42% · +0.091 ± 0.081 | +513 / +185 |
| any / 0.5 / lower_high | 2587 · 41% · +0.093 ± 0.081 | 362 · 45% · +0.155 ± 0.127 | 2994 · 44% · +0.107 ± 0.075 | 416 · 42% · +0.107 ± 0.113 | +559 / +101 |
| any / 0.5 / broken_support | 2476 · 42% · +0.110 ± 0.081 | 474 · 42% · +0.060 ± 0.111 | 2848 · 44% · +0.104 ± 0.079 | 567 · 42% · +0.121 ± 0.086 | +568 / +97 |
| any / 0.5 / ema50 | 2735 · 41% · +0.082 ± 0.079 | 221 · 53% · +0.398 ± 0.137 | 3144 · 44% · +0.109 ± 0.075 | 261 · 43% · +0.108 ± 0.109 | +567 / +116 |

### Đọc bảng

- Chỉ 5 trên 72 biến thể có nhóm chặn thấp hơn nhóm giữ ở **cả** dev lẫn val, và không cái nào "rõ":
  chênh lệch ≤ 0.6 SE ở ít nhất một nửa, nhóm chặn không âm hơn bao nhiêu (breakout: vẫn dương).

| Method | Biến thể | Giữ − chặn: dev | val | Nhóm giữ − luật hiện tại: dev / val | Tổng R giữ (hiện tại) |
|---|---|---|---|---|---|
| trend-pullback | `structure / 0.5 / ema50` | +0.012 (0.06 SE) | +0.016 (0.09 SE) | +0.004 / +0.004 | −134 (−159) |
| breakout-volume | `structure / 0.5 / lower_high` | +0.053 (0.33 SE) | +0.070 (0.53 SE) | +0.003 / +0.002 | +619 (+656) |
| breakout-volume | `structure / 0.5 / all` | +0.081 (0.56 SE) | +0.047 (0.40 SE) | +0.017 / +0.002 | +609 (+656) |
| breakout-volume | `structure / 0.3 / all` | +0.001 (0.01 SE) | +0.120 (1.05 SE) | +0.002 / +0.011 | +634 (+656) |
| breakout-volume | `structure / 0.2 / lower_high` | +0.014 (0.08 SE) | +0.295 (2.05 SE) | −0.003 / +0.007 | +649 (+656) |

  (SE của chênh lệch = căn tổng bình phương hai SE, gần đúng.) Cả 5 đều dùng `structure`, và trên lệnh thật
  chúng chỉ chặn HYPE #39 (`structure / 0.5 / all` thêm PEPE #42; `structure / 0.2 / lower_high` không chặn gì): **không chặn ADA #40, ZEC #43, AAVE #46, VET #48** — tức là
  không xử lý được đúng kịch bản trader nêu.
- **trend-pullback**: nhóm giữ lúc nào cũng ≈ luật hiện tại (−0.04..−0.05 dev, −0.01..−0.02 val). Với
  `ema50`/`any` (các biến thể chặn được #40/#46), nhóm chặn đa số **dương** và cao hơn nhóm giữ.
  `ema50 / 0.5 / ema50` có val nhóm chặn −0.171 ± 0.125 nhưng dev +0.025 (cao hơn nhóm giữ).
- **breakout-volume**: luật hiện tại dương, mọi biến thể làm tổng R giảm (ít nhất −7R). Với `ema50`/`any`,
  nhóm chặn ở dev **tốt hơn** nhóm giữ rõ (+0.2..+0.4R/lệnh).
- **Chỉ LONG** (kịch bản forward), biến thể mặc định:

| Method | Hướng | Giữ: dev | val | Chặn: dev | val |
|---|---|---|---|---|---|
| trend-pullback | LONG | −0.075 ± 0.060 (1005) | −0.069 ± 0.080 (941) | +0.113 ± 0.121 (135) | +0.036 ± 0.147 (145) |
| trend-pullback | SHORT | −0.033 ± 0.084 (1532) | −0.003 ± 0.064 (2329) | −0.061 ± 0.100 (196) | +0.132 ± 0.129 (225) |
| breakout-volume | LONG | +0.033 ± 0.085 (1047) | +0.075 ± 0.074 (1280) | +0.152 ± 0.120 (353) | +0.067 ± 0.093 (436) |
| breakout-volume | SHORT | +0.123 ± 0.125 (1396) | +0.165 ± 0.133 (1525) | +0.282 ± 0.218 (189) | −0.018 ± 0.136 (220) |

  LONG bị chặn cũng không tệ hơn LONG giữ lại. Ý của trader (long ngược D1 ở vùng cản thì thua) không hiện ra
  trong 2 năm dữ liệu này, ít nhất là với vùng cản đo bằng các định nghĩa trên.

## Kiểm forward (lệnh thật 34–48)

Biến thể mặc định chặn 35, 37, 39, 40, 43, 46 (giống Task 1). Kỳ vọng của spec: chặn 40, 46, 48, 43; không chặn
34–38, 41, 44, 45.

| ID | 34 | 35 | 36 | 37 | 38 | 39 | 40 | 42 | 46 | 47 | 48 | 41 | 43 | 44 | 45 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Method | TP | TP | TP | TP | TP | TP | TP | TP | TP | TP | TP | BO | BO | BO | BO |
| R | +1.2 | +1.8 | +1.8 | +1.6 | +1.3 | −0.3 | −1 | −1 | −1 | −1 | mở | −1 | −1 | −1 | −1 |
| `any / 0.3 / all` (mặc định) | | X | | X | | X | X | | X | | | | X | | |
| `any / 0.5 / all` | | X | | X | | X | X | X | X | | X | | X | | |
| `ema50 / 0.5 / ema50` | | | | | | X | | | | | X | | | | |

(TP = trend-pullback, BO = breakout-volume.) Trên 4 lệnh thua mà luật nhắm tới (40, 43, 46, 48), mặc định chặn 40, 43, 46 nhưng
cũng chặn 2 lệnh thắng PEPE #35/#37 (entry dưới đỉnh thấp hơn D1 0.003833 chỉ 0.03–0.09 ATR D1, rồi phá qua).

- **VET #48** chỉ bị chặn khi tol = 0.5 (`ema50/0.5/all|broken_support|ema50`, `any/0.5/all|broken_support|ema50`).
- **PEPE #35/#37** không bao giờ được thả ra với `ema50`/`any` (đỉnh thấp hơn nằm ngay trên entry ở mọi tol);
  chỉ `structure` thả chúng ra, nhưng `structure` cũng không chặn 40/43/46 (D1 lúc đó chưa có đỉnh thấp hơn +
  đáy thấp hơn đã xác nhận).
- Không biến thể nào ra đúng tập kỳ vọng.

## Khuyến nghị

| Method | `d1_zone_check` | Biến thể nếu vẫn muốn bật (forward-test) |
|---|---|---|
| trend-pullback | **off** | Nếu cần một biến thể: `counter_trend: structure`, tol 0.5 / 0.5, `zone_types: [ema50]` — đúng hướng ở cả hai nửa nhưng chênh ≈ 0 (< 0.1 SE), chặn ~1 lệnh/tuần, không chặn #40/#46/#48 |
| breakout-volume | **off** | Nếu cần một biến thể: `counter_trend: structure`, tol 0.5 / 0.5, `zone_types: [lower_high]` — đúng hướng ở cả hai nửa (0.3–0.5 SE), nhóm chặn vẫn dương (+0.05 / +0.04), tổng R −37, không chặn #43 |

Fact `d1_zone` vẫn tính mỗi snapshot (snapshot + Telegram), nên tắt check không làm mất thông tin: trader thấy
"D1 ngược + đang ở vùng cản" và tự quyết. Nếu bật như luật forward-test, nhóm shadow `d1_zone` trong
`GET /stats?source=shadow` sẽ cho biết sau vài tuần lệnh bị chặn có thực sự thua không.

**Quyết định của trader (21/12):** chọn phương án 1 — tắt check `d1_zone_check` cho cả hai method; giữ fact
`d1_zone` và dòng D1 trên Telegram, thêm dòng cảnh báo đỏ ❗ khi giá đang ở vùng cản/hỗ trợ D1 mạnh mà D1 ngược chiều lệnh.

## Giới hạn

- Replay là luật cơ học ~60 lệnh/tuần, không có phán đoán của agent; live chỉ 7–10 lệnh/tuần.
- Tập trend-pullback là luật 19/12 (chạm OB), chưa có vùng setup + nến xác nhận 20/12.
- Không lọc theo bối cảnh BTC / độ rộng thị trường. Chuỗi thua 40–47 xảy ra khi cả thị trường giảm (BTC D1
  downtrend sâu, 15–20% coin tăng); có thể bối cảnh đó mới là yếu tố, chứ không phải vùng D1 của từng coin.
  Chưa kiểm — một ý cho lần sau, không phải kết luận.
- Định nghĩa vùng (fractal 3 nến, lookback 90 ngày, 3 loại vùng) cố định; replay chỉ quét định nghĩa "ngược
  hướng", tol, loại vùng.
