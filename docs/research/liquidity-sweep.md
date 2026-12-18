# Liquidity sweep: research và replay cơ học (19/12/2026)

**Kết luận: replay chưa thấy lợi thế sau phí.** Bản đảo chiều (ý tưởng gốc của SKILL) lỗ ở mọi biến
thể. Bản đi theo cú quét có lãi trên dev nhưng không giữ được trên validation. Chưa có luật nào qua cổng
nên holdout 2026-07 → 12 không dùng cho cổng; sau đó (mục 4) nó được mở **một lần** để kiểm giả
thuyết về tốc độ CHoCH.

**Mổ xẻ lệnh thua (mục 4):** lệnh thua chủ yếu vì **sai từ đầu** (cú quét thật ra là breakout), không
phải vì bị quét SL. Dấu hiệu dùng được: CHoCH đến quá nhanh thì xấu, và nến M15 đóng lại vượt pool
nghĩa là setup đã hỏng.

Phương pháp vẫn được triển khai, nhưng ở chế độ `shadow` (không Telegram, không chiếm trần). Phần
order flow, OI, order book và phán đoán của agent không replay được; forward shadow là cách duy nhất
để đo những phần đó.

## Nguồn (bước 0)

| Ý tưởng / bằng chứng | Nguồn | Kiểm được bằng nến? |
|---|---|---|
| Stop-loss gom ngay sau mức tròn/đỉnh-đáy. Khi bị chạm, chúng **đẩy giá đi tiếp**. Take-profit gom đúng tại mức và làm giá đảo chiều. Tác động kéo dài vài giờ, không kéo dài vài ngày | Osler 2003, *J. Finance* 58(5); NY Fed Staff Report 125, 150 | Có (gián tiếp) |
| Sweep + đóng lại trong vùng trên crypto 1H–1D, 4 659 setup, phí 0.12%: winrate trung vị 47%; chỉ 7/28 cặp coin/khung dương; BTC 4H −0.24R, BTC 1H −0.25R; độ sâu râu gần như không ảnh hưởng | botsfolio.com/learn/liquidity-sweep (11/2026) | Có |
| Liquidity-sweep reversal NQ 2010–2019, 3 179 lệnh: profit factor 1.02, t < 1 ở mọi giai đoạn. "Pattern có thật nhưng không trả nổi phí" | ripbacktest.com (LSR-NQ) | Có |
| Repo SFP mã nguồn mở trên BTC/ETH perp: holdout −0.388R/lệnh, 966 lệnh (theo kết quả tìm kiếm; repo đã 404, chưa kiểm chứng) | github.com/accomplish999/swing-failure | — |
| "78% đảo chiều sau 2 SFP", "winrate 70–80%": không có cỡ mẫu, không trừ phí | blog/marketing | Bỏ qua |
| Taker-buy volume, OI, order book, funding quanh cú quét | SKILL.md | Không có trong dữ liệu 15m hiện có. Chỉ đo được ở forward |

## Thiết lập replay

- Code: `scripts/research/liquidity_sweep.py`, dùng chung `toolkit/liquidity.py` với snapshot live.
- Dữ liệu: 62 coin, nến 15m Binance USDT-M (`data/research/hist/raw`), H1/H4 gộp từ đó.
- Chia dữ liệu, chốt trước khi chạy: **dev** 2024-07 → 2025-06, **validation** 2025-07 → 2026-06,
  **holdout** `data/research/recent` 2026-07 → 12, chỉ được xem 1 lần.
- Pool = đỉnh/đáy H4 swing ±5, chỉ dùng được sau khi đủ 5 nến bên phải đã đóng. Pool chết khi có nến
  H1 **đóng** vượt qua, hoặc sau 60 nến H4.
- Cú quét = nến H1 có râu vượt pool và đóng lại bên trong. Có cột số lần quét, độ sâu râu theo ATR H1,
  số đỉnh bằng nhau.
- Chỉ lấy coin có ATR% H4 trong 0.8–8 (giống screener). Phí 0.1% notional cho cả vòng. Quản lý lệnh
  như đang deploy: chốt 50% ở TP1, sau đó dời SL về entry. Sai số chuẩn gom theo ngày.

## 1. Ý tưởng cốt lõi: sau cú quét, giá có đảo chiều không?

Đo quãng giá đi **theo hướng đảo chiều**, tính bằng ATR H1, từ giá đóng của nến quét:

| | n | +4h | +8h | +24h |
|---|---|---|---|---|
| Dev, mọi cú quét | 8 276 | −0.144 ± 0.038 | −0.281 ± 0.064 | −0.540 ± 0.151 |
| Validation | 10 936 | −0.087 ± 0.045 | −0.175 ± 0.078 | −0.277 ± 0.181 |
| Đối chứng: nến H1 bất kỳ có râu trên ≥ 0.25 ATR, đóng ở nửa dưới (dev) | 222 627 | −0.035 | −0.036 | −0.042 |

Theo volume tương đối của nến quét (÷ trung vị 20 nến H1 trước) và cấu trúc H4 lúc quét, 8h:

