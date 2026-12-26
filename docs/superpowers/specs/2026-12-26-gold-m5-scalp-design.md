# Scalping vàng khung M5 — plan (26/12/2026)

Trạng thái: **dừng ở bước 2** (26/12/2026). Trader sẽ trade vàng trên sàn forex, nên phí không còn là rào cản, nhưng luật A và cả 6 ý tưởng khác
trượt trên giá spot 2010–2025: [`docs/research/gold-m5-scalp.md`](../../research/gold-m5-scalp.md). Chưa có code. Thay cho [`2026-12-26-gold-design.md`](./2026-12-26-gold-design.md)
(3 chiến lược crypto chạy trên vàng). Hướng thay thế: [`2026-12-26-gold-watch-mt5-design.md`](./2026-12-26-gold-watch-mt5-design.md).

## Mục tiêu

- Một chiến lược riêng, khung M5, chỉ cho `XAU/USDT:USDT`. Không chạy 3 chiến lược crypto trên vàng.
- Viết theo kiểu "chiến lược + danh sách cặp + ngưỡng từng cặp", để thêm BTC chỉ là thêm config. BTC phải tự qua cổng riêng.
- Vẫn chỉ phát tín hiệu, không đặt lệnh, không API key. Không tin tức, DXY, lợi suất.

## Đã đo (XAU và BTC M5, 11/12/2025 → 26/12/2026, script tạm)

Vào ở giá mở nến kế, SL xét trước, 1 lệnh mở mỗi lúc, phiên London → 16h New York. R **trước phí**, ± sai số theo ngày.

**Phí là vấn đề chính.** ATR M5 của vàng trung vị 0.11% giá; SL kiểu scalp khoảng 0.2%. Phí taker hai chiều 0.1% vì thế ăn ~0.5–0.6R mỗi lệnh.

| Ý tưởng, TP 2R, giữ 4h, SL ≥ 0.3% | XAU, trước phí | XAU, sau phí 0.1% | BTC, trước phí |
|---|---|---|---|
| Hồi về EMA20/VWAP theo xu hướng M15 | **+0.051 ± 0.040** | −0.25 | +0.036 ± 0.038 |
| Phá vỡ M5 có volume | −0.028 ± 0.065 | −0.33 | 0.000 ± 0.056 |
| Phá biên mở phiên London / NY 8:20 / NY 9:30 | −0.073 / −0.039 / −0.038 | −0.27 đến −0.36 | +0.136 / −0.080 / +0.030 |
| Đánh ngược khi giá lệch 2 độ lệch chuẩn khỏi VWAP | −0.057 ± 0.064 | −0.36 | −0.067 ± 0.081 |
| Quét đỉnh/đáy phiên Á, ngày trước rồi đóng lại | −0.191 ± 0.065 | −0.50 | −0.025 ± 0.071 |
| Vào ngẫu nhiên | −0.027 ± 0.031 | | −0.057 ± 0.028 |

Ý tưởng đầu, chỉ 19h–24h giờ VN:

| XAU | Lệnh/tuần | Trước phí (nửa đầu / nửa sau) | Phí 0.10% | 0.07% | 0.04% | 0.01% | Phí hoà vốn |
|---|---|---|---|---|---|---|---|
| SL ≥ 0.3%, TP 2R, 4h | 8.8 | +0.117 ± 0.060 (+0.10 / +0.14) | −0.18 | −0.09 | 0.00 | +0.09 | 0.040% |
| **SL ≥ 0.5%, TP 2R, 4h** | 7.2 | +0.129 ± 0.057 (+0.12 / +0.14) | −0.06 | −0.01 | +0.05 | +0.11 | 0.067% |
| SL ≥ 0.5%, TP 3R, 8h | 6.4 | +0.103 ± 0.070 (+0.05 / +0.16) | −0.09 | −0.03 | +0.03 | +0.08 | 0.053% |

- BTC cùng luật (SL ≥ 0.5%, TP 2R): +0.026 ± 0.062, nửa sau −0.05. **Chưa có cơ sở để mở rộng sang BTC.**
- Chọn từ 7 ý tưởng và 12 biến thể trên cùng một năm: là gợi ý, **không phải bằng chứng**. Chưa tính trượt giá và funding.

