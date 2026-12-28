---
name: trend-pullback
description: Vào lệnh thuận xu hướng EMA20/EMA50 H4 khi nhịp hồi H1 sâu ≥ Fibo 0.382, phản ứng tại một vùng (order block H1/H4, đỉnh/đáy sóng trước, hoặc EMA50 H1) bằng nến xác nhận có mẫu nến + volume + đóng qua EMA50.
---

Đây là phương pháp thuận xu hướng (trend-following): chờ xu hướng rõ ở khung lớn, rồi vào
lệnh đúng lúc giá hồi lại một vùng hợp lý trên khung nhỏ. Đây **không phải** breakout (vào
khi giá phá ra khỏi vùng), và cũng không phải bắt đáy/đỉnh đảo chiều — nếu không có một xu
hướng rõ để theo, phương pháp này không có gì để làm.

**Dữ liệu có sẵn.** Mỗi lần gọi `snapshot <symbol>`, agent nhận được cho cả HTF và LTF:

- `last_close`, `ema_fast`, `ema_slow`, `atr`, `rsi`, `last_closed_ts`
- `ema_gap_atr` = `(ema_fast − ema_slow) / atr` và `close_to_ema_fast_atr` =
  `(last_close − ema_fast) / atr` — đã tính sẵn, **có dấu** (dương = phía trên). Dùng
  thẳng các số này, đừng tự tính lại.
- `recent_range` = `{bars, high, low}` — high cao nhất / low thấp nhất của 10 nến đã đóng gần
  nhất. Chỉ để tham khảo, **không** dùng cho SL nữa (xem "Đặt SL").
- `resistance_levels` / `support_levels` — tối đa 3 đỉnh/đáy swing **theo râu nến**
  (high/low) phía trên / phía dưới giá, **xếp từ gần tới xa**. Đây là nguồn TP (xem "Đặt TP").
  Của **HTF** thì đã chia phía theo `last_close` **LTF** (giá mới nhất), không theo nến HTF.
- `nearest_resistance` / `nearest_support` — mức swing gần nhất theo **giá đóng cửa**; chỉ
  dùng để chấm hợp lưu ở LTF, **không** dùng làm TP.

cộng `funding_rate` và `orderbook.{best_bid,best_ask}` ở cấp cao nhất, và **`setup_geometry`** —
hình học SL/RR **đã tính sẵn bằng code** theo đúng công thức ở "Đặt SL"/"Đặt TP", cho hướng mà
thứ tự EMA HTF đang chỉ (`null` nếu thứ tự EMA HTF không rõ):

- `direction`, `entry_reference` (giá **hiện tại** lúc snapshot, giữa bid/ask — chính là `entry`), `atr` (LTF)
- `move_since_close_atr` = giá đã chạy bao xa theo hướng lệnh kể từ lúc nến xác nhận đóng (ATR LTF, âm = lùi lại)
- `pullback_leg` = `{trend_extreme, trend_extreme_ts, pullback_extreme, bars_since_trend_extreme}`
  — đỉnh (LONG) / đáy (SHORT) xu hướng trong `params.leg_lookback_bars` nến LTF gần nhất, và
  đáy (LONG) / đỉnh (SHORT) của nhịp hồi tính từ đó tới nay. `null` = nến mới nhất chính là
  đỉnh/đáy đó, tức **chưa có nhịp hồi nào**.
- `stop_loss`, `sl_distance_atr` = `|entry − stop_loss| / atr`. `null` nếu không có nhịp hồi,
  hoặc SL theo công thức rơi sai phía `entry`.
- `targets` = `[{level, rr}]` — các mức `resistance_levels` (LONG) / `support_levels` (SHORT)
  HTF nằm **đúng phía** `entry`, gần → xa, kèm RR theo `stop_loss` ở trên.
- `trend_extreme_target` = `{level, rr}` — RR tới chính `trend_extreme` (nơi nhịp hồi bắt đầu).
- `tp_plan` = `{take_profits, rr, rr1, tp1_source, one_tp}` — TP đã chọn sẵn theo luật ở "Đặt TP"; `null` nếu không có
  mức nào hợp lệ.
- `order_block_touch` = `{timeframe, low, high, candle_ts, kind}` — order block (OB) HTF hoặc LTF mà râu
  nhịp hồi đã chạm: vùng cung (SHORT) / cầu (LONG), là nến ngược màu cuối cùng trước cú phá cấu
  trúc. `kind` = `"order_block"`, hoặc `"breaker"`: OB **phía bên kia** đã bị giá đóng cửa xuyên
  qua, nay đổi vai (cung cũ thành cầu cho LONG). `null` = chưa chạm vùng nào. Xem "Điều kiện bắt buộc 2".
  Code đã loại sẵn vùng không phải OB thật: nến OB không có thân (doji), vùng cao quá 1.5 ATR, nến OB
  quá cũ (tính từ chính nến đó), breaker chỉ bị phá sát mép, hoặc giá chưa từng rời vùng (đỉnh/đáy xu
  hướng cách mép vùng < 1 ATR). `null` thì không có OB — **không tự tìm vùng khác trong nến**.
