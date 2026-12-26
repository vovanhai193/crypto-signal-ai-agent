# Máy quét THEO DÕI vàng, giá từ MT5 — thiết kế (26/12/2026)

Trạng thái: **trader đã duyệt 26/12/2026, để làm sau**. Chưa có code. Khi làm: viết kế hoạch triển khai, bắt đầu từ bước 1 (thử đường truyền MT5).

## Vì sao

Trader scalping vàng trên sàn forex (MT5) theo 5 bước: xu hướng M15 → hồi về vùng → quét thanh khoản M5 → M1 xác nhận → SL theo cấu trúc.
Chạy máy móc, 5 bước này hoà vốn trước phí ([`gold-m5-scalp.md`](../../research/gold-m5-scalp.md) mục 3). Câu hỏi còn lại: **mắt trader có chọn được
lệnh tốt hơn máy không?** Máy quét tìm setup, trader chọn, hệ thống chấm cả tin được chọn lẫn tin bị bỏ.

**Phải có:** giá của chính sàn trader; tin tới trong ~15 giây sau khi nến M1 xác nhận đóng; mọi tin đều được chấm; thêm BTC sau này chỉ bằng config.

**Không làm:** đặt lệnh; tín hiệu vào lệnh; gọi AI; Reviewer; theo dõi lệnh thật của trader trên MT5; tin tức.

**Là thất bại nếu:** có đường nào từ hệ thống tới lệnh trên sàn; hoặc trader bấm nút sau khi đã thấy kết quả làm sai phép so sánh.

## Các cách lấy giá

| | Cách | Được | Mất |
|---|---|---|---|
| **A (chọn)** | EA nhỏ trong MT5 gửi nến M1 tới server qua HTTPS | Đúng giá và spread của sàn; chạy được cả trên VPS của MetaQuotes | Server mở cổng 443, cần tên miền |
| B | EA gửi vào `localhost`, đi qua đường hầm SSH tới server | Không mở cổng web | Máy chạy MT5 phải giữ đường hầm; không dùng được VPS của MetaQuotes |
| C | API giá vàng của bên thứ ba | Không cần MT5 mở | Không phải giá sàn của trader, sai yêu cầu |

Đã kiểm tài liệu MQL5: `WebRequest` tự chọn cổng 80/443 theo địa chỉ, chỉ chạy trong EA (không chạy trong indicator), và địa chỉ phải nằm trong danh sách
cho phép. **Chưa xác nhận:** EA gửi được dữ liệu khi MT5 đăng nhập bằng mật khẩu chỉ xem. Kiểm ở bước 1.

## Luồng

```
MT5 (EA GoldFeed) --nến M1 đã đóng + bid/ask, HTTPS--> Caddy (chỉ mở 1 đường dẫn) --> service
service: lưu nến -> chấm tin đang mở -> tìm setup -> lưu tin -> Telegram [Tôi vào] [Bỏ qua] -> bot -> service
```

### 1. EA `mt5/GoldFeed.mq5`

- Mỗi 5 giây xem có nến M1 mới đóng không; có thì gửi các nến đã đóng server chưa có. Server trả `last_ts`, EA gửi bù từ đó (tối đa 1.000 nến mỗi lần;
  lần đầu 10 ngày). Mất mạng thì lần sau tự bù.
- Gửi: tên symbol, nến (giờ server MT5, OHLC giá bid, tick volume, spread), bid/ask hiện tại, `TimeCurrent()`.
- Cài đặt: địa chỉ, token, symbol (mỗi sàn đặt tên khác nhau: `XAUUSD`, `XAUUSDm`, `GOLD`).
- **Không có hàm đặt lệnh nào** (`OrderSend`, `CTrade`): có test quét file. Khuyên đăng nhập MT5 này bằng **mật khẩu chỉ xem** (investor password).

### 2. Cổng nhận

