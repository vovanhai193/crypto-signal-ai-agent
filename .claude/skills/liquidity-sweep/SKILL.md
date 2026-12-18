---
name: liquidity-sweep
description: Vào lệnh đảo chiều sau khi giá quét thanh khoản tại một pool đỉnh/đáy H4, chỉ khi order flow (hấp thụ taker, OI, funding, order book) xác nhận và M15 đã CHoCH. Không dùng MA/RSI. Đang chạy shadow.
---

Đây là phương pháp **đảo chiều sau cú quét thanh khoản** (liquidity sweep / swing-failure).
Phía sau mỗi đỉnh/đáy rõ trên H4 có nhiều lệnh chờ: stop-loss của người đang giữ vị thế, và lệnh
breakout của người muốn đuổi theo. Giá đâm qua mức đó, khớp đám lệnh này, rồi **đôi khi** quay
ngược lại. Phương pháp chỉ vào lệnh khi có bằng chứng là cú quét **đã thất bại thật**: dòng tiền
bị hấp thụ, vị thế bị xả, và M15 đã đảo cấu trúc.

## Đọc trước: cú quét trơn KHÔNG phải lợi thế

Replay cơ học 2 năm, 62 coin (`docs/research/liquidity-sweep.md`, tóm tắt trong
`replay_note` của snapshot):

- Sau khi giá quét qua pool H4 rồi đóng H1 lại bên trong, **trung bình giá đi TIẾP qua pool**,
  không đảo chiều.
- Vào lệnh đảo chiều cơ học (CHoCH M15, SL sau râu, TP pool đối diện) thua **−0.10 đến −0.24R mỗi
  lệnh** sau phí.
- Những thứ đo được bằng nến **đều không cứu được** kết quả: lần quét đầu hay quét lặp, đỉnh/đáy bằng
  nhau, độ sâu râu, volume tương đối của nến quét, cấu trúc H4 (`range` còn tệ nhất).

Điều chưa đo được là **order flow**: taker, open interest, funding, order book. Phương pháp này tồn
tại để kiểm tra đúng một giả thuyết: *cú quét đi kèm dấu vết hấp thụ/xả vị thế thì đảo chiều thật,
cú quét không có dấu vết đó thì không*. Vì vậy:

- **Mặc định là KHÔNG gửi.** Phần lớn cú quét là cú quét trơn. Kết luận `NO_SETUP` là bình thường.
- Chỉ gửi khi Tầng 2 (order flow) đạt. Thiếu order flow thì ghi shadow
  `no_order_flow_confluence` (xem cuối) để hệ thống so hai nhóm.
- Phương pháp đang chạy **`mode: shadow`**: service chấm điểm tín hiệu nhưng không gửi Telegram.
  Cứ làm đúng quy trình như lệnh thật.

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
  - `liquidity_pools`: tối đa 8 pool gần giá nhất. Mỗi pool: `side` (`high`/`low`), `level`,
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
    `pool_touches`, `pool_age_h4`, `rel_volume`, `taker_buy_ratio` của nến quét.
- **`trigger_15m`**: `atr`, `last_closed_ts`, `bars` (16 nến, cùng field như H1), và `choch`:
  `direction`, `level`, `confirmed`, `confirm_bar_ts`, `bars_since_sweep`.
- **`orderbook_depth`**: `0.5pct` / `1pct` / `2pct` → `{bid_usd, ask_usd}`; `imbalance_1pct` =
  bid ÷ ask trong ±1%. Có thể `null`.
- **`funding_rate`**: số thập phân thô (`0.0001` = 0.01%/8h). Có thể `null`.
- **`open_interest_change`**: `{"1h": %, "4h": %}` thay đổi OI. Có thể `null`.
- **`sweep_geometry`** (`null` nếu không có cú quét): `direction`, `cluster_extreme`,
  `entry_reference`, `stop_loss`, `sl_distance_atr` (ATR H1), `sl_pct`, `valid_geometry`, `targets`
  (`[{level, rr}]`, pool H4 phía đối diện, gần → xa), `take_profits` và `rr` (đã chọn theo công
  thức RR của hệ thống, `null` nếu không có mức nào hợp lệ), `candle_ts`, `params`.
- **`replay_note`**: kết quả replay, để nhớ vì sao mặc định là không gửi.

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
4. Cụm quét chưa ngã ngũ: nến H1 hoặc M15 sau CHoCH đã tạo râu **vượt** `cluster_extreme`.
5. Pool đã không còn trong `liquidity_pools` (bị đóng vượt): cú quét đã thành breakout.

## Đọc khung Context (H4)

- Pool là nơi stop tụ lại. `equal: true` hay `touches` cao nghĩa là nhiều stop hơn. Replay cho thấy
  điều đó **không** làm cú quét đảo chiều tốt hơn, nên chỉ ghi lại trong `reasons`, không cộng điểm.
