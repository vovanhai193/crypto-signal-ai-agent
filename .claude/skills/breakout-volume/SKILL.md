---
name: breakout-volume
description: Theo đà khi một nến H1 đóng cửa phá đỉnh/đáy của 55 nến trước (vượt đỉnh/đáy 20 nến ≥ 1 ATR) với volume ≥ 2× trung bình; SL 2 ATR, 1 TP ở 2R. Bắt được nhịp đầu của xu hướng mới mà trend-pullback và liquidity-sweep bỏ lỡ. Entry/SL/TP chỉ là tham khảo, trader quyết định.
---

Đây là phương pháp **đánh theo đà** (momentum breakout). Một nến H1 đóng cửa vượt hẳn ra khỏi vùng
giá của hơn hai ngày qua, kèm volume lớn bất thường, cho thấy dòng tiền mới vừa vào. Giá thường đi
tiếp theo hướng phá thêm một đoạn trước khi nghỉ.

Khác hai phương pháp còn lại: **không** chờ giá hồi (trend-pullback) và **không** cược cú phá là giả
(liquidity-sweep). Vì vậy nó bắt được nhịp đầu của xu hướng mới, kể cả khi EMA H4 còn đang ngược
hướng.

## Vai trò: scanner cho trader, không phải người ra quyết định

Việc của bạn là **trình bày một setup** cho trader xem xét. Trader quyết định vào lệnh hay không;
`entry`, `stop_loss`, `take_profits` chỉ là **mức tham khảo**. Setup đạt mọi điều kiện bắt buộc thì
**gửi**, kèm rủi ro chính trong `reasons`. Không đạt thì **ghi shadow** với đúng lý do.

## Thống kê replay

Replay cơ học 2 năm, 62 coin, phí 0.1% (`docs/research/breakout-volume.md`), đúng luật dưới đây:

- **+0.11R/lệnh** sau phí ở cả giai đoạn dev (7/2024–6/2025) lẫn validation (7/2025–6/2026), winrate
  42–44%. Dương ở 7/9 quý; LONG và SHORT như nhau; khoảng 2/3 số coin có lãi.
- Chưa chắc chắn về thống kê (≈ 1.6 lần sai số), và được chọn từ nhiều biến thể. Đây là luật cơ
  học **khá nhất** của hệ thống, không phải lời hứa thắng.
- Hơn nửa số lệnh thua: kiểu này thắng nhờ lệnh thắng 2R bù cho lệnh thua 1R.
- **Không yếu tố nào xếp hạng được** setup bên trong luật: volume 3× hay 2×, xu hướng H4 cùng hay
  ngược hướng, giá cách EMA20 xa hay gần, nến phá đầu tiên hay nến phá tiếp theo — đều nằm trong
  sai số. Đừng tự cộng/trừ `confidence` theo các yếu tố này.
- Luật gốc lỏng hơn (đỉnh 20 nến, volume 1.5×) chỉ hoà vốn: **cú phá phải mạnh**.

## Khi nào phương pháp này KHÔNG dùng được

1. Nến H1 đã đóng gần nhất **không** đóng ra ngoài đỉnh/đáy 55 nến trước (`breakout` là `null`) —
   không có gì để làm. Không tự tìm cú phá ở nến cũ hơn.