- `POST /feed/mt5`, token riêng `FEED_TOKEN` trong `.env` (khác `SIGNAL_API_TOKEN`): lộ token này chỉ gửi được giá giả, không đọc được gì.
- Container `caddy` (TLS tự động). Chỉ chuyển tiếp đúng đường dẫn này, mọi đường khác trả 404; tối đa 1 MB mỗi yêu cầu. Cổng 8000 vẫn chỉ nghe localhost.
- Giờ sàn → UTC: service so `TimeCurrent()` với đồng hồ của mình lúc nhận, làm tròn 30 phút; không tin đồng hồ máy chạy MT5. Chỉ tính khi tick còn mới;
  chưa có độ lệch thì từ chối, EA gửi lại sau.
- Từ chối: nến trong tương lai, OHLC vô lý, symbol không có trong config, giá nhảy > 5% so với nến trước. Nến đã lưu không bao giờ bị ghi đè.

### 3. Dữ liệu (hai bảng mới trong `signals.db`)

- `feed_bars` (symbol, ts UTC, OHLC, volume, spread): giữ mãi (~370 nghìn dòng/năm). Đây cũng là dữ liệu sạch để kiểm luật mới về sau.
- `scalp_watches`: hướng, mức bị quét, đáy/đỉnh quét, giá vào giả định, SL, spread, các fact ✅/➖ (JSON), `rule_version`, lựa chọn + giờ bấm, kết quả R,
  MFE/MAE, lý do đóng, id tin Telegram. Tách hẳn khỏi `signals`: không chiếm trần, không vào `GET /stats`, Desk không đếm.

### 4. Tìm setup: `toolkit/scalp.py`

Chuyển luật đã đo từ `scripts/research/gold_sweep_pullback.py` sang đây; script nghiên cứu gọi lại hàm này, có test hai bên ra cùng kết quả.

| Bước | Luật | Bắt buộc |
|---|---|---|
| Xu hướng M15 | EMA20 trên EMA50, EMA50 cao hơn 8 nến trước | Có |
| Quét M5 | Thủng đáy M5 còn nguyên (≤ 3 giờ), sâu ≤ 1.5 ATR, đóng lại phía trên trong 3 nến | Có |
| Xác nhận M1 | Trong 30 phút, chưa thủng đáy quét, nến M1 đóng qua đỉnh M1 gần nhất | Có |
| Vùng hồi | Fibo 0.382–0.786 và gần EMA M15 hoặc đỉnh cũ đã phá | Không, chỉ là dòng ✅/➖ |
| Giờ | 14h–24h VN | Có |
| SL | Dưới đáy quét 0.1 ATR M5, tối thiểu 0.15% giá, quá 1% thì bỏ | Có |

SHORT ngược lại. Mỗi symbol 1 tin mở mỗi lúc, giống lúc đo. Chỉ gửi khi nến xác nhận đóng chưa quá 2 phút: dữ liệu gửi bù không bao giờ sinh tin cũ.
Ước tính 8–9 tin/tuần theo dữ liệu 2010–2018; thực tế trên sàn của trader có thể khác.

### 5. Tin Telegram

```
👀 THEO DÕI · VÀNG LONG
Chưa phải tín hiệu vào lệnh

Giá 3646.45 (spread 0.25$)
✅ M15 đang tăng
✅ M5 quét đáy 3641.90, xuống 3639.60 rồi đóng lại phía trên
✅ M1 đã phá đỉnh gần nhất 3645.80
➖ Chưa về vùng hồi đẹp (mới hồi 29%)

SL theo cấu trúc: 3639.20 (cách 7.25$)
Spread = 0.03R
Bỏ theo dõi: giá thủng 3639.60

[ Tôi vào ]  [ Bỏ qua ]
```

