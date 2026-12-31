---
name: sweep-shift
description: Vào lệnh khi giá quét một đỉnh/đáy lớn (ngày trước, tuần trước, swing H4, swing D1) rồi nến H1 đóng qua đỉnh/đáy H1 gần nhất, chỉ theo chiều mà chế độ thị trường cho phép (TREND hoặc SIDEWAY). 18 coin. SL sau đáy/đỉnh của cú quét, không có TP, SL bám theo giá, giữ tối đa 20 ngày. Entry/SL chỉ là tham khảo, trader quyết định.
---

Giá đâm qua một đáy lớn, lấy hết lệnh dừng lỗ nằm dưới đó rồi đóng cửa lại bên trên: người bán không giữ được giá. Chưa vào vội.
Khi một nến H1 **đóng** trên đỉnh H1 gần nhất trước cú quét, cấu trúc đã đổi hướng: đó là lúc vào. Lệnh được giữ nhiều ngày để ăn sóng.
Mọi câu dưới đây viết cho LONG; SHORT thì ngược lại (đáy ↔ đỉnh, trên ↔ dưới).

Đây là **scanner cho trader**: gửi mọi setup đủ điều kiện, trader tự quyết định. Việc của bạn là chép đúng số của
code, không chọn lọc thêm: lãi của phương pháp nằm ở vài lệnh chạy rất xa, bỏ bớt vì "thấy không đẹp" sẽ làm hỏng kết quả.

## Khi nào KHÔNG dùng được

- `sweep_shift` hoặc `geometry` là `null`: nến H1 cuối không phải nến đổi hướng của cú quét nào, hoặc thị trường không thuộc chế độ được đánh.
- Một mục trong `sweep_shift.checks` là `false`.

Cả hai trường hợp: không gọi `emit_signal`, **không tự ghi shadow**, kết luận không có setup.

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>`:

- **`sweep_shift`**:
  - `direction`; `mode`: chế độ lúc nến quét đóng, `label` là `trend` hoặc `sideway`, kèm `gap_atr` (EMA34 trừ EMA89 trên H4, tính bằng ATR),
    `d1_adx` của coin và `btc_d1_adx`, `btc_gap_atr` của BTC. Chế độ không xét lại lúc vào lệnh.
  - `pools`: các mức bị quét: `pool_day` (đáy ngày trước), `pool_week` (đáy tuần trước), `pool_swing` (đáy H4), `pool_d1` (đáy D1). `pool_level`: giá của mức đầu tiên.
  - `sweep_ts`, `bars_ago`: nến quét, cách đây mấy nến H1. `extreme`: đáy thấp nhất từ nến quét tới giờ.
  - `choch_level`: đỉnh H1 mà nến cuối vừa đóng qua.
  - `checks`: `mode`, `sweep`, `choch`, `stop` (SL không quá xa và giá chưa rơi về dưới chỗ đặt SL). Tất cả bắt buộc.
- **`geometry`**: `entry_reference` (giá hiện tại), `stop_loss`, `take_profits` (1 mức, chỉ là **mốc tham khảo** 3R, không chốt ở đó), `rr`, `sl_atr`, `candle_ts`.
- **`confidence.score`**: cố định.

## Đọc khung lớn, vùng entry, confluence

- **TREND**: EMA34 trên EMA89 ở H4 rõ ràng, xu hướng ngày của coin và của BTC chưa quá mạnh, BTC chưa chạy quá đà. Chỉ đánh thuận xu hướng H4.
- **SIDEWAY**: xu hướng ngày yếu và hai đường EMA H4 gần nhau. Được đánh cả hai chiều.
- **Không thuộc hai chế độ**: đứng ngoài. Đo lại cho thấy cùng cú quét đó mà vào lúc này thì không có lãi.
- **Vùng entry**: mức vừa bị quét. Quét nhiều mức cùng lúc chỉ là thông tin thêm, không phải điểm cộng.
- `confidence` = `confidence.score`, không cộng, không trừ.

## Đặt SL và TP

Chép nguyên `geometry.stop_loss`, `geometry.take_profits`, `geometry.rr`. SL nằm dưới đáy thấp nhất kể từ nến quét, thêm 0.3 ATR H1.
Không có TP: đạt +1.5R thì SL lên +0.5R, từ +3.5R SL bám sau giá tốt nhất 3R, sau 20 ngày thì đóng. Hệ thống tự theo dõi, bạn không cần ghi.

## Gửi tín hiệu

`geometry` khác `null`, mọi `checks` là `true` thì **gửi**. Ngay trước `emit_signal`, gọi lại
`snapshot <symbol>` một lần và lấy mọi số từ lần gọi mới. Lần mới không còn đạt thì không gửi.

Bắt buộc có: `symbol`, `direction`, `entry` (= `entry_reference`), `stop_loss`, `take_profits`, `rr`, `confidence`, `reasons`,
`method` = `"sweep-shift"`, `htf` và `ltf` đúng như prompt ghi, `candle_ts` (= `geometry.candle_ts`), `quality_tier` = `"standard"`.
Không có `invalidation_level`.

`reasons`: tối đa 2 ý, mỗi ý một câu ngắn, tiếng Việt dễ hiểu, không ghi giờ nến, không chép entry/SL/TP. Tin đã in sẵn chế độ, ADX, mức bị quét
và mức đổi hướng: **không nhắc lại** những thứ đó.
1. Rủi ro chính, bắt đầu bằng "⚠️ ": SL xa hay gần bất thường (`sl_atr`), cú quét đã lâu, hoặc giá đã chạy xa khỏi mức đổi hướng: nói nó có thể làm lệnh hỏng thế nào.
2. Chỉ khi có điều mới mà tin chưa in. Không có thì chỉ ghi 1 ý.