| Nhóm | Dev | Validation |
|---|---|---|
| rel_volume ≤ 1 / 1–1.5 / 1.5–2.5 / > 2.5 | −0.33 / −0.22 / −0.21 / −0.36 | −0.23 / −0.13 / −0.24 / −0.13 |
| Cấu trúc H4 ngược hướng đảo chiều / range / thuận | −0.17 / **−0.35** / −0.27 | −0.19 / **−0.26** / −0.03 |

Không nhóm nào đảo chiều ở cả hai nửa dữ liệu. Bộ lọc `rel_volume ≥ 1.5` của SKILL nháp không giúp
gì, và `range` (bản nháp gọi là môi trường tốt nhất) lại là nhóm tệ nhất.

Phí ≈ 0.07 ATR. Kết quả **ngược với giả thuyết**: sau khi quét pool H4 rồi đóng lại bên trong, trung
bình giá **đi tiếp** qua pool, không đảo chiều. Cùng hình dạng nến nhưng không ở pool thì gần như
không có tác động, nên chính pool là thứ quan trọng. Điều này khớp với Osler: stop-loss bị chạm làm giá
đi tiếp. Lần quét đầu hay quét lặp, đỉnh bằng nhau, độ sâu râu: không nhóm nào đảo chiều được.

## 2. Luật vào lệnh đảo chiều (giống SKILL nháp)

Base: CHoCH M15 trong 4h sau nến quét, vào ở giá đóng nến M15 đó. SL = đỉnh cao nhất của cụm quét
+ 0.1 ATR H1. TP = pool đối diện trên H4 (TP1 ≥ 1R, TP2 ≥ 2R, bỏ TP > 10R). Giữ tối đa 24h, 1 lệnh mỗi pool.

| Biến thể | Dev R/lệnh | Validation R/lệnh |
|---|---|---|
| Base | −0.238 ± 0.044 (25/tuần) | −0.102 ± 0.049 |
| Vào ngay khi nến quét H1 đóng (không chờ M15) | −0.247 ± 0.039 | −0.153 ± 0.039 |
| Chỉ lần quét đầu / chỉ quét lặp | −0.242 / −0.238 | −0.096 / −0.031 |
| Đỉnh bằng nhau (touches ≥ 1) | −0.132 ± 0.112 (1.9/tuần) | −0.050 ± 0.124 |
| Râu ≥ 0.25 ATR / ≤ 0.5 ATR | −0.188 / −0.247 | −0.133 / −0.084 |
| TP cố định 2R / 3R | −0.218 / −0.224 | −0.102 / −0.081 |
| Swing ±3 / ±8 | −0.183 / −0.233 | −0.128 / −0.028 |
| Giữ 8h / 16h | −0.157 / −0.196 | −0.146 / −0.107 |
| SL đệm 0.3 ATR, sàn SL 0.4%, không quản lý lệnh, pool ≤ 30 H4, cửa sổ CHoCH 8 | −0.24 … −0.26 | −0.10 … −0.12 |

Không biến thể nào dương trên dev. Cổng đánh giá (R > 0 trên cả dev lẫn validation) **không đạt**.

## 3. Đi theo cú quét (giả thuyết mới, lấy từ mục 1)

Vào lệnh theo hướng cú quét, ngay giá đóng của nến quét. SL 1 ATR H1, một TP 2R, giữ 16h, mỗi lúc
chỉ 1 lệnh cho mỗi (coin, hướng). Chọn trên dev bằng luật "biến thể đơn giản nhất trong vòng 1 sai số
chuẩn so với biến thể tốt nhất", rồi đóng băng.

| | n | R/lệnh sau phí | gross | phí |
|---|---|---|---|---|
| Dev | 5 243 | **+0.100 ± 0.039** | +0.175 | 0.075 |
| Validation (chạy 1 lần) | 6 617 | **−0.017 ± 0.034** | +0.066 | 0.083 |

Validation không đạt: gross chỉ còn +0.07R, thấp hơn phí. Theo quý: dương 2024Q2 → 2025Q2, rồi dao
động quanh 0 (2025Q4 −0.11, 2026Q1 +0.12, 2026Q2 −0.04). Tác động có thật nhưng nhỏ và không ổn định,
cũng như kết quả NQ ở trên. Không triển khai luật này.

## 4. Lệnh thua vì đâu (19/12, sau khi đổi mục tiêu)

Người dùng đổi mục tiêu: scanner chỉ cần **tìm setup tiềm năng**, trader quyết định, entry/SL/TP là
tham khảo. Câu hỏi không còn là "có lợi thế không" mà là "lệnh thua vì đâu, cần sửa gì".

`scripts/research/sweep_anatomy.py`: cùng sự kiện và luật vào lệnh như mục 2 (CHoCH M15, SL sau râu
+ 0.1 ATR, TP pool H4 đối diện, quản lý lệnh như đang chạy, giữ 24h). Với mỗi lệnh, nhìn tiếp **3 ngày**
sau entry, bỏ qua SL, rồi chia lệnh thua thành:

