# Thiết kế: Reviewer một người, tự đọc nến trước

Ngày 23/12/2026. Trạng thái: đã duyệt; đã code ngày 24/12/2026. Thay cho [`2026-12-19-trade-reviewer-design.md`](./2026-12-19-trade-reviewer-design.md)
(Analyst + Critic + 10 tiêu chí cộng điểm).

## Vì sao

Ý của trader (23/12/2026): reviewer hiện tại đọc thông số do code tính sẵn nên một chiều và máy móc; chia hai reviewer thì tốn
kém. Reviewer chỉ nên nhận nến, khối lượng và tiêu chí, rồi tự suy ra lệnh và phân tích khách quan.

Số liệu của 22 review trên VPS (mẫu nhỏ, chỉ để định hướng):

| | |
|---|---|
| ỦNG HỘ | 7 lệnh, thắng 2, −1.47R sau phí |
| THẬN TRỌNG | 12 lệnh, thắng 3, −3.97R sau phí |
| Không nộp được bài | 2/22 |
| Chi phí | $0.33, khoảng $0.015/review; 89% là của Analyst |
| Analyst dùng hết 8000 token mà bị cắt | 26/100 lần gọi |
| Tiêu chí "phản ứng" được điểm tối đa | 17/19 (scanner đã lọc sẵn điều này) |

## Mục tiêu

- Một reviewer, một model, một cuộc trò chuyện gồm hai câu hỏi. Không có vòng gọi tool.
- Reviewer chốt cách đọc chart của mình **trước khi** biết có lệnh nào.
- Mỗi nhận xét chỉ ra được cây nến nào; code kiểm được là nến đó có thật.
- Đo được: ý kiến của reviewer có tách lệnh tốt khỏi lệnh xấu không.

**Không làm:** không sửa hay chặn tín hiệu, không gửi giá entry/SL/TP mới như một tín hiệu, không gửi ảnh chart cho model, không
review shadow, không đọc lệnh real. Reviewer vẫn **chỉ tư vấn**.

**Coi là thất bại nếu:** gần như lúc nào cũng cho cùng một kết luận, hoặc chỉ chép lại lý do của scanner.

## Các cách đã cân nhắc

- **A. Tự tìm lệnh trước, xem lệnh sau (trader chọn).** Khách quan và vẫn góp ý được cho lệnh cụ thể; cần hai câu hỏi.
- B. Đưa hết trong một lần hỏi. Rẻ nhất, nhưng thấy sẵn lệnh thì model dễ xuôi theo.
- C. Không bao giờ cho xem lệnh, code tự so. Khách quan nhất, nhưng không giải thích được lệnh sai ở đâu.

## Luồng

```
tín hiệu mới ─► code tải nến, cắt tại lúc phát tín hiệu
                 │
     Câu 1 (mù): chỉ nến + khối lượng ─► submit_read   → KHOÁ, không sửa được nữa
                 │
     Câu 2: lộ lệnh của scanner + phần so sánh do code tính ─► submit_review
                 │
     code kiểm ─► POST /signals/{id}/review ─► tin trả lời vào tin tín hiệu
```

### Dữ liệu vào

Bảng nến đã đóng, cũ → mới: số thứ tự (`-1` = nến mới nhất), O H L C, khối lượng (chia cho trung bình của bảng, vd `1.8`).

| | D1 | H4 | H1 | M15 |
|---|---|---|---|---|
| Coin | 60 | 90 | 120 | 96 |
| BTC | – | 60 | 48 | – |

Kèm giá hiện tại và ATR14 của mỗi khung để biết biên độ bình thường. **Không có** EMA, RSI, OB, swing, Fibo, điểm số, funding,
OI hay orderbook. Khi coin là BTC thì bỏ bảng BTC.

Nến cắt tại `created_at` của tín hiệu, cả khi chạy thật lẫn khi chạy thử, để hai bên giống hệt nhau.

### Câu 1: tự đọc chart (mù)

Reviewer không được biết tên coin, không biết có tín hiệu nào, và được nói rõ rằng "không vào lệnh" là câu trả lời bình thường.

`submit_read`:
- `timeframes`: mỗi khung một câu.
- `decision`: `LONG` | `SHORT` | `NONE`.
- `lean` (LONG/SHORT, luôn phải chọn) và `conviction` 1–5. *Thêm sau lần thử đầu:* cả ba lần chạy đều chọn `NONE` cho 16–18/19 lệnh và
  `CAUTION` cho 18–19/19, nên phần đọc mù không nói lên điều gì.
- `entry_low`, `entry_high`, `stop_loss`, `take_profits` (1–2 mức); `NONE` thì để trống và ghi `would_act_if` (điều gì xảy ra thì
  mới vào).
