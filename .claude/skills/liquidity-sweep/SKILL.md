---
name: liquidity-sweep
description: Vào lệnh đảo chiều sau khi giá quét thanh khoản tại một pool đỉnh/đáy H4, xác nhận bằng volume, order flow và CHoCH trên M15. Không dùng MA/RSI.
---

Đây là phương pháp **đảo chiều sau cú quét thanh khoản** (liquidity sweep / swing-failure).
Phía sau mỗi đỉnh/đáy rõ ràng trên khung lớn có rất nhiều lệnh chờ: stop-loss của người đang giữ
vị thế, và lệnh chờ breakout của người muốn đuổi theo. Giá thường đâm qua mức đó, khớp hết đám
lệnh này rồi quay ngược lại. Phương pháp vào lệnh **ngay sau khi cú quét đã thất bại**, đặt SL
phía sau râu của cú quét, và nhắm tới pool thanh khoản ở phía đối diện.

Phương pháp này **không phải**:
- **Breakout.** Nếu giá đóng cửa xuyên qua pool và đứng được ở đó, đó là phá vỡ thật, không phải
  cú quét. Không có gì để làm.
- **Bắt đáy/đỉnh mù.** Không bao giờ vào lệnh chỉ vì giá "đã giảm nhiều" hay "chạm hỗ trợ". Phải
  có đủ 3 thứ: một cú quét thật, dấu vết dòng tiền, và một cú đảo cấu trúc trên khung nhỏ.

**Không dùng EMA, SMA hay RSI.** Mọi quyết định dựa trên cấu trúc giá (đỉnh/đáy, râu nến), volume,
dòng lệnh taker, order book, funding và open interest. ATR chỉ là **đơn vị đo** (độ sâu râu,
khoảng cách SL, buffer), không phải tín hiệu.

## Ba khung thời gian

Prompt có phần "Giá trị cấu hình đang chạy" ghi tên khung thật của từng vai trò. Dùng đúng các tên
đó; ở đây chỉ gọi theo vai trò:

| Vai trò | Mặc định | Dùng để |
|---|---|---|
| **Context** | H4 | Tìm pool thanh khoản (nơi cú quét xảy ra, nơi đặt TP) và đọc cấu trúc lớn |
| **Setup** | H1 | Nhận diện cú quét: râu, volume, dòng lệnh taker |
| **Trigger** | M15 | Xác nhận đảo chiều (CHoCH) và lấy `entry` |

H4 cho biết **SL đặt ở đâu**: phía sau pool bị quét. Nhưng SL **không** đặt ở swing H4 kế tiếp.
SL đặt ở đầu râu của chính cú quét, cộng một buffer nhỏ (xem "Đặt SL"). Nhờ vậy khoảng cách SL
thường chỉ khoảng 0.5–1.5× ATR khung Setup.

## Dữ liệu có sẵn

> *Ghi chú triển khai:* các field dưới đây là **hợp đồng dữ liệu** mà `snapshot` của phương pháp
> này phải trả về. Toolkit hiện chưa có. Tên field ở đây là tên mà code sẽ dùng khi triển khai.

Một lần gọi `snapshot <symbol>` trả về:

- **`context_4h`**:
  - `atr`, `last_closed_ts`.
  - `liquidity_pools`: danh sách đỉnh (`side: "high"`) và đáy (`side: "low"`) swing **theo râu
    nến**, xếp từ gần tới xa giá hiện tại. Mỗi pool có:
    - `level`, `ts`.
    - `touches`: số lần giá chạm lại vùng ±0.1× `atr` H4 mà không đóng cửa xuyên qua.
    - `equal`: `true` nếu là cụm **equal highs/lows** (≥ 2 đỉnh/đáy cách nhau ≤ 0.1× `atr` H4).
    - `status`:
      - `intact`: chưa bị chạm qua.
      - `swept`: đã bị râu đâm qua nhưng chưa có nến H4 nào đóng cửa xuyên qua.
      - `broken`: đã có nến H4 đóng cửa xuyên qua.
  - `structure`: chuỗi swing gần nhất kèm nhãn `HH`/`HL`/`LH`/`LL`, và `bias`
    (`up` / `down` / `range`).
