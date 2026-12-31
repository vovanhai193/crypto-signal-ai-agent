---
name: wave-pullback
description: Vào thuận một sóng H4 khi giá hồi về một vùng (order block và breaker có FVG, PoC, đỉnh cũ ở Fibo 0.5–0.618, đáy cũ) mà chưa phá đáy cũ, nến H1 có ≥ 55% volume là mua chủ động kèm volume lớn, và xu hướng D1 chưa quá mạnh (ADX ≤ 30). Chỉ 20 coin. SL cách entry 3 × ATR H1, không có TP, SL bám theo giá. Entry/SL chỉ là tham khảo, trader quyết định.
---

Một sóng tăng còn sống chừng nào nhịp hồi **chưa phá đáy cũ**. Giá có thể hồi về bất cứ đâu bên trên đáy đó; chỗ đáng vào là
chỗ giá chạm một vùng **và người mua thật sự nhảy vào**: phần lớn volume của nến H1 là lệnh mua chủ động, volume lớn hơn bình thường.
Mọi câu dưới đây viết cho LONG; SHORT thì ngược lại (đáy ↔ đỉnh, trên ↔ dưới).

Đây là **scanner cho trader**: gửi mọi setup đủ điều kiện, trader tự quyết định. Việc của bạn là chép đúng số của
code, không chọn lọc thêm: không tự bỏ một setup vì "thấy không đẹp" hay vì chỉ chạm một vùng.

## Khi nào KHÔNG dùng được

- `geometry` là `null`: chưa có sóng H4 rõ, sóng đã phá đáy cũ, không chạm vùng nào, hoặc nến H1 cuối không đủ mua chủ động.
- Một mục trong `wave_pullback.checks` là `false`.

Cả hai trường hợp: không gọi `emit_signal`, **không tự ghi shadow** (code đã ghi khi cần), kết luận không có setup.

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>`:

- **`wave_pullback`**:
  - `direction`; `ema_fast`, `ema_slow` (EMA34, EMA89 H4); `ema_gap_atr`; `late_wave`: hai đường cách nhau quá xa, sóng đã chạy lâu.
  - `wave`: sóng đi từ `old_low` (đáy cũ) tới `top`, `depth` (nhịp hồi đã đi bao nhiêu phần quãng từ đỉnh về đáy cũ). `pullback_low`: đáy hồi;
    `reaction_low`: đáy của 6 nến H1 gần nhất. Đáy cũ là đáy mà từ đó có nến H4 **đóng cửa** vượt đỉnh ngay trước nó, và là đáy của một nhịp hồi ≥ 0.382; nhịp nhún nhỏ không tính, chỉ râu vượt là đi ngang, không phải sóng mới.
  - `zones`: các vùng giá đã chạm. `order_block` và `breaker` (chỉ tính khối để lại FVG), `poc` (mức nhiều volume nhất của cả sóng),
    `fib_high` (đỉnh cũ nằm trong Fibo 0.5–0.618 kéo từ đáy cũ tới đỉnh sóng; đỉnh cũ hoặc Fibo đứng riêng không được tính), `old_low` (sát đáy cũ).
  - `zone`: `count` (số loại vùng đã chạm).
  - `reaction`: nến H1 vừa đóng. `delta`: phần volume là lệnh chủ động cùng phía với lệnh (0.58 = 58%), `volume_ratio`, `pattern`: mẫu nến đảo chiều nếu có.
  - `d1_adx`: ADX(14) của nến ngày đã đóng, đo xu hướng ngày mạnh tới đâu (không nói lên hay xuống). `distance_atr`: giá đã cách đáy phản ứng bao nhiêu ATR.
  - `checks`: `structure`, `ema_gap`, `depth` (hồi ≥ 0.382 của sóng), `delta` (≥ 55%), `zone`, `volume`, `fast_ema`, `d1_adx` (≤ 30). Tất cả bắt buộc.
- **`geometry`**: `entry_reference` (giá hiện tại), `stop_loss`, `take_profits` (1 mức, chỉ là **mốc tham khảo** 3R, không chốt ở đó), `rr`, `sl_atr`, `candle_ts`.
- **`context`**: D1, BTC, thị trường chung, sức mạnh so với BTC, funding (quy ra năm: `apr`), OI. Chỉ để trader tham khảo: tin đã in đủ, **không**
  dùng để bỏ setup hay đổi `confidence`, và không chép lại số vào `reasons`.
- **`confidence.score`**: cố định.

## Đọc khung lớn, vùng entry, confluence

- **Khung lớn (H4)**: đỉnh và đáy cao dần, EMA34 trên EMA89, giá trên EMA34. Không xét EMA nào ở H1.
- **Khung ngày**: ADX D1 trên 30 thì đứng ngoài: xu hướng ngày đã quá mạnh, nhịp hồi trong đó hay hỏng.
- **Vùng entry**: ít nhất một loại vùng. Nhiều vùng trùng nhau chỉ là thông tin thêm, không phải điểm cộng: replay không thấy vùng "mạnh" lãi hơn.
- **Phản ứng (H1)**: ≥ 55% volume là mua chủ động và volume đủ lớn. **Không cần mẫu nến**; có thêm nến đảo chiều (nhấn chìm, sao mai, hammer,
  doji, xuyên thấu) thì hệ thống tự gắn ⭐. Volume thấp hoặc giá chưa về trên EMA34 thì code tự ghi shadow và gửi tin theo dõi.
- `confidence` = `confidence.score`, không cộng, không trừ.

## Đặt SL và TP

Chép nguyên `geometry.stop_loss`, `geometry.take_profits`, `geometry.rr`. SL cách entry 3 × ATR(14) H1: đủ xa để dao động bình thường không quét.
Không có TP: đạt +1.5R thì SL lên +0.5R, từ +3.5R SL bám sau giá tốt nhất 3R. Hệ thống tự theo dõi, bạn không cần ghi.

## Gửi tín hiệu

`geometry` khác `null`, mọi `checks` là `true` thì **gửi**. Ngay trước `emit_signal`, gọi lại
`snapshot <symbol>` một lần và lấy mọi số từ lần gọi mới. Lần mới không còn đạt thì không gửi.

Bắt buộc có: `symbol`, `direction`, `entry` (= `entry_reference`), `stop_loss`, `take_profits`, `rr`, `confidence`, `reasons`,
`method` = `"wave-pullback"`, `htf` và `ltf` đúng như prompt ghi, `candle_ts` (= `geometry.candle_ts`), `quality_tier` = `"standard"` (hệ thống tự đổi thành ⭐ khi đủ).
Không có `invalidation_level`.

`reasons`: tối đa 2 ý, mỗi ý một câu ngắn, tiếng Việt dễ hiểu, không ghi giờ nến, không chép entry/SL/TP:
Tin đã in sẵn các vùng (OB, FVG, PoC, Fibo), delta, volume, mẫu nến, ADX và Bối cảnh: **không nhắc lại** những thứ đó.
1. Rủi ro chính, bắt đầu bằng "⚠️ ": sóng đã chạy lâu, giá đã cách đáy phản ứng khá xa, hoặc một dòng ⚠️ trong `context_lines` (D1 ngược chiều, funding lệch mạnh): nói nó có thể làm lệnh hỏng thế nào.
2. Chỉ khi có điều mới mà tin chưa in, ví dụ đỉnh/đáy cũ gần đó có thể chặn giá. Không có thì chỉ ghi 1 ý.
