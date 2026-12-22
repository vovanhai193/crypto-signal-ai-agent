# trend-pullback: có cần đóng qua EMA50 H1 không? (22/12/2026)

**Kết luận: giữ nguyên luật.** Không cách nào trong 5 cách nới lỏng tốt hơn luật đang chạy. EMA50 đúng là chậm
(entry xấu hơn ~0.6 ATR), nhưng phần chậm đó đổi lấy việc tránh được các nhịp hồi gãy luôn. Volume là điều kiện
có ích rõ hơn EMA50.

Xuất phát: STRK 22/12, sao mai ở nến 20h (giờ VN) tại OB H4, dưới EMA50; volume đủ ở nến 21h; đóng trên EMA50 ở nến
22h. Không nến nào đủ cả ba, nên không có tín hiệu.

Script `scripts/research/trend_ema50.py`: fact, SL/TP, quản lý lệnh từ code live (đối chiếu 150 mẫu với snapshot
live: khớp hết), phí 0.1%, 24h, chặn trùng 12h; ± = sai số chuẩn gom theo ngày. Không mô phỏng lọc funding/OI, dòng D1, LLM.
Các phương án và tiêu chí chốt trước khi chạy. `old` (7/2022–5/2024, 44 coin) chưa từng dùng để chỉnh trend-pullback.

| R/lệnh sau phí | dev 7/24–6/25 | val 7/25–6/26 | old 7/22–5/24 | rec 7–12/26 | gộp | lệnh |
|---|---|---|---|---|---|---|
| **Luật đang chạy** | −0.063 | +0.015 | −0.011 | +0.088 | **−0.010 ± 0.037** | 3138 |
| Cụm 3 nến (mẫu nến trước, volume/EMA50 sau) | −0.056 | −0.014 | −0.017 | +0.066 | −0.021 ± 0.032 | 4955 |
| + vào sớm tại OB H4, dưới EMA50 | −0.041 | −0.007 | −0.032 | +0.117 | −0.016 ± 0.035 | 3740 |
| Bỏ hẳn điều kiện EMA50 | −0.051 | −0.021 | −0.016 | +0.106 | −0.019 ± 0.033 | 4766 |
| Bỏ EMA50 + cụm 3 nến | −0.052 | −0.045 | −0.023 | +0.056 | −0.032 ± 0.029 | 6900 |
| Chỉ cần mẫu nến (không volume, không EMA50) | −0.083 | −0.024 | −0.102 | +0.026 | −0.063 ± 0.025 | 11695 |

Mẫu nến + volume khi giá còn **dưới** EMA50 (2021 setup): vào ngay hay chờ đóng qua EMA50 (tối đa 6 nến)?

| | R/setup | |
|---|---|---|
| Vào ngay | −0.031 ± 0.045 | |
| Chờ đóng qua EMA50, không có thì bỏ | +0.002 ± 0.021 | khớp 43%, trễ 2 nến, entry xấu hơn 0.59 ATR |
| Vào ngay, sau đó có đóng qua | +0.381 ± 0.058 | chỉ biết khi đã xảy ra |
| Vào ngay, không bao giờ đóng qua | −0.343 ± 0.051 | 57% số setup |

Lệnh thêm vào khi bỏ volume (đóng trên EMA50): −0.083 ± 0.027, âm rõ. Lệnh thêm vào tại OB H4 dưới EMA50: −0.045 ± 0.060,
đổi dấu giữa các giai đoạn. Đóng càng xa trên EMA50 (≥ 1 ATR) cũng không tốt hơn.

Đây cũng là replay đầu tiên của luật vùng + nến xác nhận (20/12): quanh hoà vốn, như luật 19/12 (−0.041 / −0.011).

## Tin "theo dõi" (`scripts/watch.py`)

STRK 20h còn bị loại vì lý do khác: nến H4 đã đóng (0.04604) dưới EMA20 H4 (0.0482). Vì vậy tin theo dõi nới điều kiện H4: EMA20 qua
EMA50 và giá còn đúng phía EMA50 H4. Mẫu nến tại vùng, dưới EMA50 H1, không cần volume; quy về 32 coin, chặn trùng 12h:

| Phạm vi | Tin/ngày (hist / old / rec) | R nếu vào ngay (hist / old / rec) | Đóng qua EMA50 H1 trong 6 nến |
|---|---|---|---|
| H4 như luật, mọi vùng | 2.3 / 1.9 / 2.4 | −0.058 / −0.054 / +0.068 | 50–55% |
| **Nới H4, chỉ OB H4 (đang dùng)** | 1.9 / 1.5 / 1.9 | −0.086 ± 0.044 / −0.075 ± 0.044 / +0.081 ± 0.099 | 30–34% |
| Nới H4, mọi vùng | 4.6 / 3.6 / 4.9 | −0.074 / −0.044 / +0.076 | 35–39% |

Tin để mở chart, không phải để vào lệnh.
