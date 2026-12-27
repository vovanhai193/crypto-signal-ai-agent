# trend-pullback: SL sau nến xác nhận thay vì đáy nhịp hồi (27/12/2026)

**Trader hỏi:** SL gần hơn, để lệnh thắng ăn nhiều R hơn, tỷ lệ thắng thấp hơn cũng được. Đặt SL ngay sau nến xác nhận + chút buffer thì sao?

**Hiện tại:** SL = đáy (LONG) / đỉnh (SHORT) của cả nhịp hồi, cộng buffer 0.6–1.0 ATR H1 theo biến động (hoặc 0.35 × khoảng từ entry tới đáy hồi, nếu lớn hơn). Trung vị cách entry 2.2 ATR, 3.25% giá.

**Kết luận: chưa nên đổi.** Trước chi phí SL gần tốt hơn một chút, nhưng phí và trượt giá tính theo R nặng hơn và ăn hết phần đó. Không vị trí SL nào hơn SL hiện tại khi cùng cách thoát.

`scripts/research/trend_candle_stop.py`, kế hoạch và cổng commit trước khi chạy. Cùng 3.249 lệnh, phí 0.1% + trượt giá 0.1% + funding, tối đa 2 lệnh mỗi hướng mỗi giờ. Buffer tính bằng ATR H1.

## Theo vị trí SL (cách thoát: 1/3 ở 3R, còn lại trailing 3 ATR)

| SL | Cách entry | Chi phí | Trước chi phí | Sau chi phí | Thắng | Lời trung bình khi thắng | So với SL hiện tại |
|---|---|---|---|---|---|---|---|
| **Hiện tại (đáy hồi)** | 2.23 ATR | 0.062R | +0.030 | **−0.040** | 33% | +1.45R | |
| Râu nến xác nhận + 0.1 | 1.16 ATR | 0.122R | +0.072 | −0.066 | 28% | +2.54R | −0.026 ± 0.027 |
| **Râu nến xác nhận + 0.3** | 1.36 ATR | 0.104R | +0.062 | −0.053 | 29% | +2.29R | −0.013 ± 0.021 |
| Râu nến xác nhận + 0.5 | 1.56 ATR | 0.090R | +0.043 | −0.056 | 30% | +2.04R | −0.016 ± 0.016 |
| Đáy 3 nến + 0.1 / 0.3 / 0.5 | 1.33–1.73 ATR | 0.081–0.106R | +0.029 tới +0.063 | −0.057 tới −0.062 | 29–31% | +1.84R tới +2.32R | −0.017 tới −0.022 |

Luật live hiện nay (SL hiện tại, chốt 1R ở TP1): −0.087 ± 0.029. Mọi SL gần hơn đều hơn nó 0.02–0.03R, nhưng nhờ **cách thoát**, không nhờ SL.

## TP xa với SL sau nến xác nhận + 0.3 ATR

| TP | Thắng | Lời trung bình khi thắng | R/lệnh |
|---|---|---|---|
| 2R | 35% | +1.87R | −0.089 |
| 3R | 27% | +2.80R | −0.089 |
| 5R | 19% | +4.25R | −0.102 |
| 10R | 15% | +5.43R | −0.149 |
| Giữ nguyên giá TP (3R của SL hiện tại) | 19% | +4.19R | −0.110 |
| Không TP, trailing 3 ATR | 28% | +2.39R | −0.043 |

"Thắng" = R sau chi phí > 0; gồm cả lệnh hết 5 ngày đang lãi, nên lời trung bình thấp hơn TP. Lệnh thắng đúng là ăn nhiều hơn, nhưng số lần thắng giảm nhanh ngang phần được thêm.

## Đọc kết quả

- **Cổng không qua:** SL sau nến xác nhận + 0.3 so với luật live +0.034 ± 0.033 (t = 1.0; old +0.04 / dev −0.02 / val +0.09 / rec −0.02).
- **Ý tưởng có phần đúng:** trước chi phí +0.062 so với +0.030R. Bỏ trượt giá, chỉ tính phí 0.1%, hai cách khoảng bằng nhau (+0.005 và −0.005R). Muốn SL gần có lợi thì phải giảm chi phí, ví dụ vào bằng lệnh chờ (phí maker),
  nhưng lệnh chờ bỏ lỡ một phần lệnh chạy ngay và chưa đo cùng SL này.
- Cùng kết luận với [`trend-m15-entry.md`](./trend-m15-entry.md) và ô "SL × 0.5" trong [`exit-grid.md`](./exit-grid.md).

**Giới hạn:** trượt giá 0.1% là giả định, coin lớn thực tế rẻ hơn. Mọi giai đoạn đều đã được bài trước xem.
