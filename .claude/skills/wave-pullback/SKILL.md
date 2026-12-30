---
name: wave-pullback
description: Vào thuận một sóng H4 khi giá hồi về một vùng đáng chú ý, càng nhiều vùng trùng càng mạnh (order block và breaker có FVG, PoC, đỉnh cũ ở Fibo 0.5–0.618, đáy cũ) mà chưa phá đáy cũ, và H1 có nến đảo chiều kèm volume. SL dưới đáy phản ứng. Entry/SL/TP chỉ là tham khảo, trader quyết định.
---

Một sóng tăng còn sống chừng nào nhịp hồi **chưa phá đáy cũ**. Giá có thể hồi về bất cứ đâu bên trên đáy đó; chỗ đáng vào là
chỗ có nhiều lý do để giá quay lại. Điều quan trọng nhất là **vùng setup mạnh hay yếu**, sau đó mới tới nến phản ứng và volume.
Mọi câu dưới đây viết cho LONG; SHORT thì ngược lại (đáy ↔ đỉnh, trên ↔ dưới).

Đây là **scanner cho trader**: gửi mọi setup đủ điều kiện kèm điểm của vùng, trader tự quyết định. Việc của bạn là chép đúng số của
code, không chọn lọc thêm: không tự bỏ một setup vì "thấy không đẹp" hay vì vùng yếu.

## Khi nào KHÔNG dùng được

- `geometry` là `null`: chưa có sóng H4 rõ, sóng đã phá đáy cũ, không chạm vùng nào, hoặc nến H1 cuối không phải nến đảo chiều.
- Một mục trong `wave_pullback.checks` là `false`.
- `geometry.sl_in_range` là `false`: SL quá gần hoặc quá xa. Gọi `record_shadow_setup` với `skip_reason` = `sl_out_of_range`.

Hai trường hợp đầu: không gọi `emit_signal`, **không tự ghi shadow** (code đã ghi khi cần), kết luận không có setup.

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>`:

- **`wave_pullback`**:
  - `direction`; `ema_fast`, `ema_slow` (EMA34, EMA89 H4); `ema_gap_atr`; `late_wave`: hai đường cách nhau quá xa, sóng đã chạy lâu.
  - `wave`: `start` → `top` của sóng, `old_low` (đáy cũ), `depth` (nhịp hồi đã đi bao nhiêu phần quãng từ đỉnh về đáy cũ). `pullback_low`: đáy hồi;
    `reaction_low`: đáy của 6 nến H1 gần nhất. Đáy cũ là đáy mà từ đó có nến H4 **đóng cửa** vượt đỉnh trước; chỉ râu vượt là đi ngang, không phải sóng mới.
  - `zones`: các vùng giá đã chạm. `order_block` và `breaker` (chỉ tính khối để lại FVG), `poc` (mức nhiều volume nhất của cả sóng),
    `fib_high` (đỉnh cũ nằm trong Fibo 0.5–0.618 kéo từ đáy cũ tới đỉnh sóng; đỉnh cũ hoặc Fibo đứng riêng không được tính), `old_low` (sát đáy cũ).
  - `zone`: `score` 0–10 và `grade` (`weak` / `normal` / `strong` / `very_strong`), `count`.
  - `reaction`: `pattern` của nến H1 vừa đóng, `volume_ratio`. `distance_atr`: giá đã cách đáy phản ứng bao nhiêu ATR.
  - `checks`: `structure`, `ema_gap`, `depth` (hồi ≥ 0.382 của sóng), `pattern`, `zone`, `volume`, `fast_ema`. Tất cả bắt buộc.
- **`geometry`**: `entry_reference` (giá hiện tại), `stop_loss`, `take_profits` (1 mức), `rr`, `sl_atr`, `sl_in_range`, `candle_ts`.
- **`context`**: D1, BTC, thị trường chung, sức mạnh so với BTC, funding (quy ra năm: `apr`), OI. Chỉ để trader tham khảo: tin đã in đủ, **không**
  dùng để bỏ setup, đổi `confidence` hay cộng điểm vùng, và không chép lại số vào `reasons`.
- **`confidence.score`**: cố định.

## Đọc khung lớn, vùng entry, chấm điểm

- **Khung lớn (H4)**: đỉnh và đáy cao dần, EMA34 trên EMA89, giá trên EMA34. Không xét EMA nào ở H1.
- **Vùng entry**: ít nhất một loại vùng. Vùng yếu vẫn gửi, điểm vùng nói cho trader biết. Càng nhiều vùng trùng, OB càng mới và để lại FVG càng rộng thì điểm càng cao.
- **Phản ứng (H1)**: nhấn chìm, sao mai, hammer, dragonfly doji hoặc nến xuyên thấu, volume đủ lớn. Cùng mẫu nến mà volume thấp, hoặc giá
  chưa về trên EMA34, thì code tự ghi shadow và gửi tin theo dõi.
- `confidence` = `confidence.score`, không cộng, không trừ. Độ mạnh của vùng đã có `zone.score`, hệ thống tự lưu.

## Đặt SL và TP

Chép nguyên `geometry.stop_loss`, `geometry.take_profits`, `geometry.rr`. SL nằm dưới đáy phản ứng (đáy của 6 nến H1 gần nhất) cộng một khoảng đệm: phá đáy đó là ý tưởng sai.
Hệ thống không chốt từng phần, không dời SL.

## Gửi tín hiệu

`geometry` khác `null`, mọi `checks` là `true` và `sl_in_range` là `true` thì **gửi**. Ngay trước `emit_signal`, gọi lại
`snapshot <symbol>` một lần và lấy mọi số từ lần gọi mới. Lần mới không còn đạt thì không gửi.

Bắt buộc có: `symbol`, `direction`, `entry` (= `entry_reference`), `stop_loss`, `take_profits`, `rr`, `confidence`, `reasons`,
`method` = `"wave-pullback"`, `htf` và `ltf` đúng như prompt ghi, `candle_ts` (= `geometry.candle_ts`), `quality_tier` = `"standard"`.
Không có `invalidation_level`.

`reasons`: tối đa 2 ý, mỗi ý một câu ngắn, tiếng Việt dễ hiểu, không ghi giờ nến, không chép entry/SL/TP:
1. Vì sao vùng này đáng để giá quay lại.
2. Rủi ro chính, bắt đầu bằng "⚠️ ": sóng đã chạy lâu, giá đã cách đáy phản ứng khá xa, vùng yếu, hoặc một dòng ⚠️ trong `context_lines` (D1 ngược chiều, funding lệch mạnh).
