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
ở cấp cao nhất.

**Điều kiện bắt buộc cần 2 lần gọi thị trường** (không phải 1 như trước), cộng đọc
`config/config.yaml` (`risk.min_rr`/`max_rr`, và khung giờ `htf`/`ltf` đang chạy — snapshot
không tự nêu tên khung giờ của chính nó): một lần `snapshot` (cho cả HTF và LTF), cộng một
lần `fetch_ohlcv` lấy 10 nến LTF gần nhất qua `bash` — để xác nhận nhịp hồi có thật, không
chỉ suy ra từ vị trí EMA tại một thời điểm (xem "Vùng vào lệnh và nến xác nhận"). Ví dụ lệnh
gọi `fetch_ohlcv` (nến cuối cùng trong kết quả chính là nến xác nhận):

```bash
uv run python -c "
from toolkit.binance_client import make_exchange, fetch_ohlcv
df = fetch_ohlcv(make_exchange(), '<symbol>', '<ltf>', 10)
print(df.to_json(orient='records'))
"
```

Cả hai lần gọi đều rẻ và tất định; đổi lại, phương pháp tránh được việc vào lệnh khi giá đã
chạy quá xa (xem phần dưới). Mọi chỗ cần nhiều hơn 2 lần gọi thị trường này (ví dụ xem thêm
nến HTF để tìm swing TP2, kiểm tra tương quan BTC, hoặc đọc tin tức) đều được nói rõ là
**tùy chọn**.

## Khi nào phương pháp này KHÔNG dùng được

1. HTF không có xu hướng rõ — EMA20 và EMA50 đi ngang, đan xen nhau, hoặc khoảng cách giữa
   chúng quá hẹp (xem ngưỡng cụ thể ở "Đọc xu hướng (HTF)") — không có gì để theo.
2. HTF và LTF mâu thuẫn hướng (thứ tự `ema_fast`/`ema_slow` trên LTF ngược với hướng HTF),
   hoặc giá LTF hiện tại đã nằm sai phía so với `ema_slow` HTF (xem "Đọc xu hướng (HTF)") —
   dấu hiệu xu hướng HTF đã đổi từ lúc nến đó đóng, dữ liệu HTF đang cũ.
3. Giá đã chạy quá xa khỏi vùng hồi, hoặc chưa có nến nào thật sự chạm lại vùng hồi (xem
   "Vùng vào lệnh và nến xác nhận").
4. SL (theo đáy/đỉnh nhịp hồi) rơi ra ngoài khoảng cho phép, hoặc RR tính được nằm ngoài
   `[risk.min_rr, risk.max_rr]` của `config/config.yaml` dù đã thử bỏ TP2 không cần thiết
   (xem "Đặt SL"/"Đặt TP") — hệ thống sẽ từ chối, đừng gửi biết trước sẽ bị từ chối.
5. Sắp hoặc đang có sự kiện tin tức lớn ảnh hưởng tới symbol (funding rate cực đoan là một
   tín hiệu, `web_search` cho biết thêm) — chờ qua sự kiện rồi đánh giá lại.
6. `confidence` tính ra dưới 0.5 (xem "Bắt buộc trong mỗi tín hiệu") — chờ setup khác thay
   vì gửi một tín hiệu yếu.

## Đọc xu hướng (HTF)

Tính từ một lần gọi snapshot trên HTF. Hai điều kiện dưới đây đều **bắt buộc**:

- **Thứ tự EMA**: **TĂNG** nếu `last_close > ema_fast > ema_slow`; **GIẢM** nếu ngược lại.
  Không rõ ràng theo thứ tự này → dừng lại, không có setup.
- **Độ tách biệt tối thiểu** (không phải độ dốc — đây là khoảng cách giữa hai EMA tại một
  thời điểm, khác với chẩn đoán "nới rộng dần theo thời gian" ở dưới): `|ema_fast − ema_slow|
  ≥ 0.5× atr` (HTF). EMA20/EMA50 đi ngang hoặc chỉ mới tách nhau một chút (dưới ngưỡng này)
  không phải xu hướng đủ rõ để theo, kể cả khi thứ tự đã đúng — loại ngay, đừng cố đi tiếp
  với một xu hướng yếu.

