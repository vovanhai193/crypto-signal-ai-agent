---
name: liquidity-sweep
description: Tìm setup đảo chiều sau khi giá quét thanh khoản tại pool đỉnh/đáy H4 và M15 đã CHoCH; chấm độ tin cậy theo tốc độ CHoCH và order flow. Entry/SL/TP chỉ là tham khảo, trader quyết định. Không dùng MA/RSI.
---

Đây là phương pháp **đảo chiều sau cú quét thanh khoản** (liquidity sweep / swing-failure).
Phía sau mỗi đỉnh/đáy rõ trên H4 có nhiều lệnh chờ: stop-loss của người đang giữ vị thế, và lệnh
breakout của người muốn đuổi theo. Giá đâm qua mức đó, khớp đám lệnh này, rồi **đôi khi** quay
ngược lại.

## Vai trò: scanner cho trader, không phải người ra quyết định

Việc của bạn là **tìm và trình bày một setup tiềm năng** để trader xem xét. Trader là người quyết
định vào lệnh hay không; `entry`, `stop_loss`, `take_profits` chỉ là **mức tham khảo**. Vì vậy:

- Setup đủ điều kiện kỹ thuật (mục "Tầng 1") thì **gửi**, kèm `confidence` trung thực và **rủi ro
  chính** viết rõ trong `reasons`. Không giấu setup chỉ vì nó không hoàn hảo; chỉ dừng khi setup
  đã bị vô hiệu hoặc `confidence` quá thấp.
- `confidence` phải phản ánh đúng thống kê bên dưới, không lạc quan. Trader dựa vào nó để lọc.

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
2. **CHoCH đến quá nhanh là xấu.** CHoCH trong ≤ 4 nến M15 sau giờ quét (≤ 1 giờ): tệ nhất ở mọi
   lát dữ liệu (≈ −0.27R, 31% sai từ đầu). CHoCH sau > 4 nến: ≈ −0.08R, 24% sai từ đầu. Đã kiểm
   lại trên 6 tháng dữ liệu chưa dùng (7–12/2026): cùng chiều (−0.12 so với −0.03). Đảo chiều thật
   thường cần thời gian giữ giá bên trong pool rồi mới phá cấu trúc; CHoCH tức thì thường chỉ là râu
   của chính nến quét đang co lại.
3. **SL quá sát (< 1.25 ATR H1) tệ hơn** ở mọi lát dữ liệu: dễ bị quét lần hai.
4. **TP1 gần (≤ 1.5R) chạm thường xuyên hơn** (winrate 37–49%); TP1 rất xa (> 4R) thì nhóm "sai từ
   đầu" chiếm tới 35–43%.
5. **Vào lệnh chờ khi giá hồi về pool là tệ nhất** (winrate 8–11%): giá quay lại pool thường là
   breakout đang tiếp diễn. Không khuyên trader chờ retest.
6. Những thứ **không** phân biệt được thắng/thua: độ sâu râu, quét lần đầu hay lặp, đỉnh/đáy bằng
   nhau, volume nến quét, cấu trúc H4, phiên giao dịch. Ghi lại cho trader, không cộng/trừ điểm.
7. **Order flow** (taker, OI, funding, order book) chưa kiểm được trong replay (không có dữ liệu
   lịch sử). Dùng như yếu tố cộng/trừ `confidence`, nói rõ là chưa được kiểm chứng.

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
  `direction`, `level`, `confirmed`, `confirm_bar_ts`, `bars_since_sweep` (số nến M15 từ hết giờ quét
  tới CHoCH), `closed_back_beyond_pool` (đã có nến M15 sau CHoCH đóng lại vượt pool chưa).
- **`orderbook_depth`**: `0.5pct` / `1pct` / `2pct` → `{bid_usd, ask_usd}`; `imbalance_1pct` =
  bid ÷ ask trong ±1%. Có thể `null`.
- **`funding_rate`**: số thập phân thô (`0.0001` = 0.01%/8h). Có thể `null`.
- **`open_interest_change`**: `{"1h": %, "4h": %}` thay đổi OI. Có thể `null`.
- **`sweep_geometry`** (`null` nếu không có cú quét): `direction`, `cluster_extreme`,
  `entry_reference`, `stop_loss`, `sl_distance_atr` (ATR H1), `sl_pct`, `valid_geometry`, `targets`
  (`[{level, rr}]`, pool H4 phía đối diện, gần → xa), `take_profits` và `rr` (đã chọn theo công
  thức RR của hệ thống, `null` nếu không có mức nào hợp lệ), `candle_ts`, `params`.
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

## Chấm `confidence`

### Tầng 1: điều kiện để gửi

Pool hợp lệ, cú quét đóng lại bên trong, CHoCH đã xác nhận và còn mới, không rơi vào mục "KHÔNG dùng
được", SL/TP đạt (mục "Đặt SL", "Đặt TP"). Đủ thì setup **được gửi** cho trader.

### Tầng 2: điểm, bắt đầu từ 0.5