- `setup_zone` = `{zones, zone_type, confluence, fib_band, entry_to_zone_atr, pullback_fib}` — nơi nhịp
  hồi có thể dừng, code tính sẵn (`null` khi chưa có nhịp hồi). Ba loại vùng:
  - `order_block` — chính `order_block_touch` ở trên;
  - `prior_high` — đỉnh (LONG) / đáy (SHORT) của sóng trước nằm trong sóng đẩy, đã bị sóng đẩy đóng
    vượt rõ, nay nhịp hồi chạm lại: kháng cự cũ thành hỗ trợ (và ngược lại);
  - `ema50` — EMA50 LTF.
  Mỗi vùng trong `zones` có `at_reaction`: nến xác nhận hoặc nến ngay trước nó đã có râu chạm vùng.
  `zone_type` = các vùng **đã phản ứng** nối bằng "+", vd `"order_block+ema50"`; `null` = không phản
  ứng ở vùng nào. `confluence` = số vùng đã phản ứng, cộng 1 nếu vùng nằm trong Fibo 0.5–0.618
  (`fib_band`). `entry_to_zone_atr` = entry cách vùng gần nhất (ATR LTF, 0 = trong vùng).
  `pullback_fib` = `{impulse_start, trend_extreme, pullback_depth, entry_fib, levels}`: nhịp hồi đã sâu
  bao nhiêu so với sóng đẩy (0 = còn ở đỉnh/đáy xu hướng, 1 = về hết điểm bắt đầu sóng đẩy).
- `stop_entry` = `{level, valid_bars, distance_atr}` (`null` khi giá đã vượt mức này) — mức cho **cách vào thận trọng**: lệnh chờ
  buy-stop (LONG) ở đỉnh / sell-stop (SHORT) ở đáy của nến phản ứng (nến LTF vừa đóng), hiệu lực
  `valid_bars` nến. Chỉ để gợi ý cho trader trong `reasons`; `entry` của tín hiệu vẫn là
  `entry_reference`. Replay (`docs/research/trend-confirmation.md`): ít lệnh hơn ~18%, winrate cao hơn
  ~2 điểm, R trung bình ngang cách vào ngay.

và **`review`** — các dữ kiện của bản rà soát chiến lược (`docs/strategies-review.md`), code tính:

- `trend_strength` = `{htf_ema_gap_atr, min, close_to_htf_ema_fast_atr, max, ok}` — khoảng cách
  EMA20–EMA50 HTF theo ATR HTF (đã đổi dấu theo hướng lệnh) phải ≥ `min`, và giá không cách EMA20
  HTF quá `max` ATR HTF (đuổi giá).
- `ob_score` = `{score, parts, ...}` — điểm của vùng đã chạm, 0–5.5: thân nến OB lớn (+1 / +0.5),
  volume nến OB cao (+1 / +0.5), vị trí hợp lý so với đỉnh/đáy xu hướng (+1 / +0.5), **chưa bị
  test** từ lúc hình thành (+1.5), gần EMA20 LTF (+1 / +0.5). `null` khi chưa chạm OB nào.
  **Không phải điều kiện bắt buộc**: replay 19/12/2026 cho thấy lọc điểm ≥ 3.5 làm kết quả tệ hơn
  (`docs/research/strategies-review-replay.md`). Dùng để mô tả vùng trong `reasons` và cho nhãn High-Q.
- `ob_fib` = `{impulse_start, trend_extreme, ob_fib_near, ob_fib_far, pullback_depth, zone, in_zone}`
  — vùng đã chạm nằm ở mức Fibonacci nào của sóng đẩy (0 = đỉnh/đáy xu hướng, 1 = điểm bắt đầu sóng
  đẩy). `in_zone` = vùng chồng lên `zone` (0.5–0.618). `null` khi chưa chạm vùng nào. **Chỉ là fact,
  không phải điều kiện và không cộng/trừ `confidence`**: replay 19/12/2026 chưa cho thấy nó tốt hơn ổn
  định (`docs/research/trend-fib.md`), đang được forward test. Số này đã có trong dòng điểm của
  Telegram, đừng chép lại vào `reasons`.
- `poc` = `{level, impulse_ts, entry_to_poc_atr, at_poc}` — `level` là mức giá có nhiều volume nhất của sóng đẩy
  (PoC); `at_poc` = nhịp hồi vừa phản ứng tại đó. `null` khi không đo được. **Không phải
  điều kiện gửi lệnh và không cộng/trừ `confidence`** (`docs/research/trend-poc.md`); chỉ cần cho nhãn High-Q.
  Telegram đã có dòng này, đừng chép lại vào `reasons`.