**Dữ liệu HTF không được cũ hơn thực tế**: giá hiện tại vẫn phải nằm đúng phía `ema_slow`
**HTF** theo hướng vừa xác định (trên với TĂNG, dưới với GIẢM) — ưu tiên dùng
`orderbook.best_bid`/`best_ask` (trung bình hai giá này) nếu có, vì đây là dữ liệu sống
nhất; nếu không, dùng `last_close` **LTF**. Nến HTF có thể đã đóng từ nhiều giờ trước; nếu
giá đã chạy qua khỏi `ema_slow` HTF theo hướng ngược lại từ lúc đó, xu hướng HTF coi như đã
đổi — dừng lại, không dùng dữ liệu HTF đã lỗi thời này.

Agent **có thể** (không bắt buộc) gọi lại snapshot ở các mốc nến trước, hoặc đọc thêm nến
thô qua `bash`, để xác nhận khoảng cách giữa `ema_fast` và `ema_slow` đang nới rộng dần
(xu hướng có động lượng). Đây là một bước chẩn đoán bổ sung giúp tăng độ tin cậy, **không
phải** điều kiện bắt buộc để có setup — không cần thêm lần gọi nào ngoài 2 lần đã nêu ở trên
nếu không muốn.

## Vùng vào lệnh và nến xác nhận (LTF)

Vùng hồi là khoảng giá nằm giữa `ema_fast` và `ema_slow` trên LTF — đây là vùng *hợp lệ*
để một setup xảy ra. Symbol tới được đây đã qua screener (vốn đã lọc thô theo khoảng cách
tới EMA), nhưng screener chạy ở một thời điểm khác với lúc agent xác nhận — giá có thể đã
chạy tiếp từ đó tới giờ. **Không dựa vào việc đã qua screener để bỏ qua các điều kiện dưới
đây** — phải tự kiểm tra lại bằng dữ liệu mới nhất.

**Điều kiện bắt buộc 1 — nến xác nhận** (từ snapshot LTF): giá đã thoát khỏi vùng hồi theo
đúng hướng trend, bằng chính công thức đã dùng cho HTF nhưng áp trên LTF:

- **LONG**: `last_close > ema_fast > ema_slow` trên LTF.
- **SHORT**: `last_close < ema_fast < ema_slow` trên LTF.

Nếu không đúng thứ tự này → chưa có nến xác nhận, chưa vào lệnh.

**Điều kiện bắt buộc 2 — chưa chạy quá xa** (từ snapshot LTF): `|last_close − ema_fast| ≤
1× atr` (LTF). Thứ tự EMA đúng không có nghĩa là còn kịp vào — nếu giá đã cách `ema_fast`
hơn 1 ATR, nến xác nhận này đã xảy ra từ lâu (hoặc giá đã chạy đuổi mất rồi), không phải
thời điểm vào lệnh hợp lệ nữa. Vượt ngưỡng này → bỏ setup, không hạ xuống "chẩn đoán phụ".

**Điều kiện bắt buộc 3 — nhịp hồi có thật**: gọi `fetch_ohlcv` lấy **10 nến LTF gần nhất**
(ví dụ lệnh ở phần "Dữ liệu có sẵn" bên trên) — nến cuối cùng trong kết quả chính là nến xác
nhận đang xét, 9 nến còn lại là các nến trước đó. Dùng chung đúng 10 nến này cho cả điều
kiện dưới đây, cho SL ("Đặt SL"), và cho yếu tố phụ "Độ mạnh của nến xác nhận" — không có
tập nến nào khác, không gọi thêm lần nào nữa.

Trong số 10 nến đó, phải có **ít nhất một nến** mà khoảng `[low, high]` của nó giao với vùng
hồi (giữa `ema_fast` và `ema_slow`), hoặc nằm trong `0.25× atr` quanh `ema_fast`. Nếu không
nến nào thỏa — giá chưa từng thực sự rời xa vùng này để mà "hồi" về, thứ tự EMA đúng ở điều
kiện 1 chỉ là trùng hợp của một xu hướng đang chạy liên tục, không phải một nhịp hồi thật.
Không thỏa → bỏ setup.

*Lưu ý về độ chính xác*: vùng hồi (`ema_fast`/`ema_slow`) dùng để so khớp là vùng tại **thời
điểm hiện tại**, không phải vùng tại đúng lúc mỗi nến cũ đó đóng (EMA50 cần dữ liệu nhiều
hơn 10 nến để tính lại từng điểm quá khứ) — đây là một xấp xỉ chấp nhận được, không phải
điều kiện cần làm chính xác tuyệt đối.

