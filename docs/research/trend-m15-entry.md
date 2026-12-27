# trend-pullback: vào bằng M15, SL ngắn (27/12/2026)

**Ý tưởng:** giá chạm vùng H1/H4 thì không đợi nến H1 xác nhận, mà đợi M15 đổi cấu trúc (CHoCH) rồi vào, SL sau đáy/đỉnh M15 vừa tạo. SL gần hơn nên cùng một nhịp giá được nhiều R hơn.

**Kết luận: không dùng.** Kém luật live 0.065R/lệnh (t = −2.3), kém ở cả bốn giai đoạn. SL gần hơn làm phí nặng hơn, và trước phí nó cũng không có lãi.

## Cách đo

`scripts/research/trend_m15_entry.py` (`events` ~2.5 phút, `report`, `why`). Định nghĩa và cổng commit trước lần chạy đầu. 7/2022–12/2026, 64 coin.

- Cùng điều kiện xu hướng, tuổi và độ sâu nhịp hồi như live; nến H1 vừa đóng có râu chạm vùng. **Bỏ** mẫu nến, volume và điều kiện đóng qua EMA50 của H1.
- CHoCH dùng đúng hàm live của liquidity-sweep, chờ tối đa 4 giờ, huỷ khi nến H1 đóng xuyên qua vùng.
- Phí 0.1% + trượt giá 0.1% mỗi lệnh + funding; tối đa 2 lệnh mỗi hướng mỗi giờ như Desk. Vì có thêm trượt giá nên luật live ở đây là −0.087R, thấp hơn các bài trước.
- Cổng: hơn luật live **và** hơn điểm vào live với cùng cách thoát, ở cả bốn giai đoạn, |t| ≥ 2, và hơn nhóm đối chứng.

## Kết quả

Cách thoát chính: 1/3 chốt ở 3R, còn lại trailing 3 ATR. (Số trailing đã sửa 28/12/2026, xem đầu [`exit-grid.md`](./exit-grid.md); kết luận không đổi.)

| Cách vào | Lệnh | SL (% giá) | Chi phí | Trước chi phí | **Sau chi phí** | old / dev / val / rec |
|---|---|---|---|---|---|---|
| Luật live, cách thoát live | 3.249 | 3.25% | 0.062R | −0.017 | −0.087 ± 0.029 | −0.15 / −0.12 / −0.02 / +0.02 |
| Điểm vào live, cách thoát mới | 3.249 | 3.25% | 0.062R | +0.018 | **−0.051 ± 0.034** | −0.09 / −0.12 / +0.02 / +0.08 |
| **M15, SL ngắn** | 19.174 | 1.97% | 0.101R | −0.046 | −0.162 ± 0.026 | −0.18 / −0.20 / −0.15 / −0.02 |
| M15, bỏ vùng chỉ có EMA50 | 14.583 | 2.03% | 0.099R | −0.046 | −0.158 ± 0.027 | −0.20 / −0.21 / −0.09 / −0.02 |
| M15, SL rộng hơn | 17.220 | 2.66% | 0.075R | −0.033 | −0.116 ± 0.024 | −0.14 / −0.15 / −0.11 / +0.07 |
| Đối chứng: vào ngay khi chạm vùng | 27.817 | 1.04% | 0.193R | −0.002 | −0.217 ± 0.029 | −0.26 / −0.23 / −0.20 / −0.06 |

"Chi phí" là phí + trượt giá, trung vị; cột "trước chi phí" vẫn trừ funding. Đổi cách thoát (TP 2R, TP 3R, trailing 3 ATR) không đổi kết luận: M15 SL ngắn từ −0.162 tới −0.170R.

## Vì sao không được

- **Vùng không tạo ra lợi thế về hướng.** Vào ngay khi chạm vùng được −0.002R trước chi phí: gần như ngẫu nhiên. CHoCH M15 không làm nó tốt hơn (−0.046R); nó chỉ có vẻ hơn sau chi phí vì SL rộng hơn nên phí nhẹ hơn.
- **SL càng gần, chi phí càng nặng.** SL dưới 1 ATR: −0.220R; từ 2 ATR: −0.061R. Đây là chỗ hại của "SL ngắn để được nhiều R".
- **Nhiều vùng trùng nhau không cứu được:** −0.177R.
- Nến xác nhận H1 hiện tại **có ích**: cùng cách thoát, điểm vào live hơn M15 0.111 ± 0.029R (t = 3.8). Đừng nới nó.

Kiểm tra code: 300 lệnh tính lại từ nến gốc bằng vòng lặp riêng, khớp hết.

## Giới hạn

- Chỉ tính CHoCH sau khi giờ chạm vùng đã đóng, nên trễ hơn khả năng live tới 45 phút. Nhóm đối chứng vào ngay cuối giờ chạm cũng không có lãi trước chi phí, nên vào sớm hơn khó cứu được.
- Số lệnh nhiều gấp 6 lần luật live vì đã bỏ ba điều kiện của nến H1.
- Bảng "SL dưới 1 ATR", "nhiều vùng" (`why`) thêm sau khi thấy kết quả.