- `confirmation` = `{pattern, volume_ratio, volume_ok, close_beyond_ema_slow, ok}` — nến LTF vừa đóng
  có phải nến xác nhận không, **cần đủ cả 3**: (a) `pattern` = `"engulfing"` (nến cùng chiều lệnh, thân
  bao trọn thân nến ngược chiều ngay trước nó; nến đó nhỏ thì tính cả nến ngược chiều liền trước nữa, tối đa 2 nến — `engulfed_bars` = số nến bị nhấn chìm — cả chuỗi phải có thân thật), `"morning_star"` (LONG) / `"evening_star"` (SHORT) (3 nến: nến ngược chiều thân thật, nến thân nhỏ nằm ở nửa dưới thân nến đầu (LONG), rồi nến cùng chiều lệnh thân thật đóng vượt điểm giữa thân nến đầu), `"engulfing_after_pause"` (nhấn chìm nhưng giữa nến ngược chiều và nến xác nhận có 1–2 nến nghỉ thân nhỏ, `pause_bars` = số nến nghỉ; có giá trị như các mẫu khác) hoặc `"pinbar"` (râu ngược
  nhịp hồi ≥ 2× thân và ≥ 50% cả nến, đóng ở 1/3 phía lệnh); (b) volume ≥ `params.reaction_volume` ×
  trung vị 12 nến trước; (c) đóng qua EMA50 LTF (trên với LONG). `ok` = đủ cả 3.
- `pullback_break` (nến xác nhận có đóng vượt đỉnh/đáy hồi gần nhất không) và `wait_zone` (vùng giá hồi lại 38–50%
  nến xác nhận) — **chỉ là fact**, không phải điều kiện, không cộng/trừ `confidence`, không đổi `entry`. Telegram đã có
  dòng riêng cho cả hai, đừng chép vào `reasons`.
- `filters` = `{volatility, session, crowding, open_interest_change}`:
  - `volatility.ok` — ATR H1 / giá trong `band` (%): ngoài khoảng là quá yên hoặc quá loạn.
  - `session.label` — `prime` (14–21h UTC+7), `thin` (0–7h UTC+7, thanh khoản mỏng), `normal`.
  - `crowding.crowded` — `true` khi phe cùng hướng lệnh đã quá đông: LONG với funding >
    `funding_long_max` **và** OI 4h tăng ≥ `oi_up_pct` %; SHORT với funding < `funding_short_min`
    và OI tăng. `null` khi thiếu dữ liệu.
- `checks` — từng điều kiện bắt buộc đã đạt chưa (`true`/`false`), đúng thứ tự xét:
  `trend_strength`, `pullback_age`, `setup_zone`, `pullback_depth`, `confirmation`, `near_zone`,
  `volatility`, `not_crowded`, `clear_of_d1_zone`.
- `d1_zone` = `{counter_trend, counter_reasons, atr_d1, zones, nearest, at_zone, blocked}` — D1 đang đi
  ngược lệnh không (`counter_trend`), các vùng cản D1 phía trước entry (`zones`: đỉnh thấp hơn gần nhất,
  đáy cũ đã bị phá, EMA50 D1), vùng gần nhất (`nearest`, `distance_atr` theo ATR ngày) và entry đã chạm
  vùng đó chưa (`blocked` = D1 ngược lệnh **và** entry ở vùng).
  Thiếu dữ liệu D1 thì `counter_trend` là `null`, không chặn.
- `high_q` = `{..., passed}` — nhãn **High-Q**: mọi `checks` đạt, `confluence` ≥ 2 (vd OB trùng EMA50,
  hoặc vùng nằm trong Fibo 0.5–0.618), RR1 ≥ 1.5, funding không cực đoan, `poc.at_poc` là `true` (từ 29/12/2026).

**Dùng thẳng các số trong `setup_geometry`, không tự tính lại SL hay RR** — đây là phép tính
tất định; tự làm lại bằng tay chỉ thêm sai số. Tên khung `htf`/`ltf`
và các ngưỡng `risk.*` (`min_rr`, `min_rr_tp2`, `max_rr`, `max_price_drift_atr`, `max_price_drift_pct`) có sẵn trong phần "Giá
trị cấu hình đang chạy" của prompt — dùng đúng các số đó, không đoán.

**Điều kiện bắt buộc cần 2 lần gọi thị trường**: một lần `snapshot` (cho cả HTF và LTF), cộng
một lần `fetch_ohlcv` lấy 10 nến LTF gần nhất — để đọc đúng nến xác nhận (nến cuối cùng trong
kết quả) khi chấm `confidence` và viết `reasons`.

Cả hai lần gọi đều rẻ và tất định; đổi lại, phương pháp tránh được việc vào lệnh khi giá đã
chạy quá xa (xem phần dưới). Mọi chỗ cần nhiều hơn 2 lần gọi thị trường này (ví dụ xem thêm
nến HTF để tìm swing xa hơn khi `resistance_levels`/`support_levels` không đủ mức, hoặc kiểm
tra tương quan BTC) đều được nói rõ là **tùy chọn**.

## Khi nào phương pháp này KHÔNG dùng được