*Đồng bộ giữa hai lần gọi*: nến cuối cùng trong kết quả `fetch_ohlcv` phải có `timestamp`
khớp với `last_closed_ts` (LTF) của snapshot. Nếu lệch (một nến mới đã đóng giữa hai lần
gọi) — gọi lại `fetch_ohlcv` một lần nữa để lấy đúng nến xác nhận mới nhất, dùng kết quả đó.

Đủ cả ba điều kiện trên mới có nến xác nhận hợp lệ.

**`entry` = `last_close` của chính nến LTF xác nhận này.** Đây là giá duy nhất được dùng
làm `entry` trong tín hiệu — không phải một điểm nào khác trong vùng EMA. Lưu ý: hệ thống
sẽ từ chối nếu `entry` lệch quá `risk.max_price_drift_pct` so với giá live lúc gửi — nếu
run bị trễ (lịch có thể jitter), giá có thể đã trôi khỏi `entry` này; đó không phải lỗi
tính toán, cứ gửi bình thường, hệ thống tự kiểm tra việc này.

Nếu `nearest_support` (LONG) / `nearest_resistance` (SHORT) trên LTF nằm trong hoặc sát
ngay vùng EMA này, đó là một hợp lưu tốt — ghi nhận điều này trong `reasons`.

## Yếu tố phụ (nuôi `confidence`)

Các yếu tố dưới đây không phải điều kiện bắt buộc — chúng chỉ nâng hoặc hạ `confidence`
tùy mức độ có mặt. Ngưỡng ghi cụ thể bên dưới để mỗi lần chạy chấm nhất quán, không phụ
thuộc cảm giác "cực đoan"/"bất thường" là bao nhiêu:

- **Độ mạnh của nến xác nhận**: thân nến đóng gần mức cao (LONG) / thấp (SHORT) của chính
  nó, không phải doji (thân rất nhỏ so với toàn bộ nến) — dùng lại đúng nến cuối cùng trong
  10 nến đã lấy ở "Điều kiện bắt buộc 3", không cần gọi thêm. Nến xác nhận yếu (doji, đóng
  giữa nến) → hạ confidence, không phải lý do loại bỏ setup (điều kiện loại đã nằm ở mục
  trên).
- **`rsi` (LTF) tại nến xác nhận**: `rsi > 70` (LONG) hoặc `rsi < 30` (SHORT) nghĩa là giá
  đã chạy khá xa ngay tại thời điểm xác nhận — cùng nhóm rủi ro với "chưa chạy quá xa" ở
  trên, chỉ là chưa đủ để loại hẳn — hạ confidence. (Không phải "nhịp hồi chưa kết thúc":
  RSI cao lúc này là dấu hiệu đang đuổi giá, không phải dấu hiệu còn dư địa.)
- **`funding_rate`**: field này là số thập phân thô (ví dụ `0.0001` nghĩa là 0.01%/8h, **không
  phải** số `0.01`). Ngưỡng: `funding_rate > 0.0001` khi đang định LONG, hoặc
  `funding_rate < -0.0001` khi đang định SHORT — dấu hiệu một phía đã quá đông, rủi ro bị
  squeeze ngược, hạ confidence.
- **`orderbook`**: chỉ có `best_bid`/`best_ask` (không có độ sâu), nên chỉ đọc được độ
  rộng spread (`best_ask - best_bid`). `spread / last_close > 0.05%` (LTF) là dấu hiệu
  thanh khoản kém quanh entry — hạ confidence. (Không dùng ngưỡng theo `atr`: với
  `screener.min_atr_pct` hiện tại, một ngưỡng `0.1× atr` gần như không bao giờ xảy ra trên
  top coin theo volume — xem `toolkit/screener.py`.)
- **Tương quan BTC** (bỏ qua nếu symbol chính là BTC/USDT:USDT): nếu đang định SHORT một
  altcoin trong khi BTC/USDT:USDT tự nó đang **TĂNG** theo đúng "Đọc xu hướng (HTF)" áp cho
  BTC (hoặc ngược lại, LONG altcoin khi BTC đang **GIẢM**) — rủi ro tương quan: altcoin hiếm
  khi đi ngược BTC bền, kể cả khi BTC chưa có nến xác nhận riêng của nó. Gọi thêm 1 lần
  `snapshot BTC/USDT:USDT` nếu muốn kiểm tra; không bắt buộc.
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

