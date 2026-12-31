# Chi tiết từng chiến lược

Luật đang chạy, vì sao chọn như vậy và kết quả replay của từng chiến lược. Đọc mục của chiến lược **trước khi** sửa nó.
Luật chung cho mọi chiến lược ở [`CLAUDE.md`](../CLAUDE.md); số liệu gốc ở [`research/`](./research/).

## liquidity-sweep

liquidity-sweep: preset `sweep` (H4 pool / H1 cú quét / M15 CHoCH); fact ở `toolkit/liquidity.py`
(dùng chung với replay) + `toolkit/sweep.py`. Pool gồm cả đỉnh/đáy ngày/tuần trước (`period_pools`). Replay cơ học hơi lỗ sau phí; SKILL là **scanner cho
trader** (gửi setup kèm độ tin cậy và rủi ro chính, trader quyết định):
[`docs/research/liquidity-sweep.md`](./research/liquidity-sweep.md).

## breakout-volume

breakout-volume: preset `swing` (H4 lọc xu hướng, H1 quyết định); fact ở `toolkit/breakout.py`
(config `breakout`). Mốc phải phá là **mốc cấu trúc** (22/12/2026, trader yêu cầu, thay đỉnh/đáy 55 nến): sóng
giảm H1 (đỉnh + đáy thấp dần, swing ±5) → LONG phá đỉnh gần nhất; đi ngang (24 nến ≤ 6 ATR) → phá biên; SHORT
ngược lại. Nến H1 đóng vượt mốc ≥ 0.5 ATR (mốc sóng chỉ báo một lần), volume ≥ 2× trung bình 50 nến, thân nến ≥ 1.5 ATR
và ≥ 50% chiều dài nến (`min_body_*`), **thuận xu hướng H4** (`breakout.require_htf_trend`: giá > EMA20 > EMA50, kiểm cả ở screener); SL 2 ATR; **không chốt ở TP** (27/12/2026: TP 2R chỉ là mốc tham khảo), mỗi nến H1 đóng thì SL
dời theo giá tốt nhất, cách 1.5R = 3 ATR (`trail: distance`, `trail_r`; [`exit-grid.md`](./research/exit-grid.md)), giữ 48h; `confidence` cố định 0.6. Nén biên độ, số lần chạm mốc, đóng sát đỉnh/đáy chỉ là fact + dòng ✅/➖
(`break_quality`), không chặn. Entry = giá live (orderbook) lúc snapshot, không phải giá đóng nến, để
không bị `price_drift_exceeded`. Replay +0.04 / +0.14R (dev / validation, trong sai số; luật 55 nến cũ
+0.11 / +0.11R nhưng báo muộn hơn). Live và replay `scripts/research/breakout_structure.py` dùng chung
`structure_break`: [`docs/research/breakout-structure.md`](./research/breakout-structure.md); luật cũ:
[`docs/research/breakout-volume.md`](./research/breakout-volume.md).

## daily-breakout

daily-breakout (27/12/2026, luật "Volatility Breakout" trên Minara): preset `daily`, chạy 1 lần/ngày lúc 0h08 UTC; fact ở `toolkit/daily_breakout.py` (config `daily_breakout`). **Chỉ đọc
`daily_breakout.symbols`** (BTC, ETH), không quét universe: coin khác không có lợi thế. Nến D1 đóng cách giá đóng hôm trước > 0.4 × biên độ hôm trước + volume > 1.2 × trung bình 20 ngày; SL 1.5%,
hết giờ 5 nến D1, không chốt từng phần. Luật gốc không có TP: 9.5R chỉ để qua `risk.max_rr` (chừa chỗ cho giá bị làm tròn). Quá `max_delay_minutes` sau khi nến đóng thì `geometry` = `null`, không ghi gì. Mỗi shadow mới gửi 1 tin
THEO DÕI (`shadow_watch`). ~8 lệnh/tháng, nên không chứng minh được có lãi trong vài tháng; không chỉnh ngưỡng giữa chừng. Replay BTC +0.43 ± 0.22R:
[`docs/research/daily-breakout.md`](./research/daily-breakout.md); các chiến lược ngoài khác đã thử: [`docs/research/outside-strategies.md`](./research/outside-strategies.md).