1. HTF không có xu hướng rõ — EMA20 và EMA50 đi ngang, đan xen nhau, hoặc khoảng cách giữa
   chúng quá hẹp (xem ngưỡng cụ thể ở "Đọc xu hướng (HTF)") — không có gì để theo.
2. Giá LTF đóng sai phía EMA50 LTF (dưới với LONG), hoặc giá LTF hiện tại đã nằm sai phía so với
   `ema_slow` HTF (xem "Đọc xu hướng (HTF)") — dấu hiệu xu hướng HTF đã đổi từ lúc nến đó đóng.
3. Nhịp hồi còn quá non hoặc quá nông (< Fibo 0.382), không phản ứng tại vùng nào, nến xác nhận thiếu
   mẫu nến / volume, hoặc entry đã cách vùng quá xa (xem "Vùng vào lệnh và nến xác nhận").
4. SL (theo đáy/đỉnh nhịp hồi) xa quá khoảng cho phép, hoặc `tp_plan` là `null` (xem "Đặt SL"/"Đặt TP").
5. Thị trường không phù hợp: biến động ngoài khoảng, hoặc phe cùng hướng lệnh đã quá đông (xem
   "Điều kiện bắt buộc 3").
6. `confidence` tính ra dưới 0.5 (xem "Bắt buộc trong mỗi tín hiệu") — chờ setup khác thay
   vì gửi một tín hiệu yếu.

## Đọc xu hướng (HTF)

Tính từ một lần gọi snapshot trên HTF. Hai điều kiện dưới đây đều **bắt buộc**:

- **Thứ tự EMA**: **TĂNG** nếu `last_close > ema_fast > ema_slow`; **GIẢM** nếu ngược lại.
  Không rõ ràng theo thứ tự này → dừng lại, không có setup.
- **Xu hướng đủ mạnh**: `review.checks.trend_strength` là `true` — EMA20 và EMA50 HTF tách nhau
  ≥ `review.trend_strength.min` ATR HTF, và giá chưa cách EMA20 HTF quá `review.trend_strength.max`
  ATR HTF. EMA đi ngang / mới tách một chút không phải xu hướng đủ rõ; giá đã chạy quá xa EMA20
  HTF là đang đuổi. Không đạt → bỏ setup (shadow `weak_trend` nếu đã có SL và TP cụ thể).

**Dữ liệu HTF không được cũ hơn thực tế**: giá hiện tại vẫn phải nằm đúng phía `ema_slow`
**HTF** theo hướng vừa xác định (trên với TĂNG, dưới với GIẢM) — ưu tiên dùng
`orderbook.best_bid`/`best_ask` (trung bình hai giá này) nếu có, vì đây là dữ liệu sống
nhất; nếu không, dùng `last_close` **LTF**. Nến HTF có thể đã đóng từ nhiều giờ trước; nếu
giá đã chạy qua khỏi `ema_slow` HTF theo hướng ngược lại từ lúc đó, xu hướng HTF coi như đã
đổi — dừng lại, không dùng dữ liệu HTF đã lỗi thời này.

Agent **có thể** (không bắt buộc) đọc thêm nến HTF qua `fetch_ohlcv`, để xác nhận khoảng cách giữa `ema_fast` và `ema_slow` đang nới rộng dần
(xu hướng có động lượng). Đây là một bước chẩn đoán bổ sung giúp tăng độ tin cậy, **không
phải** điều kiện bắt buộc để có setup — không cần thêm lần gọi nào ngoài 2 lần đã nêu ở trên
nếu không muốn.

## Vùng vào lệnh và nến xác nhận (LTF)

Trên LTF chỉ dùng **EMA50** (`ema_slow`): giá phải đóng đúng phía nó. EMA20 LTF **không** còn là điều
kiện (20/12/2026). Nơi nhịp hồi phải tới là **một vùng** (OB, đỉnh/đáy sóng trước, hoặc EMA50) và nến
xác nhận phải phản ứng **tại** vùng đó. Symbol tới được đây đã qua screener, nhưng screener chạy ở một
thời điểm khác với lúc agent xác nhận — giá có thể đã chạy tiếp. **Không dựa vào việc đã qua screener để
bỏ qua các điều kiện dưới đây** — phải tự kiểm tra lại bằng dữ liệu mới nhất.

**Điều kiện bắt buộc 1 — đúng phía EMA50 LTF** (từ snapshot LTF):
- **LONG**: `last_close > ema_slow` trên LTF.
- **SHORT**: `last_close < ema_slow` trên LTF.

Sai phía → chưa có setup, dừng (không ghi shadow).

**Điều kiện bắt buộc 2 — nhịp hồi, vùng và nến xác nhận** (từ `review.checks`, code tính sẵn; xét đúng
thứ tự này, thiếu điều nào thì dừng ở điều đó):

