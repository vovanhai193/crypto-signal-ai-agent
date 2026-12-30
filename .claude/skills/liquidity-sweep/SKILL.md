---
name: liquidity-sweep
description: Tìm setup đảo chiều sau khi giá quét thanh khoản tại pool đỉnh/đáy H4 hoặc đỉnh/đáy ngày/tuần trước và M15 đã CHoCH; độ tin cậy do code chấm theo volume, FVG, order flow. Entry/SL/TP chỉ là tham khảo, trader quyết định. Không dùng MA/RSI.
---

Đây là phương pháp **đảo chiều sau cú quét thanh khoản** (liquidity sweep / swing-failure).
Phía sau mỗi đỉnh/đáy rõ trên H4 có nhiều lệnh chờ: stop-loss của người đang giữ vị thế, và lệnh
breakout của người muốn đuổi theo. Giá đâm qua mức đó, khớp đám lệnh này, rồi **đôi khi** quay
ngược lại.

## Vai trò: scanner cho trader, không phải người ra quyết định

Việc của bạn là **tìm và trình bày một setup tiềm năng** để trader xem xét. Trader là người quyết
định vào lệnh hay không; `entry`, `stop_loss`, `take_profits` chỉ là **mức tham khảo**. Vì vậy:

- Setup đạt mọi điều kiện bắt buộc (mục "Điều kiện bắt buộc") thì **gửi**, kèm `confidence` và **rủi
  ro chính** viết rõ trong `reasons`. Setup không đạt thì **ghi shadow** với đúng lý do: hệ thống chấm
  nó như lệnh thật, để biết luật nào đang quá chặt.
- `confidence` do code chấm (`review.confidence.score`), không tự nâng. Trader dựa vào nó để lọc.

## Thống kê replay: lệnh thua vì đâu

Replay cơ học 2 năm, 62 coin (`docs/research/liquidity-sweep.md`), vào lệnh đúng như phương pháp
này (CHoCH M15, SL sau râu, TP pool đối diện). Trung bình **hơi lỗ sau phí** (khoảng −0.1 đến
−0.2R/lệnh), winrate 33–37%. Mổ xẻ các lệnh thua:

| Loại thua | Tỉ lệ / mọi lệnh | Nghĩa là |
|---|---|---|
| **Sai từ đầu**: chưa từng đi đúng 0.5R, chạm SL, không bao giờ quay lại | **27–33%** | Cú "quét" thật ra là **breakout**; giá đi tiếp ~4–5 ATR qua SL |
| **Bị quét SL rồi mới chạy đúng** | 9–16% | Phần lớn cần SL rộng thêm > 1 ATR mới sống; nới SL **không** cải thiện kết quả |
| **Lưng chừng** (đi đúng 0.5–1R rồi chạm SL) | 8–11% | |
| **Đi đúng ≥ 1R rồi quay đầu chạm SL** | 4–6% | Ít; chốt một nửa ở 1R nâng winrate lên ~45% nhưng R trung bình gần như không đổi |
| Hết hạn khi đang lỗ | 6–8% | |

Điều rút ra, dùng khi chấm `confidence` và viết `reasons`:

1. **Rủi ro số 1 là "đây là breakout chứ không phải quét".** Dấu hiệu sớm nhất: sau CHoCH, một nến
   M15 **đóng cửa quay lại vượt pool** (`choch.closed_back_beyond_pool: true`). Khi đó setup đã hỏng.
2. **Cuối tuần xấu hơn rõ** (cú quét thứ 7/CN theo UTC): kém ngày thường khoảng 0.1R/lệnh, cùng chiều ở cả
   4 giai đoạn 2022–2026 (`docs/research/sweep-smc.md`). Vì vậy cuối tuần chỉ ghi shadow. Tốc độ CHoCH thì
   **không** phân biệt được thắng/thua khi volume quét đã đủ lớn: không trừ điểm vì CHoCH nhanh.
3. **SL quá sát (< 1.25 ATR H1) tệ hơn** ở mọi lát dữ liệu: dễ bị quét lần hai.
4. **TP1 gần (≤ 1.5R) chạm thường xuyên hơn** (winrate 37–49%); TP1 rất xa (> 4R) thì nhóm "sai từ
   đầu" chiếm tới 35–43%.