## Các cách làm

- **A. Hồi về EMA20/VWAP, SL ≥ 0.5%, giờ Mỹ (đề xuất).** Ý tưởng duy nhất dương ở cả hai nửa năm. Đổi lại: giống intraday hơn scalp (giữ tới 4 giờ,
  ~7 lệnh/tuần) và chỉ sống được khi phí thấp.
- **B. Scalp chặt (SL 0.15–0.2%, giữ dưới 1 giờ).** Đúng cảm giác scalp. Trên Binance với phí thường thì lỗ chắc vì phí 0.5R/lệnh.
- **C. Phá biên mở phiên.** Dễ hiểu, phổ biến; trên XAU năm nay âm ngay cả trước phí. Để dành thử cho BTC (London +0.136 ± 0.073).

## Chiến lược (cách A), LONG; SHORT ngược lại

1. **Bối cảnh:** vàng đang mở cửa, 19h–24h VN; M15 đã đóng có giá > EMA20 > EMA50; giá M5 trên VWAP ngày (tính từ 18h New York).
2. **Hồi:** 1 trong 3 nến M5 gần nhất chạm EMA20 M5 hoặc VWAP.
3. **Xác nhận:** nến M5 đóng xanh, trên EMA20 và vượt đỉnh nến trước. Vào ở giá hiện tại.
4. **SL:** dưới đáy 3 nến − 0.2 ATR M5, tối thiểu 0.5% giá; quá 1.5% thì bỏ.
5. **TP:** đóng hết ở 2R. Hết 4 giờ thì đóng theo giá.
6. Một lệnh vàng mở mỗi lúc.

## Kế hoạch, mỗi bước là một cổng

1. **Chốt phí và nơi trade.** Phí thật mỗi vòng ≥ 0.067% thì dừng ở đây.
2. **Kiểm trên dữ liệu chưa nhìn:** XAUUSD spot M5 các năm trước 12/2025, luật trên giữ nguyên. Đạt khi: ≥ 300 lệnh; R sau phí thật > 0 trên toàn kỳ
   **và** ở cả hai nửa. Commit tiêu chí trước khi chạy. Không đạt thì dừng, không chỉnh ngưỡng trên dữ liệu đó.
   Lưu ý: spot chỉ có tick volume nên VWAP khác một chút; trước tiên phải khớp spot với XAU Binance ở phần trùng thời gian.
3. **Code** (nhánh `feat/gold-m5-scalp`):
   - `toolkit/scalp.py`: fact + `checks`, dùng chung cho live và replay; `toolkit/market_hours.py`: giờ mở cửa theo New York.
   - Method `m5-scalp`: thêm `symbols` (chỉ quét các cặp này) và khối ngưỡng theo từng cặp; không quét danh sách top volume.
   - **Không gọi LLM.** Nến M5 mà AI mất hơn 1 phút thì giá đã chạy. Code tự gửi `POST /signals`; Reviewer bỏ qua method này.
   - Cron mỗi 5 phút, khoá và log riêng. Guardrail của service giữ nguyên; thêm mã `market_closed`.
   - Tracker chấm method này trên nến 5m (mặc định đang 15m, dễ gặp nến chạm cả SL lẫn TP).
   - Phí riêng theo method để `net_r` đúng. Desk đếm vàng riêng (tương quan H1 với BTC 0.27).
   - `SKILL.md` vẫn viết, để mô tả luật cho người đọc.
4. **Chạy shadow + tin THEO DÕI** (dùng lại `shadow_watch`), khoảng 50 lệnh đóng (~7 tuần).
5. **Bật live** chỉ khi `net_r` > 0 và trader đồng ý.
6. **BTC:** thêm vào `symbols` với ngưỡng riêng, sau khi qua bước 2 bằng dữ liệu BTC. Có thể sẽ cần luật khác (cách C).

## Cần trader trả lời

- Trade vàng ở đâu và phí thật mỗi vòng là bao nhiêu? (quyết định bước 1)
- Chấp nhận SL ≥ 0.5% và giữ tới 4 giờ không, hay bắt buộc phải vào ra nhanh?
