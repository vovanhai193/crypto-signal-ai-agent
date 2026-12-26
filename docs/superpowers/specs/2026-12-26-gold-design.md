# Trade vàng với bộ ngưỡng riêng — thiết kế (26/12/2026)

> **Đã được thay** bằng [`2026-12-26-gold-m5-scalp-design.md`](./2026-12-26-gold-m5-scalp-design.md): trader chỉ muốn một chiến lược scalping M5 riêng.

Trạng thái cũ: **để làm sau** (trader quyết định 26/12/2026). Chưa có code nào được viết; hai câu ở mục "Cần xác nhận" còn mở.

## Mục tiêu

- Phát tín hiệu cho `XAU/USDT:USDT` (perp vàng của Binance) bằng 3 chiến lược đang có.
- Vàng có bộ ngưỡng riêng; crypto chạy y như cũ.
- Vẫn chỉ phát tín hiệu, không đặt lệnh, không cần API key.

"Chỉ số riêng" được hiểu là **ngưỡng riêng**, không phải chỉ báo mới. Không làm: DXY, lợi suất trái phiếu, tin tức
(CPI, FOMC, NFP), bạc/dầu, nguồn dữ liệu ngoài Binance, chiến lược mới chỉ cho vàng.

## Số đo làm căn cứ

XAU từ 11/12/2025 (54 tuần). PAXG (token vàng) từ 28/3/2025 dùng để đối chiếu.

| | Vàng | Crypto đang dùng |
|---|---|---|
| ATR H1 / giá | trung vị 0.34%; 90% số giờ trong 0.08–0.72% | cần ≥ 0.8% (vàng đạt 3.7% số giờ) |
| ATR H4 / giá | trung vị 0.67%; 10–90%: 0.45–1.11% | cần ≥ 0.8% ở sweep (vàng đạt 27%) |
| Biên độ nến H1 cuối tuần | 0.125% so với 0.452% ngày thường | |
| Giờ mạnh nhất (VN) | 19h–23h, và 8h | phiên ưu tiên 14h–21h |
| Tương quan H1 với BTC | 0.27 | ETH–BTC 0.89 |
| Funding (mỗi 4h), 5–95% | −0.003% đến +0.024% | ngưỡng −0.04% / +0.05% |

### Replay

Chạy bằng code live, vào ở giá đóng nến, phí 0.1% hai chiều, ATR H1 0.2–1.5%, chỉ giờ vàng mở cửa. ± là sai số chuẩn.

| XAU | Lệnh | Mỗi tuần | R trước phí | R sau phí |
|---|---|---|---|---|
| liquidity-sweep | 55 | 1.0 | +0.08 | −0.05 ± 0.14 |
| breakout-volume | 40 | 0.7 | +0.19 | +0.07 ± 0.22 |
| trend-pullback | 16 | 0.3 | +0.12 | −0.02 ± 0.23 |
| **Tổng** | **111** | **~2** | | **0.00 ± 0.11** |

- **Chưa thấy lợi thế: hoà vốn sau phí.** Trên PAXG, sweep âm rõ (−0.26 ± 0.10R, 88 lệnh), trend −0.34 ± 0.22R,
  breakout −0.07 ± 0.16R. PAXG ít thanh khoản nên volume kém tin cậy hơn.
- **Vào lệnh lúc vàng đóng cửa rất tệ:** phí khoảng 0.3–0.5R ở trend và sweep vì SL quá hẹp.
- **Đòi ATR ≥ 0.35%:** sweep và breakout tốt hơn ở cả XAU và PAXG, nhưng trend trên XAU xấu đi và số lệnh ít.
  Vì vậy chỉ làm dòng cảnh báo, không chặn.
- **Bỏ nến xác nhận ở trend** tăng từ 16 lên 71 lệnh nhưng còn −0.43 ± 0.12R. Giữ điều kiện này.
- Chưa có: dữ liệu OI, độ trượt giá, funding, luật cú quét cuối tuần. Các ngưỡng được chọn trên chính dữ liệu này, nên
  bảng là mô tả, không phải bằng chứng.

## Các cách làm

- **A. Hồ sơ theo tài sản (đề xuất).** Config có khối `instruments`, mỗi hồ sơ ghi đè vài ngưỡng cho vài cặp. Cùng chiến
  lược, cùng code. Thêm bạc sau này chỉ là thêm config. Đổi lại: mọi chỗ đọc ngưỡng phải lấy config theo cặp.
- **B. Chiến lược riêng cho vàng** (`gold-breakout`...). Tách thống kê sẵn, nhưng nhân đôi SKILL, cron, trần lệnh.
- **C. Chạy một hệ thống thứ hai.** Tách hẳn, nhưng hai DB, hai bot, và trần rủi ro không còn chung.

## Logic

### 1. Hồ sơ vàng

```yaml
instruments:
  gold:
    label: VÀNG
    symbols: [XAU/USDT:USDT]
    market_hours: comex          # bỏ trống = 24/7
    btc_context: false
    desk_group: gold
    low_atr_warn_pct: 0.35
    overrides:
      screener: { min_atr_pct: 0.2, max_atr_pct: 1.5 }
      filters:
        atr_pct_h1: [0.2, 1.5]
        session_prime_utc7: [19, 23]
        session_thin_utc7: [3, 6]
        funding_long_max: 0.00025
        funding_short_min: -0.0002
      risk: { max_price_drift_pct: 0.5 }
```

`cfg.for_symbol(symbol)` trả về config đã ghi đè; cặp không có hồ sơ nhận lại đúng config gốc. Ghi đè được kiểm lúc load:
khoá lạ, hoặc nới lỏng guardrail `risk`, thì báo `ConfigError`. Chỉ được ghi đè `screener`, `filters`, `setup_geometry`,
`liquidity`, `breakout`, `risk`, `costs`.