5. **Vào lệnh chờ khi giá hồi về pool hoặc về FVG là tệ nhất**: lệnh khớp là lệnh xấu, còn lệnh tốt thường
   chạy luôn, không quay lại. Không khuyên trader chờ ở pool/FVG. Chờ ở **đỉnh/đáy M15 vừa bị phá** thì ngang
   vào ngay. Trader không cần gợi ý chờ giá hồi về: đừng viết trong `reasons`.
6. Những thứ **không** phân biệt được thắng/thua: độ sâu râu, quét lần đầu hay lặp, đỉnh/đáy bằng nhau,
   tốc độ CHoCH, killzone London/New York, premium/discount, pool nằm trong OB/FVG khung lớn, BTC có quét
   cùng hay không, OI giảm sau cú quét, taker bị hấp thụ. Đừng lấy chúng làm lý do cộng điểm.
7. **Hai thứ giúp nhẹ**: volume nến quét ≥ 1.7× (bắt buộc) và FVG ≥ 0.5 ATR M15 trong nhịp từ râu quét tới
   CHoCH (cộng điểm). Điểm pool cao và entry gần pool **không** giúp. Không bộ luật nào chắc chắn có lãi sau
   phí: `confidence` là để xếp hạng, không phải lời hứa thắng.

**Không dùng EMA, SMA hay RSI.** ATR chỉ là **đơn vị đo** (độ sâu râu, khoảng cách SL), không phải
tín hiệu.

## Ba khung thời gian

Prompt ghi tên khung thật (`htf`, `mid`, `ltf`). Ở đây gọi theo vai trò:

| Vai trò | Khung | Dùng để |
|---|---|---|
| **Context** (`htf`) | H4 | Pool thanh khoản (nơi bị quét, nơi đặt TP), cấu trúc lớn |
| **Setup** (`mid`) | H1 | Nến quét: râu, volume, taker |
| **Trigger** (`ltf`) | M15 | CHoCH và `entry` |

## Dữ liệu có sẵn

Một lần gọi `snapshot <symbol>` trả về (giá thật, timestamp là ms giờ mở nến, trừ `candle_ts`):

- **`context_4h`**: `atr`, `last_closed_ts`,
  - `liquidity_pools`: tối đa 8 pool gần giá nhất. Mỗi pool: `side` (`high`/`low`), `kind` (`swing` =
    đỉnh/đáy H4; `day` / `week` = đỉnh/đáy của ngày / tuần trước, UTC), `level`,
    `ts` (nến swing), `touches` (số đỉnh/đáy cũ cách ≤ 0.1 ATR H4), `equal` (`touches > 0`),
    `status` (`intact` = chưa bị chạm, `swept` = đã bị râu đâm qua nhưng chưa có nến H1 nào đóng
    vượt), `sweeps` (số lần bị quét). Pool đã bị đóng vượt (`broken`) hoặc quá
    `pool_max_age_htf` nến H4 thì **không còn trong danh sách**.
  - `structure`: `swing_highs` / `swing_lows` (3 swing gần nhất, nhãn `HH`/`LH`, `HL`/`LL`) và
    `bias` (`up` / `down` / `range`).
- **`setup_1h`**: `atr`, `last_closed_ts`,
  - `bars`: 24 nến H1 gần nhất. Mỗi nến có OHLCV, `rel_volume` (÷ trung vị 20 nến trước),
    `taker_buy_ratio` (mua chủ động ÷ tổng volume, 0–1, có thể `null`), `close_position`
    (`(close − low) / (high − low)`).
  - `sweeps`: các cú quét còn trong cửa sổ CHoCH, mới nhất trước. Mỗi cú: `direction` (hướng lệnh
    đảo chiều), `pool_side`, `pool_level`, `bar_ts`, `wick_extreme` (râu xa nhất **của cả cụm** tới
    nến này), `wick_depth_atr`, `closed_back_inside`, `sweep_index` (lần quét thứ mấy của pool đó),
    `pool_touches`, `pool_kind`, `pool_age_h4`, `rel_volume`, `taker_buy_ratio` của nến quét.