- **`setup_1h`**:
  - `atr`, `last_closed_ts`.
  - `bars`: khoảng 24 nến gần nhất. Mỗi nến có `open/high/low/close`, `volume`, cùng:
    - `rel_volume`: volume ÷ trung vị volume 20 nến trước đó.
    - `taker_buy_ratio`: volume mua chủ động ÷ tổng volume, từ 0 đến 1.
    - `close_position`: vị trí giá đóng trong nến, `(close − low) / (high − low)`, 0 = đóng ở
      đáy nến, 1 = đóng ở đỉnh nến.
  - `sweeps`: các cú quét pool H4 gần đây, mới nhất trước. Mỗi cú gồm:
    - `pool_level`, `pool_side`, `bar_ts`, `wick_extreme`.
    - `wick_depth_atr`: râu đâm qua pool bao xa, tính theo ATR H1.
    - `closed_back_inside`: nến có đóng lại vào trong pool không.
    - `rel_volume`, `taker_buy_ratio`.
    - `cluster_id`: các cú quét cùng một vùng (±0.5× `atr` H4) có chung id.
    - `sweep_index`: đây là lần quét thứ mấy của cụm (1 = lần đầu).
- **`trigger_15m`**:
  - `atr`, `last_closed_ts`.
  - `bars`: khoảng 16 nến gần nhất, cùng các field như nến H1.
  - `choch`, gồm:
    - `level`: với LONG là đỉnh swing M15 gần nhất hình thành sau cú quét; với SHORT là đáy.
    - `confirmed`: đã có nến M15 đóng cửa vượt `level` chưa.
    - `confirm_bar_ts`, `bars_since_sweep`.
- **`orderbook_depth`**:
  - `bid_usd` / `ask_usd`: tổng notional lệnh chờ trong ±0.5%, ±1%, ±2% quanh giá.
  - `imbalance_1pct`: `bid_usd ÷ ask_usd` trong dải ±1%.
- **`funding_rate`**: số thập phân thô. Ví dụ `0.0001` = 0.01%/8h.
- **`open_interest_change`**: `{1h, 4h}`, phần trăm thay đổi OI. Có thể là `null` nếu sàn không
  trả về.
- **`sweep_geometry`**: hình học **do code tính sẵn** cho cú quét/cụm quét mới nhất đủ điều kiện.
  Là `null` nếu không có cú quét nào. Gồm:
  - `direction`.
  - `cluster_extreme`: râu **sâu nhất** của cả cụm quét.
  - `entry_reference`: `close` của nến M15 mới nhất.
  - `stop_loss`, `sl_distance_atr` (tính theo ATR **H1**).
  - `targets`: danh sách `[{level, rr}]`, là các pool H4 phía đối diện nằm đúng phía `entry`, từ
    gần tới xa.
  - `params`: buffer và ngưỡng đã dùng.

**Dùng thẳng các số trong `sweep_geometry`, không tự tính lại SL hay RR.** Đó là phép tính tất
định. LLM tự tính tay thì mỗi lần chạy ra một số khác. Các ngưỡng `risk.*` (`min_rr`, `max_rr`,
`max_price_drift_atr`, `max_price_drift_pct`) có trong phần cấu hình của prompt. Dùng đúng các số
đó, không đoán.

**Lần gọi thị trường bắt buộc:**
- 1 lần `snapshot`.
- Nếu `trigger_15m.last_closed_ts` mà cũ hơn thời điểm hiện tại hơn 1 nến M15 (một nến mới đã đóng
  trong lúc phân tích), gọi lại `snapshot` thêm 1 lần.

Mọi lần gọi khác là **tùy chọn**. Ví dụ: `fetch_ohlcv` thêm nến H4 để tìm pool xa hơn, hoặc
`snapshot BTC/USDT:USDT` để xem bối cảnh chung.

> **Ngưỡng số trong skill này là giá trị khởi điểm**, đánh dấu *(tạm)*. Chúng sẽ được chỉnh theo
> replay cơ học (`docs/research/liquidity-sweep.md`, chưa có) và số liệu forward test. Áp dụng
> đúng như đang ghi; không tự nới, không tự siết.

