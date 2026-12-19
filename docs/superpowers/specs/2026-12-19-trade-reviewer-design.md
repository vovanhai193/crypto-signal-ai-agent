# Trade Reviewer — agent suy luận phản biện / củng cố tín hiệu (thiết kế)

Ngày 19/12/2026. Mảnh đầu tiên của "Agent Team" (Scanner → **Reviewer** → Desk), xem
`~/.claude/plans/t-i-mu-n-build-1-gentle-alpaca-of-e8aaaebc-c26c-4a70-a729-d96a3db246f0.md`.

## Vì sao

Người dùng phàn nàn về chất lượng tín hiệu (vùng entry ảo, SL/TP kém). Họ tự quyết lệnh; scanner chỉ
đưa setup tiềm năng. Họ muốn thêm **một ý kiến thứ hai độc lập, suy luận sâu hơn** scanner: nhiều khung
thời gian, nhiều góc nhìn — để củng cố hoặc phản biện lệnh.

## Mục tiêu / không làm / phản mục tiêu

- Mục tiêu: mỗi tín hiệu live được chấp nhận có một bản review (Analyst + Critic) gửi thành tin trả lời
  vào tin tín hiệu gốc; lưu DB để sau ~4 tuần so kết quả theo verdict.
- Không làm (lần này): chặn tín hiệu theo verdict; review shadow; Desk; nút duyệt Telegram.
- Phản mục tiêu: Reviewer chấm lại đúng checklist của SKILL scanner (vô nghĩa — trùng lặp); Reviewer
  sửa entry/SL/TP; Reviewer làm chậm tín hiệu (trôi giá → `price_drift_exceeded`).

## Ràng buộc

- CLAUDE.md: toolkit chỉ trả fact; guardrail ở `validate.py`; Telegram chỉ do service gửi; không đặt lệnh;
  mọi tham số ở `config/config.yaml`; chỉ dùng nến đã đóng cho phân tích.
- Model qua OpenRouter, chuỗi model trong config.

## Cách đã cân nhắc

- A. Một agent đi qua mọi góc nhìn trong 1 vòng — rẻ nhất, nhưng các góc nhìn dễ "dính" nhau.
- B. Hội đồng: mỗi góc nhìn 1 agent + chủ toạ — độc lập thật nhưng 5–7 lượt LLM/tín hiệu.
- **C. Hai lượt (người dùng chọn)**: Analyst mù dựng nhận định riêng → Critic (model khác) phản biện cả
  scanner lẫn Analyst rồi chốt.

## Thiết kế

### Luồng