| Yếu tố | Điểm | Căn cứ |
|---|---|---|
| CHoCH sau > 4 nến M15 (`bars_since_sweep > 4`) | **+0.1** | Replay, đã kiểm trên dữ liệu chưa dùng |
| CHoCH trong ≤ 2 nến M15 | **−0.1** | Replay: nhóm tệ nhất |
| `sl_distance_atr < 1.25` | **−0.1** | Replay: SL sát dễ bị quét lần hai |
| TP1 RR ≤ 1.5 | +0.05 | Replay: TP gần chạm thường hơn |
| Mỗi yếu tố order flow thuận (bảng dưới), tối đa 2 | +0.1 | **Chưa kiểm chứng** |
| Mỗi yếu tố order flow nghịch | −0.1 | **Chưa kiểm chứng** |

Order flow (ví dụ cho LONG; SHORT đối xứng):

| Yếu tố thuận | Điều kiện |
|---|---|
| **Taker bị hấp thụ** | Nến quét: `taker_buy_ratio ≤ 0.45` mà `close_position ≥ 0.5` |
| **OI giảm** | `open_interest_change.1h ≤ −1` (%) hoặc `4h ≤ −2` |
| **Funding nghiêng ngược** | LONG: `funding_rate ≤ 0`. SHORT: `funding_rate ≥ 0.0001` |
| **Order book nghiêng về mình** | LONG: `imbalance_1pct ≥ 1.3`. SHORT: `≤ 0.77` |
| **Cạn lực** | `sweep_index ≥ 2`, râu sâu hơn cú trước nhưng `rel_volume` thấp hơn và `taker_buy_ratio` cao hơn |

Yếu tố nghịch: funding cực đoan cùng hướng lệnh (LONG mà `funding_rate > 0.0003`); OI **tăng** > 2%
trong 1h sau cú quét; cú quét sau **mạnh hơn** cú trước (volume và bán chủ động đều tăng). Field
`null` thì yếu tố đó vắng mặt.

Kết quả, giới hạn trong 0.0–1.0:
- **≥ 0.6**: setup sạch theo thống kê.
- **0.4–0.6**: setup bình thường; nêu rõ rủi ro chính.
- **< 0.4 → không gửi**, ghi shadow `low_confidence`.

## Đọc lại lịch sử

Gọi `get_agent_run_history` cho symbol + method này. Nếu đúng cụm quét này vừa bị `REJECTED` vì một
lý do chưa khắc phục, đừng gửi lại. Hỏi `GET /stats?method=liquidity-sweep&symbol=<symbol>&direction=<direction>`:
chuỗi thua gần đây trên đúng coin + hướng này thì hạ `confidence` 0.1 và ghi vào `reasons`. Lỗi
hoặc rỗng thì bỏ qua.

Chạy song song với trend-pullback: tín hiệu của method này chỉ bị chặn trùng với **chính nó**. Hai
chiến lược cùng đồng ý một coin là thông tin cho trader, không phải trùng lặp. Không cần xét tín
hiệu của method khác.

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

`reasons`: 4–6 câu ngắn, tiếng Việt dễ hiểu, viết cho trader đọc trên điện thoại:
1. Pool nào bị quét (mức, `side`, `equal`/`touches`), lần quét thứ mấy, râu sâu bao nhiêu ATR.
2. CHoCH ở mức nào, **sau bao nhiêu nến M15** kể từ giờ quét.
3. Order flow: yếu tố thuận/nghịch kèm số liệu (taker, OI, funding, imbalance), ghi "chưa kiểm
   chứng".
4. SL (`cluster_extreme`, `sl_distance_atr`) và TP (RR từng mức).
5. **Rủi ro chính** của setup này theo bảng thống kê (ví dụ: "CHoCH đến nhanh, nhóm hay là breakout
   thật"; "SL sát, dễ bị quét lần hai"; "TP xa").
6. **Dấu hiệu setup hỏng**: một nến M15 đóng lại vượt pool `<mức>`. Gợi ý cho trader: cân nhắc thoát
   sớm khi thấy dấu hiệu đó thay vì chờ SL.

## Ghi lại setup bị bỏ (shadow)

Khi đã có **`entry`, `stop_loss` và ít nhất một TP** (tức `sweep_geometry` hợp lệ, CHoCH đã xác
nhận và còn mới) nhưng quyết định **không** gửi, gọi `record_shadow_setup` **đúng 1 lần** trước khi
kết luận. Chọn lý do **đầu tiên** đã loại setup:

- `sl_out_of_range`: `sl_distance_atr` ngoài 0.5–3.0.
- `rr_below_min` / `rr_above_max`: như mục "Đặt TP".
- `low_confidence`: `confidence` < 0.4.
- `other`: lý do khác, giải thích trong `reasons`.

Số liệu ghi đúng như snapshot, **không sửa cho đẹp**:
- `entry` = `entry_reference`, `stop_loss` = `stop_loss`, kể cả khi ngoài khoảng.
- `take_profits` = `sweep_geometry.take_profits`, hoặc mức gần nhất trong `targets` nếu `null`.
- `method`/`htf`/`ltf`/`candle_ts` như tín hiệu thật; `confidence` đúng như đã chấm.

`reasons`: 1–3 câu: lý do bỏ, các điểm cộng/trừ, `sl_distance_atr`, RR.

**Không** ghi shadow khi chưa có setup cụ thể (mục "KHÔNG dùng được"), và **không** ghi shadow khi đã
gọi `emit_signal`.