SL = điểm cực trị của **chính nhịp hồi đang xét** — đáy thấp nhất (LONG) hoặc đỉnh cao nhất
(SHORT) trong đúng 10 nến đã đọc ở "Điều kiện bắt buộc 3" — trừ (LONG) hoặc cộng (SHORT)
thêm buffer **cố định 0.4× `atr`** (LTF, không phải một khoảng để tự chọn) để tránh bị quét
bởi nhiễu giá ngay sát mức. **Không dùng `nearest_support`/`nearest_resistance` cho SL
nữa** — đó là mức *gần giá hiện tại nhất*, không nhất thiết là đáy/đỉnh của chính nhịp hồi
này, nên SL theo nó có thể quá xa hoặc rơi vào vùng nhiễu ngay sát entry.

**Chặn khoảng cách**: SL (sau buffer) phải cách `entry` trong khoảng `0.5×–2.5× atr` (LTF).
Ngoài khoảng này — quá gần (nằm trong vùng nhiễu bình thường) hoặc quá xa (nhịp hồi không
còn gọn) — **bỏ hẳn setup**, đừng nắn buffer hay SL cho vừa khoảng; làm vậy vi phạm đúng
nguyên tắc dưới đây. (Sàn đặt ở 0.5×, không phải 1×: Điều kiện bắt buộc 2 đã giới hạn `entry`
không cách `ema_fast` quá 1 ATR, nên với một nhịp hồi nông — đáy/đỉnh nhịp hồi nằm gần
`ema_fast` — khoảng cách `entry`-tới-đáy/đỉnh tự nhiên đã nhỏ; sàn 1× sẽ loại bỏ chính những
entry đẹp nhất, sát vùng EMA nhất, của phương pháp.)

**Nếu không đọc được đáy/đỉnh rõ ràng** từ 10 nến đã lấy (hiếm — ví dụ giá đi ngang sát nhau
suốt): dùng `ema_slow` ∓ 1× `atr` (LTF) làm SL dự phòng, và nêu rõ trong `reasons`.

Nhắc lại nguyên tắc cốt lõi: SL phải nằm ở nơi mà nếu giá chạm tới, giả thuyết trend-pullback
đã sai — không đặt SL "cho đẹp RR".

## Đặt TP

- **TP1** = `nearest_resistance` (LONG) hoặc `nearest_support` (SHORT), trên **HTF** — mục
  tiêu gần, nhiều khả năng đạt được. Đây là giá **đóng cửa** của swing gần nhất (không phải
  high/low), nên có thể hơi bảo thủ so với đỉnh/đáy thật. **Nếu giá trị đó là `null`**
  (không có swing phù hợp trong toàn bộ dữ liệu HTF đã quét — có thể gặp khi giá đang ở gần
  đỉnh/đáy của một chuỗi dài, nhưng không phổ biến): đọc thêm nến HTF qua `bash` để tìm một
  mức swing thật xa hơn (snapshot chỉ cho mức gần nhất). **Không tìm được mức cấu trúc thật
  nào ở bước này thì bỏ hẳn setup** — không dùng một bội số RR tùy ý làm TP1 thay thế; một
  TP không gắn với cấu trúc giá thật nào là chính xác việc "nắn SL cho đẹp RR" mà nguyên tắc
  ở phần "Đặt SL" cấm, chỉ là làm ở phía TP.

**Lọc sớm**: nếu khoảng cách `entry`→TP1 đã cho RR rõ ràng dưới `risk.min_rr` ngay ở bước
này, dừng lại, bỏ setup luôn — không cần làm tiếp các bước dưới hay viết `reasons` đầy đủ.

- **TP2** (tùy chọn): **chỉ thêm khi tìm được một mức swing cấu trúc thật** xa hơn TP1 —
  đọc thêm nến HTF qua `bash` nếu muốn tìm. **Không được dùng một bội số RR tùy ý (ví dụ
  "2.5–3R") làm TP2** — cùng lý do như TP1 ở trên. Không tìm được mức nào → chỉ gửi TP1,
  không thêm TP2.