1. Scanner `emit_signal` → service chấp nhận, gửi tin Telegram như cũ (không đổi).
2. Cron riêng `deploy/run_review.sh` (mỗi 5', khoá riêng) chạy `scripts.trade_review`: lấy
   `GET /signals` (đang mở), chọn tín hiệu chưa có review, tạo trong `reviewer.max_age_minutes`.
   *Quyết định của mình*: chạy tách khỏi scanner để vài phút suy luận không làm trễ tín hiệu, không
   chiếm khoá cron của method (liquidity-sweep chạy 15'/lần).
3. Mỗi tín hiệu: **Analyst** (lượt 1) → **Critic** (lượt 2) → `POST /signals/{id}/review`.
4. Service lưu `review` (JSON) + `review_verdict`, gửi tin trả lời vào `telegram_message_id`.
   Đã có review → 409 (không gửi Telegram 2 lần).
5. Lỗi (sau 1 lần thử lại trong cùng lượt) → gửi review `verdict = FAILED` kèm lỗi, không Telegram,
   để không bị thử lại mãi mỗi 5'.

### Analyst (lượt 1, mù)

- Biết: symbol, direction, entry, SL, TP, giờ tạo. **Không** biết method, reasons, confidence của scanner.
- SKILL `.claude/skills/trade-review-analyst/SKILL.md`: 5 góc nhìn — cấu trúc & xu hướng D1→M15,
  thanh khoản, vị thế phái sinh, bối cảnh BTC/thị trường, hình học lệnh.
- Kết thúc bằng tool `submit_analysis` (JSON có schema): bias từng khung, nhận xét từng góc nhìn,
  luận điểm ủng hộ / phản đối, `stance` SUPPORT/NEUTRAL/OPPOSE, `confidence`, `invalidation_price`,
  điều cần thấy thêm.

### Critic (lượt 2)

- Biết: lệnh + method + reasons + confidence của scanner + bản Analyst.
- SKILL `.claude/skills/trade-review-critic/SKILL.md`: luật sư phản biện — viết kịch bản mạnh nhất cho
  chiều ngược lại; chấm từng lý do của scanner (đúng / yếu / sai với dữ liệu); chỉ ra chỗ Analyst
  sai/thiếu; tự gọi tool để kiểm chỗ bất đồng; chốt `verdict` CONFIRM / CAUTION / REJECT.
- Kết thúc bằng tool `submit_review`: verdict, confidence, summary (cho Telegram), main_risk,
  scanner_points, analyst_disagreements, invalidation_price, watch_for.

### Bộ fact riêng (`toolkit/reviewer.py`, chỉ fact)

Dùng chung cho cả hai lượt, đọc-only, mỗi tool tự bắt lỗi trả `{"error"}`:

- `get_mtf_view(symbol)`: 1d/4h/1h/15m — EMA20/50/200 (vị trí theo ATR, độ dốc), RSI14, ATR + phân vị
  ATR, swing gần nhất và chuỗi HH/HL/LH/LL, lần phá swing gần nhất (BOS lên/xuống), vị trí trong range
  50 nến, volume tương đối, % thay đổi. Gọi được cho symbol khác (vd BTC).
- `get_key_levels()`: các vùng giá gom từ swing 1d/4h/1h (số lần chạm, khung), đỉnh/đáy ngày/tuần trước.
- `get_trade_geometry()`: SL/TP theo ATR từng khung, mức cản nằm giữa entry→TP (theo R), mức/pool nằm
  sát SL, giá live so với entry (theo R).
- `get_liquidity_map()`: đỉnh/đáy bằng nhau (pool) trên 1h/4h chưa bị quét, tường lệnh orderbook ±3%,
  độ sâu.
- `get_derivatives()`: funding hiện tại + trung bình 3 ngày, OI thay đổi 1h/4h/24h, tỷ lệ long/short
  (tài khoản), taker buy/sell 1h gần nhất.
- `get_market_context()`: BTC/ETH (bias facts 4h/1d), tương quan + beta coin–BTC (1h, 7 ngày), độ rộng
  thị trường (tỷ lệ perp USDT tăng 24h, trung vị), sức mạnh tương đối 24h/7d so với BTC.
- `get_setup_odds()`: P(TP1 trước SL), P(SL trước), P(chưa chạm) bằng block bootstrap nến 15m của chính
  coin (seed cố định), horizon = thời hạn của method; kèm winrate hoà vốn theo RR (ý tưởng
  `trading-skills/trading-odds`).
- `get_candles(symbol, timeframe, limit≤150)`: nến thô.

### Lưu trữ / hiển thị

- `signals.review` (JSON: analyst, critic, model từng lượt, thời điểm) + `signals.review_verdict`.
- `GET /signals` trả `review_verdict`; `GET /stats` thêm `by_review_verdict`.
- Sheet: cột `review_verdict` ở tab Signals; Summary thêm cột theo verdict (CONFIRM/CAUTION/REJECT).
- Telegram (trả lời tin gốc): verdict + confidence, bias từng khung của Analyst, summary, rủi ro chính,
  mức vô hiệu. Text LLM được escape HTML.

### Config `reviewer`

`enabled`, `analyst_model` (`deepseek/deepseek-v4.1-flash`), `critic_model` (`openai/gpt-6-luna` — khác
vendor với Analyst), `fallback_models` (`anthropic/claude-haiku-5.5`), `max_output_tokens`,
`max_turns`, `max_age_minutes`, `cron`, `timeframes`, tham số `setup_odds`. Mặc định là *quyết định của
mình*, người dùng đổi 1 dòng.

### Chọn model (19/12, người dùng: "dùng model rẻ, ≤ $0.1/1M token")

Chạy thật cùng một lệnh ETH LONG:
- Sonnet 5.5 + Gemini 3.1 Pro: ~$0.14/review, nội dung tốt (REJECT, lý do có số).
- Haiku 5.5 + GPT-6 Luna: ~$0.015/review, nội dung tốt (CAUTION) nhưng Haiku nộp sai vỏ nhiều lần (field viết
  thành thẻ `<field>` trong chuỗi) → thêm bước gỡ thẻ; vẫn tốn lượt.
- **DeepSeek V4.1 Flash + GPT-6 Luna (chọn)**: ~$0.007/review, Analyst nộp đúng ngay lần đầu, nội dung tốt
  (CAUTION, chỉ ra nến 1h 47 điểm > khoảng SL 31 điểm). Analyst cùng vendor với scanner (deepseek-v4-flash)
  nhưng khác phiên bản và mù thông tin; Critic khác vendor.

## Để lại cho người build

Ngưỡng swing/cluster của fact, định dạng chi tiết tin Telegram, test cụ thể. Theo luật dự án: có test cho
mọi fact với chuỗi nến biết trước, service endpoint, format Telegram, stats, sheet.