## wave-pullback

wave-pullback (30/12/2026, định nghĩa nhịp hồi của trader; bản 2 ngày 31/12: delta, ADX, SL chạy theo giá, bỏ điểm vùng; `live`, chạy cạnh trend-pullback): preset `swing`, `:03` mỗi giờ; fact ở `toolkit/wave.py` (config `wave`).
**Chỉ đọc 30 coin trong `wave.symbols`** (trader chọn; 20 coin đầu + 10 coin thêm ngày 31/12 để có nhiều lệnh hơn, vàng = `XAU/USDT:USDT`), không quét universe; khi review tính riêng hai nhóm. Sóng H4 còn sống khi nhịp hồi **chưa phá đáy cũ**, EMA34 cách EMA89 ≥ 0.3 ATR H4, giá trên EMA34; không xét EMA H1. Đáy cũ = đáy của một nhịp hồi ≥ 0.382 (`leg_depth`) mà từ đó có
nến H4 **đóng** vượt đỉnh ngay trước nó (chỉ râu vượt = đi ngang); nhịp hồi hiện tại ≥ 0.382 (`min_depth`). Giá phải chạm ≥ 1 trong 5 loại vùng: OB H4 và breaker H4 (cả hai **phải để lại FVG**), PoC của cả sóng (M15), đỉnh cũ **nằm trong** Fibo 0.5–0.618 (đứng riêng không tính), sát đáy cũ.
**Vào lệnh**: nến H1 vừa đóng có ≥ 55% volume là mua chủ động (SHORT: bán; `min_delta`, từ taker volume của kline: `toolkit/binance_client.py::fetch_ohlcv_taker`) + volume ≥ 1.4× trung vị 12 nến. Không cần mẫu nến; có mẫu nến thì code gắn ⭐ (`is_star`, `labels.quality_tier`).
**ADX(14) D1 ≤ 30** (`max_d1_adx`, nến ngày đã đóng): cao hơn → shadow `d1_adx_high` + tin THEO DÕI "chỉ sai ADX D1" (31/12/2026, trader yêu cầu sau STRK 8/10 +12R); check cuối cùng nên nhóm shadow này là setup chỉ sai đúng ADX. Sai ADX kèm điều kiện khác → im lặng. Không đọc được D1 → lỗi coin đó, không bao giờ coi là đạt.
SL cách entry 3 × ATR(14) H1 (`sl_atr`). **Không có TP, không chốt từng phần**: +1.5R → SL lên +0.5R (về đó = HÒA), từ +3.5R SL bám sau giá tốt nhất 3R (`lock_at_r` + `trail: distance`, `trail_r: 3`); giữ 10 ngày. 3R trong `take_profits` chỉ là "Mốc" (`Plan.no_target`), không tin nào được bảo chốt ở đó.
Còn lệnh mở cùng coin + hướng thì không gửi tín hiệu mới (`repeat_by: never`). Lệnh mở trước 31/12 giữ plan cũ (TP 3R).
Tên nến lưu ở cột `pattern` (`by_pattern`). Cùng nến mà volume thấp (`low_volume`) hoặc chưa qua EMA34 (`below_fast_ema`) thì code ghi shadow và gửi tin THEO DÕI, không entry/SL/TP (`Strategy.watch_reasons`, cần `shadow_watch`, chạy cả ở mode live; `watch_note` chỉ do code gắn, không bao giờ của LLM).
Shadow đó không che tín hiệu đủ điều kiện ở nến sau; mỗi coin + hướng 1 tin THEO DÕI khi còn shadow mở, riêng tin chỉ sai ADX chỉ bị che bởi shadow cùng loại (hoặc tín hiệu đang mở). Snapshot tự đưa nhãn lưu DB trong khối `labels`.

