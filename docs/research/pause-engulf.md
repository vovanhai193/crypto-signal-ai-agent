# trend-pullback: nhấn chìm cách nến nghỉ, và phá đỉnh hồi (27/12/2026)

Xuất phát: PUMP LONG, nến H1 đóng 2h ngày 27/12 (giờ VN). Đạt 8/9 điều kiện, hụt đúng mẫu nến: nến 23h đỏ, nến 0h xanh nhỏ
(0.27 ATR), nến 1h xanh bao trọn cả hai. Sao mai hụt 0.05% (nến giữa nằm sát trên điểm giữa thân nến đỏ).

Script `scripts/research/pause_engulf.py` (chạy trên hàm live; dữ liệu, SL/TP, phí như `trend-ema50.md`, giữ 48h, chặn trùng 12h).
R/lệnh sau phí, ± = sai số chuẩn gom theo ngày. Không mô phỏng funding/OI, Desk, luật lệnh lặp, LLM.

| | dev | val | old | rec | gộp | lệnh |
|---|---|---|---|---|---|---|
| Luật cũ | −0.087 | +0.014 | −0.102 | +0.000 | −0.052 ± 0.035 | 3074 |
| **Thêm cách 1–2 nến (đang dùng)** | −0.097 | +0.027 | −0.097 | +0.053 | −0.046 ± 0.034 | 3338 |
| Riêng cách 1 nến | −0.229 | +0.230 | −0.189 | +0.632 | +0.020 ± 0.103 | 207 |
| Riêng cách 2 nến | −0.201 | +0.314 | −0.025 | +0.387 | +0.054 ± 0.092 | 197 |
| Riêng cách 3 nến (không dùng) | −0.059 | −0.109 | −0.364 | +0.751 | −0.109 ± 0.105 | 108 |
| Cách 1–2 nến, LONG | +0.188 | −0.298 | −0.292 | +0.527 | −0.108 ± 0.105 | 144 |
| Cách 1–2 nến, SHORT | −0.417 | +0.466 | +0.059 | +0.521 | +0.113 ± 0.108 | 259 |
| **Phá đỉnh/đáy hồi, không mẫu nến (tin THEO DÕI)** | −0.149 | +0.073 | −0.135 | +0.062 | −0.052 ± 0.048 | 1105 |
| ...LONG | −0.198 | −0.038 | −0.267 | +0.072 | −0.159 ± 0.068 | 408 |
| ...SHORT | −0.119 | +0.126 | −0.028 | +0.059 | +0.010 ± 0.066 | 697 |

- Không làm luật tệ hơn, chưa chứng minh có lãi; dấu đổi giữa các giai đoạn. Xem lệnh live ở nhóm `+after_pause` của `by_zone_type`.
- Cách 1 nến **kèm** phá đỉnh hồi không tốt hơn: −0.068 ± 0.109 (130 lệnh); LONG −0.388 ± 0.142 (51 lệnh, nhóm nhỏ, chọn sau khi xem số).
- Chờ hồi thay vì vào ngay (130 lệnh trên, chờ tối đa 6h): vào ngay −0.068; chờ 38% −0.045 (khớp 90%); 50% −0.067 (84%); 62% −0.056 (75%).
  Không khác rõ. Vì vậy vùng chờ chỉ là gợi ý trong tin, entry vẫn là giá live.
- "Nến thân ≥ 1 ATR đóng vượt đỉnh 3 nến trước" làm mẫu nến: −0.045 ± 0.077, không dùng.
