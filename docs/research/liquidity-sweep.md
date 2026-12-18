# Liquidity sweep: research và replay cơ học (19/12/2026)

**Kết luận: replay chưa thấy lợi thế sau phí.** Bản đảo chiều (ý tưởng gốc của SKILL) lỗ ở mọi biến
thể. Bản đi theo cú quét có lãi trên dev nhưng không giữ được trên validation. Chưa có luật nào qua cổng
nên holdout 2026-07 → 12 **chưa bị mở**, vẫn còn nguyên cho lần kiểm sau.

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

## Hệ quả cho thiết kế

- Không có ngưỡng nào từ replay đủ tốt để đưa vào SKILL như một "luật có lợi thế". SKILL viết lại
  ngày 19/12 nói rõ: cú quét trơn có xu hướng đi tiếp, nên mặc định là không gửi. Chỉ gửi khi có ít
  nhất 2 bằng chứng order flow (hấp thụ taker, OI giảm, funding nghiêng ngược, order book, cạn lực).
  Các bộ lọc đo được bằng nến (volume, range, đỉnh bằng nhau) đã bị bỏ khỏi điều kiện vào lệnh.
- Setup có đủ entry/SL/TP nhưng thiếu order flow được ghi shadow `no_order_flow_confluence`. So nhóm
  này với nhóm agent gửi (`method_shadow_mode`) là phép thử trực tiếp cho giả thuyết order flow.
- Phương pháp chạy `mode: shadow`. Sau ~4–6 tuần: so R/lệnh shadow theo `skip_reason` và theo yếu tố
  tầng 2 với các con số replay ở trên (−0.1 tới −0.24R). Chỉ khi phần agent thêm vào làm kết quả tốt
  hơn rõ ràng mới bàn tới chuyện bật `live`.
- Holdout 2026-07 → 12 vẫn còn nguyên.

## Chạy lại

    uv run python -m scripts.research.liquidity_sweep core      # mục 1
    uv run python -m scripts.research.liquidity_sweep variants  # mục 2
    uv run python -m scripts.research.liquidity_sweep cont      # mục 3, dev
    uv run python -m scripts.research.liquidity_sweep check     # mục 3, luật đã chốt