- `structure.bias` cũng chỉ là bối cảnh. Replay: `range` là nhóm tệ nhất, không phải tốt nhất.
- Pool phía bị quét phải còn đúng phía giá hiện tại (LONG: pool `low` còn dưới giá M15 mới nhất).

## Cú quét (H1) và quét nhiều lần

Cú quét hợp lệ do code xác định: râu nến H1 vượt pool, nến **đóng lại bên trong**,
`wick_depth_atr ≤ max_depth_atr`. Agent không cần kiểm lại.

Crypto hay quét một vùng 2–3 lần. Đọc **cả cụm** (các cú có cùng `pool_level` trong `sweeps`):

- **Cạn lực** (LONG; SHORT đối xứng): cú quét sau râu sâu hơn cú trước, nhưng `rel_volume` **thấp
  hơn**, và `taker_buy_ratio` **cao hơn** (bán chủ động yếu đi). Đây là một yếu tố Tầng 2.
- **Cú sau mạnh hơn cú trước** (volume và bán chủ động đều tăng): phe kia đang thắng. Không vào.
- SL luôn theo `cluster_extreme`, tức râu sâu nhất cả cụm. Code đã làm sẵn.

## Xác nhận (M15) và entry

**CHoCH** do code xác định: một nến M15 **đóng cửa** vượt swing M15 gần nhất hình thành **trước khi
giờ quét kết thúc** (với LONG là đỉnh swing của nhịp giảm vào cú quét), trong tối đa
`choch_window_bars` nến M15 sau giờ quét. Nếu có một nến H1 đóng vượt pool trước đó thì không tính.

**`entry` = `sweep_geometry.entry_reference`** (`close` của nến M15 đã đóng gần nhất). Không dùng
giá nào khác. Service từ chối nếu entry lệch giá live quá `risk.max_price_drift_atr` ATR M15 hoặc
`risk.max_price_drift_pct` %.

## Hội tụ

### Tầng 1: code đã lọc, agent chỉ xác nhận

Pool hợp lệ, cú quét đóng lại bên trong, CHoCH đã xác nhận và còn mới (mục "KHÔNG dùng được").

### Tầng 2: order flow, cần ít nhất 2 yếu tố

Đây là phần duy nhất có thể tạo khác biệt so với replay. Ví dụ cho LONG; SHORT đối xứng:

| Yếu tố | Điều kiện | Ý nghĩa |
|---|---|---|
| **Taker bị hấp thụ** | Nến quét: `taker_buy_ratio ≤ 0.45` mà `close_position ≥ 0.5` | Bán chủ động mạnh nhưng không đẩy được giá đóng thấp: có người mua thụ động hứng |
| **OI giảm** | `open_interest_change.1h ≤ −1` (%) hoặc `4h ≤ −2` | Vị thế bị đóng/thanh lý: đúng là một cú xả stop |
| **Funding nghiêng ngược** | LONG: `funding_rate ≤ 0`. SHORT: `funding_rate ≥ 0.0001` | Phe đối diện đông, là nhiên liệu cho cú đảo |
| **Order book nghiêng về mình** | LONG: `imbalance_1pct ≥ 1.3`. SHORT: `≤ 0.77` | Lệnh chờ phía mình dày hơn |
| **Cạn lực** | `sweep_index ≥ 2` và đạt định nghĩa cạn lực ở trên | Phe đẩy giá đã hết lực |

**Yếu tố nghịch**, trừ 1: funding cực đoan cùng hướng lệnh (LONG mà `funding_rate > 0.0003`), hoặc
OI **tăng** > 2% trong 1h ngay sau cú quét (người ta đang mở thêm vị thế theo hướng quét).

Field nào `null` thì yếu tố đó **vắng mặt**, không phải nghịch. Ngưỡng trên là điểm khởi đầu; chúng
sẽ được chỉnh theo kết quả shadow, đừng tự nới.

- **≥ 2 yếu tố** (sau khi trừ) → có thể gửi, nếu SL/TP đạt.
- **< 2** → không gửi; ghi shadow `no_order_flow_confluence`.

## Đọc lại lịch sử

Gọi `get_agent_run_history` cho symbol + method này. Nếu đúng cụm quét này vừa bị `REJECTED` vì một
lý do chưa khắc phục, đừng gửi lại. `GET /stats` của method này hiện gần như rỗng (method chạy
shadow); lỗi hoặc rỗng thì bỏ qua.

## Đặt SL

**`stop_loss = sweep_geometry.stop_loss`** = `cluster_extreme` ∓ `sl_buffer_atr` × ATR H1. Nếu giá
quay lại vượt râu sâu nhất của cụm thì giả thuyết đã sai.

