# Replay của bản rà soát chiến lược (19/12/2026)

Kiểm các đề xuất trong [`docs/strategies-review.md`](../strategies-review.md) bằng replay cơ học (không
LLM): `scripts/research/review_replay.py`. Fact lấy từ **chính code live** (`toolkit.market`,
`toolkit.sweep`, `toolkit.liquidity` trên khung cắt tại nến quyết định), lệnh chấm bằng
`service.management.walk_r` (lõi của tracker). Dữ liệu: 15m, 62 coin, 7/2024 → 6/2026; taker, funding,
OI lịch sử từ data.binance.vision (`scripts/research/fetch_orderflow.py`). Phí 0.1% notional khứ hồi.
Dev = trước 1/7/2025, validation = sau. Mỗi (coin, hướng) 1 lệnh mở một lúc (trend thêm chặn trùng
12h, sweep 1 lệnh mỗi pool). ± = sai số chuẩn gom theo ngày. Holdout 7–12/2026 đã dùng ngày 19/12 nên
**không** đọc lại.

Giới hạn: đây là phương pháp chạy **cơ học**, không có phán đoán của agent (chấm `confidence`, bỏ setup
xấu bằng mắt). Bảng ước lượng expectancy trong bản rà soát là giả định; dưới đây là số đo thật.

## liquidity-sweep (R/lệnh sau phí)

| Biến thể | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| Luật cũ (pool swing, SL +0.1 ATR, TP pool, quản lý cũ) | 25–30 | −0.226 ± 0.045 | −0.068 ± 0.051 |
| + SL/TP + quản lý mới | 25–30 | −0.213 ± 0.041 | −0.060 ± 0.047 |
| + thêm pool PDH/PWH (luật cũ) | 77–90 | −0.171 | −0.060 |
| SL/TP/quản lý mới, không lọc entry | 82–97 | −0.144 ± 0.034 | −0.060 ± 0.031 |
| … + CHoCH ≥ 5 + volume ≥ 1.7× | 21–27 | −0.074 ± 0.047 | −0.049 ± 0.043 |
| … + `confidence` ≥ 0.75 (thay cho mọi luật) | 13–14 | −0.099 ± 0.050 | +0.015 ± 0.047 |
| **Toàn bộ bản rà soát** (mọi điều kiện + conf ≥ 0.70) | **1.2** | +0.195 ± 0.159 | **−0.255 ± 0.139** |
| High-Q | 0.5 | +0.160 ± 0.217 | −0.476 ± 0.194 |
| Entry thận trọng (limit 50% thân nến CHoCH), không lọc | 52–62 | −0.157 | −0.072 |

Từng điều kiện riêng lẻ (luật cũ + 1 điều kiện): volume ≥ 1.7× (−0.118 / −0.032), CHoCH ≥ 5 (−0.146 /
−0.024), confidence ≥ 0.70 (−0.094 / −0.046) giúp; **điểm pool ≥ 2.5 (−0.262 / −0.094) và entry ≤ 1.8
ATR từ pool (−0.270 / −0.067) làm tệ hơn**; râu ≥ 0.35 ATR, khoảng tới pool ≥ 1.4R trung tính.
Fact: OI giảm ≥ 0.8% sau cú quét không khác nhóm chung; phiên 14–21h UTC+7 **tệ nhất** (−0.198 /
−0.096), 0–7h tốt nhất (−0.067 / −0.009) — ngược giả định của bản rà soát; ATR% H1 trong/ngoài khoảng
không khác.

## trend-pullback (R/lệnh sau phí)

| Biến thể | Lệnh/tuần | Dev | Validation |
|---|---|---|---|
| Luật đang chạy (SKILL 15/12, SL 0.5 ATR, TP cấu trúc, quản lý cũ) | 80–100 | −0.096 ± 0.040 | −0.055 ± 0.035 |
| + breaker block | 130–160 | −0.050 | −0.061 |
| + SL/TP mới | 80–97 | −0.084 | −0.043 |
| + quản lý mới (40/40/20, trailing) | 80–99 | −0.094 | −0.047 |
| + SL/TP + quản lý mới | 79–96 | −0.075 ± 0.041 | −0.038 ± 0.037 |
| … SL mới tới 3.5 ATR (bỏ trần 2.5 cũ) | 109–137 | −0.064 ± 0.038 | −0.036 ± 0.036 |
| **Toàn bộ bản rà soát** | **9–11** | −0.044 ± 0.086 | **−0.091 ± 0.069** |
| High-Q | 2–3 | +0.113 ± 0.176 | −0.094 ± 0.117 |

