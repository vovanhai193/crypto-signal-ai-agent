# Lệnh tự nhập (`/vao`)

Trạng thái: **trader duyệt 27/12/2026**, thêm lệnh `/dong`; 1R giữ $20.

## Mục đích

Trader tự tìm ra lệnh, không qua scanner, và muốn lệnh đó đi cùng con đường: Reviewer → lệnh real → tracker → (sau này) Risk & Execution → Coach. Lúc gõ, trader **còn đang cân nhắc**,
nên Reviewer nói trước, trader quyết sau.

**Đợt này:** nhập, review, vào lệnh, theo dõi, lưu đủ dữ liệu cho Coach. **Không làm:** Coach, Risk & Execution, đặt lệnh lên sàn, ảnh chart, nhập bằng ảnh.

**Hỏng nếu:** lệnh tự nhập lẫn vào thống kê scanner; một lần gõ ra hai lệnh; Reviewer lỗi làm trader không vào được lệnh; dữ liệu lệnh real cũ bị mất khi đổi bảng.

## Trader thấy gì

```
/vao sol long entry 181.5 sl 178.5 tp 188,194 reason "hồi về đáy cũ H4"

💼 LỆNH REAL · ✍️ ĐANG CÂN NHẮC
🟢 SOL LONG
Entry 181.5 · giá hiện tại 183.2 (−0.9%)
SL 178.5 (−1.7%, −1R)
TP1 188 (+3.6%, +2.17R)
TP2 194 (+6.9%, +4.17R)
Volume 6.67 SOL · rủi ro $20
Lý do: hồi về đáy cũ H4
🧐 AI đang đọc chart, khoảng 1 phút.
[Vào luôn] [✏️ Sửa] [Bỏ qua]  [🔗 Mở SOL trên Binance]

   ↓ khoảng 1 phút

🧐 REVIEW · SOL LONG · lệnh tự nhập
ỦNG HỘ / THẬN TRỌNG / PHẢN ĐỐI ...           (cùng mẫu với review tín hiệu)
[Vào lệnh] [✏️ Sửa] [Bỏ qua]  [🔗 Mở SOL trên Binance]
```

Bấm **Vào lệnh** rồi thì giống mọi lệnh real: chờ khớp, đã khớp, chạm TP, dời SL, đóng, `/lenh`, `/sua`, `/review`. Mọi tin của lệnh trả lời vào tin `/vao` của trader.

### Cách gõ
- Bắt buộc: coin, `long`/`short`, `sl`, `tp` (1 hoặc 2 mức). Thiếu thì bot nói thiếu gì, không đoán.
- `entry`: bỏ trống = vào theo giá lúc bấm nút.
- **Không nhập được rủi ro** (trader, 27/12): khối lượng do máy tính từ `risk.risk_per_trade_usd`. Gõ `risk` khi nhập hay khi sửa lệnh tự nhập đều bị từ chối, kèm lời giải thích. Sau này Risk Engine
  thay con số này bằng 1% vốn, tính lại mỗi tuần ([Risk & Execution](./2026-12-27-risk-execution-design.md)); chỗ lấy số là một hàm duy nhất để thay được. Lệnh theo tín hiệu scanner chưa đổi.
- `reason "..."` (hoặc `lý do`): không bắt buộc, lấy nguyên văn trong ngoặc kép (không có ngoặc thì tới hết tin), tối đa 300 ký tự. Bổ sung hoặc sửa bằng cách trả lời tin, **chỉ tới khi bấm Vào lệnh**: viết sau khi biết kết quả
  thì không còn giá trị.
- `/vao` không kèm gì: bot gửi mẫu để chép.

### Đóng nhanh bằng `/dong`
Cho **mọi** lệnh real, không riêng lệnh tự nhập. Như nút Đóng lệnh hiện có: **chỉ ghi nhận**, trader tự đóng trên Binance.
- `/dong sol`: đóng ở giá hiện tại. `/dong sol 190`: đóng ở giá 190 (giá thoát thật).
- `/dong`: danh sách lệnh đang mở kèm lãi/lỗ, mỗi lệnh một nút **Đóng SOL LONG**.
- Coin có nhiều lệnh đang mở: hiện nút để chọn, không tự đoán. Coin mới chỉ chờ khớp: hiện lệnh đó kèm nút Huỷ.

## Các cách đã xét

