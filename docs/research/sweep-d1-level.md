# liquidity-sweep: ngược H4, chưa tới đỉnh/đáy cũ D1 (24/12/2026)

Nhận xét của trader về #59 TRUMP SHORT: H4 đang tăng, D1 giảm nhưng giá chưa chạm đỉnh cũ. Đúng với dữ liệu: H4 đóng trên EMA20/EMA50; đỉnh cũ
D1 còn nguyên là 0.8438, cách entry 11%.

**Đỉnh cũ D1** = swing D1 ±2 nến mới nhất mà chưa nến ngày nào đóng vượt; **đã tới** = râu quét cách ≤ 0.25 ATR D1 hoặc vượt
(`toolkit/liquidity.py::old_d1_level`). LONG là gương với đáy cũ.

`scripts/research/sweep_htf_side.py`, chênh R/lệnh sau phí so với phần còn lại (mọi giai đoạn đã xem trước đó):

| Nhóm | CHoCH cũ (4753 lệnh) | CHoCH sớm (9423 lệnh) |
|---|---|---|
| Ngược H4 (EMA50), 76–77% số lệnh | +0.028 ± 0.047 | −0.010 ± 0.039 |
| Ngược H4 + chưa tới đỉnh/đáy cũ D1 | −0.010 ± 0.036 | +0.002 ± 0.029 |
| Như TRUMP: thêm D1 thuận lệnh (EMA50 D1) | +0.005 ± 0.053 | +0.048 ± 0.042 |
| Đã tới đỉnh/đáy cũ D1 | +0.019 ± 0.040 | −0.029 ± 0.031 |

- Tiêu chí đặt trước (nhóm TRUMP kém hơn ở dev, val, old và |t| ≥ 2) **không đạt**: không chặn.
- Lần chạy đầu lấy swing D1 mới nhất kể cả đã bị đóng vượt: "đã tới" +0.063 ± 0.042 với CHoCH cũ. Đổi sang mức còn nguyên thì mất: không đáng tin.
- Kết quả: chỉ là một dòng trên Telegram và nhãn `+at_d1` / `+off_d1` trong `zone_type`, xem lại bằng số live (`by_zone_type`).