## Khi nào phương pháp này KHÔNG dùng được

1. **Không có pool H4 rõ ràng** gần giá. Mọi pool đều đã `broken`, hoặc pool quá non: chỉ 1 lần
   chạm, không `equal`, hình thành dưới 3 nến H4 trước cú quét.
2. **Cú quét thực ra là breakout**:
   - Râu đâm qua pool sâu hơn **1.0× ATR H1** *(tạm)*.
   - Hoặc nến H1 đóng cửa **ngoài** pool (`closed_back_inside: false`).
   - Hoặc pool đã chuyển `broken` trên H4.
3. **Không có dấu vết dòng tiền**: `rel_volume` của nến quét < **1.5** *(tạm)*. Cú quét không có
   volume là giá trôi qua mức đó, không phải có người khớp thanh khoản ở đó.
4. **Cú quét đã cũ**:
   - Nến quét cách nến H1 đã đóng gần nhất quá **6 nến** *(tạm)*.
   - Hoặc CHoCH M15 vẫn chưa xảy ra sau **12 nến M15** *(tạm)* kể từ cú quét.
5. **Ngược một trend H4 mạnh** (xem "Đọc khung Context"). Trong trend mạnh, quét đáy chỉ là một
   nhịp hồi để trend chạy tiếp.
6. **Đang có cú quét mới sâu hơn chưa kết thúc**: nến H1 mới nhất đang đâm sâu hơn râu cũ của cụm.
   Chờ cụm quét ngã ngũ (xem "Quét nhiều lần").
7. **SL ngoài khoảng cho phép**, hoặc không có mức TP nào cho RR trong
   `[risk.min_rr, risk.max_rr]` (xem "Đặt SL"/"Đặt TP"). Service sẽ từ chối, đừng gửi một lệnh biết
   trước là bị từ chối.
8. **Thiếu hội tụ**: không đủ 2 yếu tố Tầng 2 (xem "Hội tụ hai tầng"), hoặc `confidence` < 0.5.

## Đọc khung Context (H4)

**Pool thanh khoản** là đỉnh/đáy swing H4 theo râu nến trong `liquidity_pools`. Pool càng nhiều
người đặt lệnh sau nó thì càng có giá trị. Pool **mạnh** khi có ít nhất một trong các đặc điểm:
- `equal: true`. Equal highs/lows là chỗ mọi người cùng đặt stop ở một chỗ, nên là pool mạnh nhất.
- `touches ≥ 2`.
- Là đỉnh/đáy của cả một range H4 rõ ràng, hoặc là đỉnh/đáy cao/thấp nhất của chuỗi swing đang
  xét.

Pool **yếu** là pool chỉ 1 lần chạm, nằm lọt thỏm giữa range, hoặc vừa mới hình thành. Pool yếu
không loại setup ngay, nhưng **không** được tính là yếu tố "pool mạnh" ở Tầng 2.

**Cấu trúc H4** (`structure.bias`):
- `range`: đỉnh/đáy đan xen, không có chuỗi rõ. Đây là **môi trường tốt nhất** cho phương pháp
  này. Quét đáy range thì LONG, quét đỉnh range thì SHORT.
- `up` (HH + HL) / `down` (LH + LL):
  - Quét **thuận** cấu trúc là tốt. Ví dụ: trong cấu trúc `up`, quét một đáy HL rồi đảo lên.
  - Quét **ngược** cấu trúc chỉ chấp nhận khi trend **không mạnh**.
- **Trend H4 mạnh** = **ít nhất 3 swing liên tiếp** cùng chiều (ví dụ `LH, LL, LH, LL` với hướng
  giảm), và nến H4 gần nhất vẫn tạo đáy/đỉnh mới theo chiều đó. Ngược trend mạnh là **loại**
  (điều 5 ở trên).

