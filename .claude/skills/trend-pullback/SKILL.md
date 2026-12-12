---
name: trend-pullback
description: Vào lệnh thuận xu hướng tại nhịp hồi vào vùng EMA20-EMA50, xác nhận bằng nến đảo chiều đúng hướng.
---

Đây là phương pháp thuận xu hướng (trend-following): chờ xu hướng rõ ở khung lớn, rồi vào
lệnh đúng lúc giá hồi lại một vùng hợp lý trên khung nhỏ. Đây **không phải** breakout (vào
khi giá phá ra khỏi vùng), và cũng không phải bắt đáy/đỉnh đảo chiều — nếu không có một xu
hướng rõ để theo, phương pháp này không có gì để làm.

## Khi nào phương pháp này KHÔNG dùng được

1. HTF không có xu hướng rõ — EMA20 và EMA50 đi ngang hoặc đan xen nhau — không có gì để theo.
2. HTF và LTF mâu thuẫn hướng.
3. Giá đã chạy quá xa khỏi vùng entry hợp lý, khiến SL cần đặt cho ra RR dưới ngưỡng tối
   thiểu của hệ thống.
4. Sắp hoặc đang có sự kiện tin tức lớn ảnh hưởng tới symbol (funding rate cực đoan là một
   tín hiệu, `web_search` cho biết thêm) — chờ qua sự kiện rồi đánh giá lại.
5. Nến xác nhận không rõ lực (doji, biên hẹp) — không tính là tín hiệu vào lệnh.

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

## Vùng vào lệnh (LTF)

Vùng hồi là khoảng giá nằm giữa `ema_fast` và `ema_slow` trên LTF.

- **LONG**: giá đã hoặc đang hồi vào vùng này từ phía trên, và chưa cắt xuống dưới
  `ema_slow` — hồi sâu hơn mức đó là dấu hiệu cấu trúc trend đang nghi vấn, không vào lệnh.
- **SHORT**: đối xứng — giá hồi vào vùng từ phía dưới, chưa cắt lên trên `ema_slow`.

Nếu `nearest_support` (cho LONG) hoặc `nearest_resistance` (cho SHORT) trên LTF nằm trong
hoặc sát ngay vùng EMA này, đó là một hợp lưu tốt — ghi nhận điều này trong `reasons`.

## Nến xác nhận

Bắt buộc phải có ít nhất một nến LTF **đã đóng** cho thấy giá bị từ chối ra khỏi vùng hồi
theo đúng hướng xu hướng:

- **LONG**: nến đóng trên `ema_fast` (hoặc trên vùng hồi), thân nến thể hiện lực mua rõ
  (đóng gần mức cao của nến, hoặc rõ ràng đảo chiều so với nến trước).
- **SHORT**: đối xứng — đóng dưới `ema_fast` hoặc dưới vùng, thân nến thể hiện lực bán rõ.

Một nến doji hoặc biên hẹp, không thể hiện lực rõ, không được tính là nến xác nhận.

## Yếu tố phụ (nuôi `confidence`)

Bốn yếu tố dưới đây không phải điều kiện bắt buộc — chúng chỉ nâng hoặc hạ `confidence`
tùy mức độ có mặt:

- **RSI (LTF)** không ở vùng cực đoan cùng hướng với lệnh dự kiến. Ví dụ với LONG, nếu
  RSI đã rất cao, nhịp hồi có thể chưa kết thúc thật — hạ confidence.
- **Funding rate** không cực đoan ngược hướng dự kiến. Funding rất dương khi đang định
  LONG, hoặc rất âm khi đang định SHORT, là dấu hiệu một phía đã quá đông — rủi ro bị
  squeeze ngược, hạ confidence.
- **Orderbook** (`best_bid`/`best_ask`) không cho thấy dấu hiệu thanh khoản mỏng bất
  thường quanh vùng entry dự kiến.
- **Tin tức** từ `web_search` thuận chiều hoặc trung lập với hướng lệnh dự kiến — không
  có rủi ro tin tức lớn ngược chiều đang treo lơ lửng.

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

- **TP1** = `nearest_resistance` (LONG) hoặc `nearest_support` (SHORT), nhưng trên **HTF**
  — đây là mục tiêu gần, nhiều khả năng đạt được.
- **TP2** (nếu đủ xa để RR hợp lý): dùng mức mở rộng xa hơn nếu HTF còn swing rõ ràng ở xa
  hơn; nếu không còn swing rõ, dùng một bội số RR hợp lý (2R–3R) làm TP2.

Sau khi đã có entry/SL/TP, tự tính lại RR. Nếu RR nằm ngoài khoảng hệ thống cho phép, thử
một mức TP khác hợp lý hơn trước khi bỏ hẳn setup — không gửi một signal mà tự biết trước
sẽ bị từ chối.

## Bắt buộc trong mỗi tín hiệu

`reasons` phải nêu đủ các điểm sau:
- Hướng xu hướng HTF dựa vào đâu.
- Vì sao vùng entry là một vùng hồi hợp lệ.
- Nến xác nhận là gì.
- Yếu tố phụ nào có mặt hoặc vắng mặt, và ảnh hưởng ra sao tới `confidence`.
- Điều gì sẽ làm ý tưởng này SAI — gắn trực tiếp với vị trí SL (nêu rõ nếu SL đang dùng
  mức dự phòng).

`confidence` (0.0–1.0):
- Nhiều yếu tố phụ thuận và hợp lưu rõ ràng → trên 0.7.
- Điều kiện bắt buộc đủ nhưng thiếu yếu tố phụ → 0.5–0.7.
- **Nếu đánh giá dưới 0.5, không gửi signal** — chờ một setup khác tốt hơn.

`method` = `"trend-pullback"`. `htf`/`ltf` lấy theo preset đang chạy — dùng đúng vai trò,
không hardcode tên khung giờ cụ thể. `candle_ts` = `last_closed_ts` của nến LTF xác nhận,
lấy từ snapshot — không bao giờ dùng giờ hiện tại.