Từng điều kiện (luật cũ + 1 điều kiện): **điểm OB ≥ 3.5 làm tệ hơn** (−0.134 / −0.091); độ mạnh xu
hướng không giúp (−0.114 / −0.047); phản ứng ≥ 2/3 giúp nhẹ ở dev (−0.068 / −0.049); ATR% và
funding+OI gần như không đổi (lọc rất ít lệnh: OI đủ cho 100% sự kiện, "quá đông" chỉ 0.2%). Fact:
OB ≥ 4 điểm validation +0.054 nhưng dev −0.099 (không ổn định); breaker block −0.012 / −0.034.

Số lệnh/tuần ở đây là của luật cơ học (mỗi nến H1 đạt điều kiện là 1 setup); agent live gửi ít hơn
nhiều.

## Kết luận

1. **SL/TP + quản lý lệnh mới tốt hơn chút ở cả hai chiến lược, cả hai giai đoạn** (≈ +0.01–0.02R),
   nhỏ hơn sai số — giữ, vì không hại.
2. **Bộ lọc của bản rà soát không tạo lợi thế.** Áp đủ thì trend còn ~10 lệnh/tuần, sweep ~1 lệnh/tuần,
   và cả hai đều âm ở validation. Không bộ luật nào dương sau phí trên cả dev lẫn validation.
3. Vài luật **làm tệ hơn** trong replay: điểm OB ≥ 3.5, điểm pool ≥ 2.5, entry ≤ 1.8 ATR từ pool. Phiên
   "ưu tiên" 14–21h UTC+7 không tốt hơn.
4. Luật có ích nhất cho liquidity-sweep: CHoCH ≥ 5 nến + volume nến quét ≥ 1.7×; `confidence` code
   chấm xếp hạng đúng hướng (≥ 0.75 tốt nhất).

Chạy lại: `events sweep|trend` (cache từng coin ở `data/research/hist/review/parts/`), `days` +
`fetch_orderflow oi <csv>` để tải OI, rồi `report sweep|trend`.

## Bộ luật chốt (19/12/2026, theo quyết định của trader)

Giữ SL/TP + quản lý lệnh mới; **bỏ** 3 luật làm tệ hơn khỏi điều kiện bắt buộc (điểm OB ≥ 3.5, điểm
pool ≥ 2.5, entry ≤ 1.8 ATR từ pool — vẫn là fact trong snapshot). liquidity-sweep chỉ bắt buộc
CHoCH ≥ 5 nến + volume nến quét ≥ 1.7× + không đóng lại vượt pool + `confidence` ≥ 0.40; râu và khoảng
tới pool thành fact cho High-Q. SL tối đa 3.5 ATR cho cả hai.

| Bộ luật chốt | Lệnh/tuần | Dev | Validation | So với luật cũ |
|---|---|---|---|---|
| trend-pullback | 56–69 | −0.043 ± 0.054 | −0.011 ± 0.049 | −0.096 / −0.055 |
| liquidity-sweep | 17–22 | −0.098 ± 0.051 | −0.042 ± 0.049 | −0.226 / −0.068 |
| liquidity-sweep, High-Q | 0.4–0.5 | +0.162 | −0.446 | (mẫu quá nhỏ) |
| liquidity-sweep, + `confidence` ≥ 0.75 | 8 | −0.072 ± 0.063 | +0.005 ± 0.060 | (đúng mục tiêu 7–10/tuần) |

Cả hai tốt hơn luật cũ ở cả dev lẫn validation, vẫn chưa dương sau phí; số setup vẫn đủ cho scanner.

Các dòng `CHOSEN` nằm sẵn trong `report sweep|trend` (`scripts/research/review_replay.py`). OI đã tải
đủ cho mọi ngày có sự kiện (`days` → `fetch_orderflow oi data/research/hist/review/oi_days.csv`);
trend: "quá đông" (funding + OI 4h) chỉ gặp ở 0.2% sự kiện nên gần như không lọc gì. sweep: OI tăng ≥ 2%
sau cú quét tệ ở Validation (−0.185), OI giảm ≥ 0.8% chỉ nhỉnh hơn nhóm chung (−0.019 vs −0.060).
