# Real signal: theo dõi lệnh trader thật sự vào, qua Telegram

Ngày: 2026-12-23 · Trạng thái: chờ duyệt · Nhánh: `feat/real-signal`

## Mục đích

Hệ thống chỉ biết tín hiệu nó phát ra, không biết trader có vào không, vào giá nào, thực nhận bao nhiêu sau
phí. Tính năng này ghi lại lệnh trader **tự đặt trên Binance**, theo dõi tới lúc đóng và tính `net_r`, để trả lời:
trader chọn lệnh có tốt hơn nhận hết tín hiệu không, và sau phí còn lãi không.

**Mục tiêu**
- Từ tin tín hiệu: vào lệnh, sửa entry/SL/TP, hoặc bỏ qua, ngay trên Telegram.
- Tự nhận biết khớp, tự huỷ khi quá hạn, báo các mốc và kết quả.
- `net_r` cho cả lệnh real lẫn tín hiệu gốc.

**Không làm trong đợt này**
- API key sàn (hướng B), đặt/huỷ lệnh trên sàn (hướng C). Trader dự định xem lại sau vài tháng; C cần đổi quy tắc 6
  của `CLAUDE.md` trước.
- Lệnh chờ kiểu stop-entry, chốt tay một phần, lệnh không xuất phát từ tín hiệu, `net_r` cho shadow.
- Reviewer mới và Desk: có bản thiết kế riêng, làm sau.

**Coi là thất bại nếu**: bot làm chậm hay chặn việc phát tín hiệu; số của tín hiệu gốc bị sửa theo lệnh real; hoặc
bot ghi "đã khớp/đã đóng" sai mà trader không sửa lại được.

## Các cách đã cân nhắc

| Quyết định | Các cách | Chọn |
|---|---|---|
| Biết đã khớp | **A** giá chạm entry · B đọc tài khoản bằng key chỉ đọc · C bot tự đặt lệnh | **A** (trader chọn) |
| Nhận nút bấm | **1** container riêng, long polling · 2 luồng trong service · 3 cron mỗi phút | **1** (trader chọn): phản hồi ngay, không mở cổng, lỗi không kéo service theo |

Webhook bị loại vì cần tên miền và TLS, trong khi service chỉ mở ở `localhost`.

## Các phần

```
Telegram ──getUpdates──> bot (container mới) ──HTTP──> service ──> signals.db
                                                          ^
cron 1 phút: service.real_tracker (trong container app) ──┘──> Telegram
```

- **`bot/`**: nhận nút và tin nhắn, gọi service, trả lời. Không mở DB, không chứa luật giao dịch, không gọi LLM.
- **`service/real_trades.py`**: mọi luật chuyển trạng thái và kiểm tra số. Route chỉ gọi vào đây.
- **`service/real_tracker.py`**: tìm khớp, huỷ quá hạn, theo dõi tới lúc đóng. Cron mỗi phút, khoá `flock` riêng.
- **`service/costs.py`**: hàm thuần tính phí, funding, `net_r`; dùng cho cả tín hiệu và lệnh real.

Mọi lần khớp đi qua một hàm `confirm_fill(trade, price, at, source)`, `source` = `candle` | `user`. Hướng B sau này
chỉ cần thêm nguồn `account`; không dựng sẵn interface hay code nào khác cho B/C.

## Trạng thái

```
(tín hiệu) ─ Bỏ qua ──> SKIPPED ── vẫn có thể Vào lệnh khi tín hiệu còn mở
           └ Vào lệnh ─> PENDING ── giá chạm / "Đã khớp" ──> OPEN ── SL, TP, "Đóng lệnh" ──> CLOSED
                           └ quá hạn / chạm TP1 trước / "Huỷ" ──> CANCELLED ── "Thực ra đã khớp" ──> OPEN
```

- **Vào lệnh** chỉ khi tín hiệu còn `ACTIVE`. Mỗi tín hiệu có tối đa một lệnh real `PENDING`/`OPEN`; bấm lại trả về
  lệnh đang có. Lệnh real không chiếm trần `signals.max_active_*`.
- **Khớp ngay**: lúc bấm, nếu giá đã bằng hoặc tốt hơn entry (LONG: giá ≤ entry) thì lệnh limit trên sàn sẽ khớp ngay →
  `OPEN` ở giá hiện tại, tính phí taker.
- **Khớp khi chờ**: nến 1 phút *mở sau* lúc bấm (hoặc sau lần sửa entry gần nhất) chạm entry → `OPEN` ở giá entry, phí
  maker. Nến chạm entry: tính phía bất lợi (có thể dính SL ngay), không tính phía thuận.
- **Huỷ**: hết `real_pending_hours`, hoặc chạm TP1 trước entry. Chỉ xét nến trước hạn, nên tracker chạy trễ vẫn cho cùng
  kết quả. Tin huỷ nhắc trader **tự huỷ lệnh trên sàn**.
- **"Chưa khớp"**: về lại `PENDING`, chỉ xét nến từ lúc bấm, hạn cũ giữ nguyên.