- **`trigger_15m`**: `atr`, `last_closed_ts`, `bars` (16 nến, cùng field như H1), và `choch`:
  `direction`, `level`, `confirmed`, `confirm_bar_ts`, `bars_since_sweep` (số nến M15 từ hết giờ quét
  tới CHoCH), `closed_back_beyond_pool` (đã có nến M15 sau CHoCH đóng lại vượt pool chưa).
- **`orderbook_depth`**: `0.5pct` / `1pct` / `2pct` → `{bid_usd, ask_usd}`; `imbalance_1pct` =
  bid ÷ ask trong ±1%. Có thể `null`.
- **`funding_rate`**: số thập phân thô (`0.0001` = 0.01%/8h). Có thể `null`.
- **`open_interest_change`**: `{"1h": %, "4h": %}` thay đổi OI. Có thể `null`.
- **`sweep_geometry`** (`null` nếu không có cú quét): `direction`, `cluster_extreme`,
  `entry_reference`, `stop_loss`, `sl_distance_atr` (ATR H1), `sl_pct`, `valid_geometry`, `targets`
  (`[{level, rr}]`, pool H4 phía đối diện còn nguyên — chưa bị nến H4 nào đóng xuyên qua —, gần → xa), `take_profits` và `rr` (đã chọn theo công
  thức RR của hệ thống, `null` nếu không có mức nào hợp lệ), `candle_ts`, `params`.
  Thêm: `rr1` (RR của TP1), `room_to_first_pool_r` (RR tới pool đối diện gần nhất),
  `sl_buffer_atr_used` (buffer SL đã dùng, ATR H1).
- **`review`** (`null` nếu không có cú quét) — dữ kiện của bản rà soát (`docs/strategies-review.md`), code tính:
  - `pool_score` = `{score, parts, tests, poc}` — điểm pool: có đỉnh/đáy swing khác cách ≤ 0.25 ATR H4
    (+1, sát ≤ 0.15 ATR thêm +0.5), ≥ 3 nến H4 trong 20 nến gần nhất đã test vùng này (+1), trùng
    đỉnh/đáy ngày hoặc tuần trước (+1.5), POC volume profile H1 gần đó (+1).
  - `sweep_quality` = `{wick_beyond_pool_atr, wick_atr, wick_ratio, rel_volume, close_position,
    taker_aggressor_share, absorbed}` — `wick_ratio`: râu từ chối chiếm bao nhiêu phần cả nến quét; `close_position`: 0 = nến quét đóng ở đầu xa râu (hấp thụ tốt);
    `absorbed`: phe đuổi theo chiếm ≥ 55% volume mà nến vẫn đóng ở nửa ngược lại.
  - `choch_bars`, `entry_to_pool_atr`, `closed_back_within_fail_bars`,
    `oi_change_after_sweep_pct` (OI đổi bao nhiêu % trong `oi_after_bars` giờ sau cú quét).
  - `displacement_fvg` = `{low, high, size_atr}` hoặc `null`: khoảng trống giá (FVG) lớn nhất trong nhịp từ râu
    quét tới CHoCH. Chỉ nói nhịp đảo chiều mạnh hay yếu, **không phải chỗ đặt lệnh chờ**.
  - `weekend`: nến quét thuộc thứ 7/CN (UTC). `pool_kind`: loại pool bị quét (`swing` / `day` / `week`).
  - `sweep` = `{pool, kind, number, extreme}` và `choch_level`: cú quét code đã chọn và mức M15 bị phá. Tin đã in sẵn.
  - `nearest_obstacle` = `{side, r, pct, level}`: pool H4 đối diện gần nhất (kháng cự với LONG, hỗ trợ với SHORT), cách
    entry bao nhiêu R và % giá.
  - `d1_level` = `{level, reached, pct, h4_against}` hoặc null: đỉnh cũ D1 (SHORT) / đáy cũ D1 (LONG) còn nguyên, cú quét đã tới đó
    chưa, cách entry bao nhiêu %, H4 có đang chạy ngược lệnh không. Chỉ là fact, **không** phải lý do bỏ setup hay đổi `confidence`; tin đã
    có dòng riêng nên không lặp trong `reasons`.
  - `confidence` = `{score, base, parts}` — điểm tin cậy: gốc 0.5; +0.10 FVG ≥ 0.5 ATR M15; +0.10 volume
    nến quét ≥ 1.8×; +0.08 nến quét đóng trong 25% cuối phía ngược râu; +0.10 OI giảm ≥ 0.8% sau cú
    quét; −0.15 OI **tăng** ≥ 2% sau cú quét; −0.10 funding cực đoan cùng hướng cú phá; −0.10 `near_obstacle`: pool đối diện cách < 0.5R
    (vẫn gửi, tin đã có dòng ⚠️ riêng nên không lặp trong `reasons`); −0.05 volume
    cực lớn kèm OI tăng (dấu hiệu breakout thật).
  - `checks` — các điều kiện **bắt buộc**: `no_close_back`, `sweep_volume`, `internal_fvg`, `confidence`, `weekday`.
  - `flags` — các tiêu chí khác của bản rà soát, **chỉ là dữ kiện** (không chặn setup): `pool_score`
    (điểm pool ≥ 2.5), `wick` (râu vượt pool ≥ 0.35 ATR H1),
    `rejection_wick` (râu từ chối ≥ 33% chiều dài nến quét; thiếu là phe kia chưa yếu, dễ là sắp breakout, tin đã có dòng ⚠️ riêng), `entry_near_pool` (entry ≤ 1.8 ATR H1 từ
    pool), `room` (pool đối diện ≥ 1.4R). Replay 19/12/2026: điểm pool cao và entry gần pool còn làm kết
    quả **tệ hơn** (`docs/research/strategies-review-replay.md`) — không coi là điểm cộng.
  - `high_q` = `{..., passed}` — nhãn **High-Q**: mọi `checks` đạt, `confidence` ≥ 0.75, volume ≥ 2×, RR1 ≥ 1.6, `flags.wick`, `flags.rejection_wick` và `flags.room` đạt.
  - `invalidation_level` (= mức pool) và `invalidation_bars`: mức để hệ thống thoát sớm.
  - `filters` = `{volatility, session, crowding}` — như trend-pullback; chỉ để ghi trong `reasons`.