- `observations`: 2–5 mục, mỗi mục gồm `timeframe`, `bars` (số thứ tự nến), `price`, `side` (`for_long` | `for_short`), `text`.
  Phải có ít nhất một mục cho **mỗi** phía.

### Câu 2: xem lệnh

Reviewer nhận coin, hướng, entry/SL/TP và một câu mô tả kiểu lệnh (hồi theo xu hướng / đảo chiều sau quét / phá mốc). **Không** đưa
lý do, `confidence` hay nhãn ⭐ của scanner, để khỏi bị dẫn dắt.

Code tính sẵn phần so sánh: cùng hay ngược hướng, entry của lệnh lệch vùng vào của reviewer bao nhiêu (R và %), hai SL chênh nhau
bao nhiêu, mỗi TP bằng mấy R.

`submit_review`:
- `verdict`: `CONFIRM` | `CAUTION` | `REJECT`, do reviewer tự chọn.
- `comparison`: một câu so lệnh với cách đọc của mình.
- `strengths`, `risks`: mỗi bên 1–2 mục, có `timeframe`, `bars`, `price` như trên.
- `main_risk`: một nhãn để thống kê: `against_htf`, `chasing`, `weak_reaction`, `weak_volume`, `stop_in_noise`, `stop_sweepable`,
  `target_blocked`, `btc`, `none`.
- `wrong_if`: điều gì xảy ra thì lệnh hết lý do.
- `wait_for`: bắt buộc khi `CAUTION` (sửa sau lần thử đầu: `CAUTION` chỉ dành cho lúc hai bên ngang nhau và có một điều cụ thể để chờ).

### Tiêu chí = câu hỏi để suy nghĩ

Nằm trong SKILL mới `trade-review`, không có ngưỡng số, không cộng điểm:

1. Khung lớn đang đi đâu, và đang ở giữa đường hay sát một mức quan trọng?
2. Khối lượng tăng ở nhịp đẩy hay ở nhịp hồi? Ai đang chủ động?
3. Những nến gần nhất cho thấy phe nào thắng: thân, râu, vị trí đóng cửa, khối lượng?
4. Vào ở đây là vào đúng chỗ hay đang đuổi giá?
5. SL có nằm sau một mức thật không, hay ở đúng chỗ giá hay quét qua?
6. Trên đường tới TP có chỗ nào giá từng quay đầu với khối lượng lớn?
7. BTC đang giúp hay cản?
8. Nếu lệnh này thua, nó thua theo cách nào?

SKILL nói rõ: điểm yếu thật thì nói thẳng, nhưng không bịa điểm yếu cho đủ; kiểu lệnh đảo chiều vốn ngược khung lớn, đừng chỉ vì vậy
mà phản đối.

## Code kiểm gì

1. **Đủ field, đúng kiểu, giá đúng phía** (LONG: SL dưới vùng vào, TP trên).
2. **Nến có thật:** `price` của mỗi nhận xét phải nằm trong khoảng low–high của các nến đã nêu (sai số 0.1 ATR của khung đó).
3. **Không tự mâu thuẫn:** câu 1 chọn hướng ngược với lệnh mà câu 2 lại `CONFIRM`.

Sai thì trả lại đúng một lần kèm lý do. Lần hai:
- còn nhận xét sai nến → bỏ nhận xét đó;
- còn mâu thuẫn → code hạ xuống `CAUTION`;
- còn thiếu field hoặc sai giá → gọi model dự phòng một lần, vẫn hỏng thì `FAILED` (lưu lại, không gửi Telegram).

Câu 1 chọn `NONE` thì câu 2 được tự do chọn kết luận. Luật code "hồi chưa tới Fibo 0.382 thì tối đa THẬN TRỌNG" bỏ khỏi reviewer,
vì scanner trend-pullback đã bắt buộc điều kiện này trước khi gửi tín hiệu.

## Tin Telegram

Trả lời vào tin tín hiệu gốc như hiện nay. Số trong mẫu là minh hoạ:

```
🧐 Review #61 · SOL LONG
⚠️ THẬN TRỌNG: chờ thêm rồi hãy vào

Tự đọc chart: LONG, chờ mua 178–179, SL 175.8, TP 188
So với lệnh: cùng hướng, nhưng entry 181.5 đang đuổi giá

✅ H4 tăng, nhịp hồi khối lượng giảm dần về 178
⚠️ 2 nến H1 gần nhất râu trên dài, khối lượng cao: có người bán ở 182

Chờ: nến H1 đóng trên 182
Sẽ sai nếu: nến H1 đóng dưới 177

Ý kiến tham khảo của AI, bạn quyết định.
```

- Câu 1 là `NONE` thì dòng đầu ghi: `Tự đọc chart: chưa vào lệnh, chờ <would_act_if>`.
- Không hiện số thứ tự nến, tên field hay giờ UTC. Dòng nào trống thì bỏ.
- `Sẽ sai nếu` chỉ là nhận định; SL và cách quản lý lệnh vẫn theo tin tín hiệu.