2. Thiếu một điều kiện ở bảng "Điều kiện bắt buộc".
3. `geometry` là `null`.

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>` trả về (giá thật, timestamp là ms giờ mở nến, trừ `candle_ts`):

- **`breakout`** — nến H1 đã đóng gần nhất (`null` nếu nó đóng trong vùng giá cũ ở cả hai phía):
  - `direction` (`LONG` = phá lên, `SHORT` = phá xuống), `bar_ts`, `close`.
  - `range_level`: đỉnh (LONG) / đáy (SHORT) của `range_bars` (55) nến trước; `beyond_range_atr`: giá
    đóng vượt mức đó bao nhiêu ATR H1.
  - `break_ref_level`: đỉnh/đáy của 20 nến trước; `break_atr`: giá đóng vượt **mức này** bao nhiêu ATR H1
    (đúng cách replay đo độ mạnh cú phá).
  - `rel_volume`: volume nến phá ÷ trung bình 50 nến trước.
  - `close_position`: vị trí giá đóng trong nến (1 = đóng sát đầu theo hướng phá).
  - `atr` (ATR H1), `atr_pct`, `ema_fast` và `ema_fast_distance_atr` (giá cách EMA20 H1, ATR).
  - `first_close_beyond`: nến trước còn đóng trong vùng (đây là nến phá đầu tiên).
  - `htf_trend`: EMA20/50 của nến H4 đã đóng so với hướng lệnh — `with` / `against` / `mixed`.
  - `checks` — điều kiện **bắt buộc**: `range_break`, `volume`, `volatility`, `clear_of_d1_zone`.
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
  - `back_inside_range`: giá hiện tại đã quay về bên trong `range_level` chưa.
  - `stop_loss`, `sl_distance_atr` (= 2), `take_profits` (1 mức), `rr` (= 2), `candle_ts`.
- **`confidence`** = `{score, note}` — điểm cố định (0.6), xem mục "`confidence`".
- **`recent_bars`**: 12 nến H1 gần nhất (OHLCV).
- **`funding_rate`**: số thập phân thô (`0.0001` = 0.01%/8h). Có thể `null`.
- **`params`**, **`replay_note`**.

## Điều kiện bắt buộc

Từ `breakout.checks`, xét đúng thứ tự. Điều kiện đầu tiên không đạt là `skip_reason` của shadow:

| `checks.*` | Nghĩa | `skip_reason` |
|---|---|---|
| `range_break` | Giá đóng vượt đỉnh/đáy 55 nến, và vượt đỉnh/đáy 20 nến ≥ 1 ATR H1 | `small_breakout` |
| `volume` | Volume nến phá ≥ 2× trung bình 50 nến | `weak_breakout_volume` |
| `volatility` | ATR H1 trong khoảng của screener (0.8–8% giá) | `volatility_out_of_band` |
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
SL cách entry 2 ATR H1, một TP ở 2R. Chép nguyên, không thêm TP, không đổi mức, không đặt SL theo
đáy/đỉnh nến (replay: SL theo nến phá tệ hơn).

**Hệ thống quản lý lệnh** (tự làm, Telegram tự in): đóng hết ở TP; không chốt từng phần, không dời SL;
hết 24 giờ mà chưa chạm SL/TP thì đóng theo giá lúc đó.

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
`confidence`, Entry · SL, các TP kèm R, khối lượng, khối điểm ✅/⚠️ (`scorecard`), các bước quản lý lệnh
(chốt từng phần, dời SL, thoát sớm). `reasons` nằm cuối tin, nên **không lặp lại** bất cứ thứ gì ở trên:
không chép giá entry/SL/TP, RR, khối lượng, điểm số, không viết "sai nếu chạm SL", không câu chung chung
đúng với mọi lệnh. Mỗi ý phải là điều người đọc **chưa thấy** trong các con số.

Cách viết, áp cho mọi ý:
- **Không ghi giờ nến** (kiểu "nến 09:00"): giờ trong dữ liệu là UTC, trader đọc theo giờ VN nên sẽ lệch
  7 tiếng. Viết "nến vừa đóng", "nến trước đó", "3 nến gần nhất".
- **Mỗi điều chỉ nói một lần**: một chướng ngại hay một rủi ro đã nêu ở ý này thì không nhắc lại ở ý khác.
- Ý rủi ro bắt đầu bằng "⚠️ ". Khoảng cách tới một mức giá ghi bằng % giá, vd "kháng cự 28.36 chỉ cách
  entry +1%" (không ghi "0.26" hay "0.39R").
- Không viết tắt, không tên field kỹ thuật (`swallow50`, `ema_gap_atr`...).

`reasons`: **2–3 ý**, mỗi ý một câu ngắn (dưới ~90 ký tự), tiếng Việt dễ hiểu:
1. **Cú phá** — phá đỉnh/đáy 55 nến ở mức nào (`range_level`) và đó là nhịp đầu của xu hướng mới hay
   tiếp diễn (`htf_trend`). Vd "Phá đỉnh 55 giờ 197.5, nhịp đầu sau 2 ngày đi ngang".
2. **Rủi ro chính**: cú phá thất bại, giá quay lại vùng cũ. `back_inside_range` là `true` thì ghi
   "⚠️ Giá đã quay về dưới/trên mức phá 197.5"; funding cực đoan cùng chiều phá thì nêu.
3. Chỉ khi `move_since_close_atr` ≥ 0.5: "Giá đã chạy thêm X ATR từ lúc nến đóng".

## Ghi lại setup bị bỏ (shadow)

Khi `geometry` có đủ `entry`, `stop_loss`, TP nhưng quyết định **không** gửi, gọi
`record_shadow_setup` **đúng 1 lần** trước khi kết luận, với lý do **đầu tiên** đã loại setup (bảng
"Điều kiện bắt buộc", theo thứ tự), hoặc `other` (giải thích trong `reasons`).

Số liệu ghi đúng như snapshot: `entry` = `entry_reference`, `stop_loss`, `take_profits`, `method`,
`htf`, `ltf`, `candle_ts`, `confidence` như tín hiệu thật. `reasons`: 1–2 câu (lý do bỏ, số liệu).

**Không** ghi shadow khi `breakout` là `null` (không có setup), và **không** ghi shadow khi đã gọi
`emit_signal`.