Khoảng cho phép: `sl_distance_atr` trong **0.5–3.0**.
- Dưới 0.5: SL nằm trong vùng nhiễu, phí ăn phần lớn R.
- Trên 3.0: CHoCH đến muộn, giá đã chạy xa khỏi râu.
- Ngoài khoảng → không gửi, ghi shadow `sl_out_of_range`.

Đừng nắn SL cho vừa khoảng.

## Đặt TP

**`take_profits = sweep_geometry.take_profits`, `rr = sweep_geometry.rr`.** TP là pool H4 phía đối
diện, tức thanh khoản bên kia. Code đã chọn theo đúng công thức của hệ thống:
- TP1 = mức gần nhất có RR ≥ `risk.min_rr`.
- TP2 = mức kế tiếp có RR ≥ `risk.min_rr_tp2`, bỏ nếu > `risk.max_rr`.

Không bao giờ dùng bội số R tùy ý. Nếu `take_profits` là `null`:
- Mọi mức trong `targets` < `risk.min_rr` → shadow `rr_below_min`, TP = mức có RR cao nhất trong
  `targets`.
- Mức gần nhất đạt min lại > `risk.max_rr` → shadow `rr_above_max`.
- `targets` rỗng → `NO_SETUP`, không shadow.

Hệ thống quản lý lệnh: chạm TP1 thì chốt 50% và SL về entry (TP1 > 2R: SL về entry ở 2R).

## Bắt buộc trong mỗi tín hiệu

Đúng hình dạng `SignalPayload`: `symbol`, `direction`, `entry`, `stop_loss`, `take_profits`, `rr`,
`confidence`, `reasons`, `method`, `htf`, `ltf`, `candle_ts`.

- `method` = `"liquidity-sweep"`; `htf` = khung Context, `ltf` = khung Trigger, **đúng như prompt
  ghi** (service từ chối nếu sai: `timeframe_mismatch`).
- `candle_ts` = `sweep_geometry.candle_ts`, không bao giờ dùng giờ hiện tại.
- `direction` = `sweep_geometry.direction`.

`reasons`: 4–5 câu ngắn, tiếng Việt dễ hiểu:
1. Pool nào bị quét (mức, `side`, `equal`/`touches`), cú quét thứ mấy, râu sâu bao nhiêu ATR.
2. CHoCH ở mức nào; `entry`.
3. Các yếu tố Tầng 2 có mặt, kèm số liệu (taker, OI, funding, imbalance); yếu tố nghịch nếu có.
4. SL (`cluster_extreme`, `sl_distance_atr`) và TP (RR từng mức).
5. Điều gì làm ý tưởng sai: một nến H1 đóng vượt râu sâu nhất của cụm.

`confidence` (0.0–1.0):
- **≥ 0.7**: ≥ 3 yếu tố Tầng 2, không yếu tố nghịch.
- **0.5–0.7**: đúng 2 yếu tố, hoặc ≥ 3 yếu tố nhưng có yếu tố nghịch.
- **< 0.5 → không gửi**, shadow `low_confidence`.

## Ghi lại setup bị bỏ (shadow)

Khi đã có **`entry`, `stop_loss` và ít nhất một TP** (tức `sweep_geometry` hợp lệ, CHoCH đã xác
nhận và còn mới) nhưng quyết định **không** gửi, gọi `record_shadow_setup` **đúng 1 lần** trước khi
kết luận. Chọn lý do **đầu tiên** đã loại setup:

- `sl_out_of_range`: `sl_distance_atr` ngoài 0.5–3.0.
- `rr_below_min` / `rr_above_max`: như mục "Đặt TP".
- `no_order_flow_confluence`: Tầng 2 < 2 yếu tố. **Đây là nhóm so sánh quan trọng nhất**: luôn ghi
  khi có setup mà thiếu order flow.
- `low_confidence`: Tầng 2 đạt nhưng `confidence` < 0.5 (ví dụ cú quét sau mạnh hơn cú trước).
- `other`: lý do khác, giải thích trong `reasons`.

Số liệu ghi đúng như snapshot, **không sửa cho đẹp**:
- `entry` = `entry_reference`, `stop_loss` = `stop_loss`, kể cả khi ngoài khoảng.
- `take_profits` = `sweep_geometry.take_profits`, hoặc mức gần nhất trong `targets` nếu `null`.
- `method`/`htf`/`ltf`/`candle_ts` như tín hiệu thật.

`reasons`: 1–3 câu: lý do bỏ, các yếu tố Tầng 2 có/vắng kèm số, `sl_distance_atr`, RR.

**Không** ghi shadow khi chưa có setup cụ thể (mục "KHÔNG dùng được"), và **không** ghi shadow khi đã
gọi `emit_signal`.