1. **Đủ tuổi** (`pullback_age`): nhịp hồi ≥ `params.min_pullback_bars` nến LTF tính từ đỉnh/đáy xu hướng.
2. **Có vùng** (`setup_zone`): `setup_zone.zone_type` khác `null` — nến xác nhận hoặc nến ngay trước nó
   đã chạm ít nhất một vùng: OB/breaker hợp lệ, đỉnh/đáy sóng trước, hoặc EMA50 LTF. Không tự tìm vùng
   bằng mắt.
3. **Hồi đủ sâu** (`pullback_depth`): `setup_zone.pullback_fib.pullback_depth` ≥ `params.min_pullback_fib`
   (0.382). Hồi nông hơn thì dù xu hướng mạnh tới đâu cũng **không** phải vùng vào hợp lý.
4. **Nến xác nhận** (`confirmation`): `review.confirmation.ok` — đủ cả mẫu nến (nhấn chìm, nhấn chìm cách nến nghỉ, sao mai/sao hôm hoặc pinbar),
   volume và đóng qua EMA50 LTF.
5. **Entry sát vùng** (`near_zone`): `setup_zone.entry_to_zone_atr` ≤ `params.max_entry_to_zone_atr`
   (1 ATR LTF) và giá hiện tại vẫn đúng phía EMA50 LTF. Xa hơn là đã đuổi giá; lùi qua EMA50 là nến xác nhận đã hỏng.

Thiếu một điều → **bỏ setup**, kể cả khi mọi yếu tố khác đẹp. Không tự nhìn nến để thay cho các dữ kiện
này, không bù bằng `confidence`. Nếu `setup_geometry` có `stop_loss` và `tp_plan` khác `null` thì **vẫn
phải gọi `record_shadow_setup`** trước khi kết luận, `skip_reason` theo điều thiếu đầu tiên:
`pullback_too_young` → `no_setup_zone` → `shallow_pullback` → `no_confirmation` → `far_from_zone`.

**Điều kiện bắt buộc 3 — thị trường phù hợp** (từ `review.checks`):
- `volatility` là `true` — không thì shadow `volatility_out_of_band`.
- `not_crowded` là `true` — phe cùng hướng lệnh chưa quá đông (funding + OI). Không thì shadow
  `crowded_futures`.

**Điều kiện bắt buộc 4 — chưa tới vùng cản D1** (từ `review.checks.clear_of_d1_zone`): ta đánh daily, theo
xu hướng H4, nên D1 đi ngược lệnh là bình thường — đó chỉ là nhịp hồi H4 trong một nhịp lớn hơn, vẫn ăn
được khi giá còn cách cản D1. Chỉ bỏ khi nhịp hồi đã chạm cản mạnh của D1 (đỉnh thấp hơn gần nhất, đáy
cũ đã bị phá, EMA50 D1) — lúc đó `clear_of_d1_zone` là `false` thì shadow `d1_zone`. Hiện check này đang tắt
trong config (luôn `true`): `d1_zone.blocked` = true chỉ là rủi ro mà tin Telegram đã hiện bằng dòng ❗ — đừng
nhắc lại trong `reasons` kèm số, và đừng bỏ setup vì nó.

*Đồng bộ giữa hai lần gọi*: nến cuối cùng trong kết quả `fetch_ohlcv` phải có `timestamp`
khớp với `last_closed_ts` (LTF) của snapshot. Nếu lệch (một nến mới đã đóng giữa hai lần
gọi) — gọi lại `fetch_ohlcv` một lần nữa để lấy đúng nến xác nhận mới nhất, dùng kết quả đó.

Đủ cả bốn điều kiện trên (và xu hướng đủ mạnh ở phần HTF) mới được vào lệnh.

**`entry` = `setup_geometry.entry_reference`**: giá thật lúc snapshot, không phải giá đóng nến và không
phải một điểm nào khác trong vùng. Nến xác nhận vẫn xét trên nến đã đóng; SL, TP, RR đã được code tính theo
`entry` này. Giá đã chạy quá xa vùng, hoặc đã lùi lại qua EMA50 LTF, thì `near_zone` là `false` → bỏ.

## Lấy giá mới ngay trước khi gửi

Hệ thống từ chối tín hiệu nếu `entry` lệch giá live quá `risk.max_price_drift_atr` ATR
(`price_drift_exceeded`). Vì vậy, khi đã quyết định gửi: **gọi lại
`snapshot <symbol>` một lần, ngay trước `emit_signal`**, rồi lấy `entry`, `stop_loss`, `take_profits`,
`rr`, `stop_entry`, `quality_tier` từ lần gọi **mới** này. Chỉ chép, không tự tính. Nếu lần gọi mới có một điều kiện
trong `review.checks` là `false` hoặc `sl_distance_atr` > 3.5: không gửi, ghi shadow như thường với số của lần
gọi mới. Nếu không còn `tp_plan`, hoặc `last_closed_ts` LTF đã khác (sang nến mới): không gửi, kết luận không
có setup.

## Hợp lưu

Nhiều vùng trùng nhau (`setup_zone.confluence` ≥ 2) là hợp lưu tốt — nêu ngắn trong ý điểm cộng của
`reasons`.

