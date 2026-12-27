# Lệnh limit nên chờ khớp bao lâu (27/12/2026)

Câu hỏi của trader về lệnh tự nhập `/vao`. Trước đó `real.manual.pending_hours` = 24 giờ, chọn không có số liệu.

**Cách đo**: 64 coin, nến M15, 6/2024–6/2026. Giá đóng H1 vượt đỉnh H1 gần nhất (swing ±3) từ 0.2 đến 2 ATR (SHORT ngược lại), đặt limit ở mức
vừa phá hoặc sâu hơn 0.5 ATR, SL 1.5 ATR, TP 2R, giữ tối đa 7 ngày. TP chạm trước khi khớp thì bỏ. Phí maker/taker 0.02% / 0.05%, chưa tính
funding. SL xét trước TP. 55.863 setup.

| Trong các lệnh khớp được (tối đa 72 giờ), đã khớp trong | Limit ở mức vừa phá | Sâu hơn 0.5 ATR |
|---|---|---|
| 4 giờ | 82% | 63% |
| 8 giờ | 91% | 83% |
| 12 giờ | 95% | 92% |
| 24 giờ | 99% | 98% |

| R sau phí mỗi lệnh, theo hạn chờ | Ở mức vừa phá | Sâu hơn 0.5 ATR |
|---|---|---|
| 4 giờ | −0.007 ± 0.021 | −0.043 ± 0.021 |
| 12 giờ | −0.012 ± 0.020 | −0.032 ± 0.019 |
| 24 giờ | −0.014 ± 0.020 | −0.028 ± 0.019 |

- Khớp muộn không tệ hơn rõ rệt: ở mức vừa phá, khớp sau 1–4 giờ +0.02 đến +0.03R, sau 4–24 giờ −0.04 đến −0.06R, gần như trong sai số; limit
  sâu thì không thấy khác biệt. Hạn chờ không tạo ra lợi thế, chỉ để dọn lệnh cũ.
- **Chọn 12 giờ**: giữ được hơn 90% số lệnh sẽ khớp mà không để lệnh treo tới khi chart và review đã cũ.
- Chỉ đúng cho lệnh nhìn trên H1. Đây là phép đo một lần, script không giữ trong repo.