**Dữ liệu H4 không được cũ.** Nến H4 có thể đã đóng từ vài giờ trước. Luôn đánh giá pool theo giá
**mới nhất**, tức `close` M15 hoặc trung bình `best_bid`/`best_ask` của order book:
- Pool phía dưới (cho LONG) phải còn nằm **dưới** giá hiện tại.
- Nếu giá hiện tại đã ở dưới pool, nghĩa là cú quét đã biến thành phá vỡ. Dừng lại.

## Cú quét (Setup, H1)

Một **cú quét hợp lệ** (LONG; SHORT đối xứng) phải có đủ:
- `low` của nến H1 đâm **dưới** `pool_level` của một pool `low` đang `intact` hoặc `swept`.
- Nến đó **đóng lại trên** `pool_level` (`closed_back_inside: true`).
- `wick_depth_atr ≤ 1.0` *(tạm)*.
- `rel_volume ≥ 1.5` *(tạm)*.

### Quét nhiều lần

Crypto rất hay quét một vùng **2–3 lần** rồi mới đảo chiều thật. Cú quét đầu tiên lấy stop của
người vào sớm. Cú thứ hai sâu hơn một chút lấy stop của chính những người vừa bắt cú quét đầu.
Vì vậy:

- **Đọc theo cụm, không theo từng cú.** Các cú quét có chung `cluster_id` là một cụm, tức cùng một
  vùng thanh khoản. Mọi đánh giá dưới đây áp cho **cả cụm**.
- **Lần quét đầu tiên** (`sweep_index = 1`) của một pool mới là **rủi ro nhất**. Chỉ vào khi Tầng 2
  có yếu tố khác bù lại (xem "Hội tụ hai tầng"). Không đủ thì ghi shadow
  `first_sweep_no_confluence`.
- **Lần quét thứ 2 trở đi** (`sweep_index ≥ 2`) mà **cạn lực** là một trong những tín hiệu mạnh
  nhất của phương pháp. Cạn lực nghĩa là cú quét sau:
  - tạo râu **sâu hơn** cú trước,
  - nhưng `rel_volume` **thấp hơn** cú trước,
  - **và** áp lực bán chủ động yếu hơn: `taker_buy_ratio` **cao hơn** cú trước (với LONG).

  Đây là người bán đã cạn: đẩy giá xuống thấp hơn được nhưng với ít lực hơn.
- **Cú quét sau mạnh hơn cú trước** (volume và áp lực bán đều tăng) là dấu hiệu phe kia đang
  thắng, cụm này đang tiến dần tới breakout. Không vào. Nếu đã có pool `broken` thì loại hẳn.
- **Cụm chưa ngã ngũ**: nến H1 mới nhất đang tạo râu sâu hơn mà chưa có CHoCH M15 sau đó. Chờ,
  không vào theo cú quét cũ.
- **SL luôn đặt theo râu sâu nhất của cả cụm** (`sweep_geometry.cluster_extreme`), không theo râu
  gần nhất. Đặt theo râu gần nhất thì chính cú quét kế tiếp sẽ lấy SL của mình.

## Xác nhận và vào lệnh (Trigger, M15)

**CHoCH** (change of character): sau cú quét, M15 phải đảo cấu trúc theo hướng vào lệnh. Với LONG,
một nến M15 **đóng cửa** trên `trigger_15m.choch.level`, tức đỉnh swing M15 gần nhất hình thành
**sau** cú quét. Râu chạm qua mà không đóng cửa vượt thì chưa tính.

- `choch.confirmed: false` → chưa có xác nhận, chưa vào lệnh.
- CHoCH phải đến trong **≤ 12 nến M15** *(tạm)* tính từ nến quét.
- **Retest** (tùy chọn, là một yếu tố Tầng 2): sau CHoCH, giá hồi về gần `choch.level` hoặc gần
  `pool_level` mà không tạo đáy mới thấp hơn đáy sau cú quét, rồi có một nến M15 đóng thuận
  hướng (`close_position ≥ 0.6` với LONG). Nến đó là nến xác nhận.

**`entry` = `close` của nến M15 xác nhận**, chính là `sweep_geometry.entry_reference`. Đó là nến
CHoCH, hoặc nến xác nhận sau retest. Không dùng một giá nào khác.