| Nhóm | Dev | Val | Dev (swing 10) | Val (swing 10) |
|---|---|---|---|---|
| Số lệnh / R sau phí | 1 256 / −0.24 | 1 566 / −0.11 | 506 / −0.22 | 633 / −0.05 |
| Thắng | 33% | 37% | 33% | 36% |
| **C. Sai từ đầu**: chưa đi đúng 0.5R, chạm SL, không bao giờ tới TP1 | **28%** | **27%** | **33%** | **30%** |
| A. Bị quét SL, sau đó giá tới TP1 trong 3 ngày | 15% | 16% | 9% | 10% |
| D. Đi đúng 0.5–1R rồi chạm SL | 11% | 8% | 11% | 9% |
| B. Đi đúng ≥ 1R rồi chạm SL | 5% | 4% | 5% | 6% |
| E. Hết hạn khi đang lỗ | 6% | 7% | 8% | 7% |

- **Thua chủ yếu vì sai từ đầu.** Gần một nửa số lệnh chạm SL thuộc nhóm C. Sau SL, giá đi tiếp trung
  vị 4–5.5 ATR H1: cú "quét" là breakout thật.
- **"Bị quét SL rồi chạy đúng" là có**, nhưng giá vượt SL trung vị 1.1–2.0 ATR trước khi quay lại.
  Chỉ 17–34% nằm trong +0.5 ATR. Nới SL +0.5/+1 ATR: winrate tăng 4–8 điểm, R gần như không đổi.
- **Đi đúng rồi quay đầu** hiếm (4–6%). TP 1R hoặc chốt một nửa ở 1R nâng winrate lên 41–48%, R/lệnh
  thay đổi không đáng kể.
- **Lệnh chờ khi giá hồi về pool là tệ nhất** (winrate 8–11%, −0.24 đến −0.50R). Giá quay lại pool
  chính là breakout đang tiếp diễn. Thoát khi M15 đóng lại vượt pool: tốt hơn một chút ở cả 4 lát
  (−0.24→−0.20, −0.11→−0.09, −0.22→−0.19, −0.05→−0.03).
- **CHoCH đến quá nhanh**: nhóm ≤ 2 nến M15 tệ nhất ở cả 4 lát (−0.38, −0.27, −0.48, −0.31), nhóm C
  33–41%. Nhóm > 4 nến tốt hơn rõ.
- **SL < 1.25 ATR H1** tệ hơn ở cả 4 lát. TP1 > 4R thì nhóm C chiếm 35–43%.
- Không phân biệt được: độ sâu râu, quét lần đầu/lặp, đỉnh bằng nhau, volume, cấu trúc H4, hướng
  BTC 24h, phiên giao dịch, đà tăng vào pool. Kết quả đổi dấu giữa dev và validation.

**Kiểm holdout, 1 lần**: giả thuyết chốt trước khi chạy là "CHoCH > 4 nến tốt hơn ≤ 4 nến"
(`scripts/research/sweep_holdout_choch.py`, 40 coin, 2026-07 → 12):

| | Dev + Val | Holdout |
|---|---|---|
| CHoCH ≤ 4 nến | n 1 313, −0.265 ± 0.041, sai từ đầu 31% | n 218, −0.122 ± 0.084, sai từ đầu 26% |
| CHoCH > 4 nến | n 1 509, −0.079 ± 0.044, sai từ đầu 24% | n 225, −0.033 ± 0.093, sai từ đầu 20% |

Cùng chiều, nhưng chênh lệch trên holdout nằm trong sai số. Holdout đã dùng, không còn dữ liệu sạch.

## Hệ quả cho thiết kế

- SKILL (viết lại 19/12, lần 2) là **scanner cho trader**: setup đủ điều kiện kỹ thuật thì gửi, kèm
  `confidence` theo thống kê trên và **rủi ro chính** trong `reasons`.
  - CHoCH > 4 nến: +0.1. ≤ 2 nến: −0.1.
  - SL < 1.25 ATR: −0.1.
  - TP1 ≤ 1.5R: +0.05.
  - Order flow ±0.1 mỗi yếu tố, ghi rõ là chưa kiểm chứng.
- Snapshot thêm `choch.closed_back_beyond_pool`: có thì setup hỏng, không gửi. Trong `reasons`, gợi ý
  trader thoát sớm khi thấy dấu hiệu này.
- Không khuyên vào lệnh chờ ở retest. Không nới SL.
- Kiểm định trên dữ liệu thật: so R theo nhóm `confidence` của shadow/tín hiệu sau 4–6 tuần.

## Chạy lại

    uv run python -m scripts.research.liquidity_sweep core      # mục 1
    uv run python -m scripts.research.liquidity_sweep variants  # mục 2
    uv run python -m scripts.research.liquidity_sweep cont      # mục 3, dev
    uv run python -m scripts.research.liquidity_sweep check     # mục 3, luật đã chốt
    uv run python -m scripts.research.sweep_anatomy             # mục 4, lệnh thua vì đâu