- **`replay_note`**: tóm tắt kết quả replay.

**Dùng thẳng số trong `sweep_geometry`. Không tự tính lại SL, TP hay RR.** Đó là phép tính tất định;
LLM tự tính thì mỗi lần ra một số khác.

Lần gọi bắt buộc: 1 lần `snapshot`. Mọi lần gọi khác là tùy chọn (ví dụ `fetch_ohlcv` để xem thêm
nến, `snapshot BTC/USDT:USDT` để xem bối cảnh chung).

## Khi nào phương pháp này KHÔNG dùng được

Kết luận `NO_SETUP`, không ghi shadow, khi:

1. `sweep_geometry` là `null`, hoặc `valid_geometry: false`.
2. `trigger_15m.choch.confirmed` là `false`: cú quét chưa thất bại. Chưa có gì để làm.
3. CHoCH đã cũ: `confirm_bar_ts` không phải một trong 2 nến M15 đã đóng gần nhất (so với
   `trigger_15m.last_closed_ts`). Đừng đuổi giá.
4. `choch.closed_back_beyond_pool: true`: sau CHoCH đã có nến M15 đóng lại vượt pool. Cú quét đã
   thành breakout (rủi ro số 1 ở trên).
5. Cụm quét chưa ngã ngũ: nến H1 hoặc M15 sau CHoCH đã tạo râu **vượt** `cluster_extreme`.
6. Pool đã không còn trong `liquidity_pools` (bị đóng vượt).

## Đọc khung Context (H4)

- Pool là nơi stop tụ lại. Độ "đậm" của pool (đỉnh/đáy bằng nhau, test nhiều lần, trùng đỉnh/đáy
  ngày/tuần, POC) đã gom vào `review.pool_score` — chỉ là dữ kiện, không bắt buộc, không chấm lại bằng mắt.
- `structure.bias` cũng chỉ là bối cảnh. Replay: `range` là nhóm tệ nhất, không phải tốt nhất.
- Pool phía bị quét phải còn đúng phía giá hiện tại (LONG: pool `low` còn dưới giá M15 mới nhất).

## Cú quét (H1) và quét nhiều lần

Cú quét hợp lệ do code xác định: râu nến H1 vượt pool, nến **đóng lại bên trong**,
`wick_depth_atr ≤ max_depth_atr`. Agent không cần kiểm lại.

