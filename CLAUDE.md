# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Dự án này là gì

Hệ thống **phát hiện tín hiệu** trading crypto futures (entry / SL / TP kèm lý do), với bộ não là
một **AI agent** (vòng lặp tool-calling `scripts/local_run.py`, gọi model qua OpenRouter), chạy
theo cron mỗi nhịp đóng nến LTF trên VPS.

Hiện đang ở giai đoạn **forward paper test** trên EC2 (chạy live, ghi tín hiệu, không bỏ tiền).

**KHÔNG phải trading bot — không bao giờ đặt lệnh.** Ràng buộc kiến trúc, không phải feature chưa
làm: chỉ dùng public market data của Binance, không có API key sàn, không có code đặt order. Khi
thêm tính năng, không được mở đường nào dẫn tới việc gửi order lên sàn.

## Hai nửa của hệ thống

| | Chạy ở đâu | Việc của nó |
|---|---|---|
| **Agent** | `scripts/local_run.py` trên VPS (cron), model qua OpenRouter | Đọc thị trường, suy luận theo phương pháp, đề xuất tín hiệu |
| **Service** | Docker trên cùng VPS (`localhost:8000`) | Validate, lưu DB, gửi Telegram, theo dõi TP/SL, đồng bộ Google Sheet |

Agent đề xuất — service phán quyết. Agent **không** được tin về mặt số học.

Hướng ban đầu (Claude Managed Agents: `agents.create`, deployment theo cron, vault, memory store,
`scripts/setup_agent.py`/`watchdog.py`/`replay.py`, `agent/prompts/`) **đã bị bỏ, chưa từng được
xây** — đừng tìm các file đó. Spec gốc còn ở `~/.claude/plans/init-d-n-crypto-imperative-micali.md`
chỉ để tham khảo lịch sử.

Mỗi lượt chạy (`run()` trong `scripts/local_run.py`):

1. Kiểm tra quota OpenRouter (`scripts/openrouter_usage.py`) — hết hẳn thì alert Telegram và bỏ lượt.
2. `toolkit.screener` → candidates, cắt còn `method.max_candidates_per_run`. Rỗng → kết thúc
   (lượt rẻ nhất). Truyền `<symbol>` trên CLI thì bỏ qua screener.
   **Bộ lọc** (`scripts/prefilter.py`, `agent.prefilter`, 24/12/2026): lấy snapshot trước; thiếu một điều kiện trong `checks` thì code tự ghi
   `NO_SETUP` + shadow (đúng `skip_reason` của SKILL, bảng `Strategy.skip_reasons`), **không gọi model**. Có ở trend-pullback và liquidity-sweep
   (breakout-volume, daily-breakout: screener đã lọc). Thiếu fact / điều kiện lạ → vẫn gọi model. Coin qua lọc: log một dòng `SO SÁNH {json}` đặt quyết định
   của riêng code (`code_decision`) cạnh quyết định của model — xem sau ~20 dòng để biết model còn thêm được gì không.
3. Mỗi candidate còn lại (`_analyze_symbol`): system prompt = `SKILL.md` của `method.active` + bảng map tên
   tool. Agent gọi tool:
   - `get_market_snapshot` — fact JSON (nến, chỉ báo, S/R, funding, orderbook) cho HTF/LTF, kèm
     `setup_geometry`: nhịp hồi, SL, RR tới từng mức S/R HTF — **code tính, agent dùng thẳng**
     (LLM tự tính số học thì kết quả lệch giữa các lần chạy)
   - `get_recent_candles` — vài nến gần nhất để kiểm nến xác nhận
   - `get_setup_history` — `GET /stats` lọc theo method/symbol/direction
   - `get_agent_run_history` — `GET /agent-runs`, để không đề xuất lại setup vừa bị `REJECTED`
   - `emit_signal` — `POST /signals` → service validate → lưu → Telegram
   - `record_shadow_setup` — `POST /shadow-setups`: setup đã tính entry/SL/TP nhưng tự bỏ
4. Không gọi `emit_signal` → script tự báo `NO_SETUP` qua `POST /agent-runs`. Câu trả lời cuối
   phải có dòng `KẾT LUẬN: ...` (nhận cả dạng markdown); thiếu dòng đó và chưa emit/ghi shadow
   thì agent được nhắc tiếp tối đa `MAX_CONCLUSION_NUDGES` lần (chặn câu trả lời rỗng/cụt).

**Tin theo dõi của lệnh scanner đang TẮT** (`signals.notify_updates: false`, 28/12/2026, trader yêu cầu): không gửi tin 📡 chạm TP1 / dời SL / đóng; tín hiệu mới và mọi tin lệnh real vẫn gửi, DB và Sheet vẫn ghi đủ. Đoạn dưới mô tả khi bật.

**Báo đóng lệnh**: khi tracker đóng một signal thật (WIN/LOSS/HÒA, kể cả khi hết giờ giữ), nó gửi Telegram **trả
lời vào tin tín hiệu gốc** (`signals.telegram_message_id`, lưu lúc `POST /signals` gửi tin): tiền
lời/lỗ (R × `risk.risk_per_trade_usd`, chưa trừ phí/funding), R, giá chạm, mức lãi cao nhất từng có, thời gian giữ. Best-effort — gửi lỗi chỉ ghi log, không chặn việc đóng. Shadow
không bao giờ báo. Chỉ chứa số do service tính, không có text của agent.

**Quản lý lệnh = plan lưu cùng mỗi lệnh** (`service/management.py`): lúc `POST /signals` /
`POST /shadow-setups`, service giải `method.methods.<tên>.management` thành giá tuyệt đối và lưu vào cột
`management` (JSON) — đổi config **không** chấm lại lệnh cũ. Plan gồm: các mức chốt từng phần (`tp1`,
`tp`, hoặc mức R), SL về entry sau lần chốt đầu, **khoá** (chạm `lock_at_r` → SL về entry +
`lock_stop_r`), **trailing** phần còn lại theo swing LTF đã xác nhận, và **thoát sớm** khi một nến đã
đóng quay lại vượt `invalidation_level` trong `invalidation_bars` nến đầu. Lõi chấm theo R `walk_r`
dùng chung cho tracker và replay; trong 1 nến SL được xét trước, mọi thay đổi SL có hiệu lực từ nến kế; SL trailing mà lúc dời giá đã qua mức đó thì tính thoát ở giá đóng nến (28/12/2026), còn SL khoá / về entry / trader tự đặt thì khớp đúng mức.
Kết quả theo R (`status_of`): WIN khi > `signals.min_win_r` (0.5R, đúng 0.5R là HÒA; 26/12/2026, trader yêu cầu) / LOSS khi âm / `CLOSED_BE` = HÒA ở giữa (ngoài
winrate/expectancy, nhưng R và tiền vẫn cộng vào tổng). Hết giờ giữ = đóng ở giá cuối, xếp WIN/LOSS/HÒA theo R như
mọi lệnh, chỉ `close_reason` = `EXPIRED` (26/12/2026; trước đó là một `status` riêng, `relabel_closed` xếp lại lệnh cũ; cột `expired` trong thống kê đếm chồng lên ba nhóm kia). Lệnh real cùng ngưỡng, theo `net_r`. Đổi ngưỡng thì lượt tracker kế
xếp lại nhãn mọi lệnh đã đóng (`SignalStore.relabel_closed`), `outcome_rr` không đổi.
`close_reason` = `STOP` | `TP` | `INVALIDATED` | `EXPIRED`; `partials_hit` = số phần đã chốt;
`tp1_hit_at` / `be_hit_at` = lần chốt đầu / lần khoá (mỗi cái 1 tin Telegram trả lời tin gốc nếu lệnh
còn mở). Lệnh cũ không có plan (`management` NULL) dùng luật cũ = mặc định code của `ManagementConfig`:
50% ở TP1 (hoặc 3R với 1 TP xa hơn), SL về entry, khoá 2R trước mục tiêu đầu
([`docs/research/trade-management.md`](./docs/research/trade-management.md)).
Plan hiện tại (26/12/2026, trader yêu cầu; [`docs/research/tp1-one-r.md`](./docs/research/tp1-one-r.md)):
**chốt ở TP1 phải lời ≥ 1R** (`management.tp1_bank_r`: tỷ lệ = 1 / R của TP1, làm tròn lên) và **TP2 ≥ 3R, không có thì đóng hết ở TP1**.
trend-pullback: phần còn lại trailing swing H1 tới TP2 (TP1 < `two_tp_min_rr1` 1.1R thì chỉ đặt 1 TP); liquidity-sweep: khoá
+0.15R ở 1.3R, 59% ở TP1 (1.7R), thoát sớm khi nến M15 đóng lại vượt pool trong 4 nến đầu.
`current_r` = `open_r` (tính cả phần đã chốt). Tracker quét lại từ đầu mỗi lần (không có state).

**MFE/MAE**: `service/tracker.py` ghi `mfe_r`/`mae_r` (giá đi thuận/nghịch xa nhất, tính bằng R)
cho mọi signal và shadow ở mỗi lần chạy — kể cả đang mở — trên đúng các nến dùng để chấm kết
quả. Nến chạm SL không tính phía thuận (giống luật SL-trước). Đây là dữ liệu để chỉnh TP/SL
(TP gần hơn có chạm không? lệnh thắng lùi sâu tới đâu?). Có trong `GET /signals` và Sheet.
Cùng lúc tracker lưu `last_price` (close của nến tracker mới nhất, kể cả nến đang chạy — không
tốn request thêm) + `price_at`; `current_r` (lời/lỗ hiện tại theo R, `service/sizing.py::r_multiple`)
tính lúc hiển thị. Sheet chỉ hiện 3 cột này cho dòng `ACTIVE`; chậm tối đa 30' (nhịp cron Sheet) + 1 nhịp tracker.