## sweep-shift

sweep-shift (01/01/2027, đặc tả của trader; `live`, chạy cạnh liquidity-sweep, không thay nó): preset `swing`, `:05` mỗi giờ; fact ở `toolkit/sweep_shift.py` (config `sweep_shift`).
**Chỉ đọc 18 coin trong `sweep_shift.symbols`** (18 coin đã đo trong đặc tả); BTC luôn được đọc vì là bộ lọc.
1. **Pool**: đáy ngày trước, tuần trước (UTC, tuần từ thứ Hai), swing H4 (60 nến), swing D1 (60 ngày). Nến H1 **đóng** dưới pool thì pool mất; râu xuyên thì vẫn còn.
2. **Quét**: râu H1 qua pool, đóng lại trên pool.
3. **Chế độ**, chốt lúc nến quét đóng: TREND (gap EMA34/89 H4 > 0.3 ATR thuận chiều, ADX D1 của coin và BTC ≤ 30, gap BTC ≤ 1.4) hoặc SIDEWAY (ADX D1 < 22, |gap| < 1). Ngoài ra thì đứng ngoài.
4. **CHoCH**: nến H1 đầu tiên đóng qua swing H1 gần nhất (cách nến quét ≥ 6 nến), trong 48 nến. Nhiều cú quét cùng dẫn tới một nến: lấy TREND trước, rồi cú quét sớm nhất.
5. **SL** = đáy thấp nhất từ nến quét − 0.3 ATR H1 (0.4 đến 10 ATR). Không TP: +1.5R → SL +0.5R, từ +3.5R SL bám sau giá tốt nhất 3R; giữ 20 ngày.

Không lưu trạng thái: mỗi lượt đọc lại 48 giờ gần nhất, nên bỏ lỡ một lượt cron thì chỉ mất tín hiệu của đúng nến đó. SL bám cập nhật theo nến H1 đã đóng (đặc tả: 15 phút; đo lại chênh dưới 0.01R/lệnh).
Trần riêng 6 lệnh; một coin có thể có cả LONG và SHORT (`repeat_by: never` chỉ chặn cùng hướng). Chế độ, mức quét, giờ quét, mức CHoCH lưu ở `context.mode`
(`by_context.mode` trong `GET /stats`), pool ở `zone_type` (`pool_day`, `pool_week`, `pool_swing`, `pool_d1`).

Replay +0.20 ± 0.07R/lệnh trên 18 coin, +0.16 ± 0.06R trên 50 coin khác, nhưng vào ngẫu nhiên cùng chế độ cũng được khoảng một nửa: chưa chứng minh có lãi
([`docs/research/sweep-shift.md`](./research/sweep-shift.md)). **Không đổi tham số trước khi đủ 100 lệnh đóng**; R âm hoặc sụt vốn > 20% thì dừng và xem lại, không chỉnh số để cứu.

## Khối "Bối cảnh"

**Khối "Bối cảnh"** (31/12/2026, `toolkit/context.py`, config `context`; hiện chỉ wave-pullback): change và volume 24h của coin so với trung bình 20 ngày, D1 (EMA50, vùng cản D1), BTC H4, % coin tăng 24h, mạnh/yếu hơn BTC, funding quy ra năm (APR), OI 4h. Chỉ hiện + lưu (cột `context` JSON, `by_context` trong
`GET /stats`), **không chặn**; `local_run` gắn `context`/`context_lines` như `scorecard`; đọc lỗi thì thiếu dòng đó, không mất tín hiệu; replay (`now`) không có khối này.
Replay 20 coin đầu +0.27 ± 0.08R (2023–2026), 10 coin thêm +0.01 ± 0.09R, mọi coin +0.18 ± 0.06R, nhưng luật chọn trên chính dữ liệu đó: chưa chứng minh có lãi ([`docs/research/wave-pullback.md`](./research/wave-pullback.md)).