## Yếu tố phụ (nuôi `confidence`)

Các yếu tố dưới đây không phải điều kiện bắt buộc — chúng chỉ nâng hoặc hạ `confidence`
tùy mức độ có mặt. Ngưỡng ghi cụ thể bên dưới để mỗi lần chạy chấm nhất quán, không phụ
thuộc cảm giác "cực đoan"/"bất thường" là bao nhiêu:

- **Độ mạnh của nến xác nhận**: thân nến đóng gần mức cao (LONG) / thấp (SHORT) của chính
  nó, không phải doji (thân rất nhỏ so với toàn bộ nến) — dùng lại đúng nến cuối cùng trong
  10 nến `fetch_ohlcv` đã lấy, không cần gọi thêm. Nến xác nhận yếu (doji, đóng
  giữa nến) → hạ confidence, không phải lý do loại bỏ setup (điều kiện loại đã nằm ở mục
  trên).
- **`rsi` (LTF) tại nến xác nhận**: `rsi > 70` (LONG) hoặc `rsi < 30` (SHORT) nghĩa là giá
  đã chạy khá xa ngay tại thời điểm xác nhận — cùng nhóm rủi ro với "chưa chạy quá xa" ở
  trên, chỉ là chưa đủ để loại hẳn — hạ confidence. (Không phải "nhịp hồi chưa kết thúc":
  RSI cao lúc này là dấu hiệu đang đuổi giá, không phải dấu hiệu còn dư địa.)
- **Phiên** (`review.filters.session.label`): `thin` (0–7h UTC+7, thanh khoản mỏng) → hạ
  confidence; `prime` (14–21h UTC+7) → có thể nâng nhẹ. Không phải lý do loại setup.
- **`funding_rate`**: field này là số thập phân thô (ví dụ `0.0001` nghĩa là 0.01%/8h, **không
  phải** số `0.01`). Ngưỡng: `funding_rate > 0.0001` khi đang định LONG, hoặc
  `funding_rate < -0.0001` khi đang định SHORT — dấu hiệu một phía đã quá đông, rủi ro bị
  squeeze ngược, hạ confidence.
- **`orderbook`**: chỉ có `best_bid`/`best_ask` (không có độ sâu), nên chỉ đọc được độ
  rộng spread (`best_ask - best_bid`). `spread / last_close > 0.05%` (LTF) là dấu hiệu
  thanh khoản kém quanh entry — hạ confidence. (Không dùng ngưỡng theo `atr`: với
  `screener.min_atr_pct` hiện tại, một ngưỡng `0.1× atr` gần như không bao giờ xảy ra trên
  top coin theo volume — xem `toolkit/screener.py`.)
- **Chướng ngại trước TP1** (xem "Đặt TP"): có mức trong `setup_geometry.targets` nằm gần hơn
  TP1 (RR dưới `risk.min_rr`), tức giá phải phá qua nó mới tới TP1 — hạ confidence. Có TP2
  không phải là chướng ngại. Hạ mạnh hơn nếu mức chướng ngại đó cách entry dưới `0.5×` khoảng `|entry − SL|` (kháng
  cự/hỗ trợ nằm sát ngay trên/dưới điểm vào).
- **Tương quan BTC** (bỏ qua nếu symbol chính là BTC/USDT:USDT): nếu đang định SHORT một
  altcoin trong khi BTC/USDT:USDT tự nó đang **TĂNG** theo đúng "Đọc xu hướng (HTF)" áp cho
  BTC (hoặc ngược lại, LONG altcoin khi BTC đang **GIẢM**) — rủi ro tương quan: altcoin hiếm
  khi đi ngược BTC bền, kể cả khi BTC chưa có nến xác nhận riêng của nó. Gọi thêm 1 lần
  `snapshot BTC/USDT:USDT` nếu muốn kiểm tra; không bắt buộc.

## Đọc lại lịch sử của đúng setup này

Nếu gọi được, hỏi `GET /stats?method=trend-pullback&symbol=<symbol>&direction=<direction>`
trước khi chốt confidence — đây là lịch sử của **chính setup đang xét** (cùng coin, cùng
hướng, cùng phương pháp), không phải thống kê chung chung.

Nhìn vào `recent_outcomes` (vài lần gần nhất) nhiều hơn là `win_rate` tổng của field đó —
một chuỗi thua liên tiếp gần đây trên đúng coin + hướng này đáng để hạ confidence hoặc bỏ
qua, kể cả khi `win_rate` dài hạn vẫn ổn (dài hạn có thể đang được kéo lên bởi một giai đoạn
thị trường đã qua).

Đây là thông tin tham khảo thêm, không phải điều kiện bắt buộc — hệ thống có thể chưa có đủ
lịch sử (mới chạy, hoặc setup này hiếm gặp), và việc gọi `/stats` thất bại hay trả về rỗng
không được chặn việc ra tín hiệu.

## Đặt SL

