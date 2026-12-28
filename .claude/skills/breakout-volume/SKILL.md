---
name: breakout-volume
description: Theo đà khi một nến H1 đóng cửa phá mốc cấu trúc (đỉnh gần nhất của sóng giảm, hoặc biên vùng đi ngang; SHORT ngược lại) ≥ 0.5 ATR với volume ≥ 2× trung bình, thân nến ≥ 1.5 ATR, thuận xu hướng H4; SL 2 ATR, không chốt ở TP mà dời SL theo giá. Bắt được nhịp đầu của xu hướng mới mà trend-pullback và liquidity-sweep bỏ lỡ. Entry/SL/TP chỉ là tham khảo, trader quyết định.
---

Đây là phương pháp **đánh theo đà** (momentum breakout). Mốc phải phá lấy từ **cấu trúc giá H1**, không
phải từ số nến cố định:

- **Sóng giảm** (đỉnh sau thấp hơn đỉnh trước, đáy sau thấp hơn đáy trước): LONG khi giá đóng vượt **đỉnh
  gần nhất, cũng là đỉnh thấp nhất** của sóng. Sóng tăng thì ngược lại: SHORT khi thủng đáy gần nhất.
- **Đi ngang**: LONG khi đóng vượt **biên trên**, SHORT khi thủng **biên dưới**.

Cả hai trường hợp, lệnh phải **thuận xu hướng H4** (khung lớn): LONG chỉ khi H4 đang tăng, SHORT chỉ khi H4
đang giảm. Phá đỉnh sóng giảm H1 trong xu hướng tăng H4 = nhịp hồi vừa kết thúc.

Nến phá kèm volume lớn bất thường cho thấy dòng tiền mới vừa vào.

Khác hai phương pháp còn lại: **không** chờ giá hồi (trend-pullback) và **không** cược cú phá là giả
(liquidity-sweep). Vì vậy nó bắt được nhịp đầu của đợt chạy tiếp theo xu hướng H4.

## Vai trò: scanner cho trader, không phải người ra quyết định

Việc của bạn là **trình bày một setup** cho trader xem xét. Trader quyết định vào lệnh hay không;
`entry`, `stop_loss`, `take_profits` chỉ là **mức tham khảo**. Setup đạt mọi điều kiện bắt buộc thì
**gửi**, kèm rủi ro chính trong `reasons`. Không đạt thì **ghi shadow** với đúng lý do.

## Thống kê replay

Replay cơ học 2 năm, 62 coin, phí 0.1% (`docs/research/breakout-structure.md`), đúng luật dưới đây:

- **+0.04R/lệnh** (7/2024–6/2025) và **+0.14R/lệnh** (7/2025–6/2026) sau phí, winrate 39–44%. Dương ở cả
  hai giai đoạn nhưng còn trong sai số, không phải lời hứa thắng.
- Các số trên là khi đóng hết ở 2R. Từ 27/12/2026 lệnh không chốt ở 2R mà dời SL theo giá, cách 3 ATR
  (`docs/research/exit-grid.md`): 7/2022–12/2026 được +0.019R/lệnh so với +0.006R của cách cũ (chênh +0.013 ± 0.016), chưa chứng minh là hơn.
- Khoảng 6 trong 10 lệnh lỗ; lãi đến từ số ít lệnh chạy xa (≥ 3R: khoảng 6% số lệnh).
- Cú phá yếu (không đủ volume, vượt ít) thì lỗ: **cú phá phải mạnh**.

Đừng tự cộng/trừ `confidence` theo các con số này.

## Khi nào phương pháp này KHÔNG dùng được

1. Nến H1 đã đóng gần nhất **không** đóng vượt mốc cấu trúc (`breakout` là `null`) —
   không có gì để làm. Không tự tìm cú phá ở nến cũ hơn.