**Lệnh real** (`real` trong config; [thiết kế](./docs/superpowers/specs/2026-12-23-real-signal-design.md)): lệnh trader **tự đặt
trên Binance** theo một tín hiệu; hệ thống chỉ theo dõi, không đặt/huỷ gì trên sàn. Tin tín hiệu có nút Vào lệnh / Sửa rồi vào / Bỏ qua;
gõ `/lenh` để xem mọi lệnh đang mở/chờ khớp kèm giá hiện tại (`list_message`); sửa bằng `/sua xrp tp 0.818`, nút Sửa (mở sẵn ô trả lời; không trả lời trong 10 phút thì bot xoá tin hỏi) hoặc trả lời tin (`entry 181.5 sl 178.5 tp 188,194 risk 40`, `khớp 181.6`, `đóng 190`). Lệnh real là **bản sao** của signal
(bảng `real_trades`, nối bằng `signal_id`): không bao giờ ghi ngược vào `signals`, không chiếm trần `max_active_*`.
- `bot/` (container `bot`, long polling, chỉ nghe `TELEGRAM_OWNER_ID` trong `TELEGRAM_CHAT_ID`) → HTTP → `service/real_api.py` →
  luật ở `service/real_trades.py` (hàm thuần, trả về giá trị cần ghi) → `service/real_store.py` (khoá `version`: ai đọc bản cũ thì ghi
  hụt và đọc lại). Bot không có luật, không mở DB. Câu chữ ở `service/real_messages.py`.
- `service/real_tracker.py` (cron mỗi phút, chỉ nến 1m **đã đóng**, chấm lại từ lúc khớp mỗi lần): giá chạm entry = khớp; quá
  `real_pending_hours` hoặc chạm TP1 trước = huỷ theo dõi; SL/TP chạm = đóng; dời SL thì nhắc và coi như đã dời (trailing từng bước ≥
  `trail_notify_r`); thoát sớm **chỉ nhắc**. **Không có giới hạn giờ giữ** (26/12/2026, trader yêu cầu): đã khớp thì theo dõi tới khi chạm SL/TP cuối hoặc trader đóng. Bot không thấy tài khoản nên mọi ghi nhận đều sửa lại được bằng nút.