- Nến xác nhận phải là **nến M15 đã đóng gần nhất**: `trigger_15m.last_closed_ts` phải khớp
  `confirm_bar_ts`.
- Nếu CHoCH đã xảy ra vài nến trước và giá đã chạy xa, đó không còn là thời điểm vào lệnh. Trường
  hợp này sẽ lộ ra ở trần khoảng cách SL (xem "Đặt SL"). Đừng đuổi theo giá.

Service sẽ từ chối nếu `entry` lệch giá live quá `risk.max_price_drift_atr` lần ATR (khung
Trigger) hoặc quá `risk.max_price_drift_pct` %. Đó là kiểm tra phía service. Cứ gửi bình thường
nếu mọi điều kiện đạt.

## Hội tụ hai tầng

### Tầng 1 — bắt buộc, thiếu 1 là bỏ

1. Pool H4 hợp lệ: còn `intact` hoặc `swept`, không `broken`, và đúng phía giá hiện tại.
2. Cú quét H1 hợp lệ: đóng lại vào trong, `wick_depth_atr ≤ 1.0`.
3. Volume: `rel_volume` của nến quét ≥ 1.5.
4. CHoCH M15 đã xác nhận, trong cửa sổ thời gian cho phép.
5. Không ngược một trend H4 mạnh.

### Tầng 2 — cần ít nhất 2 yếu tố

Đếm số yếu tố có mặt, theo đúng ngưỡng (ghi ví dụ cho LONG; SHORT đối xứng):

| Yếu tố | Ngưỡng *(tạm)* | Ý nghĩa |
|---|---|---|
| **Quét lần 2+ có cạn lực** | `sweep_index ≥ 2` và đạt định nghĩa cạn lực ở trên | Người bán đã cạn |
| **Taker bị hấp thụ** | Nến quét có `taker_buy_ratio ≤ 0.45` nhưng `close_position ≥ 0.5` | Bán chủ động mạnh nhưng không đẩy giá đóng thấp được: có người mua thụ động hứng hết |
| **OI giảm trong cú quét** | `open_interest_change.1h ≤ −1%` | Vị thế bị đóng/thanh lý hàng loạt, đúng là một cú xả stop |
| **Funding nghiêng ngược hướng vào lệnh** | LONG: `funding_rate ≤ 0`. SHORT: `funding_rate ≥ 0.0001` | Phe đối diện đang đông, là nhiên liệu cho cú squeeze ngược |
| **Order book nghiêng về hướng vào lệnh** | LONG: `imbalance_1pct ≥ 1.3`. SHORT: `≤ 0.77` | Lệnh chờ phía mình dày hơn |
| **Pool mạnh** | `equal: true` hoặc `touches ≥ 2` | Nhiều stop tụ lại, cú quét có ý nghĩa |
| **Có retest** | Như mô tả ở "Xác nhận và vào lệnh" | Đảo chiều đã được thử lại và giữ được |
| **Thuận cấu trúc H4** | `bias = range`, hoặc quét thuận trend | Bối cảnh lớn ủng hộ |

Ngược lại, **funding cực đoan cùng hướng vào lệnh** là yếu tố **nghịch**. Ví dụ: LONG khi
`funding_rate > 0.0003`, tức phe long vẫn còn đông chưa bị xả hết. Nó **trừ 1** khỏi số yếu tố
Tầng 2.

- **< 2 yếu tố** (sau khi trừ) → không gửi.
  - Nếu là lần quét đầu tiên: ghi shadow `first_sweep_no_confluence`.
  - Ngược lại: ghi shadow `low_confidence`.
- `orderbook_depth`, `funding_rate` và `open_interest_change` có thể thiếu (`null` / lỗi). Thiếu
  thì yếu tố đó coi như **vắng mặt**, không phải nghịch.

## Đọc lại lịch sử của đúng setup này

Nếu gọi được, hỏi `GET /stats?method=liquidity-sweep&symbol=<symbol>&direction=<direction>` trước
khi chốt `confidence`. Xem `recent_outcomes` nhiều hơn `win_rate` tổng: một chuỗi thua gần đây trên
đúng coin + hướng này đáng để hạ `confidence`.