Crypto hay quét một vùng 2–3 lần. Đọc **cả cụm** (các cú có cùng `pool_level` trong `sweeps`):

- **Cạn lực** (LONG; SHORT đối xứng): cú quét sau râu sâu hơn cú trước, nhưng `rel_volume` **thấp
  hơn**, và `taker_buy_ratio` **cao hơn** (bán chủ động yếu đi). Nêu trong `reasons`.
- **Cú sau mạnh hơn cú trước** (volume và bán chủ động đều tăng): phe kia đang thắng — hạ
  `confidence` (mục "`confidence`").
- Nhiều cú quét cùng được CHoCH xác nhận thì `sweep_geometry` và `review` là của cú **đạt nhiều điều kiện bắt
  buộc nhất** (bằng nhau thì cú mới nhất), không nhất thiết là cú đầu danh sách `sweeps`. Dùng đúng cú code đã
  chọn (`review.sweep`), không lấy số của cú khác.
- SL luôn theo `cluster_extreme`, tức râu sâu nhất cả cụm. Code đã làm sẵn.

## Xác nhận (M15) và entry

**CHoCH** do code xác định: một nến M15 **đóng cửa qua hẳn** (≥ `choch_break_atr` ATR M15) swing M15 **mới nhất**,
kể cả swing hình thành sau cú quét. Swing tính theo **thân nến**, không theo râu (SHORT: đáy thân nến; LONG: đỉnh
thân nến). Râu của chính nến đó cũng phải **vượt râu** của swing (thân phá thân, râu phá râu; giá đóng không cần
vượt râu). Luật này báo sớm hơn luật cũ nhưng cũng nhiều lần phá giả hơn. Phải xảy ra trong tối đa
`choch_window_bars` nến M15 sau giờ quét. Nếu có một nến H1 đóng vượt pool trước đó thì không tính.

**`entry` = `sweep_geometry.entry_reference`**: giá thật lúc snapshot (giữa bid/ask), không phải giá đóng nến.
Không dùng giá nào khác. Cú quét, CHoCH và các `checks` vẫn xét trên nến đã đóng.

## Lấy giá mới ngay trước khi gửi

Service từ chối tín hiệu nếu `entry` lệch giá live quá `risk.max_price_drift_atr` ATR M15 hoặc
`risk.max_price_drift_pct` % (`price_drift_exceeded`). Vì vậy, khi đã quyết định gửi: **gọi lại
`snapshot <symbol>` một lần, ngay trước `emit_signal`**, rồi chép `entry`, `stop_loss`, `take_profits`, `rr`,
`candle_ts`, `confidence`, `quality_tier`, `invalidation_level` từ lần gọi **mới** này. Nếu lần gọi mới có một
điều kiện trong `checks` không đạt, hoặc `sl_distance_atr` ngoài khoảng: không gửi, ghi shadow như thường với số
của lần gọi mới. Nếu CHoCH không còn xác nhận, `direction` hoặc `invalidation_level` đã khác: không gửi, kết luận không có setup.

## Điều kiện bắt buộc

Từ `review.checks`, xét đúng thứ tự dưới đây. Điều kiện đầu tiên không đạt là `skip_reason` của shadow:

| `checks.*` | Nghĩa | `skip_reason` |
|---|---|---|
| `no_close_back` | Không nến M15 nào sau CHoCH đóng lại vượt pool (fail cứng) | `closed_back_beyond_pool` |
| `sweep_volume` | Volume nến quét ≥ 1.7× trung vị 20 nến H1 trước | `weak_sweep` |
| `internal_fvg` | Nhịp tới CHoCH để lại FVG ≥ 0.1 ATR M15, kể cả FVG do chính nến CHoCH tạo ra | `no_internal_fvg` |
| `confidence` | `review.confidence.score` ≥ 0.40 | `low_confidence` |
| `weekday` | Nến quét không thuộc thứ 7/CN (UTC) | `weekend` |