`take_profits` liệt kê theo thứ tự gần → xa (TP1 trước, TP2 sau nếu có). Hệ thống tính RR
dựa trên phần tử **cuối cùng** của `take_profits` — nếu chỉ có TP1, RR tính theo TP1; nếu
có TP2 (cấu trúc thật, theo quy tắc trên), RR tính theo TP2.

Sau khi đã có `entry`/SL/TP, tự tính lại RR theo quy tắc trên.

- **Nếu RR (theo TP2, khi có TP2) vượt quá `risk.max_rr`**: trước tiên thử **bỏ hẳn TP2**,
  chỉ gửi TP1 và tính lại RR theo TP1 — đây không phải "đổi sang một mức TP khác" (TP1
  không đổi), chỉ là bỏ bớt một TP2 không cần thiết. Nếu RR theo TP1 vẫn vượt `risk.max_rr`,
  hoặc dưới `risk.min_rr`, bỏ hẳn setup.
- **Nếu RR (chỉ có TP1, không có TP2) nằm ngoài `[risk.min_rr, risk.max_rr]`**: bỏ hẳn
  setup. **Không được nghĩ ra một mức TP khác** (số mới, không gắn cấu trúc) chỉ để RR lọt
  qua ngưỡng — không gửi một signal mà tự biết trước sẽ bị từ chối.

## Bắt buộc trong mỗi tín hiệu

Signal phải đúng hình dạng `shared/schemas.py::SignalPayload`: `symbol`, `direction`
(`"LONG"` hoặc `"SHORT"`), `entry`, `stop_loss`, `take_profits`, `rr`, `confidence`,
`reasons`, `method`, `htf`, `ltf`, `candle_ts`.

`reasons` phải nêu đủ các điểm sau:
- Hướng xu hướng HTF dựa vào đâu, và dữ liệu HTF còn mới (giá LTF vẫn đúng phía `ema_slow`
  HTF).
- Vì sao vùng entry là một vùng hồi hợp lệ: khoảng cách tới `ema_fast` (Điều kiện bắt buộc
  2) và nến nào trong số đã đọc xác nhận giá đã thực sự chạm vùng hồi (Điều kiện bắt buộc
  3). `entry` lấy từ đâu (`last_close` của nến xác nhận).
- SL lấy từ đáy/đỉnh nào của nhịp hồi (hay đang dùng mức dự phòng `ema_slow∓1×atr`, nêu rõ
  nếu vậy). TP2 có dựa trên một mức cấu trúc thật hay không có TP2.
- Yếu tố phụ nào có mặt hoặc vắng mặt, và ảnh hưởng ra sao tới `confidence`.
- Điều gì sẽ làm ý tưởng này SAI — gắn trực tiếp với vị trí SL.

`confidence` (0.0–1.0):
- Nhiều yếu tố phụ thuận và hợp lưu rõ ràng → từ 0.7 trở lên.
- Điều kiện bắt buộc đủ, có một vài yếu tố phụ thuận hoặc trung tính → từ 0.5 đến dưới 0.7.
- **Dưới 0.5, không gửi signal** — áp dụng khi điều kiện bắt buộc tuy đủ nhưng xảy ra ít
  nhất một trong các trường hợp: (a) từ hai yếu tố phụ trở lên nghịch chiều rõ ràng theo
  đúng ngưỡng đã nêu (ví dụ `rsi` qua ngưỡng cực đoan cùng lúc `funding_rate` qua ngưỡng
  cực đoan ngược hướng); (b) SL đang dùng mức dự phòng (`ema_slow∓1×atr`, vì không đọc được
  đáy/đỉnh nhịp hồi rõ ràng từ 10 nến đã lấy) **và** không có hợp lưu nào khác bù lại (không
  có `nearest_support`/`nearest_resistance` LTF nằm gần vùng EMA, không yếu tố phụ nào
  thuận). Gặp một trong hai, chờ setup khác.

`method` = `"trend-pullback"`. `htf`/`ltf` lấy theo preset đang chạy — dùng đúng vai trò,
không hardcode tên khung giờ cụ thể. `candle_ts` = `last_closed_ts` của nến LTF xác nhận,
lấy từ snapshot — không bao giờ dùng giờ hiện tại.