## Sửa lệnh

Bấm **Sửa** hoặc trả lời thẳng vào tin của lệnh: `entry 181.5 sl 178.5 tp 188,194 risk 40`. Ghi field nào sửa field đó.

- Phân tích bằng regex. Số thập phân dùng dấu chấm; dấu phẩy chỉ để ngăn cách các TP. `entry 181,5` bị từ chối kèm ví dụ
  đúng, không đoán.
- Khi `PENDING`: sửa được tất cả, kiểm phía SL/TP bằng `geometry_errors` sẵn có. Số cách giá hiện tại quá
  `real.max_edit_distance_pct` bị từ chối (gõ nhầm).
- Khi `OPEN`: sửa SL và TP. SL phải ở phía lỗ, TP ở phía lời **so với giá hiện tại**, nên dời SL khoá lời là hợp lệ.
- RR thấp hơn mức của hệ thống chỉ **cảnh báo**, vì đây là quyết định của trader.
- Bot luôn đọc lại toàn bộ số sau khi lưu.

## Theo dõi sau khi khớp

- Lúc khớp, `management.resolve()` tạo plan từ giá khớp thật, SL, TP và luật của method.
- **1R = |giá khớp − SL lúc khớp|**, không đổi khi dời SL. Khối lượng chốt lúc vào lệnh (`risk_usd / |entry − SL|`).
- Dùng chung `walk_r` trên nến 1 phút. Thêm tham số tuỳ chọn `overrides` (nến → SL/TP mới) để áp các lần sửa đúng thời
  điểm; không truyền thì kết quả tín hiệu hiện tại **không đổi một số nào**.
- Sửa TP: phần đã chốt giữ nguyên; phần còn lại chia lại theo luật của method.

Bot không thấy tài khoản, nên phân biệt hai loại thoát:

| Loại | Bot làm gì |
|---|---|
| SL, TP (đã đặt sẵn trên sàn) | Giá chạm là ghi nhận, báo tin |
| Dời SL về entry, trailing | Nhắc dời và coi như đã dời; trailing chỉ nhắc khi SL đổi ≥ 0.25R |
| Thoát sớm (sweep), hết thời gian giữ | **Chỉ nhắc**, có nút `Đóng lệnh` / `Giữ tiếp`; vẫn theo dõi tới khi thật sự đóng |

Tin đóng lệnh có nút **Sửa kết quả** để nhập giá thoát thật của phần còn lại.

**Hai bẫy đã kiểm chứng**
- `walk_r` đếm `invalidation_bars` theo *nến được quét*. Hiện đúng vì tracker quét M15; quét 1 phút thì "4 nến" thành 4
  phút. Lệnh real bỏ phần này khỏi plan đưa vào `walk_r` và kiểm riêng trên nến M15 đã đóng.
- Gọi 1 phút với `limit=1500` chỉ nhận 1000 nến (< 17 giờ). Cần hàm tải theo trang và thêm `1m` vào `_TIMEFRAME_MS`.

## net_r

```
net_r     = gross_r − fee_r − funding_r
fee_r     = (phí_vào × giá_vào + Σ phần_i × phí_ra × giá_ra_i) / |giá_vào − SL_ban_đầu|
funding_r = ± Σ (rate × mark_price × phần_còn_mở) / |giá_vào − SL_ban_đầu|     (+ với LONG, − với SHORT)
```

- Phí mặc định maker 0.02%, taker 0.05% (mức ccxt trả cho USDT-M), sửa được trong config. Vào lệnh chờ = maker; vào ngay
  và mọi lần thoát = taker, để không tính lạc quan.
- Funding lấy từ lịch sử công khai của Binance, trong khoảng từ khớp tới đóng. Lấy lỗi thì `net_r` để trống và tính lại
  lần sau; việc đóng lệnh không bị chặn.
- Tín hiệu gốc cũng có `net_r`, giả định taker cả hai chiều. WIN/LOSS của tín hiệu vẫn theo `outcome_rr` như cũ.
- Một lệnh chạy tay tính `net_r` cho tín hiệu đã đóng, có `--dry-run`.

## Database

**`real_trades`** (mới): `id`, `signal_id`, `status`, `symbol`, `direction`, `method`, `ltf`, `entry`, `stop_loss`,
`take_profits`, `risk_usd`, `qty`, `created_at`, `expires_at`, `fill_scan_from`, `filled_at`, `fill_price`, `fill_source`,
`initial_stop`, `management`, `edits` (JSON: thời điểm + giá trị mới), `partials_hit`, `mfe_r`, `mae_r`, `closed_at`,
`close_reason`, `gross_r`, `fee_r`, `funding_r`, `net_r`, `version`.
- Index duy nhất có điều kiện trên `signal_id` với `status IN ('PENDING','OPEN')`.
- `version` tăng mỗi lần ghi; tracker chỉ ghi khi version chưa đổi. Nhờ vậy trader sửa SL đúng lúc tracker đang chấm thì
  lần chấm cũ bị bỏ, phút sau chấm lại.

