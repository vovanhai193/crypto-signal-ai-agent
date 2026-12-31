# sweep-shift: đo lại đặc tả của trader (01/01/2027)

Đặc tả: quét đỉnh/đáy ngày, tuần, H4, D1 trên H1 → H1 đóng qua swing H1 gần nhất (CHoCH) → chỉ vào theo chế độ TREND / SIDEWAY → không TP, SL dời theo giá
(1.5R → +0.5R, trên 3.5R → lãi cao nhất − 3R, tối đa 20 ngày). Code viết lại từ đặc tả, không xem code gốc.

    uv run python -m scripts.research.sweep_shift run|cases|report   # vài giây, cần data/research/long/ (nến 15m + funding từ 2020)

R sau phí 0.1%, trượt giá 0.1% và funding thật. `±` = sai số chuẩn gộp theo tháng. "Ngẫu nhiên" = 40 lần vào ở giờ bất kỳ trong ±6 tháng, cùng coin, chiều,
chế độ, độ rộng SL (theo ATR) và cách thoát.

| Nhóm | Lệnh | R/lệnh | Thắng | Ngẫu nhiên | Hơn ngẫu nhiên |
|---|---|---|---|---|---|
| 18 coin của đặc tả | 2.113 | +0.200 ± 0.072 | 45% | +0.110 | +0.089 ± 0.068 |
| - 8 coin chấm cuối | 956 | +0.089 ± 0.073 | 43% | +0.061 | +0.028 ± 0.073 |
| 50 coin đặc tả chưa đo | 2.475 | +0.161 ± 0.063 | 45% | +0.075 | +0.085 ± 0.061 |
| - TREND | 929 | +0.233 ± 0.093 | 47% | +0.106 | +0.126 ± 0.097 |
| - SIDEWAY | 1.546 | +0.117 ± 0.063 | 43% | +0.057 | +0.061 ± 0.062 |
| Chế độ OFF, 18 coin / 50 coin | 4.085 / 4.894 | 0.000 ± 0.038 / −0.050 ± 0.032 | 42 / 40% | | |

- **Khớp đặc tả:** 8/8 ca BTC (giờ, entry, SL, R); 2.113 lệnh so với 2.124; +0.200 so với +0.205. 8 coin chấm cuối thấp hơn: +0.089 so với +0.112.
- **Không nhìn trước:** cắt dữ liệu ngay sau một lệnh ở 36 chỗ, 1.771 lệnh so lại, 0 khác.
- Khoảng một nửa phần lãi đến từ chế độ + cách giữ lệnh (ngẫu nhiên cũng có lãi). Phần của riêng quét + CHoCH chưa chắc.
- 50 coin mới: năm 2023 −0.007, 2024 −0.034, 2025 +0.259, 2026 +0.183. Các coin này được chọn vì đang có volume lớn, và cùng giai đoạn với 18 coin,
  nên chưa phải kiểm tra độc lập hoàn toàn.
- Vào trễ 15 phút: +0.188 / +0.182 (18 / 50 coin); trễ 1 giờ: +0.168 / +0.146. Trượt giá gấp đôi: +0.177 / +0.144.
- 20 lệnh lớn nhất = 52% / 57% tổng lãi. 60% số tháng có lãi. 54% lệnh chạm SL ban đầu. Giữ trung vị 4 ngày.
- Tối đa 6 lệnh, rủi ro 0.5%, từ 2023 (sụt vốn tính trên lệnh đã đóng): 18 coin ×1.96, sụt 13%; 30 coin của wave-pullback ×1.30, sụt 21%.

## Code chạy live so với bản đo này

- `toolkit/sweep_shift.py` đọc lại quá khứ như lúc live trên 18 coin: 2.302 tín hiệu giống hệt (chiều, entry, SL, chế độ, nến quét, mức CHoCH), 0 thừa, 0 thiếu trong 8.605 giờ thử.
- Cách dời SL của hệ thống (`service/management.py`, bám theo nến H1 đã đóng): +0.255R so với +0.260R trước phí trên 18 coin; 50 coin: +0.206 so với +0.197.
- Desk (tối đa 2 lệnh cùng hướng / 45 phút) sẽ giữ lại 118 lệnh, nhóm đó −0.08 ± 0.17R; phần được gửi +0.217R.
