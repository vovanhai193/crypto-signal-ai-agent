---
name: trend-pullback
description: Vào lệnh thuận xu hướng tại nhịp hồi vào vùng EMA20-EMA50, xác nhận bằng nến đảo chiều đúng hướng.
---

Đây là phương pháp thuận xu hướng (trend-following): chờ xu hướng rõ ở khung lớn, rồi vào
lệnh đúng lúc giá hồi lại một vùng hợp lý trên khung nhỏ. Đây **không phải** breakout (vào
khi giá phá ra khỏi vùng), và cũng không phải bắt đáy/đỉnh đảo chiều — nếu không có một xu
hướng rõ để theo, phương pháp này không có gì để làm.

**Dữ liệu có sẵn.** Mỗi lần gọi `python -m toolkit.market snapshot <symbol>`, agent nhận
được cho cả HTF và LTF: `last_close`, `ema_fast`, `ema_slow`, `atr`, `rsi`, `nearest_resistance`,
`nearest_support`, `last_closed_ts` — cộng `funding_rate` và `orderbook.{best_bid,best_ask}`
ở cấp cao nhất. Toàn bộ phương pháp dưới đây chỉ dùng đúng những field này; bất cứ chỗ nào
cần nhiều hơn (ví dụ xem lại nhiều nến, xem thân nến chi tiết) đều được nói rõ là **tùy chọn**,
agent tự lấy thêm qua `bash` nếu muốn, không phải điều kiện bắt buộc.

## Khi nào phương pháp này KHÔNG dùng được

1. HTF không có xu hướng rõ — EMA20 và EMA50 đi ngang hoặc đan xen nhau — không có gì để theo.
2. HTF và LTF mâu thuẫn hướng (thứ tự `ema_fast`/`ema_slow` trên LTF ngược với hướng HTF).
3. Giá đã chạy quá xa khỏi vùng entry hợp lý, khiến SL cần đặt cho ra RR dưới
   `risk.min_rr` của `config/config.yaml` (hệ thống sẽ từ chối, đừng gửi biết trước sẽ bị
   từ chối).
4. Sắp hoặc đang có sự kiện tin tức lớn ảnh hưởng tới symbol (funding rate cực đoan là một
   tín hiệu, `web_search` cho biết thêm) — chờ qua sự kiện rồi đánh giá lại.
5. Nến xác nhận không rõ lực (xem phần "Nến xác nhận" — đây chỉ là chẩn đoán bổ sung, không
   chặn điều kiện bắt buộc, nhưng nếu rõ ràng yếu thì không nên vào).

## Đọc xu hướng (HTF)

Chỉ cần tính từ một lần gọi snapshot trên HTF:

- **TĂNG** nếu `last_close > ema_fast > ema_slow`.
- **GIẢM** nếu thứ tự ngược lại.
- Nếu không rõ ràng theo hai điều kiện trên → dừng lại, không có setup.

Agent **có thể** (không bắt buộc) gọi lại snapshot ở các mốc nến trước, hoặc đọc thêm nến
thô qua `bash`, để xác nhận khoảng cách giữa `ema_fast` và `ema_slow` đang nới rộng dần
(xu hướng có động lượng). Đây là một bước chẩn đoán bổ sung giúp tăng độ tin cậy, **không
phải** điều kiện bắt buộc để có setup — phương pháp vẫn chạy được chỉ với một lần gọi
snapshot.

## Vùng vào lệnh và nến xác nhận (LTF)

Vùng hồi là khoảng giá nằm giữa `ema_fast` và `ema_slow` trên LTF — đây là vùng *hợp lệ*
để một setup xảy ra (symbol tới được đây đã qua screener, vốn đã lọc những symbol giá nằm
quá xa vùng này).

**Điều kiện bắt buộc (tính được từ đúng một lần gọi snapshot LTF)** — nến xác nhận đã đóng
và giá đã thoát khỏi vùng hồi theo đúng hướng trend, bằng chính công thức đã dùng cho HTF
nhưng áp trên LTF:

- **LONG**: `last_close > ema_fast > ema_slow` trên LTF.
- **SHORT**: `last_close < ema_fast < ema_slow` trên LTF.

Nếu không đúng thứ tự này → chưa có nến xác nhận, chưa vào lệnh.

**`entry` = `last_close` của chính nến LTF xác nhận này.** Đây là giá duy nhất được dùng
làm `entry` trong tín hiệu — không phải một điểm nào khác trong vùng EMA.

Nếu `nearest_support` (LONG) / `nearest_resistance` (SHORT) trên LTF nằm trong hoặc sát
ngay vùng EMA này, đó là một hợp lưu tốt — ghi nhận điều này trong `reasons`.

**Chẩn đoán bổ sung, không bắt buộc:** nếu muốn chắc chắn hơn đây thực sự là một nhịp hồi
(không phải giá chưa từng rời xa vùng từ trước), hoặc muốn xem thân nến xác nhận có thể
hiện lực rõ hay không (đóng gần mức cao/thấp, không phải doji), agent có thể đọc thêm vài
nến thô qua `bash` (`toolkit/binance_client.py::fetch_ohlcv`). Việc này làm tín hiệu chắc
chắn hơn nhưng không phải điều kiện cổng — phương pháp vẫn vào lệnh được chỉ với điều kiện
bắt buộc ở trên.

## Yếu tố phụ (nuôi `confidence`)

Bốn yếu tố dưới đây không phải điều kiện bắt buộc — chúng chỉ nâng hoặc hạ `confidence`
tùy mức độ có mặt:

- **`rsi` (LTF)** không ở vùng cực đoan cùng hướng với lệnh dự kiến. Ví dụ với LONG, nếu
  `rsi` đã rất cao, nhịp hồi có thể chưa kết thúc thật — hạ confidence.