2. Thiếu một điều kiện ở bảng "Điều kiện bắt buộc".
3. `geometry` là `null`.

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>` trả về (giá thật, timestamp là ms giờ mở nến, trừ `candle_ts`):

- **`breakout`** — nến H1 đã đóng gần nhất (`null` nếu nó không đóng vượt mốc, hoặc mốc sóng đó đã bị phá từ trước):
  - `direction` (`LONG` = phá lên, `SHORT` = phá xuống), `bar_ts`, `close`.
  - `level_type`: `wave` = đỉnh gần nhất của sóng giảm (SHORT: đáy gần nhất của sóng tăng); `sideway` =
    biên vùng đi ngang 24 nến H1.
  - `level`: giá của mốc đó; `break_atr`: giá đóng vượt mốc bao nhiêu ATR H1.
  - `rel_volume`: volume nến phá ÷ trung bình 50 nến trước.
  - `close_position`: vị trí giá đóng trong nến (1 = đóng sát đầu theo hướng phá).
  - `atr` (ATR H1), `atr_pct`, `ema_fast` và `ema_fast_distance_atr` (giá cách EMA20 H1, ATR).
  - `body_atr`, `body_ratio`: thân nến phá theo ATR H1 và theo chiều dài nến (động lượng, bắt buộc).
  - Chỉ là thông tin, **không** phải điều kiện (tin Telegram đã có dòng riêng, đừng nhắc lại trong `reasons`):
    `squeeze_ratio`/`squeezed` (biên độ nến có co lại trước cú phá không), `level_touches`/`clear_level` (mốc đã
    được chạm mấy lần trong 24 nến), `decisive_close` (nến đóng sát đầu theo hướng phá).
  - `htf_trend`: EMA20/50 của nến H4 đã đóng so với hướng lệnh — `with` / `against` / `mixed`.
  - `checks` — điều kiện **bắt buộc**: `range_break`, `volume`, `candle`, `volatility`, `htf_trend`, `clear_of_d1_zone`.
  - `d1_zone` = `{counter_trend, counter_reasons, atr_d1, zones, nearest, at_zone, blocked}` — D1 đang đi
    ngược lệnh không, các vùng cản D1 phía trước entry (đỉnh thấp hơn gần nhất, đáy cũ đã bị phá, EMA50 D1),
    vùng gần nhất (`distance_atr` theo ATR ngày) và entry (giá hiện tại) đã chạm vùng đó chưa (`blocked` =
    D1 ngược lệnh **và** entry ở vùng). Thiếu dữ liệu D1 thì `counter_trend` là `null`, không chặn.
- **`geometry`** (`null` khi `breakout` là `null`):
  - `entry_reference`: giá **hiện tại** (`entry_source = orderbook_mid`; khi không lấy được thì là giá
    đóng nến phá, `breakout_close`). Dùng giá hiện tại để tín hiệu không bị service từ chối vì giá đã
    chạy trong lúc phân tích.
  - `move_since_close_atr`: giá đã đi thêm bao nhiêu ATR theo hướng phá kể từ lúc nến đóng (âm =
    đang lùi lại).
  - `back_inside_range`: giá hiện tại đã quay về bên trong `level` chưa.
  - `stop_loss`, `sl_distance_atr` (= 2), `take_profits` (1 mức), `rr` (= 2), `candle_ts`.
- **`confidence`** = `{score, note}` — điểm cố định (0.6), xem mục "`confidence`".
- **`recent_bars`**: 12 nến H1 gần nhất (OHLCV).
- **`funding_rate`**: số thập phân thô (`0.0001` = 0.01%/8h). Có thể `null`.
- **`params`**, **`replay_note`**.

## Điều kiện bắt buộc

Từ `breakout.checks`, xét đúng thứ tự. Điều kiện đầu tiên không đạt là `skip_reason` của shadow:

| `checks.*` | Nghĩa | `skip_reason` |
|---|---|---|
| `range_break` | Giá đóng vượt mốc cấu trúc (`level`) ≥ 0.5 ATR H1 | `small_breakout` |
| `volume` | Volume nến phá ≥ 2× trung bình 50 nến | `weak_breakout_volume` |
| `candle` | Thân nến phá ≥ 1.5 ATR H1 và chiếm ≥ 50% chiều dài nến | `weak_breakout_candle` |
| `volatility` | ATR H1 trong khoảng của screener (0.8–8% giá) | `volatility_out_of_band` |
| `htf_trend` | `htf_trend` = `with`: nến H4 đã đóng có giá > EMA20 > EMA50 (SHORT ngược lại) | `against_htf_trend` |
| `clear_of_d1_zone` | chưa tới vùng cản D1 (D1 ngược hướng + entry sát vùng mạnh) | `d1_zone` |

Check `clear_of_d1_zone` hiện đang tắt trong config (luôn `true`): `d1_zone.blocked` = true chỉ là rủi ro mà tin
Telegram đã hiện bằng dòng ❗ — đừng nhắc lại trong `reasons` kèm số, và đừng bỏ setup vì nó.

Mọi `checks` đạt → **gửi**. Không thêm điều kiện của riêng bạn, không bỏ qua điều kiện nào.

## `confidence`

**`confidence = confidence.score`** (0.6). Chỉ được **hạ**, không nâng:
- −0.1 khi lịch sử gần đây của đúng coin + hướng này là chuỗi thua (mục "Đọc lại lịch sử").

`quality_tier` luôn là `"standard"`: replay không tìm được nhóm nào tốt hơn hẳn để gắn High-Q.

## Đọc lại lịch sử

Gọi `get_agent_run_history` cho symbol + method này. Nếu đúng cú phá này (`candle_ts`) vừa bị
`REJECTED` vì một lý do chưa khắc phục, đừng gửi lại. Hỏi
`GET /stats?method=breakout-volume&symbol=<symbol>&direction=<direction>`: chuỗi thua gần đây thì hạ
`confidence` 0.1 và ghi vào `reasons`. Lỗi hoặc rỗng thì bỏ qua.

Chạy song song với trend-pullback và liquidity-sweep: tín hiệu của method này chỉ bị chặn trùng với
**chính nó**. Các chiến lược khác cùng (hoặc ngược) hướng trên coin này là thông tin cho trader, ghi
vào `reasons` nếu bạn biết, không phải lý do bỏ.

## Đặt SL và TP

**`stop_loss = geometry.stop_loss`**, **`take_profits = geometry.take_profits`**, **`rr = geometry.rr`**:
SL cách entry 2 ATR H1, một TP ở 2R. TP này chỉ là **mốc tham khảo** (service bắt buộc phải có), lệnh không
đóng ở đó. Chép nguyên, không thêm TP, không đổi mức, không đặt SL theo
đáy/đỉnh nến (replay: SL theo nến phá tệ hơn).

**Hệ thống quản lý lệnh** (tự làm, Telegram tự in): không chốt ở TP, không chốt từng phần. Mỗi khi
một nến H1 đóng, SL dời theo giá tốt nhất từ lúc vào, cách 1.5R (= 3 ATR H1), chỉ dời theo hướng có lợi. Hết 48 giờ
mà chưa chạm SL thì đóng theo giá lúc đó.

## Lấy giá mới ngay trước khi gửi

Cú phá thường chạy nhanh, còn service từ chối tín hiệu nếu `entry` lệch giá live quá
`risk.max_price_drift_atr` ATR (`price_drift_exceeded`). Vì vậy, khi đã quyết định gửi: **gọi lại
`snapshot <symbol>` một lần, ngay trước `emit_signal`**, rồi lấy `entry`, `stop_loss`,
`take_profits`, `rr`, `candle_ts` từ `geometry` của lần gọi **mới** này (code tính lại từ giá live, bạn
chỉ chép). Nếu lần gọi mới cho `breakout` là `null` hoặc `candle_ts` khác (đã sang nến H1 mới), cú phá
này đã qua: không gửi, kết luận không có setup.

## Bắt buộc trong mỗi tín hiệu

Đúng hình dạng `SignalPayload`: `symbol`, `direction`, `entry`, `stop_loss`, `take_profits`, `rr`,
`confidence`, `reasons`, `method`, `htf`, `ltf`, `candle_ts`.

- `method` = `"breakout-volume"`; `htf`/`ltf` **đúng như prompt ghi** (service từ chối nếu sai:
  `timeframe_mismatch`).
- `entry` = `geometry.entry_reference` của lần snapshot **cuối** (mục trên); `direction` = `geometry.direction`.
- `candle_ts` = `geometry.candle_ts` (giờ mở nến phá, giây), không bao giờ dùng giờ hiện tại.
- `quality_tier` = `"standard"`. Không có `invalidation_level`.


Tin Telegram do service in sẵn, **từ số của bạn và của code**: chiến lược + High-Q, coin + hướng +
`confidence`, Entry · SL, các TP kèm R, khối lượng, khối "Phân tích" ✅/⚠️ (`scorecard`). Các bước quản lý lệnh
(chốt từng phần, dời SL, thoát sớm) không in và cũng không viết trong `reasons`. `reasons` nằm cuối tin, nên **không lặp lại** bất cứ thứ gì ở trên:
không chép giá entry/SL/TP, RR, khối lượng, điểm số, không viết "sai nếu chạm SL", không câu chung chung
đúng với mọi lệnh. Mỗi ý phải là điều người đọc **chưa thấy** trong các con số.

Cách viết, áp cho mọi ý:
- **Không ghi giờ nến** (kiểu "nến 09:00"): giờ trong dữ liệu là UTC, trader đọc theo giờ VN nên sẽ lệch
  7 tiếng. Viết "nến vừa đóng", "nến trước đó", "3 nến gần nhất".
- **Mỗi điều chỉ nói một lần**: một chướng ngại hay một rủi ro đã nêu ở ý này thì không nhắc lại ở ý khác.
- Ý rủi ro bắt đầu bằng "⚠️ ". Khoảng cách tới một mức giá ghi bằng % giá, vd "kháng cự 28.36 chỉ cách
  entry +1%" (không ghi "0.26" hay "0.39R").
- Không viết tắt, không tên field kỹ thuật (`swallow50`, `ema_gap_atr`...).

`reasons`: **tối đa 2 ý**, mỗi ý một câu ngắn (dưới ~90 ký tự), tiếng Việt dễ hiểu:
1. **Cú phá** — phá mốc nào (`level_type`, `level`), và đó là nhịp đầu của xu hướng mới hay tiếp diễn
   (`htf_trend`). Vd "Phá đỉnh gần nhất của sóng giảm 0.2451, H4 vẫn tăng" hoặc "Phá biên trên 197.5 sau
   một ngày đi ngang".
2. **Rủi ro chính**: cú phá thất bại, giá quay lại vùng cũ. `back_inside_range` là `true` thì ghi
   "⚠️ Giá đã quay về dưới/trên mức phá 197.5"; funding cực đoan cùng chiều phá thì nêu.
   Không có hai điều đó mà `move_since_close_atr` ≥ 0.5: "⚠️ Giá đã chạy thêm X ATR từ lúc nến đóng".

## Ghi lại setup bị bỏ (shadow)

Khi `geometry` có đủ `entry`, `stop_loss`, TP nhưng quyết định **không** gửi, gọi
`record_shadow_setup` **đúng 1 lần** trước khi kết luận, với lý do **đầu tiên** đã loại setup (bảng
"Điều kiện bắt buộc", theo thứ tự), hoặc `other` (giải thích trong `reasons`).

Số liệu ghi đúng như snapshot: `entry` = `entry_reference`, `stop_loss`, `take_profits`, `method`,
`htf`, `ltf`, `candle_ts`, `confidence` như tín hiệu thật. `reasons`: 1–2 câu (lý do bỏ, số liệu).

**Không** ghi shadow khi `breakout` là `null` (không có setup), và **không** ghi shadow khi đã gọi
`emit_signal`.