SL = điểm cực trị của **chính nhịp hồi đang xét**, cộng thêm buffer **theo độ biến động** để tránh
bị quét bởi nhiễu giá ngay sát mức. Code đã tính sẵn: **`stop_loss = setup_geometry.stop_loss`**.

- Nhịp hồi = đoạn giá từ `pullback_leg.trend_extreme` (đỉnh xu hướng gần nhất với LONG, đáy với
  SHORT, trong `params.leg_lookback_bars` nến LTF) tới nến hiện tại.
- Buffer = max(bội số ATR theo ATR% H1: < 1.2% → 0.6, 1.2–2% → 0.8, > 2% → 1.0; 0.35 × khoảng
  entry → đáy/đỉnh hồi), và SL không bao giờ gần entry hơn 0.7 ATR. Buffer đã dùng:
  `params.sl_buffer_used_atr`.
- **LONG**: SL **DƯỚI** `entry`. **SHORT**: SL **TRÊN** `entry`.

Vì sao không lấy cực trị của 10 nến cố định như trước: cửa sổ cố định hay kéo cả đoạn giá
**trước** khi nhịp hồi bắt đầu, làm SL xa hơn cần thiết. Replay cơ học trên dữ liệu thật
(`docs/research/sl-geometry.md`) cho thấy SL theo đáy/đỉnh của chính nhịp hồi tốt hơn rõ.

**Không có SL hợp lệ → không có setup**: `setup_geometry` là `null`, `pullback_leg` là `null`
(chưa có nhịp hồi nào), hoặc `stop_loss` là `null` (giá đã vượt qua đáy/đỉnh nhịp hồi — giả
thuyết đã sai). Dừng, không ghi shadow.

**Chặn khoảng cách**: `sl_distance_atr` phải ≤ `3.5`. Xa hơn — nhịp hồi không còn gọn — **bỏ hẳn
setup**, đừng nắn buffer hay SL cho vừa khoảng. (Không còn sàn riêng: code đã ép SL ≥ 0.7 ATR.)

Nhắc lại nguyên tắc cốt lõi: SL phải nằm ở nơi mà nếu giá chạm tới, giả thuyết trend-pullback
đã sai — không đặt SL "cho đẹp RR".

## Đặt TP

**Dùng thẳng `setup_geometry.tp_plan`** = `{take_profits, rr, rr1, tp1_source, one_tp}` — code đã
chọn theo luật của bản rà soát:
- **TP1** = đỉnh (LONG) / đáy (SHORT) swing LTF có **volume cao** (≥ 1.3× trung vị) nằm trong khoảng
  `risk.min_rr` tới dưới 2R (`tp1_source = "volume_swing"`); không có thì TP1 = **1.5R**
  (`"fixed_r"`).
- **TP2** = mức swing HTF gần nhất (`targets`) cách entry ≥ **3R** (≤ `risk.max_rr`).
- Không có TP2 (hoặc TP1 gần hơn 1.1R) → chỉ **1 TP ở TP1** (`one_tp = true`).

Chép nguyên `take_profits` và `rr` vào tín hiệu, đủ cả 2 TP nếu có. Không thêm, bớt hay đổi mức.
`tp_plan` là `null` (không có SL) → không có setup.

**Cách hệ thống quản lý lệnh** (tự làm, không đổi cách chọn TP — Telegram tự in các dòng này):
- 2 TP: chạm TP1 chốt đủ phần để lời ≥ 1R (tỷ lệ = 1 / R của TP1, vd 1.5R → 67%) và dời SL về entry;
  phần còn lại chạy tới TP2, SL kéo theo đáy/đỉnh swing LTF gần nhất đã xác nhận.
- 1 TP: chạm TP thì đóng hết.

Mức trong `targets` nằm gần hơn TP1 là **chướng ngại**: nêu ngắn trong `reasons` và tính vào
`confidence` (xem "Yếu tố phụ").

## Bắt buộc trong mỗi tín hiệu

Signal phải đúng hình dạng `shared/schemas.py::SignalPayload`: `symbol`, `direction`
(`"LONG"` hoặc `"SHORT"`), `entry`, `stop_loss`, `take_profits`, `rr`, `confidence`,
`reasons`, `method`, `htf`, `ltf`, `candle_ts`.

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
- Không viết tắt, không tên field kỹ thuật (`pullback_depth`, `ema_gap_atr`...).

`reasons`: **tối đa 2 ý**, mỗi ý **một câu ngắn (dưới ~90 ký tự)**, tiếng Việt thường, như nhắn cho
một trader khác. Vùng vào, độ sâu nhịp hồi, nến xác nhận và volume đã có dòng riêng ở khối điểm; SL/TP đã in
ở trên: không viết lại. Theo thứ tự:
1. **Rủi ro chính** — điểm trừ quan trọng nhất (cái đã làm hạ `confidence`), gồm cả chướng ngại trước TP1,
   vd "⚠️ Kháng cự 4h 28.36 chỉ cách entry +1%, dễ bị chặn trước TP". Không có điểm trừ đáng kể thì nêu
   điểm cộng mạnh nhất (không có ⚠️).
