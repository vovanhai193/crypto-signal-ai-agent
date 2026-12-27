---
name: daily-breakout
description: Theo đà sau một nến ngày đóng xa giá đóng hôm trước hơn 0.4 lần biên độ hôm trước, với volume > 1.2× trung bình 20 ngày; chỉ BTC và ETH; SL 1.5%, giữ tối đa 5 ngày. Đang chạy shadow.
---

Đây là phương pháp **theo đà khung ngày**. Một ngày giá đi xa hơn hẳn mức bình thường, kèm nhiều người giao dịch, thường kéo
thêm vài ngày cùng hướng. SL đặt rất gần nên phần lớn lệnh thua 1R; tiền lãi nằm ở vài lệnh chạy xa.

Phương pháp đang chạy thử để đo đúng **luật cơ học** dưới đây. Việc của bạn là chép đúng số của code, không chọn lọc thêm:
tự bỏ một lệnh vì "thấy không đẹp" làm hỏng phép đo.

## Khi nào KHÔNG dùng được

- `geometry` là `null`: nến ngày vừa đóng không đạt điều kiện, dữ liệu thiếu, hoặc đã quá muộn sau khi nến đóng. Không có setup.
- Coin không nằm trong `params.symbols`. Các coin khác không có lợi thế trong replay.

Cả hai trường hợp: không gọi `emit_signal`, **không ghi shadow**, kết luận không có setup.

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>`:

- **`daily_breakout`**: nến ngày (UTC) đã đóng gần nhất so với ngày trước nó.
  - `direction`: `LONG` = đóng cao hơn hôm trước, `SHORT` = thấp hơn.
  - `break_ratio`: khoảng cách hai giá đóng, tính bằng số lần biên độ hôm trước. `rel_volume`: volume so với trung bình 20 ngày.
  - `minutes_since_close`: số phút từ lúc nến ngày đóng.
  - `checks`: `range_break`, `volume`, `fresh`, cả ba bắt buộc.
- **`geometry`**: `entry_reference` (giá hiện tại), `stop_loss`, `take_profits` (1 mức), `rr`, `candle_ts`, `move_since_close_pct`.
- **`confidence.score`**: cố định. **`funding_rate`**: có thể `null`.

## Đọc khung lớn, vùng entry, chấm điểm

Không có bước nào cần bạn tự đọc: xu hướng, vùng giá và các yếu tố trùng nhau **không** thuộc phương pháp này. Entry là giá hiện tại
ngay sau khi nến ngày đóng, không chờ giá hồi. `confidence` = `confidence.score`, không cộng, không trừ, kể cả khi lịch sử gần đây
thua nhiều (chuỗi thua dài là bình thường ở kiểu lệnh này).

## Đặt SL và TP

Chép nguyên `geometry.stop_loss`, `geometry.take_profits`, `geometry.rr`. TP đặt rất xa có chủ đích: đa số lệnh đóng ở SL hoặc khi hết 5 ngày.
Hệ thống không chốt từng phần, không dời SL.

## Gửi tín hiệu

`geometry` khác `null` thì **gửi**. Ngay trước `emit_signal`, gọi lại `snapshot <symbol>` một lần và lấy mọi số từ lần gọi mới. Lần mới
cho `geometry` là `null` thì không gửi.

Bắt buộc có: `symbol`, `direction`, `entry` (= `entry_reference`), `stop_loss`, `take_profits`, `rr`, `confidence`, `reasons`,
`method` = `"daily-breakout"`, `htf` và `ltf` đúng như prompt ghi, `candle_ts` (= `geometry.candle_ts`), `quality_tier` = `"standard"`.
Không có `invalidation_level`.

`reasons`: tối đa 2 ý, mỗi ý một câu ngắn, tiếng Việt dễ hiểu, không ghi giờ nến, không chép entry/SL/TP:
1. Nến ngày phá thế nào so với hôm trước.
2. Rủi ro chính, bắt đầu bằng "⚠️ ": funding cực đoan cùng chiều lệnh, hoặc giá đã chạy thêm bao nhiêu % từ lúc nến đóng.
