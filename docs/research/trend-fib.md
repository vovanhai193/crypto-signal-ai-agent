# trend-pullback: ngưỡng độ mạnh xu hướng và vị trí Fibo của OB (replay 19/12/2026)

Câu hỏi của trader (sau khi TAO 18–19/12 có 3 lệnh LONG đang lãi bị luật `trend_strength` loại):
EMA làm vào lệnh chậm. Hạ ngưỡng khoảng cách EMA20–EMA50 H4 từ 0.7 xuống 0.4 ATR thì sao? Và nếu hạ
thì có bù được bằng một điều kiện khác không: OB nằm trong Fibo 0.5–0.618 của sóng đẩy, hoặc OB nằm
ở đỉnh/đáy cũ (kháng cự cũ thành hỗ trợ)?

Replay cơ học, không có LLM, cùng dữ liệu/cách chia/thống kê với
[`strategies-review-replay.md`](./strategies-review-replay.md): 64 coin, 15m 2024-06..2026-07, dev
< 1/7/2025 ≤ validation, entry ở giá đóng nến H1, phí 0.1%, quản lý lệnh mới, ± = sai số chuẩn theo
ngày. Bộ luật nền = luật đang chạy (`CHOSEN`): chạm OB/breaker, phản ứng ≥ 2/3, ATR% H1, không quá
đông, SL ≤ 3.5 ATR, giá không cách EMA20 H4 quá 2.2 ATR. Holdout đã dùng trước đó nên không có tập
sạch thứ ba.

Script: `scripts/research/trend_fib.py` (`events` ~8 phút rồi `report`).

## Định nghĩa

- **Fibo**: sóng đẩy = từ đáy thấp nhất (LONG) / đỉnh cao nhất (SHORT) của N nến H1 trước đỉnh/đáy xu
  hướng, tới đỉnh/đáy đó. Đạt khi vùng OB **chồng lên** dải 0.5–0.618. N = 24 / 48 / 96; live dùng
  48. Đây chính là `toolkit/market.py::ob_fib`.
- **Đỉnh/đáy cũ**: LONG — một đỉnh swing hình thành trước đỉnh xu hướng (fractal ±5 nến H1, hoặc ±3
  nến H4) nằm trong vùng OB ± 0.25 ATR H1. SHORT ngược lại.

## Kết quả (R/lệnh sau phí; số lệnh/tuần là của luật cơ học, agent gửi ít hơn nhiều)

| Biến thể | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| **Đang chạy: khoảng cách EMA ≥ 0.7** | 56–69 | −0.043 ± 0.054 | −0.011 ± 0.049 |
| ≥ 0.6 | 61–75 | −0.042 | −0.006 |
| ≥ 0.5 | 67–83 | −0.047 | −0.018 |
| ≥ 0.4 | 71–90 | −0.040 ± 0.046 | −0.019 ± 0.043 |
| bỏ hẳn | 91–118 | −0.031 | −0.025 |
| ≥ 0.4 + Fibo (sóng 24 nến) | 48–60 | −0.019 | −0.013 |
| **≥ 0.4 + Fibo (sóng 48 nến)** | 40–49 | −0.024 ± 0.053 | **+0.045 ± 0.052** |
| ≥ 0.4 + Fibo (sóng 96 nến) | 19–26 | −0.037 | +0.038 |
| ≥ 0.4 + OB ở đỉnh/đáy cũ H1 | 63–79 | −0.028 | −0.027 |
| ≥ 0.4 + OB ở đỉnh/đáy cũ H4 | 58–73 | −0.037 | −0.004 |
| ≥ 0.4 + Fibo **và** đỉnh/đáy cũ | 38–47 | −0.019 | +0.048 |
| ≥ 0.7 + Fibo | 32–37 | −0.015 ± 0.062 | +0.047 ± 0.057 |

Chỉ riêng phần lệnh mà ngưỡng 0.4 thêm vào (khoảng cách EMA 0.4–0.7):

| | Dev | Validation |
|---|---|---|
| tất cả | −0.013 | −0.047 |
| trong Fibo | −0.055 | +0.034 |
| ngoài Fibo | +0.048 | −0.104 |

Độ sâu nhịp hồi (sóng 48 nến, ngưỡng 0.4): không có quy luật lặp lại ở cả hai giai đoạn — 0.382–0.618
tệ nhất ở dev (−0.09) nhưng tốt ở validation (+0.04), 0.618–0.786 là −0.04 / +0.09.

## Kết luận

1. **Ngưỡng `trend_strength` không đổi kết quả**, chỉ đổi số lệnh: mọi ngưỡng từ 0 tới 0.7 nằm trong
   khoảng ±0.01R của nhau, nhỏ hơn nhiều so với sai số.
2. **Fibo nhích kết quả ở cả hai giai đoạn** (+0.02R dev, +0.06R validation so với ngưỡng 0.4 không bù),
   lần đầu trend-pullback dương ở validation — nhưng vẫn trong sai số, dev vẫn âm, và trong nhóm lệnh
   0.4–0.7 hiệu ứng **đảo dấu** giữa dev và validation. Có ~15 biến thể đã thử; chọn cái đẹp nhất trên
   validation dễ là khớp nhiễu.
3. **Đỉnh/đáy cũ theo định nghĩa trên không lọc gì**: 80–88% setup đã đạt (gần OB trên H1 hầu như luôn
   có một swing cũ). Muốn thử lại phải chặt hơn (chỉ đỉnh/đáy H4 hoặc ngày đã bị phá rõ, nằm trong thân OB).
4. OB thường rộng (TAO 18/12: 0.22–0.69 của sóng), nên "chồng lên 0.5–0.618" là điều kiện lỏng (~51%
   setup đạt).

## Đã làm

Không đổi luật: ngưỡng vẫn 0.7, Fibo không phải điều kiện. Fibo thành **fact + nhãn để forward test**:
`review.ob_fib` trong snapshot, "Fibo OB 0.52–0.61 ✓" trên dòng 📊 Telegram, `fib_zone` lưu trên signal
và shadow (code gắn, LLM không điền), `GET /stats` có `by_fib_zone`, Sheet có cột `fib_zone`, cột
Summary `Fibo ✓`/`Fibo ✗` và nhóm `fib_zone` ở Shadow Summary. Sau vài tuần: nếu nhóm `in_zone` vẫn tốt
hơn `outside` trên dữ liệu mới (signal + shadow `weak_trend`), đó mới là bằng chứng để hạ ngưỡng xuống
0.4 kèm điều kiện Fibo — nhớ hạ cả `setup_geometry.min_htf_ema_gap_atr` lẫn
`screener.min_htf_ema_gap_atr` (screener loại xu hướng yếu trước khi agent thấy).
