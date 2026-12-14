# Nghiên cứu: cách đặt SL/TP cho trend-pullback (2026-12-14)

Script: `scripts/research/sl_geometry.py` — **replay cơ học, không có LLM**. Áp đúng các điều
kiện bắt buộc của `.claude/skills/trend-pullback/SKILL.md` lên dữ liệu Binance thật, rồi so sánh
nhiều cách đặt SL/TP trên **cùng** các setup đó. Không có model nào tham gia nên không có vấn đề
"model đã biết giá chạy đi đâu" (xem CLAUDE.md, mục backtest).

## Dữ liệu và cách chấm

- 35 coin crypto (`underlyingType = COIN`) top volume, 167 ngày nến 1h + 4h (đến 2026-12-14).
- Setup = mọi nến 1h đã đóng thỏa: thứ tự EMA20/50 trên 4h + khoảng cách `≥ 0.5×ATR`, giá đúng
  phía EMA50 4h, thứ tự EMA 1h cùng hướng, `|close − EMA20| ≤ 1×ATR`, có nến chạm vùng hồi trong
  10 nến; ATR% trong 0.8–8. Mỗi coin tối đa 1 setup / 12 nến. → **3542 setup (~21/ngày)**.
- Chỉ dùng dữ liệu đã có tại thời điểm t: nến 4h đã đóng, pivot swing đã được xác nhận.
- Kết quả: 24 nến 1h tiếp theo, giống `expire_after_bars`. Nến chạm cả SL lẫn TP tính là
  **thua**. Chấm trên nến 1h (thô hơn 15m của tracker), nên **bất lợi cho SL hẹp**. Hết hạn thì
  tính theo giá đóng cửa (mark-to-market).
- Phí: 0.1% notional mỗi lệnh (taker vào + ra), quy ra R theo từng lệnh.
- SL phải nằm trong 0.5–2.5×ATR. TP = luật hiện tại: mức swing 4h gần nhất trong 3 mức có
  RR ≥ 1.5, với RR ≤ 10.

## Kết quả

Số liệu: kỳ vọng mỗi lệnh (R) **sau phí**, swing 4h dò ±8 nến. `±` là sai số chuẩn.

| SL | Lệnh | Net R | Nửa đầu | Nửa sau | Win% | SL (ATR) |
|---|---|---|---|---|---|---|
| **Đáy/đỉnh nhịp hồi (30 nến) ± 0.5 ATR** | 1475 | **+0.080 ± 0.043** | −0.035 | +0.193 | 22.4 | 1.26 |
| Đáy/đỉnh nhịp hồi (20 / 50 nến) ± 0.5 | 1678 / 1159 | +0.079 / +0.083 | | | | |
| Đáy/đỉnh nhịp hồi ± 0.4 / ± 0.6 | | +0.057 / +0.075 | | | | |
| 1.0 ATR cố định | 2400 | +0.045 ± 0.035 | −0.096 | +0.195 | 24.9 | 1.00 |
| Cực trị 5 nến ± 0.4 | 1956 | +0.033 ± 0.036 | | | | |
| **Cực trị 10 nến ± 0.4 (cách cũ)** | 1508 | +0.018 ± 0.036 | | | 17.8 | ~1.8 |

Mức swing 4h dò ±3 / ±5 / ±8 nến: ±8 tốt nhất với mọi cách đặt SL. Ví dụ với cách cũ:
−0.008 / −0.008 / +0.018; với đáy/đỉnh nhịp hồi: +0.003 / +0.033 / +0.057.

So sánh theo cặp trên cùng setup (swing ±5): đáy/đỉnh nhịp hồi ± 0.4 hơn cách cũ
**+0.043 ± 0.027 R**.

Các biến thể không tốt hơn:
- **TP theo bội số R cố định** (1R, 1.5R, 2R, 3R): không hơn TP theo cấu trúc.
- **Dời SL về hòa vốn khi đạt +1R**: không cải thiện.

## Kết luận

1. **Đổi SL sang đáy/đỉnh của chính nhịp hồi.** Cực trị 10 nến cố định hay lấy cả đoạn giá
   trước khi nhịp hồi bắt đầu, làm SL xa hơn (~1.8 vs ~1.3 ATR) và RR thấp hơn. Kết quả ổn định
   theo độ dài cửa sổ (20/30/50 gần như nhau), nên chọn 30. Buffer 0.5 ATR.
2. **Mức S/R 4h dùng swing ±8 nến.** Chỉ giữ các đỉnh/đáy quan trọng hơn, mục tiêu có ý nghĩa
   hơn.
3. **Cảnh báo quan trọng: edge cơ học rất mỏng và phụ thuộc giai đoạn thị trường.**
   - Mọi biến thể đều chỉ cách 0 khoảng 1–2 sai số chuẩn sau phí.
   - Nửa đầu giai đoạn âm nhẹ, nửa sau dương.
   - Cách cũ sau phí ≈ 0.
   - Phần "lọc bằng phán đoán" của agent (confidence, nến xác nhận...) phải tạo ra edge thật.
     Forward test + shadow mới trả lời được điều đó, replay này không trả lời được.
4. P(giá đi được ≥ 1R trước khi chạm SL) ≈ 47–51%; P(≥ 2R) ≈ 25–34%. Win rate thấp (~22%) với
   RR trung vị ~2.5 là đặc trưng của luật TP hiện tại. MFE/MAE thật (cột `mfe_r`/`mae_r`) sẽ cho
   biết điều này có đúng với tín hiệu của agent không.

Tham số đã áp dụng (config `setup_geometry`): `leg_lookback_bars: 30`, `sl_buffer_atr: 0.5`,
`htf_level_swing_lookback: 8`.