- Tin của tracker real đi qua bảng `real_outbox`: ghi cùng giao dịch với thay đổi của lệnh, gửi được mới xoá, hỏng thì phút sau gửi lại (đúng
  thứ tự, quá 5' thì ghi giờ sự việc, quá 24h thì bỏ). Tin trễ có thể bị trùng, không bị mất.
- 1R = |giá khớp − SL lúc khớp|, không đổi khi dời SL. Kết quả thắng/hoà/thua theo `net_r` (hoà: lãi < `signals.min_win_r`).
- Agent không có tool nào đọc dữ liệu real. Người đọc: `GET /stats?source=real`, tab `Real` / `Real Summary` (gồm so sánh tín hiệu
  đã vào / bỏ qua / không trả lời theo `net_r` của **tín hiệu gốc**).

**Lệnh tự nhập `/vao`** (27/12/2026; [thiết kế](./docs/superpowers/specs/2026-12-27-manual-trade-design.md)): lệnh của riêng trader, không từ scanner: `/vao sol long entry 181.5 sl 178.5 tp 188,194
reason "..."` (`entry`, `reason` không bắt buộc; `lý do` cũng được). Lưu trong `real_trades` với `signal_id` trống, `method = "manual"`, trạng thái `DRAFT` (không theo dõi, không vào thống kê) → Reviewer đọc
**trước** (`held_review.start_entry_review`, bảng `entry_reviews`, chung hạn mức và khoá với `/review`; AI không thấy tiền; lý do chỉ được hỏi ở câu 3, `## PHẦN 4` của SKILL, **sau khi** đã chốt kết luận: lời trader có thấy trên chart không, `reason_check` RIGHT/PARTLY/WRONG/UNCLEAR, lỗi thì bỏ câu này, review vẫn giữ) → trader bấm Vào lệnh / Bỏ qua → theo dõi như mọi
lệnh real. Review không bao giờ khoá nút. `review_id` = review khớp đúng số lúc quyết định; sửa số thì review cũ không tính. Không nhập được `risk` (`real_trades.risk_usd`, sau này Risk Engine thay).
Route ở `service/manual_api.py`, số ở `real.manual`. Không đụng `signals`, trần, Desk, prompt của tín hiệu. Kết quả theo review: `GET /stats?source=real` (`typed_by_review`), tab `Real Summary`.
**`/dong`**: `/dong sol [190]` ghi nhận đã đóng lệnh real (mọi loại); không rõ lệnh nào thì hiện nút chọn. Chỉ ghi nhận, không đóng gì trên sàn.

**`/scan`** (26/12/2026): coin nào đang chờ gì. Cuối mỗi lượt quét thật, `local_run` gửi `POST /scans` (bảng `scan_runs`, giữ 90 ngày) phần tóm tắt snapshot của từng
coin (`Strategy.scan` → `toolkit/scan.py`; breakout-volume, daily-breakout không có; wave-pullback gửi cả coin bị screener loại: `scan_all`). `GET /scan` (`service/scan_api.py`, lời ở `service/scan_messages.py`) xếp theo việc đang chờ: đủ điều
kiện / chờ nến xác nhận / chờ hồi thêm / còn xa, kèm giá hiện tại; `/scan SOL` đọc lại ngay một coin. Không gọi AI, không tạo tín hiệu, không entry/SL/TP. Thiếu đúng nến xác
nhận chỉ ~10% thành tín hiệu trong 12h (5/48) nên không gọi là "sắp có". Lỗi lưu chỉ in cảnh báo, không ảnh hưởng tín hiệu.

**`/review`** (`service/held_review.py`, `POST /held-reviews`, 26/12/2026): Reviewer đọc lại chart cho **lệnh real đang mở** (gõ `/review`, `/review SOL` hoặc nút
trong `/lenh`): câu 1 mù như review tín hiệu, câu 2 (`## PHẦN 3` của SKILL, `chart_review.review_held`) lộ vị thế hiện tại → `HOLD`/`CAREFUL`/`EXIT`, % chạm TP kế tiếp trước SL
(code tính mức cần để giữ lợi hơn đóng ngay), `exit_if`. Chỉ tư vấn, không sửa lệnh. Chạy nền trong container `app`, kết quả gửi bằng tin riêng; 1 lượt một lúc,
`reviewer.held_max_per_day`/ngày (dùng chung key OpenRouter với scanner), cùng nến M15 và cùng SL/TP thì gửi lại kết quả cũ. Lưu ở bảng `held_reviews` kèm
`r_now` (R nếu đóng lúc đó) để sau này so với `net_r`; **chưa chứng minh có ích**.
Tín hiệu **chưa vào** cũng review lại được (nút trong `/tinhieu`, `/review <coin>`): dùng lại `review_signal` với entry = giá live và plan tính lại từ giá đó; không cho AI biết
kết luận lần đầu; lưu ở `signal_rechecks`, không ghi đè `signals.review`, chung hạn mức ngày. `wrong_if`/`exit_if` phải là phản ứng giá đến **trước** SL: `wrong_price`/`exit_price`
nằm trong 25% cuối quãng đường tới SL thì trả lại.
**5 yếu tố** (`factors`, version 4 / hold 2, 27/12/2026): cả hai loại review chấm `path`/`trend`/`reaction`/`stop`/`btc` là good/bad/neutral (good/bad phải chỉ đúng nến) **trước** khi nêu %
chạm TP; code đưa mức xuất phát theo khoảng cách TP/SL và trả lại khi đa số yếu tố ngược với con số. Tin chỉ in % chạm TP và % chạm SL (`sl_chance`, tổng ≤ 100), không kèm lời bình. Tin Review không in câu so sánh với lệnh, mức cản gần nhất, `wrong_if` (29/12/2026, trader yêu cầu): vẫn lưu trong DB. % là ước lượng của AI: đối chiếu ở `review_odds` sau ~30 lệnh.

**`/tinhieu`** (`service/open_signals.py`, 26/12/2026): tín hiệu còn mở mà trader chưa vào (không có lệnh real đang chờ/mở/đã đóng), xếp theo giá còn gần entry
(`real.near_entry_r`) → đi ngược → đã chạy xa → đã chạm TP1; bấm coin thì trả lời vào tin gốc kèm nút Vào lệnh. Chỉ đọc. `/lenh` có thêm dòng tổng lỗ nếu mọi lệnh cùng chạm SL.

**`/thongke`** (`service/report.py`, `GET /report/message`, 31/12/2026): số lệnh đã đóng, thắng/thua/hoà, tiền lời, tiền lỗ, theo chiến lược và theo ngày/tuần. Lệnh real và tín hiệu scanner luôn tách riêng, không cộng chung. Lệnh tính vào ngày nó
**đóng** (giờ VN), tiền theo `net_r` (chưa có thì dùng R chưa trừ phí và tin nói rõ). `/thongke` = tuần này; `ngay`, `tuan`, `tuan truoc`, hoặc tên chiến lược (`sweep`, gõ có dấu hay không đều được); nút `t:<kỳ>:<real|signal>`. Chỉ đọc.
**`/help`** và lệnh gõ sai: bot (`bot/handlers.py`) trả lời danh sách `COMMANDS`; lệnh có `@<bot khác>` thì bỏ qua.

**Tin rút gọn** (31/12/2026, trader duyệt): review của tín hiệu mới chỉ còn kết luận, % chạm TP/SL và tối đa 3 yếu tố ⚠️ (`format_review_brief`), nút "Xem đầy đủ" → `GET /signals/{id}/review/message`; `/review` do trader gọi vẫn in đủ. Cảnh báo hệ thống bằng lời thường,
mỗi loại 1 tin/ngày (`service/alerts.py`; `.alerts_sent.json` trên host, file tạm trong container). Sửa lệnh real đang mở thì tin ghi "✏️ ĐÃ SỬA".

**net_r** (`service/costs.py`, config `costs`) = R − phí − funding (lịch sử công khai của Binance), cho signal (giả định taker hai chiều; cột
`net_r`, `total_net_r` trong `GET /stats`) và lệnh real (chờ khớp = maker). Không đổi WIN/LOSS/HÒA hay `outcome_rr` của signal. Tính sau khi
đóng, lỗi mạng thì lượt sau tính lại. Lệnh real tự đóng tay: tính ngay khi bấm (`real_api._priced`) nên chỉ có 1 tin; lỗi mạng thì tracker tính và gửi lại. Lệnh cũ hơn 7 ngày: chạy tay `python -m service.costs [--dry-run]` trong container.

**Shadow setups** (bảng `shadow_signals`, tách hẳn khỏi `signals`): setup agent tự bỏ, hoặc signal
bị `validate.py` từ chối (service tự lưu, `skip_reason=rejected_by_service`). `service/tracker.py`
chấm chúng bằng đúng luật của signal thật (`run_shadow_tracker`). Không Telegram, không tính vào
trần/chặn trùng/`GET /stats` mặc định — agent **không** đọc được; người đọc qua
`GET /stats?source=shadow` (có `by_skip_reason`) để biết quy tắc nào trong SKILL.md đang quá
chặt hay đang đúng. Mỗi (symbol, direction, method) chỉ có 1 shadow ACTIVE.

**Trade Reviewer** (`scripts/trade_review.py`, cron riêng `reviewer.cron` qua `deploy/run_review.sh`, khoá
`.review.lock`, log `review.log`): **một model, một cuộc trò chuyện, hai câu hỏi** (`scripts/chart_review.py`, SKILL `trade-review`) cho mỗi
signal live đã nhận (mọi method), chưa có review, tạo trong `reviewer.max_age_minutes`. Thay bản Analyst + Critic + 10 tiêu chí cộng điểm ngày
24/12/2026 ([thiết kế](./docs/superpowers/specs/2026-12-23-single-reviewer-design.md)).
- **Câu 1 (mù)**: chỉ bảng nến + khối lượng (`toolkit/candle_table.py`; coin D1/H4/H1/M15, BTC H4/H1; cắt tại `created_at` của signal),
  không tên coin, **không** hé là có lệnh. Model chốt `decision` LONG/SHORT/NONE, luôn phải nói `lean` (nghiêng phía nào)
  kèm entry/SL/TP cho phía đó (kể cả khi NONE), `regime` (kiểu thị trường), `resistance`/`support` gần nhất (26/12/2026, trader yêu cầu).
  `prompts()` tách SKILL tại `## PHẦN 2`: phần 1 không được nhắc gì tới lệnh được đề xuất (có test).
- **Câu 2**: lộ lệnh + kiểu lệnh (`Strategy.style`) + phần so sánh do code tính (`shared/review.py::compare`) + kế hoạch
  của lệnh (`plan_text`: mức bị quét/vùng hồi, chốt từng phần, dời SL, giờ giữ, từ `management` đã lưu). Model phải đoán `tp1_chance` (% chạm TP1
  trước khi lệnh đóng); CONFIRM mà thấp hơn mức hoà vốn (`breakeven_pct`) → trả lại 1 lần, vẫn giữ thì **không** đổi kết luận. **Không** cho xem lý do,
  `confidence`, ⭐ của scanner. Model tự chọn `verdict` CONFIRM/CAUTION/REJECT; CAUTION bắt buộc có `wait_for`.
- **Code chỉ kiểm, không chấm** (`shared/review.py`): giá đúng phía, mỗi nhận xét phải chỉ đúng nến có thật (`points_at_candle`), không
  CONFIRM lệnh ngược hướng mình vừa chọn. Sai → trả lại 1 lần; còn sai thì bỏ nhận xét / hạ xuống CAUTION / hỏi `fallback_models[0]` /
  `FAILED` (lưu, không Telegram). OpenRouter từ chối cả tài khoản (429/402) → dừng, không ghi `FAILED`.
- **Chỉ tư vấn**: `POST /signals/{id}/review` lưu `review` (JSON, `version: 3`) + `review_verdict` (1 lần, lần 2 → 409) và gửi tin trả lời vào
  tin tín hiệu gốc; không đổi signal, không chặn. Không funding/OI/orderbook, không review shadow. Signal đóng trước lượt review thì bỏ.
- **Đo**: `GET /stats` có `by_review_verdict` (review của bản cũ gom vào `old`), `by_review_read` (`enter_same`, `enter_opposite`, `aside_same`,
  `aside_opposite` — cách đọc mù có giá trị không), `by_review_risk`, `by_review_regime`, `review_odds` (% đoán so với % thực tế chạm TP1); chỉ đếm bản 3, bản 1–2 vào `old`; Sheet: nhóm Reviewer ở Summary, tab `Review Read` (tab
  `Review Criteria` cũ không còn được ghi). **Chưa chứng minh có ích**: xem lại sau ~30 lệnh.
- ~$0.005/review. Thử: `uv run python -m scripts.trade_review --trade ETH/USDT:USDT LONG 1565 1534 1612,1658 --method trend-pullback` (luôn
  dry-run). Trước khi đổi prompt/model của Reviewer: chạy bộ đề cố định ở [`evaluation/`](./evaluation/README.md) (đúng quy trình, ổn định khi hỏi lại, có
  phân biệt được lệnh không, chi phí; không chứng minh có lãi) — tốn tiền, dùng chung key OpenRouter với hệ thống live, chỉ chạy tay
  ([kết quả các lần thử đầu](./docs/research/single-reviewer.md)).

**Nhiều chiến lược chạy song song** (`trend-pullback` + `liquidity-sweep` + `breakout-volume` + `daily-breakout` + `wave-pullback`; trend-pullback, liquidity-sweep, wave-pullback `live`; breakout-volume `shadow` từ 26/12/2026, daily-breakout `shadow` từ đầu).
Một method = 3 thứ, không có `if method == ...` ở chỗ nào khác:
- **Code**: `toolkit/strategies.py` (registry) trỏ tới screener (`run_screener(cfg, method)`, chỉ
  loại) và snapshot (`build_snapshot(exchange, symbol, cfg, method, now=None)`) của nó.
  `scripts/local_run.py` và tool `get_market_snapshot` chỉ gọi qua registry.
- **Lời**: `.claude/skills/<tên>/SKILL.md`.
- **Config**: `method.methods.<tên>`: `mode` (live|shadow), `timeframes` (preset), `cron`,
  `max_candidates_per_run`, `expire_after_bars`, `max_active`. `ResolvedMethod`
  (`cfg.resolve_method(tên)`) gom sẵn giá trị đã áp mặc định toàn cục.

Mỗi method một dòng cron (`run_agent.sh --method <tên>`, khoá `.agent-<tên>.lock`, log
`ResolvedMethod.log_file`: method mặc định giữ `agent_run.log`, còn lại `agent_<tên>.log`), sinh
từ config bởi `scripts/deploy_cron.py`. Service kiểm `method` + `htf`/`ltf` khớp preset
(`unknown_method`/`timeframe_mismatch`), lấy ATR theo `ltf` của tín hiệu. Tracker đếm hết hạn theo
`ltf` + `expire_after_bars` của từng method: trend-pullback 48h (26/12/2026, trader yêu cầu), breakout-volume 48h (27/12/2026), liquidity-sweep 24h
([`docs/research/hold-hours.md`](./docs/research/hold-hours.md)). Giới hạn đọc từ config lúc chấm, không lưu theo lệnh.

Luật giữa các method (`service/validate.py`):
- Chặn trùng (`duplicate_recent_signal`, và `uq_signal_candle_method` (symbol, direction, method,
  candle_ts) trong DB) **theo từng method**: hai chiến lược cùng đồng ý một coin là 2 tín hiệu.
- Trần `signals.max_active_per_symbol`/`max_active_total` **dùng chung**: giới hạn rủi ro của
  trader, bất kể chiến lược nào tìm ra lệnh.
- `max_active` của method: trần riêng (`max_active_method_exceeded`), để method chạy dày
  (liquidity-sweep, 15'/lần) không chiếm hết chỗ.
- **Không method nào chặn method khác** (bất biến có test ở `tests/test_breakout.py`): mọi method live
  có `max_active` và tổng ≤ `max_active_total` (10 + 5 + 25 = 40, 31/12/2026, trader chọn; breakout-volume đang shadow, bật live lại thì phải chia lại); `max_active_per_symbol` ≥ số method
  live (3: mỗi method 1 lệnh/coin); mỗi method một phút cron, một khoá, một log riêng.

**Desk** (`service/desk.py`, config `desk`, 24/12/2026; [thiết kế](./docs/superpowers/specs/2026-12-24-prefilter-desk-design.md)): sau
`validate.py`, trong cùng khoá ghi, giữ lại tín hiệu hợp lệ khi đã có 2 lệnh **cùng hướng** gửi trong 45 phút (`desk_same_time`) hoặc đủ 70
tín hiệu trong tuần tính từ thứ Hai 0h giờ VN (`desk_week_full`). Bị giữ = shadow, không Telegram, `agent_runs` ghi `SHADOW`; cùng coin + hướng +
method không được gửi lại ở lượt sau trong `dedupe_hours`. Đếm gộp mọi method: **ngoại lệ có chủ đích** của luật "không method nào chặn method
khác". Mục đích là giảm thua dồn, chưa chứng minh tăng lãi: so ở `Shadow Summary`.

**Tín hiệu lặp lại** (`service/repeat.py`, `method.methods.<tên>.repeat_by`, 26/12/2026, trader yêu cầu): method còn lệnh mở cùng coin + hướng (đã quá
`dedupe_hours`: trend-pullback 6h, liquidity-sweep 12h = `signals.dedupe_hours`) thì tín hiệu mới chỉ được gửi khi **hơn mọi lệnh đang mở**, không thì shadow `repeat_not_better`. Xét sau `validate.py`, trước Desk, cùng khoá ghi.
Tốt hơn nhưng còn trong `dedupe_hours`: vẫn `422 duplicate_recent_signal`, kèm shadow `repeat_too_soon` để chấm luật này.
Điểm so = `setup_score` do code chấm, `local_run` tự gắn như `zone_type`: trend-pullback = `setup_zone.confluence` (`zones`), liquidity-sweep = `review.confidence.score`
(`confidence`). `never` (wave-pullback): còn lệnh mở thì không gửi. Lệnh cũ chưa có điểm: so số vùng trong `zone_type` / `confidence` đã lưu. Tin được gửi có thêm dòng 🔁 ([`docs/research/better-repeat.md`](./docs/research/better-repeat.md)).

**Nhãn tin** (26/12/2026): dòng đầu luôn là `💼 LỆNH REAL` (`service/real_messages.py::_head`) hoặc `📡 SCANNER` (`service/telegram.py::_scanner_head`: tín hiệu mới,
chạm TP1, dời SL, đóng) — không gửi tin nào về lệnh mà thiếu nhãn (tin Review và THEO DÕI có tiêu đề riêng). Mọi mức SL/TP ghi kèm R (trừ SL ở tin tín hiệu), tối đa 7 chữ số; tiền ở tin scanner ghi "giả định". **🟢/🔴 chỉ nghĩa là LONG/SHORT** (`side_icon`); kết quả: 🏆 thắng, ❌ thua, 🤝 hoà; lệnh real đang chạy: 💰 đang lãi, 🩸 đang lỗ; `/scan`: ✅ đạt, ⬜ chưa đạt. **Một sự việc một tin**: tín hiệu đang có lệnh real chờ khớp/đang mở (hoặc vừa đóng vì chính sự việc đó) thì tracker không gửi tin 📡 chạm TP1 / dời SL / đóng (`service/tracker.py::told_by_real_trade`); DB và Sheet vẫn ghi đủ.

Tin Telegram (`service/telegram.py::format_signal_message`; viết gọn lại 29/12/2026, trader yêu cầu), các khối cách nhau 1 dòng trống: (1) nhãn + `#id` + chiến lược, rồi 🟢/🔴 coin +
hướng + ⭐ High-Q + `confidence` (%, chỉ method có `repeat_by: confidence`: ở trend-pullback số này không báo trước được kết quả, 26/12/2026); (2) Entry, SL (chỉ % giá, vì luôn là −1R), TP (% giá và R), Volume; (3) "Phân
tích" (field `scorecard` của snapshot cuối, do `toolkit/scorecard.py` tạo, `local_run` tự gắn vào `emit_signal` —
LLM không gõ số này): mỗi ý một dòng ✅/⚠️/➖ (Xu hướng, Vùng vào, PoC, Nhịp hồi, Phản ứng; sweep: Xu hướng, Cú quét, Đảo chiều, Vùng D1), thêm dòng ❗ khi giá ở vùng cản/hỗ trợ D1 mà D1
ngược chiều lệnh; fact chỉ ở mức bình thường thì không in, fact xấu luôn in; không có ⭐ thì dòng cuối `Chưa đạt ⭐: <lý do>`; (4) "AI" = `reasons` tối đa 2 ý (service cắt, ý ⚠️ lên trước), **không lặp** số đã có
ở trên, không ghi giờ nến (dữ liệu là UTC). **Không in cách quản lý lệnh** (chốt từng phần, dời SL, thoát sớm, giờ giữ): plan vẫn lưu và chấm như cũ, tin lệnh real vẫn nhắc. **Ảnh chart** (26/12/2026, `toolkit/chart.py`): tin tín hiệu là ảnh + chữ trong một tin (`send_signal`). `local_run` lấy từ snapshot cuối những gì cần chỉ vào (`Strategy.chart_notes`, field `chart`, gắn như
`scorecard`, không lưu DB); service tải nến đã đóng rồi vẽ bằng matplotlib. Chữ > 1.024 ký tự → tin chữ trước, ảnh trả lời dưới; không vẽ/gửi được ảnh → chỉ tin chữ, không bao giờ mất tín hiệu. Method không có `chart` thì
không có ảnh. Nút `📈 Mở <coin> trên Binance` (`binance_button`) chỉ là link web tới trang Futures, có cả ở lệnh real chờ khớp/đang mở; link `app.binance.com` mở app nhưng không vào đúng coin nên không dùng. Tab `Summary` có dòng `Tất cả` + 1 dòng mỗi method (kèm cột `Tổng R` và `Lãi/lỗ (USD)` = tổng R × `risk_per_trade_usd`, chưa trừ phí),
`Shadow Summary` tách theo method. `mode: shadow`: tín hiệu hợp lệ thành shadow
`method_shadow_mode` (không Telegram, không chiếm trần; `agent_runs.outcome = SHADOW`). DB cũ có
khoá (symbol, direction, candle_ts) được `SignalStore._migrate_candle_key` dựng lại bảng một lần
khi mở.

liquidity-sweep: preset `sweep` (H4 pool / H1 cú quét / M15 CHoCH); fact ở `toolkit/liquidity.py`
(dùng chung với replay) + `toolkit/sweep.py`. Pool gồm cả đỉnh/đáy ngày/tuần trước (`period_pools`). Replay cơ học hơi lỗ sau phí; SKILL là **scanner cho
trader** (gửi setup kèm độ tin cậy và rủi ro chính, trader quyết định):
[`docs/research/liquidity-sweep.md`](./docs/research/liquidity-sweep.md).

breakout-volume: preset `swing` (H4 lọc xu hướng, H1 quyết định); fact ở `toolkit/breakout.py`
(config `breakout`). Mốc phải phá là **mốc cấu trúc** (22/12/2026, trader yêu cầu, thay đỉnh/đáy 55 nến): sóng
giảm H1 (đỉnh + đáy thấp dần, swing ±5) → LONG phá đỉnh gần nhất; đi ngang (24 nến ≤ 6 ATR) → phá biên; SHORT
ngược lại. Nến H1 đóng vượt mốc ≥ 0.5 ATR (mốc sóng chỉ báo một lần), volume ≥ 2× trung bình 50 nến, thân nến ≥ 1.5 ATR
và ≥ 50% chiều dài nến (`min_body_*`), **thuận xu hướng H4** (`breakout.require_htf_trend`: giá > EMA20 > EMA50, kiểm cả ở screener); SL 2 ATR; **không chốt ở TP** (27/12/2026: TP 2R chỉ là mốc tham khảo), mỗi nến H1 đóng thì SL
dời theo giá tốt nhất, cách 1.5R = 3 ATR (`trail: distance`, `trail_r`; [`exit-grid.md`](./docs/research/exit-grid.md)), giữ 48h; `confidence` cố định 0.6. Nén biên độ, số lần chạm mốc, đóng sát đỉnh/đáy chỉ là fact + dòng ✅/➖
(`break_quality`), không chặn. Entry = giá live (orderbook) lúc snapshot, không phải giá đóng nến, để
không bị `price_drift_exceeded`. Replay +0.04 / +0.14R (dev / validation, trong sai số; luật 55 nến cũ
+0.11 / +0.11R nhưng báo muộn hơn). Live và replay `scripts/research/breakout_structure.py` dùng chung
`structure_break`: [`docs/research/breakout-structure.md`](./docs/research/breakout-structure.md); luật cũ:
[`docs/research/breakout-volume.md`](./docs/research/breakout-volume.md).

daily-breakout (27/12/2026, luật "Volatility Breakout" trên Minara): preset `daily`, chạy 1 lần/ngày lúc 0h08 UTC; fact ở `toolkit/daily_breakout.py` (config `daily_breakout`). **Chỉ đọc
`daily_breakout.symbols`** (BTC, ETH), không quét universe: coin khác không có lợi thế. Nến D1 đóng cách giá đóng hôm trước > 0.4 × biên độ hôm trước + volume > 1.2 × trung bình 20 ngày; SL 1.5%,
hết giờ 5 nến D1, không chốt từng phần. Luật gốc không có TP: 9.5R chỉ để qua `risk.max_rr` (chừa chỗ cho giá bị làm tròn). Quá `max_delay_minutes` sau khi nến đóng thì `geometry` = `null`, không ghi gì. Mỗi shadow mới gửi 1 tin
THEO DÕI (`shadow_watch`). ~8 lệnh/tháng, nên không chứng minh được có lãi trong vài tháng; không chỉnh ngưỡng giữa chừng. Replay BTC +0.43 ± 0.22R:
[`docs/research/daily-breakout.md`](./docs/research/daily-breakout.md); các chiến lược ngoài khác đã thử: [`docs/research/outside-strategies.md`](./docs/research/outside-strategies.md).

wave-pullback (30/12/2026, định nghĩa nhịp hồi của trader; bản 2 ngày 31/12: delta, ADX, SL chạy theo giá, bỏ điểm vùng; `live`, chạy cạnh trend-pullback): preset `swing`, `:09` mỗi giờ; fact ở `toolkit/wave.py` (config `wave`).
**Chỉ đọc 30 coin trong `wave.symbols`** (trader chọn; 20 coin đầu + 10 coin thêm ngày 31/12 để có nhiều lệnh hơn, vàng = `XAU/USDT:USDT`), không quét universe; khi review tính riêng hai nhóm. Sóng H4 còn sống khi nhịp hồi **chưa phá đáy cũ**, EMA34 cách EMA89 ≥ 0.3 ATR H4, giá trên EMA34; không xét EMA H1. Đáy cũ = đáy của một nhịp hồi ≥ 0.382 (`leg_depth`) mà từ đó có
nến H4 **đóng** vượt đỉnh ngay trước nó (chỉ râu vượt = đi ngang); nhịp hồi hiện tại ≥ 0.382 (`min_depth`). Giá phải chạm ≥ 1 trong 5 loại vùng: OB H4 và breaker H4 (cả hai **phải để lại FVG**), PoC của cả sóng (M15), đỉnh cũ **nằm trong** Fibo 0.5–0.618 (đứng riêng không tính), sát đáy cũ.
**Vào lệnh**: nến H1 vừa đóng có ≥ 55% volume là mua chủ động (SHORT: bán; `min_delta`, từ taker volume của kline: `toolkit/binance_client.py::fetch_ohlcv_taker`) + volume ≥ 1.4× trung vị 12 nến. Không cần mẫu nến; có mẫu nến thì code gắn ⭐ (`is_star`, `labels.quality_tier`).
**ADX(14) D1 ≤ 30** (`max_d1_adx`, nến ngày đã đóng): cao hơn → shadow `d1_adx_high` + tin THEO DÕI "chỉ sai ADX D1" (31/12/2026, trader yêu cầu sau STRK 8/10 +12R); check cuối cùng nên nhóm shadow này là setup chỉ sai đúng ADX. Sai ADX kèm điều kiện khác → im lặng. Không đọc được D1 → lỗi coin đó, không bao giờ coi là đạt.
SL cách entry 3 × ATR(14) H1 (`sl_atr`). **Không có TP, không chốt từng phần**: +1.5R → SL lên +0.5R (về đó = HÒA), từ +3.5R SL bám sau giá tốt nhất 3R (`lock_at_r` + `trail: distance`, `trail_r: 3`); giữ 10 ngày. 3R trong `take_profits` chỉ là "Mốc" (`Plan.no_target`), không tin nào được bảo chốt ở đó.
Còn lệnh mở cùng coin + hướng thì không gửi tín hiệu mới (`repeat_by: never`). Lệnh mở trước 31/12 giữ plan cũ (TP 3R).
Tên nến lưu ở cột `pattern` (`by_pattern`). Cùng nến mà volume thấp (`low_volume`) hoặc chưa qua EMA34 (`below_fast_ema`) thì code ghi shadow và gửi tin THEO DÕI, không entry/SL/TP (`Strategy.watch_reasons`, cần `shadow_watch`, chạy cả ở mode live; `watch_note` chỉ do code gắn, không bao giờ của LLM).
Shadow đó không che tín hiệu đủ điều kiện ở nến sau; mỗi coin + hướng 1 tin THEO DÕI khi còn shadow mở, riêng tin chỉ sai ADX chỉ bị che bởi shadow cùng loại (hoặc tín hiệu đang mở). Snapshot tự đưa nhãn lưu DB trong khối `labels`.
**Khối "Bối cảnh"** (31/12/2026, `toolkit/context.py`, config `context`; hiện chỉ wave-pullback): change và volume 24h của coin so với trung bình 20 ngày, D1 (EMA50, vùng cản D1), BTC H4, % coin tăng 24h, mạnh/yếu hơn BTC, funding quy ra năm (APR), OI 4h. Chỉ hiện + lưu (cột `context` JSON, `by_context` trong
`GET /stats`), **không chặn**; `local_run` gắn `context`/`context_lines` như `scorecard`; đọc lỗi thì thiếu dòng đó, không mất tín hiệu; replay (`now`) không có khối này.
Replay 20 coin đầu +0.27 ± 0.08R (2023–2026), 10 coin thêm +0.01 ± 0.09R, mọi coin +0.18 ± 0.06R, nhưng luật chọn trên chính dữ liệu đó: chưa chứng minh có lãi ([`docs/research/wave-pullback.md`](./docs/research/wave-pullback.md)).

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
`weekend`, xét cuối cùng). **Entry = giá live** (giữa bid/ask) lúc snapshot, agent gọi lại snapshot ngay trước khi gửi, replay vẫn vào ở giá đóng; hỗ trợ/kháng cự H4 gần nhất và TP2 bỏ các đáy/đỉnh đã bị nến H4 đóng xuyên qua (`standing_levels_only`, 25/12/2026, DOGE #68: replay trung tính, [`docs/research/sweep-broken-levels.md`](./docs/research/sweep-broken-levels.md)); pool, lần quét, râu, mức CHoCH, mức cản gần do scorecard in, `reasons` không ghi giá. CHoCH ≥ 5 nến bỏ ngày 22/12/2026, thay bằng điểm cộng FVG ≥ 0.5 ATR (`review.displacement_fvg`,
`toolkit/liquidity.py::leg_fvg`, không phải chỗ đặt lệnh chờ). Nhiều cú quét cùng CHoCH: `toolkit/sweep.py::pick_setup` lấy cú qua được nhiều `checks` nhất. Loại pool lưu ở `zone_type` (`pool_day`/`pool_week`/`pool_swing`), xem kết quả ở `by_zone_type`. Pool H4 đối diện cách < `conf_room_r` (0.5R): −0.10 `confidence` + dòng ⚠️, vẫn gửi. **CHoCH sớm** (`choch_break_atr`, 24/12/2026, trader yêu cầu sau TRUMP #59): swing M15 tính theo
thân nến, lấy swing mới nhất kể cả sau cú quét, nến đóng qua ≥ 0.1 ATR, và từ 30/12/2026 râu nến đó phải vượt râu của swing (`choch_break_wick`, trader yêu cầu sau STRK #102; cùng lúc: râu từ chối của nến quét < `min_wick_ratio` 33% chiều dài nến thì có ⚠️ "dễ là sắp breakout" và không có ⭐, vẫn gửi, [`docs/research/sweep-rejection.md`](./docs/research/sweep-rejection.md)); sớm hơn luật cũ ~30 phút nhưng gấp đôi số setup, R/lệnh không
hơn ([`docs/research/choch-body.md`](./docs/research/choch-body.md)); SL/TP không đổi. Dòng gợi ý chờ giá hồi về đã bỏ. **Đỉnh/đáy cũ D1** (`review.d1_level`, `d1_swing`,
`d1_near_atr`): dòng ✅ đã quét tới / ⚠️ chưa tới + H4 ngược lệnh, và đuôi `+at_d1`/`+off_d1` của `zone_type`; chỉ là fact, không chặn, lỗi tải D1 thì
không có dòng ([`docs/research/sweep-d1-level.md`](./docs/research/sweep-d1-level.md)). Các yếu tố SMC/ICT khác đo rồi, không giúp:
[`docs/research/sweep-smc.md`](./docs/research/sweep-smc.md). Replay A/B: `scripts/research/review_replay.py`, kết quả ở
[`docs/research/strategies-review-replay.md`](./docs/research/strategies-review-replay.md).
trend-pullback còn có `review.ob_fib` (`toolkit/market.py::ob_fib`, config `setup_geometry.fib_*`): vùng
đã chạm ở Fibo nào của sóng đẩy 48 nến H1; `in_zone` = chồng lên 0.5–0.618. **Chỉ là fact + nhãn** (dòng
"✅ OB ở vùng Fibo đẹp" / "➖ Hồi nông/sâu"), `local_run` tự gắn `fib_zone` vào signal/shadow như `scorecard` — lưu DB, Sheet có cột
`fib_zone` + dòng Summary `Fibo ✓`/`Fibo ✗` + nhóm `fib_zone` ở Shadow Summary, `GET /stats` có
`by_fib_zone`. Đang forward test, chưa thành luật: [`docs/research/trend-fib.md`](./docs/research/trend-fib.md).
**Nhãn PoC** (`review.poc`, `toolkit/setup_zones.py::impulse_poc`, config `setup_geometry.poc_*`, 28/12/2026): mức giá nhiều volume nhất của chính sóng đẩy đó, tính từ nến
M15. `at_poc` = nến xác nhận hoặc nến trước chạm tới (≤ 0.25 ATR) và entry vượt PoC ≤ `max_entry_to_zone_atr`. Cùng đường đi với `fib_zone`: `local_run` gắn `poc_zone`, DB, cột Sheet
`poc_zone`, `PoC ✓`/`PoC ✗`, `by_poc_zone`; dòng "✅ PoC: trùng …" / "➖ PoC: không trùng"; ảnh chart có đường PoC tím, vẽ từ đầu sóng đẩy. **Không chặn, không vào `checks`**; từ 29/12/2026 là một điều kiện của ⭐ (`high_q.poc`, trader yêu cầu); lỗi tải M15 thì không có nhãn và không có ⭐. Replay:
trùng PoC +0.044R, không trùng −0.081R ([`docs/research/trend-poc.md`](./docs/research/trend-poc.md)).

**Kiểm D1** (`toolkit/htf_zones.py::d1_zone_facts`, config `d1_zones`; 21/12/2026, từ 8 lệnh LONG thua ID 40–47 khi BTC D1 giảm sâu): fact "D1 ngược chiều lệnh" (đóng dưới EMA50 D1, hoặc LH+LL) + entry trong/gần vùng D1 mạnh (LH gần nhất, đáy cũ đã bị phá, EMA50 D1) = `blocked`. Cả trend-pullback (`review.d1_zone`) và breakout-volume (`breakout.d1_zone`, entry = giá live) mang fact này kèm `checks.clear_of_d1_zone` (check cuối; shadow `d1_zone`), nhưng công tắc `method.methods.<tên>.d1_zone_check` **TẮT** cho cả hai: replay 2 năm cho thấy chặn làm mất R (trend −159R → −197R, breakout +656R → +553R). Fact vẫn còn: scorecard Telegram có dòng D1 (`✅ D1 cùng chiều lệnh` / `✅ D1 đang hồi...` / `➖ Không đủ dữ liệu D1`) và `❗ Giá đang ở vùng cản D1, D1 ngược chiều` khi `blocked` — trader quyết định. Check không tính vào ⭐. Nếu bật công tắc: build lại container service trước (SkipReason mới `d1_zone`, không thì `POST /shadow-setups` trả 422). Lỗi tải D1 → không có D1 → không bao giờ chặn. [`docs/research/d1-zone.md`](./docs/research/d1-zone.md).

**Tin "theo dõi"** (`scripts/watch.py`, cron riêng `trend_watch.cron` qua `deploy/run_watch.sh`, khoá `.watch.lock`, log
`watch.log`; 22/12/2026, từ STRK): mẫu nến đảo chiều H1 tại OB/breaker H4 khi giá **chưa** đóng qua EMA50 H1 — sớm hơn luật vào
lệnh của trend-pullback. Chỉ code (`toolkit/watch.py::facts`), không LLM, **không phải tín hiệu**: không entry/SL/TP, không qua
`POST /signals`, không chiếm trần, không vào DB/`GET /stats`, Reviewer không chấm. Nới một điều kiện so với luật: nến H4 được đóng
dưới EMA20 H4 (`allow_htf_pullback`). Mỗi coin + hướng 1 tin / `dedupe_hours` (nhớ trong `.watch_sent.json`, chỉ ghi khi gửi được),
nhiều coin gộp 1 tin. ~2 tin/ngày; vào lệnh ngay theo mọi tin này lỗ ~0.08R/lệnh khi replay
([`docs/research/trend-ema50.md`](./docs/research/trend-ema50.md)). Thử: `uv run python -m scripts.watch --dry-run`.
Loại thứ hai (`trend_watch.pullback_break`, 27/12/2026): nến H1 đầu tiên đóng vượt **thân** của đỉnh hồi (SHORT: đáy hồi) gần nhất, đủ mọi điều kiện
vào lệnh trừ mẫu nến (không xét funding/OI) — có mẫu nến thì đó là việc của tín hiệu, không gửi tin này. ~0.3–0.6 tin/ngày, nhớ riêng với loại đầu
(khoá `|break`). Mọi tin THEO DÕI (cả của breakout-volume) có nút mở coin trên Binance.

**Tin THEO DÕI của method shadow** (`method.methods.<tên>.shadow_watch`, 26/12/2026; breakout-volume **tắt** từ 31/12/2026, trader duyệt; còn daily-breakout): method ở `mode: shadow` mà bật cờ này thì mỗi shadow
`method_shadow_mode` **mới được lưu** gửi 1 tin (`service/telegram.py::format_watch_note`), không entry/SL/TP, chỉ có nút mở Binance, không lời của agent. Nút 👻 View Shadow (31/12/2026, `service/shadow_view.py`, `w:<id>:show`; mọi tin THEO DÕI có shadow, không có ở tin của `scripts/watch.py`) mới hiện entry/SL/mốc, R hiện tại hoặc kết quả của shadow đó; chỉ xem. Thân tin
= `watch_note` của snapshot cuối (`toolkit/scorecard.py::breakout_watch`), `local_run` tự gắn như `scorecard`. Gửi lỗi chỉ ghi log; không báo khi đóng.

**Thêm một chiến lược**: (1) `.claude/skills/<tên>/SKILL.md`; (2) module toolkit có 2 hàm trên và `computed_setup`;
(3) 1 dòng `Strategy(...)` trong `toolkit/strategies.py`; (4) `method.methods.<tên>` trong config
(có `cron`); (5) trên VPS chạy lại `deploy/provision.sh` để sinh cron. Test
`tests/test_strategies.py` bắt method có config mà thiếu code.

Các candidate được phân tích **song song** (`agent.max_parallel` thread, mỗi thread 1 instance ccxt
riêng; log từng candidate in thành 1 khối khi xong). Mỗi request OpenRouter có timeout
`agent.request_timeout_seconds` + `agent.max_retries`. Lỗi 1 candidate (timeout/5xx) được cô lập. Riêng `openai.RateLimitError` (429)
thì đặt cờ dừng: candidate chưa bắt đầu bị bỏ, candidate đang chạy dừng trước lượt gọi LLM kế,
alert đúng 1 lần — vì đó là trần theo ngày.

## Setup

```bash
uv venv --python 3.12 && uv sync
cp .env.example .env    # secret: TELEGRAM_*, SIGNAL_API_TOKEN, DATABASE_URL, OPENROUTER_API_KEY, GOOGLE_SERVICE_ACCOUNT_JSON
docker compose -f service/docker-compose.yml up -d --build
```

Deploy lên EC2 (service + agent loop chạy chung 1 máy, qua `localhost`): `deploy/provision.sh` +
`deploy/README.md`. Script cài các cron trong `/etc/cron.d/crypto-futures-signal`:
- tracker mỗi 5' (`*/5`), exec vào container, bọc `flock` trong container (lượt trước chưa xong thì bỏ qua, im lặng)
- real_tracker mỗi phút — exec vào container, khoá riêng, log `real_tracker.log`; không có lệnh real nào thì thoát ngay
- Google Sheet `8,38 * * * *` — exec vào container chạy `python -m service.sheets_sync`, chỉ đọc DB; tracker và
  agent không ghi Sheet
- reviewer `reviewer.cron` (`*/5`) — `deploy/run_review.sh`, khoá riêng, không chặn agent
- tin theo dõi `trend_watch.cron` (`:06` mỗi giờ) — `deploy/run_watch.sh`, khoá riêng
- monitor `20 1 * * *` (8h20 sáng giờ VN, 1 lần/ngày) — `scripts/monitor.py` chạy trên host (không trong container): báo
  Telegram tình trạng service/container, ổ đĩa/RAM/CPU, độ mới + lỗi của các cron khác (đọc
  `agent_run.log`/`tracker.log`), số kết luận agent trong 24h (`GET /agent-runs`), hạn mức key +
  số dư credits OpenRouter. Telegram chỉ nhận cảnh báo + 1 dòng tóm tắt (`format_brief`), danh sách đủ ở `monitor.log`. Chỉ đọc, không tự sửa gì. Ngưỡng ở `monitor` trong config
  (`notify: always|problems`). Thử: `uv run python -m scripts.monitor --dry-run`.
- agent: mỗi method một dòng `deploy/run_agent.sh --method <tên>` (bọc `uv run python -m
  scripts.local_run` bằng `flock` — lượt trước chưa xong thì lượt sau tự bỏ qua), lịch lấy từ
  `method.methods.<tên>.cron` (`scripts/deploy_cron.py`): trend-pullback `:02` mỗi giờ,
  liquidity-sweep `1,16,31,46`, breakout-volume `:04` mỗi giờ, daily-breakout `8 0 * * *`, wave-pullback `:09` mỗi giờ (monitor so với lượt đáng lẽ phải chạy gần nhất theo cron). Đổi lịch/khung giờ = sửa config rồi chạy lại `provision.sh`.

`service.base_url` trong `config/config.yaml` trỏ `http://localhost:8000` theo đúng kiến trúc này —
chỉ đổi sang domain thật khi làm dashboard public (Caddy + TLS, chưa xây).

## Commands

```bash
# Deterministic — không tốn tiền AI
uv run pytest
uv run python -m toolkit.screener                       # candidates hiện tại
uv run python -m toolkit.market snapshot BTC/USDT:USDT  # fact dạng JSON
uv run python -m toolkit.sweep screen                   # candidates liquidity-sweep
uv run python -m toolkit.sweep snapshot ETH/USDT:USDT   # fact liquidity-sweep
uv run python -m toolkit.breakout screen                # candidates breakout-volume
uv run python -m toolkit.breakout snapshot ETH/USDT:USDT  # fact breakout-volume
uv run python -m toolkit.daily_breakout screen          # daily-breakout; có cả `snapshot <symbol>`
uv run python -m toolkit.wave screen                    # wave-pullback; có cả `snapshot <symbol>`
uv run python -m scripts.research.liquidity_sweep core  # replay (cần data/research/)
uv run python -m service.tracker     # chạy 1 lần (local, cần DATABASE_URL đã export trong shell)
uv run python -m service.real_tracker  # như trên, cho lệnh real
uv run python -m service.costs --dry-run  # net_r cho signal đã đóng chưa có
# KHÔNG chạy bot.main ở máy cá nhân bằng token của server: một token chỉ một tiến trình được đọc
# Trên VPS thật: KHÔNG chạy `uv run` trần ngoài container — service/app.py và
# docker-compose.yml trỏ DATABASE_URL vào /app/data/signals.db bên trong volume,
# còn .env không tự được load bởi tracker/service (không gọi load_dotenv() —
# khác với scripts/local_run.py, vốn là script local nên có gọi) —
# chạy trần sẽ KeyError hoặc mở nhầm 1 DB rỗng khác, nhìn như chạy ổn nhưng không
# đóng signal nào. Phải exec vào đúng container đang chạy, để kế thừa đúng env:
#   */5 * * * * docker compose -f /path/to/repo/service/docker-compose.yml \
#     exec -T app uv run python -m service.tracker >> /path/to/repo/tracker.log 2>&1

# Agent (gọi LLM thật qua OpenRouter — tốn credit)
uv run python -m scripts.local_run <symbol> --dry-run   # 1 symbol, không POST thật
uv run python -m scripts.local_run <symbol>              # 1 symbol, POST thật lên service
uv run python -m scripts.local_run --dry-run             # bỏ trống symbol -> chạy toolkit.screener
uv run python -m scripts.local_run                        # đúng lệnh cron chạy trên VPS
uv run python -m scripts.local_run --method liquidity-sweep --dry-run   # method khác

# Tắt tạm agent + tracker trên VPS (service vẫn chạy)
sudo rm /etc/cron.d/crypto-futures-signal               # bật lại: chạy lại deploy/provision.sh
```

Endpoint của service (đều yêu cầu `Authorization: Bearer <SIGNAL_API_TOKEN>` trừ `/health`):
`POST /signals` (nhận signal, agent gọi), `POST /shadow-setups` (setup bị bỏ, chỉ để chấm
điểm), `GET /signals` (danh sách signal đang mở),
`GET /stats` (winrate/RR trung bình/breakdown theo method — **đây là chỗ agent đọc lại hiệu
quả quá khứ**, không phải qua Google Sheet; lọc được theo `method`/`symbol`/`direction` để hỏi
đúng setup đang xét, kèm `recent_outcomes` để thấy pattern gần đây), `POST /agent-runs` (agent
tự báo khi kết luận không có setup — nhánh duy nhất service không tự thấy được qua
`POST /signals`), `GET /agent-runs` (lịch sử kết luận gần đây — agent đọc qua tool
`get_agent_run_history` trước khi quyết định, để không lặp lại một setup vừa bị từ chối). Chi
tiết đầy đủ request/response, mã lỗi guardrail
(`rr_below_min`, `invalid_sl_side`, `duplicate_recent_signal`...), và status code: xem
[`docs/api.md`](./docs/api.md).

Bảng `agent_runs` (SQLite, trong `signals.db`) có 1 dòng mỗi lần service thực sự thấy một kết
luận: `ACCEPTED`/`REJECTED` service tự ghi bên trong `POST /signals`, `NO_SETUP` agent tự báo qua
`POST /agent-runs`. Không phải mọi lần gọi `POST /signals` đều sinh dòng — `200 duplicate` (trùng
`candle_ts`) và `503 live_price_unavailable` thì không. Hiện **chỉ xem được thủ công**, image
`python:3.12-slim` không có sẵn `sqlite3` CLI nên dùng module `sqlite3` của Python thay vì
`docker exec ... sqlite3`:
```bash
docker compose -f service/docker-compose.yml exec -T app python3 -c \
  "import sqlite3; print(sqlite3.connect('/app/data/signals.db').execute('SELECT outcome, symbol, errors, signal_id FROM agent_runs').fetchall())"
```
Đọc lại được qua `GET /agent-runs` (lọc `method`/`symbol`, `limit`, mới nhất trước) —
`scripts/local_run.py` cho agent gọi qua tool `get_agent_run_history` trước khi kết luận, để
không đề xuất lại một setup vừa bị `REJECTED` vì lý do chưa khắc phục. Chưa dùng để tính lại
`confidence` bằng số — agent chỉ đọc nguyên văn lịch sử, tự diễn giải.

## Mọi thứ đều config — không hardcode

`config/config.yaml` là nguồn sự thật cho **mọi** tham số, dùng chung bởi `toolkit/`, `service/`
và `scripts/local_run.py`.

| Muốn đổi | Sửa ở |
|---|---|
| Danh sách cặp trade | `universe` — `mode`, `limit`, `include`, `exclude`, `underlying_types` (`[COIN]`: loại perp cổ phiếu/hàng hoá/FX của Binance theo `underlyingType`), `min_depth_usd`/`depth_band_pct` (lệnh chờ ±2% quanh giá, phía mỏng hơn ≥ $300k — loại coin rác/wash-trade; đọc order book lần lượt theo volume tới khi đủ `limit`), `min_listing_days` (90). `include` bỏ qua mọi bộ lọc |
| Công thức SL/RR tính sẵn | `setup_geometry` — `leg_lookback_bars`, `sl_buffer_atr`, `htf_level_swing_lookback`. Điều kiện vào lệnh `trend-pullback` (20/12/2026, `review.checks`, `toolkit/setup_zones.py`): giá LTF đóng đúng phía EMA50 LTF (EMA20 LTF không còn là điều kiện, cả ở screener — `max_distance_to_ema_atr` đo tới EMA50); nhịp hồi ≥ `min_pullback_bars` nến LTF; nến xác nhận hoặc nến trước nó chạm một **vùng setup** (`setup_geometry.setup_zone`, `zone_reaction_bars`): order block H1/H4 hợp lệ (`order_block_touch`, `toolkit/order_blocks.py`, `order_block_*`; `BlockRules`: thân ≥ 0.3 ATR, cao ≤ 1.5 ATR hiện tại, tuổi tính từ chính nến OB, breaker phải đóng vượt ≥ 0.3 ATR, đỉnh/đáy xu hướng cách mép vùng ≥ 1 ATR LTF), đỉnh/đáy sóng trước bị sóng đẩy đóng vượt rõ (`prior_high_*`), hoặc EMA50 LTF (`ema_touch_tol_atr`); nhịp hồi sâu ≥ Fibo `min_pullback_fib` (0.382) của sóng đẩy (`pullback_fib`); **nến xác nhận** (`review.confirmation`) đủ cả mẫu nến (nhấn chìm, kể cả cách ≤ `engulf_max_pause` = 2 nến nghỉ thân nhỏ (27/12/2026, từ PUMP; 0 = tắt; `zone_type` thêm đuôi `+after_pause`, tin thêm dòng ⏳ chờ hồi về 38–50% nến xác nhận, entry vẫn là giá live; [`docs/research/pause-engulf.md`](./docs/research/pause-engulf.md)) / sao mai, sao hôm / pinbar `pin_wick_*`) + volume ≥ `reaction_volume`× + đóng qua EMA50; entry cách vùng ≤ `max_entry_to_zone_atr`. Thiếu thì shadow `pullback_too_young`/`no_setup_zone`/`shallow_pullback`/`no_confirmation`/`far_from_zone`. High-Q cần `confluence` ≥ 2 (số vùng trùng nhau, +1 nếu trong Fibo 0.5–0.618). `zone_type` (vd `order_block+ema50`) được `local_run` gắn vào signal/shadow như `fib_zone` — DB, Sheet, `GET /stats` `by_zone_type`. `stop_entry` (đỉnh/đáy nến phản ứng, hiệu lực
`stop_entry_valid_bars` nến) chỉ là gợi ý "vào thận trọng" trong `reasons` (`null` khi giá đã vượt). **Entry = giá live (giữa bid/ask) lúc snapshot** (25/12/2026, từ ENA 23/12 bị `price_drift_exceeded`), SL/TP/RR/khoảng cách vùng tính theo giá đó, `near_zone` còn đòi giá live đúng phía EMA50 LTF, agent gọi lại snapshot ngay trước khi gửi; nến xác nhận và vùng vẫn xét trên nến đã đóng; replay (`now`) vẫn vào ở giá đóng
([`docs/research/trend-confirmation.md`](./docs/research/trend-confirmation.md)). Chọn bằng replay cơ học: [`docs/research/sl-geometry.md`](./docs/research/sl-geometry.md) (script `scripts/research/sl_geometry.py`) |
| Cặp khung giờ | `method.methods.<tên>.timeframes` → preset (`swing` H4–H1, `intraday` H1–M15, `scalp` M15–M5, `position` D1–H4, `sweep` H4–H1–M15, `daily` D1); `timeframes.active` chỉ là mặc định khi method không khai. Đổi khung thì đổi luôn `cron` của method đó và cân nhắc `expire_after_bars` (tính theo số nến LTF), rồi chạy lại `provision.sh`. |
| Phương pháp trade | `method.methods.<tên>` (`mode`, `timeframes`, `cron`, `max_candidates_per_run`, `expire_after_bars`, `max_active`) + code ở `toolkit/strategies.py`; `method.active` = method chạy khi `local_run` không có `--method` |
| Fact của liquidity-sweep | `liquidity` — swing pool, tuổi pool, độ sâu râu tối đa, cửa sổ CHoCH, buffer SL |
| Luật của daily-breakout | `daily_breakout` — `symbols`, `break_ratio`, `min_rel_volume`, `sl_pct`, `tp_r`, `max_delay_minutes` |
| Luật của wave-pullback | `wave` — `symbols`, EMA, `min_delta`, `min_volume`, `max_d1_adx`, `leg_depth`, vùng, `min_zones`, mẫu nến (⭐), SL; cách dời SL ở `method.methods.wave-pullback.management` |
| Khối "Bối cảnh" trong tin | `context` (`volume_days`, `d1_ema`, `market_coins`, `market_with`, `funding_apr_max`, `oi_flat_pct`) |
| Quản lý lệnh / RR riêng của method | `method.methods.<tên>.management` (`partials_two_tp`, `partials_one_tp`, `tp1_bank_r`, `one_tp_runner`, `lock_at_r`, `lock_stop_r`, `lock_only_before_first_target`, `trail` (`ltf_swing`: sau lần chốt đầu \| `distance`: từ lúc vào, cách `trail_r`), `invalidation_bars`), `min_rr`/`min_rr_tp2` (chỉ được chặt hơn `risk.*`) |
| Lệnh tự nhập `/vao` | `real.manual` (`draft_hours`, `pending_hours`, `drift_warn_r`, `management`) |
| Lệnh real | `real` (`enabled`, `pending_hours`, `max_edit_distance_pct`, `max_tp_distance_pct`, `trail_notify_r`), `method.methods.<tên>.real_pending_hours`. `enabled: false` = không nút, không tracker real, phần phát tín hiệu như cũ |
| Phí để tính `net_r` | `costs` — `maker_pct`, `taker_pct` |
| Tin "theo dõi" của trend-pullback | `trend_watch` — `enabled`, `cron`, `zones` (`htf_order_block`/`any`), `allow_htf_pullback`, `pullback_break`, `dedupe_hours` |
| Kiểm vùng D1 | `d1_zones` (`bars`, `swing`, `lookback_days`, `below_tol_atr`, `above_tol_atr`, `zone_types`, `counter_trend`); `method.methods.<tên>.d1_zone_check` (hiện `false` cả hai method: chỉ fact + dòng ❗ trên Telegram, không chặn) |
| Lọc chung + ngưỡng của bản rà soát | `filters` (ATR% H1, phiên UTC+7, funding/OI); `setup_geometry` (`min_ob_score`, `min_reaction_count`, `sl_regime`, `tp1_r`, `tp2_min_r`, `one_tp_r`, `two_tp_min_rr1`, `high_q_*`); `liquidity` (`period_pools`, `sl_min_atr`, `tp1_r`, `min_*`, `conf_*`, `high_q_*`); `screener.min_htf_ema_gap_atr`/`max_close_to_htf_ema_atr` |
| Tỷ lệ RR và guardrail | `risk` — `min_rr` (TP1 hoặc TP duy nhất), `min_rr_tp2` (từ TP2), `max_rr`; toolkit chọn sẵn TP theo luật này (`setup_geometry.tp_plan`; đỉnh/đáy nơi nhịp hồi bắt đầu thành TP1 nếu ≥ `min_rr`, gần hơn TP1 cũ và còn TP2 phía sau), `validate.py` kiểm lại; `max_price_drift_atr` (ngưỡng lệch chính, theo ATR LTF do service tự tính), `max_price_drift_pct` (trần cứng %) |
| Độ chặt của bộ lọc / chi phí | `screener`, `method.max_candidates_per_run` |
| Lọc trước khi gọi model | `agent.prefilter` |
| Desk: chặn lệnh ra dồn, trần tuần | `desk` (`enabled`, `max_same_direction`, `window_minutes`, `max_per_week`) |
| Song song / timeout của agent | `agent.max_parallel` (riêng từng method: `method.methods.<tên>.max_parallel`; wave-pullback = 1 để setup có ⭐ và delta cao tới Desk trước), `agent.request_timeout_seconds`, `agent.max_retries` |
| Model/provider của agent | `agent.model` — chuỗi OpenRouter tự do (`vendor/model[:free]`, xem openrouter.ai/models); đổi provider (kể cả sang/từ Claude) chỉ cần đổi dòng này, không đổi code. `agent.fallback_models`: OpenRouter tự chuyển sang khi model chính lỗi/429/timeout. Model **thực sự trả lời** (lấy từ response, không phải do LLM khai) được lưu ở cột `model` của `signals`/`shadow_signals`/`agent_runs`; `GET /stats` có `by_model` |
| Độ mịn khi tracker xét chạm SL/TP | `signals.tracker_timeframe` (mặc định `15m`) — nến càng to càng dễ gặp 1 nến chạm cả SL lẫn TP (tính là thua) |
| Lãi tối thiểu để tính là WIN | `signals.min_win_r` (0.5R; từ mức này trở xuống, chưa âm, là HÒA) |
| Trần số dòng hiển thị trên Google Sheet | `sheets.max_rows` (mặc định 500) — DB vẫn giữ full lịch sử, chỉ Sheet bị cắt để tránh phình vô hạn |

Secret **không bao giờ** nằm trong YAML, chỉ nằm trong `.env`. Không đặt key vào system prompt hay
message gửi model — nó sẽ rời khỏi máy và nằm trong log của provider.
`scripts/local_run.py` cần `OPENROUTER_API_KEY` trong `.env` (tự load qua `python-dotenv`, không
cần `export` tay).

**Agent không đọc tin tức** — đã chủ động bỏ (không có `web_search`, không có config `news`).
Phương pháp chỉ dựa trên fact thị trường từ toolkit. Memory hiện chỉ là lịch sử có cấu trúc
(`/stats` + `agent_runs`: outcome/errors/summary); **chưa** có nhật ký định tính kiểu "bài học rút ra".

`agent.per_session_budget_usd`/`schedule_timezone`/`schedule_offset_minutes` là field còn sót từ
hướng Managed Agents, **không code nào đọc** — `schedule_offset_minutes: 2` chỉ khớp tay với phút
`:02` của cron agent.

**Free-tier OpenRouter dễ dính `429 free-models-per-day`** (gặp thật trong production — giới hạn
request/ngày cho model `:free`, không phải lỗi thoáng qua). `run()` tự kiểm tra quota qua
`scripts/openrouter_usage.py::check_openrouter_usage` (gọi `GET /api/v1/key`) **trước** khi chạy
screener: hết hẳn (`remaining <= 0`) → bắn alert Telegram rồi bỏ qua cả lượt chạy; còn ít
(`<= FREE_QUOTA_WARN_THRESHOLD`) → bắn alert cảnh báo nhưng vẫn chạy tiếp. Nếu dính 429 ngay giữa
vòng lặp candidate (quota vừa hết đúng lúc đó), `run()` bắt riêng `openai.RateLimitError` → bắn
alert + `break` hẳn (không `continue` sang candidate kế — khác hẳn lỗi khác như timeout/5xx, vì
đây là trần theo ngày nên mọi candidate còn lại chắc chắn cũng 429).

## Phương pháp trading là Skill, không phải code

Phương pháp sống trong `.claude/skills/<tên>/SKILL.md`, **viết bằng lời như dạy cho một trader**,
không dịch thành `if ema50 > ema200`. `scripts/local_run.py::_build_system_prompt` đọc nguyên văn
file này vào system prompt mỗi lần phân tích 1 symbol. SKILL.md gọi hành động bằng tên chung
(`snapshot <symbol>`, `fetch_ohlcv`, `GET /stats`...) — prompt có bảng map sang tool thật; thêm
tool mới thì nhớ cập nhật bảng đó.

Thêm phương pháp mới: xem "Thêm một chiến lược" ở trên. Mỗi skill phải nêu rõ:
**khi nào KHÔNG dùng được**, cách đọc HTF, vùng entry, cách chấm confluence, cách đặt SL/TP, và
danh sách thông tin bắt buộc phải có trong tín hiệu.

Vì commit được vào repo là sửa được hành vi agent (VPS `git pull` rồi chạy), repo này **để
private và không merge PR từ ngoài**.

## Quy tắc không được vi phạm

1. **Guardrail nằm ở `service/validate.py`, không nằm trong prompt.** Mọi ràng buộc kiểm chứng được
   (RR, phía của SL, độ lệch giá, dedupe, trần số lệnh) phải được enforce server-side. Prompt có thể
   bị hallucinate; `validate.py` thì không.
2. **Telegram chỉ bắn tín hiệu sau khi validate pass.** Không có đường tắt nào từ agent thẳng tới Telegram. Chiều ngược lại, bot chỉ nhận
   lệnh từ `TELEGRAM_OWNER_ID` và chỉ sửa được `real_trades`; tin về lệnh real do service tạo, không có text của agent. (Tin "theo dõi" và monitor
   do code tạo, không có text của agent, không có entry/SL/TP.)
3. **`toolkit/` chỉ trả fact, không ra quyết định.** Nếu đang viết `if` để quyết định có vào lệnh
   hay không trong `toolkit/`, nghĩa là logic đó thuộc về `SKILL.md`. Ngoại lệ duy nhất là
   `screener.py` — bộ lọc thô để tiết kiệm tiền, và nó chỉ được loại bỏ, không được kết luận.
4. **Luôn dùng "nến đã đóng gần nhất" theo timestamp** cho mọi thứ **ra quyết định** (screener,
   snapshot, agent). Cron có thể trễ, không bao giờ giả định "bây giờ là đúng lúc nến đóng".
   Ngoại lệ duy nhất: `service/tracker.py` xét chạm SL/TP trên nến `signals.tracker_timeframe`
   **kể cả nến đang chạy** (`fetch_ohlcv(..., include_open=True)`) — nó chỉ ghi nhận một lần chạm
   đã xảy ra (high/low chỉ nới ra, không co lại), không quyết định gì. Nến chứa lúc ra tín hiệu chỉ tính từ phút kế tiếp (nến 1m, `_since_signal`): giá trước đó không thuộc về lệnh. Hết hạn vẫn đếm nến LTF đã đóng.
5. **Indicator tự implement** trong `toolkit/indicators.py`; không thêm `pandas-ta` (0.3.14b vỡ với
   numpy≥2). Mỗi hàm có test với chuỗi giá biết trước.
6. **Không thêm code đặt order**, không thêm API key có quyền trade.

## Config field chưa triển khai (đọc trước khi đổi các giá trị này)

3 config field sau bị `load_config()` chặn nếu đặt khác giá trị mặc định, vì chưa có code
triển khai hành vi thay thế — đừng tự nới `service/validate.py`/`shared/config.py` để "sửa" chúng:
`screener.require_htf_trend` phải là `true`, `universe.mode` phải là `top_volume`,
`risk.require_sl_side_check` phải là `true`. Đặt khác đi sẽ raise `ConfigError` rõ ràng ngay
lúc load, không im lặng bỏ qua.

`signals.max_active_per_symbol`/`max_active_total` vẫn là trần cứng: `service/tracker.py` (chạy
qua cron, xem mục Commands) tự đóng signal khi chạm SL/TP hoặc hết hạn theo `expire_after_bars`,
nên các trần này tự giải phóng theo thời gian — không cần xóa thủ công trong DB nữa.

## Setup Google Sheet (việc thủ công, không tự động hoá được)

Để bật đồng bộ Sheet (`sheets.enabled: true` trong `config.yaml`):
1. Tạo một Google Cloud service account, tải file JSON key.
2. Dán nội dung JSON đó (một dòng) vào `GOOGLE_SERVICE_ACCOUNT_JSON` trong `.env`.
3. Tạo một Google Sheet, share quyền **Editor** cho email của service account (dạng
   `...@...iam.gserviceaccount.com`, có trong file JSON).
4. Lấy `spreadsheet_id` từ URL của Sheet (`.../d/<ĐÂY>/edit`), điền vào `config/config.yaml`.

Sheet chỉ được `service/sheets_sync.py::sync_all` ghi một chiều (cron riêng, mỗi 30') — agent không bao giờ có
credential này.

**Trình bày** (31/12/2026): `service/sheet_layout.py` (cột, định dạng số, màu; mỗi tab ghi bằng **một** `batch_update` nên lỗi giữa chừng không để lại tab trống), `service/sheet_labels.py` (mã trong DB → chữ tiếng Việt; thêm `SkipReason`
thì thêm chữ ở đây, có test), `service/sheets_sync.py` (nội dung). Mỗi lượt ghi thay hết định dạng, bảng (Table) và quy tắc màu làm tay; chỉ giữ **cột trader ẩn** (theo tên cột, không theo vị trí) và **bộ lọc**. Danh sách xếp lệnh mới nhất lên
đầu, giờ là ngày thật (giờ VN), màu chỉ ở ô trạng thái; bảng tổng kết mỗi nhóm một dòng, `Đã đóng` = thắng + thua + hoà (khác `closed` của `GET /stats`, không tính hoà). Mã gốc của `skip_reason`/`zone_type` ở cột `Mã` của `Shadow Summary`.
Các chỗ khác trong file này gọi cột Sheet theo tên trong DB.

Tab trên Sheet: `Signals` + `Summary` (signal thật), `Real` + `Real Summary` (lệnh real, chỉ có khi đã có ít nhất một lệnh), `Weekly` (mỗi tuần T2–CN giờ UTC+7 một dòng, lệnh tính vào tuần nó **đóng**: số lệnh mới/đã đóng, thắng/thua/hoà/hết hạn, winrate, tổng R, lãi/lỗ USD, R theo từng method — `service/stats.py::weekly_stats`, không có trong `GET /stats` để không làm dài kết quả tool của agent), `Shadow` + `Shadow Summary` (shadow setup —
`Shadow Summary` có 1 dòng cho tổng, mỗi `skip_reason`, mỗi mã lỗi guardrail: winrate/expectancy
để quyết định quy tắc nào trong SKILL.md quá chặt). Lệnh mở đã chốt từng phần hiện status
`Đang mở · <nhãn mức chốt>` (`TP1`, `2.5R`, `3R`...), đã chạm mức khoá mà chưa chốt hiện
`Đang mở · SL entry` / `Đang mở · SL +0.15R` (màu vàng) — chỉ hiển thị, DB vẫn `ACTIVE`. Cột
`quality_tier`, `close_reason` trên cả `Signals` và `Shadow`. Tab chưa có thì tự tạo; sync shadow nằm trong
`try` riêng, lỗi không ảnh hưởng tab signal thật.

## Về backtest

Có replay **cơ học** ở `scripts/research/` (chỉ code, không gọi model; cần `data/research/`, không có trong git), kết quả ở `docs/research/`: dùng để so
hai cách đặt luật với nhau. Chưa có replay của **agent**, và nếu làm thì nó không chứng minh được phương pháp có lãi: model đã đọc lịch sử crypto
tới cutoff của nó, nên có thể đã biết giá chạy đi đâu. Thước đo thật là **forward paper test** —
cho chạy live, ghi tín hiệu, không bỏ tiền, đọc winrate sau vài tuần. Khi số liệu xấu, sửa `SKILL.md`,
đừng nới `risk` guardrail.

## Ghi chú

Symbol dùng format ccxt Binance USDT-M perpetual: `BTC/USDT:USDT`.
`risk.risk_per_trade_usd` (mặc định $20): 1R = số tiền này. Hệ thống tự tính volume gợi ý theo
2 đơn vị — số coin (`risk_per_trade_usd / |entry - stop_loss|`) và USDT notional (số coin đó ×
`entry`) — hiện trong tin Telegram, `GET /signals` (`suggested_volume`/`suggested_volume_usdt`),
và Google Sheet. Chỉ là tham khảo, không theo lot-size/step-size của sàn, hệ thống không vào lệnh.