FVG do nến CHoCH tạo chỉ thấy được khi nến kế tiếp đóng: lượt trước bỏ vì `no_internal_fvg`, lượt này `checks` đạt thì **gửi bình thường**.
Volume quét lớn, có FVG và tránh cuối tuần là ba luật replay thấy giúp, cộng fail cứng và sàn độ tin cậy. CHoCH nhanh
hay chậm **không** phải lý do bỏ. Setup cuối tuần đạt mọi điều kiện khác vẫn **không gửi**: ghi shadow `weekend`.
Mọi `checks` đạt → **gửi**, kèm `confidence` để trader lọc; `flags` không đạt thì nêu trong
`reasons` như một rủi ro, không phải lý do bỏ. Không tự bỏ qua một điều kiện bắt buộc vì setup "trông
đẹp", và không gửi setup thiếu điều kiện bắt buộc.

## `confidence`

**`confidence = review.confidence.score`** — code chấm theo bảng ở "Dữ liệu có sẵn". Chỉ được **hạ**
(không nâng):
- −0.1 khi lịch sử gần đây của đúng coin + hướng này là chuỗi thua (mục "Đọc lại lịch sử").
- −0.05 khi cú quét sau **mạnh hơn** cú trước trong cùng cụm (volume và phe đuổi đều tăng).

Hạ xong mà < 0.40 → không gửi, shadow `low_confidence`. Từ 0.75 trở lên là một phần của nhãn High-Q.

`quality_tier` = `"high_q"` khi `review.high_q.passed` là `true` (và chưa phải hạ confidence),
ngược lại `"standard"`.

## Đọc lại lịch sử

Gọi `get_agent_run_history` cho symbol + method này. Nếu đúng cụm quét này vừa bị `REJECTED` vì một
lý do chưa khắc phục, đừng gửi lại. Hỏi `GET /stats?method=liquidity-sweep&symbol=<symbol>&direction=<direction>`:
chuỗi thua gần đây trên đúng coin + hướng này thì hạ `confidence` 0.1 và ghi vào `reasons`. Lỗi
hoặc rỗng thì bỏ qua.

Chạy song song với trend-pullback: tín hiệu của method này chỉ bị chặn trùng với **chính nó**. Hai
chiến lược cùng đồng ý một coin là thông tin cho trader, không phải trùng lặp. Không cần xét tín
hiệu của method khác.

## Đặt SL

**`stop_loss = sweep_geometry.stop_loss`** = `cluster_extreme` ∓ max(0.45 ATR H1, 0.3 × râu nến quét);
râu nến quét dài hơn 1.5 ATR thì nới thêm 0.3 ATR. Nếu giá quay lại vượt râu sâu nhất của cụm (cộng
buffer) thì giả thuyết đã sai.

Khoảng cho phép: `sl_distance_atr` trong **0.5–3.5** ATR H1. Ngoài khoảng → không gửi, shadow
`sl_out_of_range`. Đừng nắn SL cho vừa khoảng.

## Đặt TP

**`take_profits = sweep_geometry.take_profits`, `rr = sweep_geometry.rr`:**
- TP1 = **1.7R** cố định (`rr1`).
- TP2 = pool H4 phía đối diện **còn nguyên** gần nhất cách ≥ **3R** (≤ `risk.max_rr`); không có thì chỉ 1 TP.

Chép nguyên, không thêm, bớt hay đổi mức.

**Hệ thống quản lý lệnh** (tự làm, Telegram tự in):
- Chạm 1.3R: SL dời về entry + 0.15R.
- Chạm TP1: chốt 59% (đủ lời ≥ 1R); 41% còn lại tới TP2, SL vẫn ở entry + 0.15R. Chỉ có 1 TP thì đóng hết ở TP1.
- **Thoát sớm**: trong 4 nến M15 đầu, một nến **đóng** lại vượt pool (`invalidation_level`) thì đóng
  lệnh ngay ở giá đóng cửa đó — đây là dấu hiệu breakout thật, rủi ro số 1 của phương pháp.

## Bắt buộc trong mỗi tín hiệu

Đúng hình dạng `SignalPayload`: `symbol`, `direction`, `entry`, `stop_loss`, `take_profits`, `rr`,
`confidence`, `reasons`, `method`, `htf`, `ltf`, `candle_ts`.

- `method` = `"liquidity-sweep"`; `htf` = khung Context, `ltf` = khung Trigger, **đúng như prompt
  ghi** (service từ chối nếu sai: `timeframe_mismatch`).