| Cách | Được | Mất |
|---|---|---|
| **A. Lưu vào `real_trades`, không có tín hiệu gốc** (chọn) | Dùng lại tracker, bot, Sheet, tính phí; thống kê tách theo method | Dựng lại bảng một lần vì `signal_id` đang bắt buộc |
| B. Tạo tín hiệu giả | Sửa ít nhất | Bẩn thống kê scanner, chiếm trần số lệnh, bị Desk và chặn trùng xét |
| C. Bảng riêng | Tách sạch | Viết lại tracker, bot, Sheet |

## Trạng thái

```
/vao ─► DRAFT ──Vào lệnh──► PENDING ─► OPEN ─► CLOSED        (như lệnh real hiện nay)
          │  ▲                 └─────► CANCELLED
          │  └─ đổi ý
          └──Bỏ qua──► SKIPPED
```

- `DRAFT` không được tracker theo dõi, không có trong `/lenh`, không tính vào thống kê lệnh.
- **Bản nháp có hạn 4 giờ** tính từ lúc gõ hoặc lần sửa cuối. Quá hạn, bấm Vào lệnh thì bot bảo gõ lại, vì giá và review đã cũ. Không cần cron: chỉ kiểm lúc bấm.
- Lúc bấm Vào lệnh hoặc Bỏ qua, lệnh ghi lại `review_id`: review khớp đúng số của lệnh lúc đó.
- **Vào luôn** khi AI chưa đọc xong vẫn được. Review vẫn chạy nốt, vẫn gửi, không kèm nút vào lệnh.

### Lúc bấm Vào lệnh, đọc lại giá
- Entry để trống: vào ở giá lúc bấm, `OPEN` ngay. Entry đã ghi: giá chưa tới thì `PENDING`; giá đã bằng hoặc tốt hơn entry thì khớp ngay ở giá hiện tại (luật hiện có).
- Giá đã vượt SL hoặc TP1: từ chối, nói lý do.
- Entry để trống mà giá đã lệch ≥ 0.25R so với lúc review: vẫn vào, kèm dòng ⚠️ ghi lệch bao nhiêu R.

### Sửa bản nháp
Sửa entry, SL hoặc TP thì review cũ không còn đúng: tin mới ghi rõ "review trước đó theo số cũ" và có nút **🧐 Review lại**. Không tự chạy lại, để không tốn lượt vì sửa nhiều lần.
Sửa trong lúc AI đang đọc: kết quả vẫn gửi, ghi rõ là theo số cũ. Chỉ sửa `lý do` thì kết luận vẫn giữ nguyên; muốn AI xét lý do mới thì bấm Review lại.

## Quản lý lệnh

Config mới `real.manual`, cùng dạng với `management` của method:
- 1 TP: đóng hết ở TP.
- 2 TP: chốt ở TP1 đủ lời 1R (`tp1_bank_r: 1.0`), SL về entry, phần còn lại tới TP2. TP1 dưới 1R thì đóng hết ở TP1, tin báo trước.
- Không trailing, không khoá lãi sớm, không thoát sớm (không có mức vô hiệu).
- Chờ khớp tối đa **12 giờ** từ lúc bấm Vào lệnh (ban đầu 24, đổi 27/12/2026 sau khi đo: `docs/research/limit-wait.md`). Tin ghi thời gian còn lại, kèm giờ và ngày.

Kiểm số gõ nhầm, SL/TP sai phía, cảnh báo RR thấp: dùng luật hiện có. Thêm một cảnh báo, không chặn: coin này đang có lệnh real khác (trên sàn chế độ một chiều sẽ gộp thành một vị thế).

## Reviewer

- Dùng lại `review_signal`: câu 1 đọc chart mù, câu 2 mới thấy lệnh. Kết luận CONFIRM / CAUTION / REJECT.
- **Không đổi SKILL, không đổi câu hỏi của tín hiệu scanner**, nên số liệu review đang đếm không bị ảnh hưởng.
- Lệnh tự nhập có thêm một dòng khi entry chưa tới: "Lệnh chờ: chỉ vào khi giá về entry; ước lượng % tính từ lúc khớp".
- AI **không được xem** khi đọc chart và khi kết luận: lý do của trader, số tiền rủi ro, việc đây là lệnh tự nhập.
- Bổ sung 27/12/2026 (trader yêu cầu): có lý do thì hỏi thêm câu 3 **sau khi** đã chốt kết luận: điều trader nói có thấy trên chart không. Không đổi kết luận; lỗi thì review vẫn gửi.
- Dùng chung hạn mức `reviewer.held_max_per_day` (20/ngày) và luật "một lượt một lúc" với `/review`. Bận, hết lượt, hoặc lỗi: nói rõ, kèm nút Review lại; nút Vào lệnh vẫn dùng được.
- Chỉ tư vấn: PHẢN ĐỐI không khoá nút Vào lệnh.