2. **Vào thận trọng** — chép `stop_entry.level` và `valid_bars`, vd (LONG) "Vào chắc hơn: chờ giá vượt
   182.6 (buy-stop), trong 3 giờ tới" / (SHORT) "Vào chắc hơn: chờ giá thủng 46890 (sell-stop), trong 3
   giờ tới" (giờ = số nến × khung LTF). Bỏ ý này khi `stop_entry` là `null`.

Không dùng tên field kỹ thuật (`ema_gap_atr`, `sl_distance_atr`...). Phần lập luận đầy đủ để ở câu
trả lời cuối, không nhồi vào `reasons`.

`confidence` (0.0–1.0):
- Nhiều yếu tố phụ thuận và hợp lưu rõ ràng → từ 0.7 trở lên.
- Điều kiện bắt buộc đủ, có một vài yếu tố phụ thuận hoặc trung tính → từ 0.5 đến dưới 0.7.
- **Dưới 0.5, không gửi signal** — áp dụng khi điều kiện bắt buộc tuy đủ nhưng xảy ra ít
  nhất một trong các trường hợp: (a) từ hai yếu tố phụ trở lên nghịch chiều rõ ràng theo
  đúng ngưỡng đã nêu (ví dụ `rsi` qua ngưỡng cực đoan cùng lúc `funding_rate` qua ngưỡng
  cực đoan ngược hướng); (b) nhịp hồi quá cũ để tin là một nhịp hồi thật
  (`pullback_leg.bars_since_trend_extreme` gần chạm `params.leg_lookback_bars`)
  **và** không có hợp lưu nào khác bù lại (`setup_zone.confluence` < 2, không yếu tố phụ nào
  thuận). Gặp một trong hai, chờ setup khác.

`quality_tier` = `"high_q"` nếu `review.high_q.passed` là `true`, ngược lại `"standard"` — chép đúng
dữ kiện, không tự nâng. Telegram hiện ⭐ High-Q và thống kê tách riêng nhóm này.

`method` = `"trend-pullback"`. `htf`/`ltf` lấy theo preset đang chạy — dùng đúng vai trò,
không hardcode tên khung giờ cụ thể. `candle_ts` = `last_closed_ts` của nến LTF xác nhận,
lấy từ snapshot — không bao giờ dùng giờ hiện tại.

## Ghi lại setup bị bỏ (shadow)

Khi đã tính ra **đủ `entry`, `stop_loss` và ít nhất một TP cụ thể** nhưng quyết định **không**
gửi tín hiệu, gọi `record_shadow_setup` **đúng 1 lần** trước khi kết luận. Đây không phải tín
hiệu: không ai được báo, không tính vào thống kê thật — hệ thống chỉ theo dõi xem nếu đã vào
thì lệnh đó thắng hay thua, để biết quy tắc vừa loại nó có đúng không.

`skip_reason` — chọn đúng lý do **đầu tiên** đã loại setup:
- `weak_trend` — `review.checks.trend_strength` là `false`.
- `pullback_too_young` — nhịp hồi chưa đủ `params.min_pullback_bars` nến.
- `no_setup_zone` — `review.checks.setup_zone` là `false`.
- `shallow_pullback` — `review.checks.pullback_depth` là `false`.
- `no_confirmation` — `review.checks.confirmation` là `false`.
- `far_from_zone` — `review.checks.near_zone` là `false`.
- `volatility_out_of_band` — `review.checks.volatility` là `false`.
- `crowded_futures` — `review.checks.not_crowded` là `false`.
- `d1_zone` — `review.checks.clear_of_d1_zone` là `false`.
- `sl_out_of_range` — `sl_distance_atr` > 3.5.
- `low_confidence` — mọi điều kiện đạt nhưng `confidence` < 0.5.
- `other` — lý do khác, giải thích trong `reasons`.

Số liệu ghi đúng như setup đã tính, **không sửa cho đẹp**: `entry` = `entry_reference`,
`stop_loss` = `setup_geometry.stop_loss` (kể cả khi `sl_distance_atr` nằm ngoài khoảng cho phép).
`take_profits` = `tp_plan.take_profits`. `quality_tier` như tín hiệu thật.

`confidence` bỏ trống nếu chưa chấm tới bước đó. `reasons` ngắn gọn, 1–3 ý: lý do bỏ + các con
số chính (RR từng mức, khoảng cách SL theo `atr`).

**Không** ghi shadow khi chưa có setup cụ thể (HTF không có thứ tự EMA, chưa đạt điều kiện bắt buộc
1 trên LTF, `setup_geometry.stop_loss` hoặc `tp_plan` là `null`). Thiếu xu hướng đủ mạnh, điều kiện
bắt buộc 2 hoặc 3 thì **phải** ghi. Và **không** ghi khi đã gọi `emit_signal` — nếu
service từ chối tín hiệu, service tự lưu nó thành shadow.