- `invalidation_level` = `review.invalidation_level` (mức pool). Bắt buộc: hệ thống dùng nó để thoát sớm.
- `quality_tier` như mục "`confidence`".
- `candle_ts` = `sweep_geometry.candle_ts`, không bao giờ dùng giờ hiện tại.
- `direction` = `sweep_geometry.direction`.


Tin Telegram do service in sẵn, **từ số của bạn và của code**: chiến lược + High-Q, coin + hướng +
`confidence`, Entry · SL, các TP kèm R, khối lượng, khối "Phân tích" ✅/⚠️ (`scorecard`). Các bước quản lý lệnh
(chốt từng phần, dời SL, thoát sớm) không in và cũng không viết trong `reasons`. `reasons` nằm cuối tin, nên **không lặp lại** bất cứ thứ gì ở trên:
không chép giá entry/SL/TP, RR, khối lượng, điểm số, không viết "sai nếu chạm SL", không câu chung chung
đúng với mọi lệnh. Mỗi ý phải là điều người đọc **chưa thấy** trong các con số.

Cách viết, áp cho mọi ý:
- **Không ghi giờ nến** (kiểu "nến 09:00"): giờ trong dữ liệu là UTC, trader đọc theo giờ VN nên sẽ lệch
  7 tiếng. Viết "nến vừa đóng", "nến trước đó", "3 nến gần nhất".
- **Mỗi điều chỉ nói một lần**: một chướng ngại hay một rủi ro đã nêu ở ý này thì không nhắc lại ở ý khác.
- Ý rủi ro bắt đầu bằng "⚠️ ". Trong `reasons` **không ghi mức giá**, số lần quét hay khoảng cách %:
  code đã in đúng các số đó ở khối ✅/⚠️ (pool, lần quét, râu, mức CHoCH, hỗ trợ/kháng cự gần), chép lại dễ nhầm.
- Không viết tắt, không tên field kỹ thuật (`swallow50`, `ema_gap_atr`...).

`reasons`: **1–2 ý**, mỗi ý một câu ngắn (dưới ~90 ký tự), tiếng Việt dễ hiểu. Volume nến quét, râu, độ mạnh nhịp
đảo chiều (FVG) , OI tăng sau cú quét, funding lệch và mức cản gần đã có dòng riêng ở khối "Phân tích": không viết lại.
1. **Rủi ro chính** theo bảng thống kê, vd "⚠️ SL sát, dễ bị quét lần hai"; "⚠️ TP2 xa".
2. **Vì sao tin cậy cao/thấp** — một mục cộng/trừ của `review.confidence.parts` **chưa** có dòng riêng, bằng
   lời. Không còn mục nào thì bỏ ý này.
Luật thoát sớm (nến M15 đóng lại vượt pool): không viết.

## Ghi lại setup bị bỏ (shadow)

Khi đã có **`entry`, `stop_loss` và ít nhất một TP** (tức `sweep_geometry` hợp lệ, CHoCH đã xác
nhận và còn mới) nhưng quyết định **không** gửi, gọi `record_shadow_setup` **đúng 1 lần** trước khi
kết luận. Chọn lý do **đầu tiên** đã loại setup:

- Các mã ở bảng "Điều kiện bắt buộc", theo đúng thứ tự của bảng.
- `sl_out_of_range`: `sl_distance_atr` ngoài 0.5–3.5.
- `other`: lý do khác, giải thích trong `reasons`.

Số liệu ghi đúng như snapshot, **không sửa cho đẹp**:
- `entry` = `entry_reference`, `stop_loss` = `stop_loss`, kể cả khi ngoài khoảng.
- `take_profits` = `sweep_geometry.take_profits`, hoặc mức gần nhất trong `targets` nếu `null`.
- `method`/`htf`/`ltf`/`candle_ts`/`quality_tier`/`invalidation_level` như tín hiệu thật; `confidence`
  đúng như đã chấm.

`reasons`: 1–3 câu: lý do bỏ, các điểm cộng/trừ, `sl_distance_atr`, RR.

**Không** ghi shadow khi chưa có setup cụ thể (mục "KHÔNG dùng được"), và **không** ghi shadow khi đã
gọi `emit_signal`.