## Bản rà soát chiến lược (trend-pullback, liquidity-sweep)

**Bản rà soát chiến lược** (áp 19/12/2026; file gốc `docs/strategies-review.md` đã xoá có chủ đích, code và SKILL còn nhắc tên nó):
mỗi snapshot có khối `review` — fact + `checks` (điều kiện bắt buộc của review) + `high_q` (nhãn
High-Q). trend-pullback: điểm OB (`toolkit/order_blocks.py::score_order_block`, chỉ là fact), breaker block,
độ mạnh xu hướng; từ 20/12 vùng setup + nến xác nhận (xem bảng config, `setup_geometry`). liquidity-sweep: điểm pool,
chất lượng cú quét, điểm tin cậy (`toolkit/liquidity.py::sweep_confidence`), fail cứng. Lọc chung
(`toolkit/filters.py`, config `filters`): ATR% H1, phiên (UTC+7), funding + OI. SKILL chép
`quality_tier` ("high_q"/"standard"; Telegram ⭐, Sheet Summary có nhóm High-Q, `GET /stats` có
`by_quality_tier`/`by_close_reason`) và (sweep) `invalidation_level` = pool. Setup thiếu điều kiện
nào thì shadow với mã riêng (`weak_trend`, `shallow_pullback`, `no_confirmation`, `weak_sweep`, `weekend`...).
Sau replay, 3 luật làm tệ hơn **không còn bắt buộc**, chỉ là fact: điểm OB ≥ 3.5 (trend), điểm pool
≥ 2.5 và entry ≤ 1.8 ATR từ pool (sweep, cùng khoảng tới pool ≥ 1.4R và râu ≥ 0.35 ATR — nằm ở
`review.flags`, dùng cho High-Q); sweep chỉ bắt buộc volume nến quét ≥ 1.7× + CHoCH để lại FVG ≥ `choch_min_fvg_atr` (0.1 ATR M15, kể cả FVG của chính nến CHoCH, biết sau 1 nến; shadow `no_internal_fvg`) + không
đóng lại vượt pool + `confidence` ≥ 0.40 + ngày trong tuần (`liquidity.weekdays_only`: cú quét thứ 7/CN UTC → shadow
`weekend`, xét cuối cùng). **Entry = giá live** (giữa bid/ask) lúc snapshot, agent gọi lại snapshot ngay trước khi gửi, replay vẫn vào ở giá đóng; hỗ trợ/kháng cự H4 gần nhất và TP2 bỏ các đáy/đỉnh đã bị nến H4 đóng xuyên qua (`standing_levels_only`, 25/12/2026, DOGE #68: replay trung tính, [`docs/research/sweep-broken-levels.md`](./research/sweep-broken-levels.md)); pool, lần quét, râu, mức CHoCH, mức cản gần do scorecard in, `reasons` không ghi giá. CHoCH ≥ 5 nến bỏ ngày 22/12/2026, thay bằng điểm cộng FVG ≥ 0.5 ATR (`review.displacement_fvg`,
`toolkit/liquidity.py::leg_fvg`, không phải chỗ đặt lệnh chờ). Nhiều cú quét cùng CHoCH: `toolkit/sweep.py::pick_setup` lấy cú qua được nhiều `checks` nhất. Loại pool lưu ở `zone_type` (`pool_day`/`pool_week`/`pool_swing`), xem kết quả ở `by_zone_type`. Pool H4 đối diện cách < `conf_room_r` (0.5R): −0.10 `confidence` + dòng ⚠️, vẫn gửi. **CHoCH sớm** (`choch_break_atr`, 24/12/2026, trader yêu cầu sau TRUMP #59): swing M15 tính theo
thân nến, lấy swing mới nhất kể cả sau cú quét, nến đóng qua ≥ 0.1 ATR, và từ 30/12/2026 râu nến đó phải vượt râu của swing (`choch_break_wick`, trader yêu cầu sau STRK #102; cùng lúc: râu từ chối của nến quét < `min_wick_ratio` 33% chiều dài nến thì có ⚠️ "dễ là sắp breakout" và không có ⭐, vẫn gửi, [`docs/research/sweep-rejection.md`](./research/sweep-rejection.md)); sớm hơn luật cũ ~30 phút nhưng gấp đôi số setup, R/lệnh không
hơn ([`docs/research/choch-body.md`](./research/choch-body.md)); SL/TP không đổi. Dòng gợi ý chờ giá hồi về đã bỏ. **Đỉnh/đáy cũ D1** (`review.d1_level`, `d1_swing`,
`d1_near_atr`): dòng ✅ đã quét tới / ⚠️ chưa tới + H4 ngược lệnh, và đuôi `+at_d1`/`+off_d1` của `zone_type`; chỉ là fact, không chặn, lỗi tải D1 thì
không có dòng ([`docs/research/sweep-d1-level.md`](./research/sweep-d1-level.md)). Các yếu tố SMC/ICT khác đo rồi, không giúp:
[`docs/research/sweep-smc.md`](./research/sweep-smc.md). Replay A/B: `scripts/research/review_replay.py`, kết quả ở
[`docs/research/strategies-review-replay.md`](./research/strategies-review-replay.md).

## Nhãn Fibo của trend-pullback

trend-pullback còn có `review.ob_fib` (`toolkit/market.py::ob_fib`, config `setup_geometry.fib_*`): vùng
đã chạm ở Fibo nào của sóng đẩy 48 nến H1; `in_zone` = chồng lên 0.5–0.618. **Chỉ là fact + nhãn** (dòng
"✅ OB ở vùng Fibo đẹp" / "➖ Hồi nông/sâu"), `local_run` tự gắn `fib_zone` vào signal/shadow như `scorecard` — lưu DB, Sheet có cột
`fib_zone` + dòng Summary `Fibo ✓`/`Fibo ✗` + nhóm `fib_zone` ở Shadow Summary, `GET /stats` có
`by_fib_zone`. Đang forward test, chưa thành luật: [`docs/research/trend-fib.md`](./research/trend-fib.md).

## Nhãn PoC của trend-pullback

**Nhãn PoC** (`review.poc`, `toolkit/setup_zones.py::impulse_poc`, config `setup_geometry.poc_*`, 28/12/2026): mức giá nhiều volume nhất của chính sóng đẩy đó, tính từ nến
M15. `at_poc` = nến xác nhận hoặc nến trước chạm tới (≤ 0.25 ATR) và entry vượt PoC ≤ `max_entry_to_zone_atr`. Cùng đường đi với `fib_zone`: `local_run` gắn `poc_zone`, DB, cột Sheet
`poc_zone`, `PoC ✓`/`PoC ✗`, `by_poc_zone`; dòng "✅ PoC: trùng …" / "➖ PoC: không trùng"; ảnh chart có đường PoC tím, vẽ từ đầu sóng đẩy. **Không chặn, không vào `checks`**; từ 29/12/2026 là một điều kiện của ⭐ (`high_q.poc`, trader yêu cầu); lỗi tải M15 thì không có nhãn và không có ⭐. Replay:
trùng PoC +0.044R, không trùng −0.081R ([`docs/research/trend-poc.md`](./research/trend-poc.md)).

## Kiểm D1

**Kiểm D1** (`toolkit/htf_zones.py::d1_zone_facts`, config `d1_zones`; 21/12/2026, từ 8 lệnh LONG thua ID 40–47 khi BTC D1 giảm sâu): fact "D1 ngược chiều lệnh" (đóng dưới EMA50 D1, hoặc LH+LL) + entry trong/gần vùng D1 mạnh (LH gần nhất, đáy cũ đã bị phá, EMA50 D1) = `blocked`. Cả trend-pullback (`review.d1_zone`) và breakout-volume (`breakout.d1_zone`, entry = giá live) mang fact này kèm `checks.clear_of_d1_zone` (check cuối; shadow `d1_zone`), nhưng công tắc `method.methods.<tên>.d1_zone_check` **TẮT** cho cả hai: replay 2 năm cho thấy chặn làm mất R (trend −159R → −197R, breakout +656R → +553R). Fact vẫn còn: scorecard Telegram có dòng D1 (`✅ D1 cùng chiều lệnh` / `✅ D1 đang hồi...` / `➖ Không đủ dữ liệu D1`) và `❗ Giá đang ở vùng cản D1, D1 ngược chiều` khi `blocked` — trader quyết định. Check không tính vào ⭐. Nếu bật công tắc: build lại container service trước (SkipReason mới `d1_zone`, không thì `POST /shadow-setups` trả 422). Lỗi tải D1 → không có D1 → không bao giờ chặn. [`docs/research/d1-zone.md`](./research/d1-zone.md).

## Tin "theo dõi"

**Tin "theo dõi"** (`scripts/watch.py`, cron riêng `trend_watch.cron` qua `deploy/run_watch.sh`, khoá `.watch.lock`, log
`watch.log`; 22/12/2026, từ STRK): mẫu nến đảo chiều H1 tại OB/breaker H4 khi giá **chưa** đóng qua EMA50 H1 — sớm hơn luật vào
lệnh của trend-pullback. Chỉ code (`toolkit/watch.py::facts`), không LLM, **không phải tín hiệu**: không entry/SL/TP, không qua
`POST /signals`, không chiếm trần, không vào DB/`GET /stats`, Reviewer không chấm. Nới một điều kiện so với luật: nến H4 được đóng
dưới EMA20 H4 (`allow_htf_pullback`). Mỗi coin + hướng 1 tin / `dedupe_hours` (nhớ trong `.watch_sent.json`, chỉ ghi khi gửi được),
nhiều coin gộp 1 tin. ~2 tin/ngày; vào lệnh ngay theo mọi tin này lỗ ~0.08R/lệnh khi replay
([`docs/research/trend-ema50.md`](./research/trend-ema50.md)). Thử: `uv run python -m scripts.watch --dry-run`.
Loại thứ hai (`trend_watch.pullback_break`, 27/12/2026): nến H1 đầu tiên đóng vượt **thân** của đỉnh hồi (SHORT: đáy hồi) gần nhất, đủ mọi điều kiện
vào lệnh trừ mẫu nến (không xét funding/OI) — có mẫu nến thì đó là việc của tín hiệu, không gửi tin này. ~0.3–0.6 tin/ngày, nhớ riêng với loại đầu
(khoá `|break`). Mọi tin THEO DÕI (cả của breakout-volume) có nút mở coin trên Binance.

## Tin THEO DÕI của method shadow

**Tin THEO DÕI của method shadow** (`method.methods.<tên>.shadow_watch`, 26/12/2026; breakout-volume **tắt** từ 31/12/2026, trader duyệt; còn daily-breakout): method ở `mode: shadow` mà bật cờ này thì mỗi shadow
`method_shadow_mode` **mới được lưu** gửi 1 tin (`service/telegram.py::format_watch_note`), không entry/SL/TP, chỉ có nút mở Binance, không lời của agent. Nút 👻 View Shadow (31/12/2026, `service/shadow_view.py`, `w:<id>:show`; mọi tin THEO DÕI có shadow, không có ở tin của `scripts/watch.py`) mới hiện entry/SL/mốc, R hiện tại hoặc kết quả của shadow đó; chỉ xem. Thân tin
= `watch_note` của snapshot cuối (`toolkit/scorecard.py::breakout_watch`), `local_run` tự gắn như `scorecard`. Gửi lỗi chỉ ghi log; không báo khi đóng.