- Spread > 0.1R thì dòng spread thành ⚠️.
- Nút chỉ nhận trong **15 phút** và khi tin chưa đóng; muộn hơn thì bot báo "quá giờ, không tính". Đổi ý trong 15 phút được. Không bấm = "không trả lời".
- Nút chỉ **ghi lựa chọn**, không tạo lệnh real (theo dõi lệnh real đang dùng giá Binance).
- Khi đóng: chỉ trả lời những tin trader đã chọn "Tôi vào", 1 dòng kết quả R.

### 6. Chấm điểm

- Vào giả định ở ask (LONG) hoặc bid (SHORT) lúc gửi tin. Thoát: SL, TP 2R hoặc hết 4 giờ; chấm trên nến M1; trong 1 nến SL xét trước.
- Nến MT5 là giá bid nên lệnh SHORT xét chạm ở giá cộng spread: **R đã gồm spread**. Commission khai riêng trong config (mặc định 0, trader điền).
- Thiếu nến khi tin đang mở: chờ gửi bù rồi mới chấm. Quá 24 giờ vẫn thiếu thì ghi `NO_DATA`, không tính vào thống kê.

### 7. Xem kết quả

Tab `Vàng` trên Sheet: danh sách tin, và bảng so **Tôi vào / Bỏ qua / Không trả lời** (số tin, tỉ lệ thắng, R trung bình ± sai số), cùng bảng theo vùng hồi ✅/➖.

**50 tin chỉ đủ để xem sơ bộ.** Với 25 tin mỗi nhóm, sai số của chênh lệch khoảng 0.4R, nên chỉ thấy được khác biệt rất lớn (~0.8R). Muốn thấy khác biệt
0.4R cần khoảng 200 tin (~6 tháng). Không đổi luật giữa chừng; đổi thì tăng `rule_version` và đếm lại.

### 8. Khi mất dữ liệu

Cron mỗi 5 phút: thị trường mở (18h Chủ nhật → 17h thứ Sáu, nghỉ 17h–18h hằng ngày, giờ New York) mà 10 phút không có nến → 1 tin "MT5 ngừng gửi giá"; có lại →
1 tin. Ngày lễ có thể báo nhầm, chấp nhận.

## Config

```yaml
scalp_watch:
  enabled: true
  choice_minutes: 15
  max_hold_hours: 4
  tp_r: 2
  stale_minutes: 10
  symbols:
    XAUUSD: { label: VÀNG, hours_vn: [14, 24], min_stop_pct: 0.15, max_stop_pct: 1.0, commission_pct: 0 }
```

Thêm BTC = thêm một dòng symbol và gắn EA vào chart BTC của sàn. Giờ mở cửa khai theo symbol lúc đó. Chưa có số đo nào cho BTC với luật này.

## Thứ tự làm

1. **Thử đường truyền (làm trước, có thể đổi thiết kế):** EA + cổng nhận + lưu nến; chạy 2 ngày; kiểm mật khẩu chỉ xem, nến không thiếu, giờ đúng.
2. `toolkit/scalp.py` + test khớp với script nghiên cứu.
3. Lưu tin, Telegram, nút bấm, chấm điểm, cảnh báo mất dữ liệu.
4. Tab Sheet. Bật thật khi trader duyệt.

Test: giờ đổi mùa, gửi trùng/thiếu nến, bấm muộn, SHORT tính spread, SL và TP cùng nến, EA không có lệnh đặt, Caddy không lộ đường dẫn khác.

## Trader cần chuẩn bị

- Máy chạy MT5 liên tục 14h–24h giờ VN, thứ Hai đến thứ Sáu, và thêm 4 giờ sau đó để chấm (tắt sớm thì chấm bù khi mở lại). Máy ngủ là mất tin.
- Một tên miền (tên miền phụ miễn phí cũng được) trỏ về server; mở cổng 80 và 443 trong Security Group.
- Tên symbol vàng trên sàn, commission nếu có.

## Người xây tự quyết

Tên cột, cách chia module trong `service/`, định dạng JSON của feed, thư viện test. Không được đổi: luật ở mục 4, giới hạn 15 phút, cách chấm, và việc EA không đặt lệnh.