Gọi `get_agent_run_history` cho symbol + method này. Nếu đúng cụm quét này vừa bị `REJECTED` vì
một lý do chưa khắc phục, đừng gửi lại.

Lịch sử chỉ là tham khảo: `/stats` lỗi hoặc rỗng không được chặn việc ra tín hiệu.

## Đặt SL

**`stop_loss = sweep_geometry.stop_loss`**, được tính như sau:
- LONG: `cluster_extreme − 0.25 × ATR H1` *(tạm)*.
- SHORT: `cluster_extreme + 0.25 × ATR H1`.

Logic: nếu giá quay lại vượt qua râu sâu nhất của cụm quét, giả thuyết "thanh khoản đã bị lấy
xong, giá sẽ đảo chiều" đã sai. Không đặt SL ở swing H4 kế tiếp, vì làm vậy SL xa và RR mất hết ý
nghĩa.

**Khoảng cách cho phép**: `sl_distance_atr` (theo ATR **H1**) trong **0.5–2.0** *(tạm)*.
- **Dưới 0.5**: SL nằm trong vùng nhiễu. Phí giao dịch (≈ 0.1% notional) cũng thành một phần
  đáng kể của R. → bỏ, ghi shadow `sl_out_of_range`.
- **Trên 2.0**: thường là CHoCH đến muộn, giá đã chạy xa khỏi râu. → bỏ, ghi shadow
  `sl_out_of_range`.

Đừng nắn buffer hay SL cho vừa khoảng. `sweep_geometry` là `null` hoặc `stop_loss` là `null` →
không có setup, không ghi shadow.

## Đặt TP

TP chỉ lấy từ **pool thanh khoản H4 phía đối diện**: đỉnh (LONG) hoặc đáy (SHORT) trong
`sweep_geometry.targets`, đã xếp gần → xa, kèm `rr`. Đó là nơi thanh khoản phía bên kia đang chờ,
mục tiêu tự nhiên của cú đảo chiều. **Không bao giờ** dùng một bội số R tùy ý.

**Cách hệ thống chấm**: RR tính theo phần tử **cuối cùng** của `take_profits`. Lệnh chỉ thắng khi
giá chạm TP cuối. Chạm SL trước là thua, kể cả khi đã đi qua TP1.

Chọn TP cuối bằng cách duyệt `targets` theo thứ tự, **tối đa 3 mức**:
1. TP cuối = **mức gần nhất cho RR ≥ `risk.min_rr`**. Không nhảy qua mức đó để với tới mức xa hơn
   cho đẹp RR.
2. RR của mức đó > `risk.max_rr` → bỏ, ghi shadow `rr_above_max`.
3. Cả 3 mức đều < `risk.min_rr` → bỏ, ghi shadow `rr_below_min`.
4. `targets` rỗng: có thể `fetch_ohlcv` thêm nến H4 tìm một đỉnh/đáy swing thật xa hơn, ghi rõ
   timestamp trong `reasons`. Không có → bỏ.

`take_profits`:
- TP cuối là mức đầu tiên → `[TP cuối]`.
- TP cuối là mức thứ 2 hoặc 3 → `[mức đầu tiên, TP cuối]`. Mức đầu là **chướng ngại** giá phải phá
  qua. Ghi rõ trong `reasons` và hạ `confidence`.

`rr` = đúng giá trị `rr` của TP cuối trong `sweep_geometry.targets`. Service tự tính lại và đối
chiếu.

## Bắt buộc trong mỗi tín hiệu

Signal phải đúng hình dạng `shared/schemas.py::SignalPayload`: `symbol`, `direction`, `entry`,
`stop_loss`, `take_profits`, `rr`, `confidence`, `reasons`, `method`, `htf`, `ltf`, `candle_ts`.

- `method` = `"liquidity-sweep"`.
- `htf` = tên khung **Setup**, `ltf` = tên khung **Trigger**, lấy đúng như prompt ghi. Nếu schema
  có field `context_tf` thì điền tên khung Context.