## Dữ liệu

**`real_trades`:**
- `signal_id` cho phép trống. Lệnh tự nhập có `method = "manual"`, hiển thị "tự nhập".
- Cột mới: `reason`, `source_message_id` (duy nhất: Telegram gửi lặp cùng một tin thì trả về lệnh đã có, không tạo lệnh hay review thứ hai), `entered_at`, `market_entry` (entry để trống), `review_id`.

**Bảng mới `entry_reviews`**, cùng dạng `signal_rechecks`: `real_trade_id`, lúc chạy, trạng thái, kết luận, entry/SL/TP đã được review, nội dung, lỗi. Mỗi lần review một dòng. Chọn bảng thay cho hai
cột trên `real_trades`, vì một lệnh có thể được review nhiều lần và lần lỗi cũng phải đếm vào hạn mức. Review "của lệnh" = `review_id`.

**Lệnh bỏ qua vẫn lưu** đủ entry, SL, TP, giờ và review. Kết quả "nếu vào thì sao" chưa chấm ở đợt này: Coach tính lại được từ nến lịch sử, không mất gì.

**Dựng lại bảng `real_trades`:** một lần khi mở DB, theo cách `SignalStore._migrate_candle_key` đang làm (khoá ghi, chép, đổi tên, trong một giao dịch), giữ nguyên `id` và tạo lại chỉ mục. Trước khi
deploy phải sao lưu `signals.db`. Quay về code cũ sau khi đã có lệnh tự nhập thì code cũ sẽ lỗi ở các dòng đó: quay về phải dùng bản sao lưu.

## Những chỗ đang giả định luôn có tín hiệu

| Chỗ | Sửa |
|---|---|
| `real_trades.confirm_fill`, `edit_trade` | không có tín hiệu = không có mức vô hiệu |
| `real_api._signal` | lệnh tự nhập không tra tín hiệu |
| `real_tracker` (`deliver_one`, `waiting`), `held_review._trade_review` | trả lời vào `source_message_id` |
| `real_messages`: nút của lệnh bỏ qua | nút theo lệnh, không theo tín hiệu |
| `real_stats.choice_stats` | bỏ qua lệnh không có `signal_id` (`min()` sẽ lỗi khi gặp giá trị trống) |
| `real_stats._group`, Sheet | không đếm `DRAFT`; cột riêng cho "manual" |
| `real_trades._rules`, `warnings` | "manual" đọc `real.manual` |

`Real Summary` thêm khối nhỏ: lệnh tự nhập theo kết luận Reviewer (số lệnh vào, bỏ qua, tổng R sau phí).

## Kiểm

- Gõ `risk` khi nhập, khi sửa nháp, khi sửa lệnh đang chờ hoặc đang mở: đều bị từ chối, không đổi gì.
- Cách gõ: thiếu SL, sai coin, 3 TP, số có dấu phẩy, `lý do` chứa chữ "sl"/"tp", ký tự HTML trong lý do.
- Gõ một lần nhưng tin tới hai lần; bấm Vào lệnh hai lần.
- Bấm vào khi: AI đang đọc, review lỗi, hết lượt, bản nháp quá 4 giờ, giá đã vượt SL/TP1, không lấy được giá.
- Sửa số trong lúc AI đang đọc.
- Trọn đường đi: nháp → review → chờ khớp → khớp → TP1 → SL về entry → đóng → `net_r`.
- Chuyển DB cũ có dữ liệu: đủ dòng, đúng `id`, chỉ mục còn, mở nhiều tiến trình cùng lúc.
- Trước khi kết luận, AI không nhận được lý do, tiền, hay chữ "tự nhập"; prompt cho tín hiệu scanner không đổi một chữ.
- Toàn bộ test cũ vẫn đạt.

Không gọi model trả tiền khi làm; lần review thật đầu tiên là do trader gõ sau khi deploy.

## Tự quyết khi làm

Tên hàm, chia file, câu chữ nhỏ trong tin. Ba số do tôi chọn nằm trong config: hạn nháp 4 giờ, chờ khớp 12 giờ, cảnh báo lệch giá 0.25R.