Vì sao các số này:
- **ATR 0.2–1.5%:** bỏ giờ chết, giữ phần lớn giờ có sóng. Sweep so cùng khoảng này với ATR H4 nên gần như luôn qua.
- **Funding:** một nửa ngưỡng crypto, vì vàng thu mỗi 4h thay vì 8h.
- **Trần lệch giá 0.5%:** 1.5% là hơn 4 ATR H1 của vàng. Ngưỡng chính 0.25 ATR giữ nguyên.
- **Giữ nguyên** SL, TP, volume, thân nến, OB, Fibo, số nến: chúng đã đo bằng ATR hoặc R nên tự co theo vàng. Chỉnh riêng
  trên 16–55 lệnh là khớp vào nhiễu.

### 2. Giờ mở cửa

Đóng: 17h thứ Sáu → 18h Chủ Nhật, và 17h–18h mỗi ngày, theo giờ New York (tự xử lý giờ mùa hè). Giờ VN là khoảng 4–5h sáng
thứ Bảy đến 5–6h sáng thứ Hai.

- Screener bỏ qua vàng khi đóng cửa: không gọi model, không tốn tiền.
- Service từ chối với mã `market_closed`, nên agent không thể lách.
- Lệnh đang mở vẫn được theo dõi, vì perp Binance chạy 24/7.
- Lệnh có thời hạn vắt qua cuối tuần: thêm dòng `⚠️ Vàng nghỉ cuối tuần sau Xh`.
- Luật "cú quét cuối tuần" của sweep giữ nguyên. Ngày lễ chưa xử lý riêng, chỉ dựa vào sàn ATR.

### 3. Danh sách quét

- Cặp có hồ sơ luôn được quét, và không bị cắt bởi `max_candidates_per_run`.
- Loại `PAXG` và `XAUT` khỏi danh sách crypto: đó cũng là vàng, sẽ thành lệnh trùng chạy bằng ngưỡng crypto.

### 4. Rủi ro và Desk

- Trần lệnh mở và 40 tín hiệu/tuần vẫn dùng chung.
- Luật "tối đa 2 lệnh cùng hướng trong 45 phút" đếm vàng riêng: luật này chống các coin cùng chạy theo BTC, mà vàng tương
  quan với BTC chỉ 0.27.

### 5. Agent và Reviewer

- Prompt của cặp có hồ sơ thêm một đoạn ngắn: đây là vàng, ngưỡng thật nằm trong snapshot, bỏ qua phần tương quan BTC.
- Các ngưỡng crypto ghi cứng trong SKILL (như 0.8–8% ở breakout) sửa thành "theo khoảng trong snapshot".
- Reviewer không nhận nến BTC và bỏ câu hỏi về BTC khi chấm vàng.

### 6. Hiển thị và đo

- Telegram: `📡 SCANNER · VÀNG`, thêm dòng `Phí ≈ 0.13R`, thêm ⚠️ khi ATR H1 < 0.35%.
- `GET /stats` có `by_asset`; tab `Summary`, `Shadow Summary` có cột `VÀNG`. Agent hỏi lịch sử vàng theo symbol như hiện nay.

```
📡 SCANNER · VÀNG
🔴 XAU SHORT · breakout-volume · 60%

Entry 3645.9
SL 3670.7 (+0.68%, −1R)
TP 3596.3 (−1.36%, +2R)
Phí ≈ 0.15R
⚠️ Vàng nghỉ cuối tuần sau 9h
```

## Kế hoạch

Làm trên nhánh `feat/gold`, mỗi bước có test và một commit.

1. **Hồ sơ:** `instruments`, `for_symbol`, kiểm lỗi khi load. Test: config của BTC không đổi một giá trị nào.
2. **Giờ mở cửa:** hàm thuần, test quanh 17h/18h New York và hai lần đổi giờ.
3. **Scanner:** nối `for_symbol` vào 3 screener, snapshot, bộ lọc trước, tin THEO DÕI; sửa danh sách quét và trần candidate.
4. **Service:** `validate`, Desk, `market_closed`, phí.
5. **Agent và Reviewer:** prompt, SKILL, bỏ BTC.
6. **Telegram, stats, Sheet.**
7. **Replay lại qua code mới:** `scripts/research/gold_replay.py` phải khớp bảng trên, trừ khác biệt giải thích được. Kết quả
   ghi vào `docs/research/gold.md`. So kết quả replay crypto trước và sau: phải giống hệt.
8. **Chạy thử:** toàn bộ test, `local_run XAU/USDT:USDT --dry-run` cho 3 chiến lược, cập nhật `CLAUDE.md`, `docs/api.md`.
9. **Deploy:** chỉ khi được đồng ý. Build container service trước, rồi agent.

Tắt vàng: đưa `XAU/USDT:USDT` vào `universe.exclude`.

## Xem lại

Sau khoảng 30 lệnh vàng đã đóng (chừng 15 tuần ở nhịp 2 lệnh/tuần), so `net_r` theo chiến lược và theo ATR trên/dưới 0.35%.

## Cần xác nhận

- **Chạy live hay shadow?** Đề xuất: cả 3 live, vì đang paper test và trader tự quyết từng lệnh. Muốn thận trọng thì để
  trend-pullback shadow riêng cho vàng; khi đó hồ sơ cần thêm `mode` theo chiến lược.
- **Phí vàng thật trên tài khoản:** đang giả định như crypto (0.02% / 0.05%), API công khai không cho biết.