**`telegram_messages`** (mới): `chat_id`, `message_id`, `signal_id`, `real_trade_id`, để biết trader trả lời tin nào.

**`signals`**: thêm `fee_r`, `funding_r`, `net_r` (cho phép trống, hợp với `_ensure_columns`). Bật WAL vì có thêm tiến
trình ghi.

## API (đều cần token như hiện tại)

`POST /signals/{id}/real` (`enter`|`skip`) · `PATCH /real-trades/{id}` · `POST /real-trades/{id}/fill` · `/unfill` ·
`/cancel` · `/close` · `/keep` · `GET /real-trades` · `GET /telegram-messages/{message_id}` · `GET /stats?source=real`

Gọi lặp lại phải an toàn: Telegram gửi lại update khi bot khởi động lại. Agent không có tool nào đọc dữ liệu real.

## Tin nhắn

```
⏳ SOL LONG · chờ khớp
Entry 181.5 · SL 178.5 (−1.7%) · TP 188 (+3.6%), 194 (+6.9%)
Volume 6.67 SOL · rủi ro $20
Tự huỷ lúc 18:30 nếu chưa khớp
[Đã khớp] [✏️ Sửa] [Huỷ]

✅ SOL LONG · đã khớp 181.5
Tính theo giá chạm. Nếu lệnh trên sàn chưa khớp, bấm "Chưa khớp".
[Chưa khớp] [✏️ Sửa SL/TP] [Đóng lệnh]

⌛ SOL LONG · đã huỷ theo dõi: sau 4 giờ giá chưa về 181.5
Nhớ huỷ lệnh chờ trên Binance.
[Thực ra đã khớp]

🟢 SOL LONG · lãi $35.60 sau phí
Trước phí +1.85R · phí và funding −0.07R · còn lại +1.78R
[✏️ Sửa kết quả]
```

Giờ hiển thị theo giờ Việt Nam. Tin tín hiệu giữ nguyên nội dung, chỉ thêm ba nút. Gửi kèm nút lỗi thì vẫn phải gửi được tin.

## Bảo mật và vận hành

- Chỉ xử lý update có `from.id` = `TELEGRAM_OWNER_ID` **và** đúng `TELEGRAM_CHAT_ID`; còn lại bỏ qua, ghi log. Thiếu
  `TELEGRAM_OWNER_ID` thì bot không khởi động.
- Container `bot` dùng cùng image, `restart: unless-stopped`, healthcheck theo lần gọi Telegram gần nhất. Trong container,
  `localhost` không phải service, nên địa chỉ lấy từ biến `SERVICE_URL=http://app:8000`.
- Mỗi token chỉ một tiến trình được gọi `getUpdates`: chạy thử ở máy cá nhân phải dùng bot khác.
- `monitor` kiểm thêm container `bot` và log của `real_tracker`.
- `real.enabled: false` tắt nút và tracker real; phần phát tín hiệu chạy như cũ.

```yaml
real:
  enabled: true
  pending_hours: 4              # method ghi đè bằng real_pending_hours: sweep 1, breakout 1
  max_edit_distance_pct: 15
  trail_notify_r: 0.25
costs:
  maker_pct: 0.02
  taker_pct: 0.05
```

## Google Sheet

Tab `Real` (mỗi lệnh một dòng) và `Real Summary`: số lệnh, tỷ lệ khớp, winrate, tổng `net_r` và USD, theo method, và so ba nhóm
tín hiệu **đã vào / bỏ qua / không trả lời** bằng `net_r` của *tín hiệu gốc*, để đo riêng khả năng chọn lệnh.

## Kiểm thử

- Hàm thuần: `net_r` tính tay cho LONG/SHORT, nhiều lần chốt, funding dương/âm; bộ phân tích tin sửa, gồm dấu phẩy thập phân.
- Khớp/huỷ: chạm đúng hạn, quá hạn khi tracker trễ, TP1 trước entry, khớp và dính SL cùng nến, "Chưa khớp" rồi khớp lại.
- Sửa SL/TP giữa chừng; sửa trùng lúc tracker ghi; bấm đúp; update gửi lại; người lạ bấm nút.
- Thoát sớm của sweep đúng 4 nến M15 khi quét bằng nến 1 phút.
- Hồi quy: toàn bộ test hiện có qua; kết quả `walk_r` không có `overrides` không đổi.

## Thứ tự làm

1. `costs.py`, `net_r` cho tín hiệu, tính lại lệnh cũ.
2. Bảng, luật trạng thái, API, `real_tracker`.
3. Container bot, nút và tin nhắn.
4. Sheet, monitor, cập nhật `CLAUDE.md`, `docs/api.md`, `deploy/`.

Làm trên nhánh, không push hay deploy khi trader chưa đồng ý. Khi deploy cần trader thêm `TELEGRAM_OWNER_ID` vào `.env` trên VPS.

## Người làm tự quyết

Tên hàm, cách chia file trong `bot/`, định dạng `callback_data`, bố cục cột trên Sheet, câu chữ các tin lỗi (giữ tiếng Việt đơn giản).