## Lưu và thống kê

- Vẫn cột `review` (JSON, thêm `version: 2`, `read`, `model`, `cost_usd`) và `review_verdict`. Không đổi cấu trúc bảng.
- `GET /stats`: `by_review_verdict` chỉ đếm review bản mới, review cũ gom vào nhóm `old`; thêm `by_review_read` (`enter_same` |
  `enter_opposite` | `aside_same` | `aside_opposite`: reviewer tự vào hay đứng ngoài, và phía nó nghiêng về so với lệnh) và `by_review_risk`. Bỏ `by_review_criterion`.
- Sheet: các cột `Review <kết luận>` chỉ đếm bản mới; tab `Review Criteria` ngừng ghi (dữ liệu cũ để nguyên); thêm tab `Review Read`.

`by_review_read` là số đáng xem nhất: nó cho biết cách đọc chart **mù** có giá trị không, tách khỏi phần góp ý sau khi thấy lệnh.

## Chạy thử trước khi thay

`scripts/research/reviewer_replay.py`, chạy trên máy cá nhân, chỉ đọc: lấy các tín hiệu đã đóng trên VPS (57 lúc viết), cắt nến tại
lúc phát tín hiệu, chạy đúng code của reviewer mới, ghi ra file. Không POST, không Telegram.

1. **Chọn model:** 20 tín hiệu cho `openai/gpt-6-luna`, `deepseek/deepseek-v4.1-flash`, `anthropic/claude-haiku-5.5`. Loại model hay
   bị cắt hoặc hay nêu sai nến; còn lại chọn model rẻ. **Không** chọn theo lãi/lỗ: 20 lệnh quá ít, chọn vậy là chọn may rủi.
2. **Chạy cả bộ** với model đã chọn, và chạy lại 20 lệnh lần hai để xem nó có ổn định không.

Mức cần đạt, định trước khi thấy kết quả:

| Kiểm | Mức |
|---|---|
| Nộp được bài | ≥ 98% |
| Nhận xét chỉ đúng nến ngay lần đầu | ≥ 90% |
| Chạy lại cho cùng kết luận | ≥ 80% |
| Một kết luận chiếm quá nhiều | không loại nào > 80% |
| Chi phí | ≤ $0.015/review (bằng hiện nay) |
| R trung bình sau phí | nhóm ỦNG HỘ không thấp hơn nhóm còn lại |

57 lệnh **không đủ để chứng minh** reviewer có ích, chỉ đủ để phát hiện nó vô dụng rõ ràng hoặc chạy sai. Các tín hiệu này phát ra
sau khi model được huấn luyện nên khả năng model nhớ sẵn kết quả là thấp, nhưng tôi sẽ đối chiếu ngày huấn luyện của từng model.
Thước đo thật vẫn là chạy live vài tuần.

**Thực tế:** trader dừng phần này để tiết kiệm, chọn thay luôn và đo khi chạy thật; các mức ở bảng trên **chưa được kiểm**.

Kết quả ghi vào `docs/research/single-reviewer.md`. **Trader xem rồi quyết định** có thay hay không; tới lúc đó reviewer cũ vẫn chạy.

## Thay bản cũ

- Mới: SKILL `trade-review`, `toolkit/candle_table.py` (dựng bảng nến), `shared/review.py` (schema và luật kiểm, hàm thuần),
  `scripts/trade_review.py` viết lại (giữ cron, khoá, `--dry-run`, `--signal-id`, `--trade`, cách dừng khi OpenRouter hết tiền).
- Xoá khi thay: SKILL `trade-review-analyst` / `trade-review-critic`, `scripts/review_tools.py`, `shared/review_rubric.py`, và những
  hàm trong `toolkit/reviewer.py` không còn ai dùng.
- Config `reviewer`: còn `enabled`, `model`, `fallback_models`, `max_output_tokens`, `reasoning_effort`, `max_age_minutes`, `cron`,
  `candles`, `btc_candles`. Các ngưỡng chấm điểm cũ bỏ hết.
- Service và script phải deploy cùng lúc vì dạng dữ liệu của `POST /signals/{id}/review` đổi.

## Những điểm tôi tự chọn, trader xem lại

1. Bỏ funding, OI, orderbook: đúng ý "chỉ nến và khối lượng", nhưng reviewer sẽ không thấy phe nào đang quá đông.
2. Không cho reviewer xem lý do của scanner.
3. Reviewer tự chọn kết luận, code chỉ chặn khi nó tự mâu thuẫn. Trước đây code cộng điểm ra kết luận.
4. Giấu tên coin ở câu 1.
5. Số nến mỗi khung như bảng trên; sẽ chỉnh nếu chạy thử cho thấy quá dài.
