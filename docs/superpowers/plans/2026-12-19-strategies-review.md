# Áp dụng `docs/strategies-review.md` (19/12/2026)

Yêu cầu: "đọc thật kỹ docs/strategies-review.md và áp dụng triệt để, implement, review và test cho
tới khi xong, sau đó replay". Làm trên branch `feat/strategies-review` (tách từ `feat/liquidity-sweep`).
Không push, không deploy.

## Nguyên tắc khi áp dụng

- Mọi ngưỡng của review vào `config/config.yaml`, không hardcode. Giá trị mặc định = số của review.
- `toolkit/` chỉ trả fact: điểm OB, điểm pool, từng điều kiện bắt buộc đạt/không đạt, điểm tin cậy
  theo bảng của review, cờ High-Q. Quyết định gửi hay bỏ nằm trong SKILL.md. Setup bị bỏ vẫn ghi
  shadow, để biết luật nào quá chặt.
- Quản lý lệnh mới (chốt nhiều phần, runner, dời SL lên entry + xR, thoát khi setup hỏng) được
  service chấm, không phải agent. Kế hoạch quản lý của mỗi lệnh được **lưu lúc tạo lệnh** (giá tuyệt
  đối), nên đổi config sau này không chấm lại lệnh cũ. Lệnh cũ (chưa có kế hoạch) giữ luật cũ.
- Guardrail chỉ được siết, không nới: `min_rr`, `min_rr_tp2` theo từng method.
- "Bảng Expectancy giả định" của review là ước tính, không phải số đo. Replay thay nó bằng số thật.

## Chỗ review chưa rõ hoặc tự mâu thuẫn: cách tôi chọn

| Chỗ | Review viết | Chọn |
|---|---|---|
| SL liquidity-sweep | mục 2: `max(0.4 ATR, 0.25 × râu)`; mục deep dive: `max(0.45 ATR, 0.3 × râu)` | deep dive (cụ thể hơn, viết sau) + cộng 0.3 ATR khi râu > 1.5 ATR |
| Dời SL liquidity-sweep | mục 2: 1.5R → entry + 0.2R; deep dive: 1.3R → entry + 0.15R | deep dive |
| TP liquidity-sweep | mục 2: TP1 = pool, bỏ nếu < 1.4R, thêm TP 1.8R; deep dive: TP1 = 1.6–1.8R cố định (40%), TP2 = pool nếu ≥ 2.4R | TP1 = 1.7R (40%), TP2 = pool đầu tiên ≥ 2.4R. Không có pool ≥ 2.4R: 1 TP tại pool gần nhất. Pool gần nhất < 1.4R: bỏ setup |
| Volume nến quét | bắt buộc ≥ 1.7×; bảng điểm +0.10 khi ≥ 1.8×; High-Q ≥ 2.0× | cả ba, đúng như viết |
| CHoCH | bắt buộc ≥ 5 nến; bảng điểm +0.12; High-Q ≥ 6 | cả ba (điểm +0.12 vì vậy luôn có) |
| Không đóng lại vượt pool | bảng: 3 nến M15 sau CHoCH; deep dive: 4 nến; High-Q: 4 nến sau entry | luật thoát lệnh: M15 đóng vượt pool trong 4 nến sau entry thì tracker đóng lệnh ở giá đóng đó. Trước entry: nến nào đã đóng vượt pool thì bỏ (như cũ) |
| TP trend-pullback | TP1 = 1.5R hoặc đỉnh volume cao gần hơn 2R; TP2 = swing H4 ≥ 2.8R; không có TP2: 70% ở 2R, 30% runner; chốt 40% TP1 / 40% 2.5R / 20% runner | có TP2: 40% TP1, 40% ở 2.5R, 20% chạy tới TP2 (trailing theo swing H1). Không có TP2: 1 TP ở 2R chốt 70%, 30% trailing theo swing H1 tới hết hạn |
| Đỉnh volume cao | không định nghĩa | swing LTF (±2 nến) có volume ≥ 1.3× trung vị 20 nến, RR từ `min_rr` tới < 2R |
| Điểm OB | bảng 5 tiêu chí "≥ 3/5", pseudo-code tính điểm "≥ 3.5" | pseudo-code (cụ thể hơn); bắt buộc ≥ 3.5, High-Q ≥ 4 |
| Phản ứng trend-pullback | "≥ 2/3" điều kiện, điều kiện thứ 4 (taker) tuỳ chọn | 3 điều kiện tính bằng nến; taker chỉ là fact khi có dữ liệu |
| Phiên | "London + New York overlap (khoảng 14:00–21:00 UTC+7)", "00:00–07:00 UTC+7 thanh khoản thấp" | giờ London+NY overlap thật là ~20:00–24:00 UTC+7; dùng giờ ghi trong review (theo UTC+7) như con số người dùng đọc, có trong config; replay đo từng khung giờ để kiểm |
| Funding & OI | không vào LONG khi funding > +0.05% và OI tăng mạnh; SHORT khi funding < −0.04% và OI tăng | "OI tăng mạnh" = OI 4h tăng ≥ 2% (ngưỡng đang dùng ở liquidity-sweep) |
| Breaker block | "biến thể riêng" | fact `breaker`: OB ngược chiều đã bị đóng xuyên qua, giá quay lại test từ phía kia |
| Pool PDH/PDL/PWH/PWL | +1.5 điểm, và "luật hiện tại bỏ sót pool chất lượng" | thêm đỉnh/đáy ngày và tuần trước làm pool, và cộng điểm khi swing H4 trùng chúng |
| POC | "nếu có" | volume profile 20 nến H4 dựng từ nến H1, POC trong 0.5 ATR H4 của pool |
| Lệnh chờ (conservative entry) | "đề xuất test" | chỉ trong replay; live vẫn vào ở giá đóng (tracker chưa có lệnh chờ) |

## Thứ tự làm

1. Quản lý lệnh tổng quát: `service/management.py`, config `method.methods.<tên>.management`, lưu
   vào lệnh, tracker, Telegram, Sheet, `GET /signals`. Replay dùng cùng lõi.
2. trend-pullback: điểm OB, breaker, chất lượng phản ứng, SL theo regime, TP mới, bộ lọc chung,
   kiểm tra bắt buộc, High-Q. Screener. SKILL.
3. liquidity-sweep: pool score, pool ngày/tuần, chất lượng cú quét, SL, TP, điểm, High-Q, thoát khi
   hỏng. SKILL.
4. Service: `quality_tier`, `invalidation_level`, `min_rr`/`min_rr_tp2` theo method, Telegram, Sheet
   (High-Q), `GET /stats` theo tier.
5. Replay A/B: luật cũ, từng thay đổi, toàn bộ, High-Q. Tải funding/taker/OI từ data.binance.vision
   cho phần order flow.
6. Tài liệu: CLAUDE.md, docs/api.md, research, trang HTML.