- `candle_ts` = `last_closed_ts` của nến M15 xác nhận, lấy từ snapshot, không bao giờ dùng giờ
  hiện tại.

`reasons` phải nêu đủ:
- **Pool nào** bị quét: mức, H4 timestamp, `touches`/`equal`, bối cảnh `structure.bias`.
- **Cụm quét**: gồm những cú nào (timestamp, độ sâu râu, `rel_volume`, `taker_buy_ratio`), đây là
  lần thứ mấy, có cạn lực không.
- **Xác nhận**: CHoCH ở mức nào, nến nào. Có retest không. `entry` lấy từ đâu.
- **Tầng 1**: từng điều kiện đạt ra sao. **Tầng 2**: yếu tố nào có, yếu tố nào vắng, yếu tố nào
  nghịch, tổng cộng mấy.
- **SL**: `cluster_extreme`, `sl_distance_atr`. **TP**: mức thứ mấy, RR từng mức, chướng ngại.
- **Điều gì làm ý tưởng này sai**: giá đóng cửa H1 vượt qua râu sâu nhất của cụm, tức pool chuyển
  thành breakout.

`confidence` (0.0–1.0):
- **≥ 0.7**: ≥ 3 yếu tố Tầng 2 thuận, không yếu tố nghịch, TP cuối là mức đầu tiên (không chướng
  ngại).
- **0.5–0.7**: đúng 2 yếu tố Tầng 2, hoặc ≥ 3 yếu tố nhưng có chướng ngại hoặc có yếu tố nghịch.
- **Dưới 0.5 → không gửi.** Ví dụ: chuỗi thua gần đây trên đúng setup này, hoặc chướng ngại nằm
  sát entry (cách dưới 0.5× `|entry − SL|`) mà chỉ có 2 yếu tố.

## Ghi lại setup bị bỏ (shadow)

Khi đã có **đủ `entry`, `stop_loss` và ít nhất một TP** nhưng quyết định **không** gửi, gọi
`record_shadow_setup` **đúng 1 lần** trước khi kết luận. Shadow không báo ai, không tính vào thống
kê thật. Nó chỉ dùng để chấm xem quy tắc vừa loại setup có đúng không.

`skip_reason`: chọn lý do **đầu tiên** đã loại setup.
- `sl_out_of_range`: `sl_distance_atr` ngoài 0.5–2.0.
- `rr_below_min`: không mức nào trong 3 mức đầu cho RR ≥ `risk.min_rr`.
- `rr_above_max`: mức gần nhất đạt min lại cho RR > `risk.max_rr`.
- `first_sweep_no_confluence`: lần quét đầu tiên của pool, Tầng 2 < 2 yếu tố.
- `low_confidence`: mọi điều kiện đạt, nhưng Tầng 2 < 2 yếu tố (không phải lần quét đầu) hoặc
  `confidence` < 0.5.
- `other`: lý do khác, giải thích trong `reasons`. Ví dụ: ngược trend H4 mạnh, nhưng chỉ khi đã có
  đủ entry/SL/TP.

Số liệu ghi đúng như đã tính, **không sửa cho đẹp**:
- `entry` = `sweep_geometry.entry_reference`.
- `stop_loss` = `sweep_geometry.stop_loss`, kể cả khi ngoài khoảng.
- TP:
  - Với `rr_below_min`: `[mức đầu tiên, mức có RR cao nhất đã xét]`.
  - Với lý do khác: đúng như sẽ gửi, hoặc mức đầu tiên nếu chưa chọn được TP cuối.

`reasons` ngắn gọn: lý do bỏ, số yếu tố Tầng 2, RR các mức, `sl_distance_atr`.

**Không** ghi shadow khi chưa có setup cụ thể:
- Không có cú quét hợp lệ.
- Cú quét là breakout.
- Volume không đạt.
- Chưa có CHoCH.
- Cụm quét chưa ngã ngũ.
- `sweep_geometry.stop_loss` là `null`.

Và **không** ghi shadow khi đã gọi `emit_signal`: nếu service từ chối, service tự lưu nó thành
shadow.