- **`funding_rate`** không cực đoan ngược hướng dự kiến. Funding rất dương khi đang định
  LONG, hoặc rất âm khi đang định SHORT, là dấu hiệu một phía đã quá đông — rủi ro bị
  squeeze ngược, hạ confidence.
- **`orderbook`**: chỉ có `best_bid`/`best_ask` (không có độ sâu), nên chỉ đọc được độ
  rộng spread (`best_ask - best_bid`). Spread rộng bất thường so với `atr` là dấu hiệu
  thanh khoản kém quanh entry — hạ confidence; nếu không đọc được gì bất thường, bỏ qua
  yếu tố này, không cần ép đánh giá.
- **Tin tức** từ `web_search` thuận chiều hoặc trung lập với hướng lệnh dự kiến — không
  có rủi ro tin tức lớn ngược chiều đang treo lơ lửng.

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

SL = `nearest_support` (LONG) hoặc `nearest_resistance` (SHORT) trên LTF, trừ (LONG) hoặc
cộng (SHORT) thêm một buffer khoảng 0.3–0.5× `atr` (LTF), để tránh bị quét bởi nhiễu giá
ngay sát mức swing.

**Nếu giá trị đó là `null`** (không có swing phù hợp trong dữ liệu đã lấy): dùng
`ema_slow` ∓ 1× `atr` (LTF) làm mức SL dự phòng, và nêu rõ trong `reasons` rằng SL đang
dùng mức dự phòng này.

Nhắc lại nguyên tắc cốt lõi: SL phải nằm ở nơi mà nếu giá chạm tới, giả thuyết trend-pullback
đã sai — không đặt SL "cho đẹp RR".

## Đặt TP

- **TP1** = `nearest_resistance` (LONG) hoặc `nearest_support` (SHORT), trên **HTF** — mục
  tiêu gần, nhiều khả năng đạt được. **Nếu giá trị đó là `null`** (không có swing phù hợp
  trên HTF — khá thường gặp khi giá đang ở gần đỉnh/đáy một nhịp mạnh): dùng một bội số RR
  hợp lý (1.5–2R) làm TP1 thay thế, nêu rõ trong `reasons` rằng TP1 dùng bội số RR vì không
  có swing HTF phù hợp.
- **TP2** (tùy chọn, chỉ thêm nếu đủ xa để RR vẫn hợp lý): mặc định dùng một bội số RR hợp
  lý khác, xa hơn TP1 (ví dụ 2.5–3R). Agent **có thể** (không bắt buộc) đọc thêm nến HTF
  qua `bash` để tìm một mức swing cụ thể xa hơn thay cho bội số RR này, nếu muốn — snapshot
  chỉ cho mức swing gần nhất, không cho danh sách nhiều swing.

`take_profits` liệt kê theo thứ tự gần → xa (TP1 trước, TP2 sau nếu có). Hệ thống tính RR
dựa trên phần tử **cuối cùng** của `take_profits` — nếu chỉ có TP1, RR tính theo TP1; nếu
có TP2, RR tính theo TP2.

Sau khi đã có `entry`/SL/TP, tự tính lại RR theo quy tắc trên. Nếu RR nằm ngoài khoảng
`[risk.min_rr, risk.max_rr]` trong `config/config.yaml`, thử một mức TP khác hợp lý hơn
trước khi bỏ hẳn setup — không gửi một signal mà tự biết trước sẽ bị từ chối.

## Bắt buộc trong mỗi tín hiệu

Signal phải đúng hình dạng `shared/schemas.py::SignalPayload`: `symbol`, `direction`
(`"LONG"` hoặc `"SHORT"`), `entry`, `stop_loss`, `take_profits`, `rr`, `confidence`,
`reasons`, `method`, `htf`, `ltf`, `candle_ts`.

`reasons` phải nêu đủ các điểm sau:
- Hướng xu hướng HTF dựa vào đâu.
- Vì sao vùng entry là một vùng hồi hợp lệ, và `entry` lấy từ đâu (`last_close` của nến
  xác nhận).
- Yếu tố phụ nào có mặt hoặc vắng mặt, và ảnh hưởng ra sao tới `confidence`.
- Điều gì sẽ làm ý tưởng này SAI — gắn trực tiếp với vị trí SL (nêu rõ nếu SL hoặc TP1
  đang dùng mức dự phòng).

`confidence` (0.0–1.0):
- Nhiều yếu tố phụ thuận và hợp lưu rõ ràng → từ 0.7 trở lên.
- Điều kiện bắt buộc đủ, có một vài yếu tố phụ thuận hoặc trung tính → từ 0.5 đến dưới 0.7.
- **Dưới 0.5, không gửi signal** — áp dụng khi điều kiện bắt buộc tuy đủ nhưng xảy ra ít
  nhất một trong các trường hợp: (a) từ hai yếu tố phụ trở lên nghịch chiều rõ ràng (ví dụ
  `rsi` cực đoan cùng lúc `funding_rate` cực đoan ngược hướng); (b) cả SL và TP1 đều phải
  dùng mức dự phòng (không có `nearest_support`/`nearest_resistance` phù hợp ở cả hai nơi)
  mà không có hợp lưu nào khác bù lại. Gặp một trong hai, chờ setup khác.

`method` = `"trend-pullback"`. `htf`/`ltf` lấy theo preset đang chạy — dùng đúng vai trò,
không hardcode tên khung giờ cụ thể. `candle_ts` = `last_closed_ts` của nến LTF xác nhận,
lấy từ snapshot — không bao giờ dùng giờ hiện tại.
