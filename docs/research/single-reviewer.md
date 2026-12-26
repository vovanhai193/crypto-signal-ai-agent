# Reviewer một người: lần chạy thử 24/12/2026

Thiết kế: [`2026-12-23-single-reviewer-design.md`](../superpowers/specs/2026-12-23-single-reviewer-design.md). Script:
`scripts/research/reviewer_replay.py` (đã xoá 27/12/2026, thay bằng [`evaluation/`](../../evaluation/README.md)), trên signal live đã đóng, nến cắt tại lúc phát tín hiệu.

**Chưa kết luận được reviewer có ích hay không.** Chỉ mới chọn model và sửa một lỗi thiết kế.

## Lần 1: 19 lệnh, bản prompt đầu

| Model | Chi phí/review | Thời gian | Bị trả lại | Nộp được | THẬN TRỌNG | Đứng ngoài |
|---|---|---|---|---|---|---|
| gpt-6-luna, effort low | $0.0034 | 8s | 1 | 19/19 | 18 | 18 |
| gpt-6-luna, effort high | $0.0051 | 29s | 0 | 19/19 | 19 | 18 |
| deepseek-v4.1-flash, effort low | $0.0072 | 25s | 3 | 19/19 | 18 | 17 |

Một lượt `claude-haiku-4.5` chạy nhầm ($0.084/review, tổng ~$1.6) cũng cho 18/19 THẬN TRỌNG. `claude-haiku-5.5` không có số liệu.

Reviewer luôn đòi "chờ đóng nến rồi retest", nên kết luận không phân biệt lệnh nào. Sửa (theo cách trả lời, không theo lãi/lỗ): luôn phải nêu
`lean` + `conviction`; `CAUTION` chỉ khi hai bên ngang nhau và phải ghi điều cần chờ.

## Lần 2: 1 lệnh, bản prompt hiện tại

#58 HYPE LONG (breakout, thua −1.04R): đứng ngoài, nghiêng LONG 3/5; kết luận PHẢN ĐỐI vì entry 68.05 sát dưới cản 68.37. $0.005.

Trader chọn dừng thử để tiết kiệm. Chưa biết: bản hiện tại có phản đối quá nhiều không, chạy lại có cho cùng kết luận không.

## 22 review live của bản 2 (24–26/12/2026) và bản 3

Chọn đứng ngoài 22/22 lần; độ chắc chỉ toàn 2 hoặc 3; câu về SL không lần nào được trả lời ở phần đọc chart. Đã đóng 15 lệnh: PHẢN ĐỐI 9 lệnh trung bình
−0.53R, ỦNG HỘ 5 lệnh −0.36R (quá ít để kết luận). 4 trong 9 lệnh thua đã đi đúng hướng khoảng 1R trước khi quay về SL.

Bản 3 (26/12/2026): luôn viết lệnh cho phía nghiêng về, chốt kiểu thị trường và hai mức cản gần nhất, thấy kế hoạch quản lý lệnh, đoán % chạm TP1 thay
cho độ chắc. **Đếm lại từ đầu.** Chưa có số liệu cho thấy bản 3 đoán đúng hơn.

## Xem lại sau ~30 lệnh live

`GET /stats` hoặc tab `Review Read`: CONFIRM có hơn REJECT không; `*_same` có hơn `*_opposite` không; có kết luận nào chiếm > 80% không.
