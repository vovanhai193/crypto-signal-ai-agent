# Plan triển khai: SKILL.md cho trend-pullback

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.
>
> **Lưu ý về hình dạng plan này:** plan chỉ có 1 Task và không có code. Deliverable là một playbook dạng văn xuôi (`.claude/skills/trend-pullback/SKILL.md`) mà AI agent đọc và làm theo — trong kiến trúc dự án này, chính file đó **là** phần triển khai của phương pháp (CLAUDE.md: "Phương pháp trading là Skill, không phải code"). Không có vòng RED/GREEN; mỗi bước viết một phần theo nội dung đã chốt trong plan, và việc "hoàn thành Task" được xác nhận bằng một checklist nội dung, không phải bằng `pytest`.

**Mục tiêu:** Thay stub của Phase 0 tại `.claude/skills/trend-pullback/SKILL.md` bằng playbook thật: một phương pháp thuận xu hướng, vào lệnh tại nhịp hồi, mà AI agent có thể làm theo chỉ bằng các fact đã có sẵn trong snapshot của `toolkit/market.py`, và cho ra output khớp đúng `SignalPayload` trong `shared/schemas.py`.

**Kiến trúc:** Một file markdown, viết chung theo **vai trò** HTF/LTF (không bao giờ gọi tên khung giờ cụ thể), để chạy được không đổi trên mọi preset trong `timeframes.presets`. Có một cổng điều kiện bắt buộc (hướng trend HTF qua thứ tự EMA, vùng hồi LTF nằm giữa EMA20–EMA50, một nến xác nhận) quyết định có setup hay không; danh sách yếu tố phụ (RSI, funding, orderbook, tin tức) nuôi `confidence` và `reasons` của agent — đây là Approach C đã chốt trong buổi brainstorm, chọn thay cho checklist số học (thực chất viết lại code bằng tiếng Việt) và playbook thuần định tính (không có gì để audit lại).

**Công nghệ:** Markdown + frontmatter YAML (đúng định dạng Agent Skills mà repo đã dùng cho stub của Phase 0).

**Spec:** phần chốt trong buổi brainstorm của hội thoại này (Approach C) + phần "phương pháp là Skill" trong `/Users/mac/.claude/plans/init-d-n-crypto-imperative-micali.md` + `CLAUDE.md` của repo này.

## Ràng buộc chung

- Viết bằng tiếng Việt, khớp văn phong với mọi tài liệu văn xuôi khác trong repo (`CLAUDE.md`, comment trong `config/config.yaml`).
- Chỉ gọi khung giờ theo **vai trò** (`HTF`, `LTF`) — không bao giờ viết `4h`/`1h` theo nghĩa đen — để file không cần sửa khi đổi giữa `timeframes.presets.{swing,intraday,scalp,position}`.
- Chỉ dùng những fact mà `toolkit/market.py::build_snapshot` đã trả về cho mỗi khung giờ: `last_close`, `ema_fast` (chu kỳ 20), `ema_slow` (chu kỳ 50), `atr` (chu kỳ 14), `rsi` (chu kỳ 14), `nearest_resistance`, `nearest_support`, `last_closed_ts` — cộng `funding_rate` và `orderbook.{best_bid,best_ask}` ở cấp cao nhất. `ema_fast`/`ema_slow` là 2 EMA chung của screener (comment trong `config/config.yaml`: "NOT the active method's own EMA periods") — thiết kế này dùng lại chính 2 EMA đó làm mốc trend/vùng hồi của phương pháp, vì chưa có config field hay output snapshot nào cho EMA riêng của method, và 20/50 vốn đã là cặp chu kỳ chuẩn cho trend-pullback.
- Mọi tên field trong phần output phải khớp **chính xác** với `shared/schemas.py::SignalPayload`: `symbol`, `direction`, `entry`, `stop_loss`, `take_profits`, `rr`, `confidence` (0.0–1.0), `reasons` (list không rỗng), `method`, `htf`, `ltf`, `candle_ts`.
- Không nhắc lại các guardrail của `service/validate.py` (khoảng RR, phía SL/TP, độ trôi giá, dedupe, trần số lệnh) như thể method phải tự lo — method chỉ đề xuất, service mới quyết (CLAUDE.md quy tắc 1). Việc của method là tạo ra một đề xuất **đúng hình học và có lý do rõ ràng**.
- `candle_ts` phải lấy từ `last_closed_ts` của nến LTF xác nhận trong snapshot, không bao giờ dùng giờ hiện tại (CLAUDE.md quy tắc 4 — lịch chạy bị jitter).
- Ngoài phạm vi của Task này (đã chốt phạm vi trong buổi brainstorm): `agent/prompts/system.md`, `agent/prompts/run_playbook.md`, `scripts/local_run.py`, một method thứ hai.

## Trọng tâm review

- **Một setup không có điều kiện làm nó sai.** Mỗi signal, trong `reasons`, phải nói rõ điều gì sẽ chứng minh ý tưởng sai (gắn với vị trí `stop_loss`) — một method đặt được stop mà không nói được vì sao giá chạm tới đó là ý tưởng sai, thì không phải một ý tưởng trading thật.
- **Tiêu chí trend/vùng hồi không tính được từ một lần gọi snapshot.** Cách đọc trend HTF và cách check vùng LTF phải tính được từ đúng những field `build_snapshot` trả về trong một lần gọi — bất cứ điều kiện nào ngầm cần một chuỗi theo thời gian (ví dụ "khoảng cách EMA phải đang nới rộng qua vài nến") phải được viết như một bước chẩn đoán **tùy chọn** mà agent có thể tự làm thêm qua `bash`, không bao giờ nằm trong cổng bắt buộc — nếu không, method sẽ không chạy được với tooling hiện có.
- **Trường hợp không có swing phù hợp, không có fallback.** `nearest_support`/`nearest_resistance` có thể là `null` (không có swing phù hợp trong khoảng dữ liệu đã lấy) — phần SL/TP phải nói rõ làm gì khi mốc chính này vắng mặt, không được ngầm giả định nó luôn tồn tại.
- **Không có sàn rõ ràng cho việc bỏ qua setup.** "Dùng judgment" mà không có một mức hợp lưu tối thiểu (và một mức `confidence` tối thiểu, dưới đó thì không nên ra signal) sẽ lặp lại đúng vấn đề mơ hồ của Approach B (đã bị loại) — phải có một sàn cụ thể, dù chỉ là ước lượng.
- **Một yêu cầu ngầm phụ thuộc vào code chưa tồn tại.** Không chỗ nào trong file được giả định một khả năng của `toolkit`/`service` vượt quá những gì Phase 0 đã thực sự xây (mức Fibonacci, danh sách nhiều swing, EMA riêng của method, một field trong `/signals` không có trong `SignalPayload`) — đây là cách dễ nhất khiến một file method âm thầm kéo theo code Phase 1 chưa được lên kế hoạch.

---

## Cấu trúc file

```
.claude/skills/trend-pullback/SKILL.md   # SỬA — thay stub của Phase 0 bằng playbook đầy đủ
```

Không sửa file nào khác. Việc này thay thế stub đã viết ở Task 1 của Phase 0 (stub đó chỉ có nhiệm vụ để `load_config()` xác nhận `method.active` trỏ tới một thư mục skill thật).

---

### Task 1: Viết playbook trend-pullback

**File:**
- Sửa: `.claude/skills/trend-pullback/SKILL.md`

**Interface:**
- Tiêu thụ: tên field trong kết quả trả về của `toolkit/market.py::build_snapshot` và tên field của `shared/schemas.py::SignalPayload` (cả hai chỉ đọc — Task này không sửa file nào trong số đó).
- Tạo ra: không có gì để Task khác import. Đây là file nội dung ở "lá cây"; các phase sau (ví dụ `agent/prompts/run_playbook.md` của Phase 1, khi được viết) sẽ tham chiếu tới nó qua tên (`.claude/skills/trend-pullback/`), không qua bất kỳ ký hiệu nào định nghĩa ở đây.

Mỗi bước dưới đây viết một phần của file. Nội dung cụ thể của từng phần đã được chốt ngay tại đây — bước cần làm là "chép lại đúng nội dung này bằng văn xuôi tiếng Việt, theo đúng văn phong của file", không phải "tự quyết định method làm gì".

- [ ] **Bước 1: Frontmatter + đoạn mở đầu**

```yaml
---
name: trend-pullback
description: Vào lệnh thuận xu hướng tại nhịp hồi vào vùng EMA20-EMA50, xác nhận bằng nến đảo chiều đúng hướng.
---
```

Theo sau là một đoạn ngắn nêu hình dạng của method trong một câu: thuận xu hướng (trend-following), vào lúc giá hồi (pullback entry), không phải breakout hay bắt đáy/đỉnh đảo chiều.

- [ ] **Bước 2: "Khi nào phương pháp này KHÔNG dùng được"**

Năm điều kiện, mỗi điều kiện một dòng: (1) HTF không có trend rõ (EMA20/EMA50 đi ngang hoặc đan xen) — không có gì để theo; (2) HTF và LTF mâu thuẫn hướng; (3) giá đã chạy quá xa khỏi vùng entry hợp lý, SL cần đặt sẽ cho RR dưới ngưỡng tối thiểu của hệ thống; (4) sắp/đang có sự kiện tin tức lớn ảnh hưởng symbol (funding rate cực đoan là một tín hiệu, `web_search` cho biết thêm) — chờ qua sự kiện; (5) nến xác nhận không rõ lực (doji, biên hẹp).

- [ ] **Bước 3: "Đọc xu hướng (HTF)"**

Chỉ tính từ một lần gọi snapshot HTF (Trọng tâm review mục 2): TĂNG nếu `last_close > ema_fast > ema_slow`; GIẢM nếu ngược lại; nếu không rõ ràng → dừng, không có setup. Thêm một đoạn tùy chọn: agent **có thể** (không bắt buộc) gọi lại snapshot ở các mốc nến trước, hoặc đọc thêm nến thô qua `bash`, để xác nhận khoảng cách EMA đang nới rộng (trend có động lượng) — đây là chẩn đoán bổ sung, không phải điều kiện cổng.

- [ ] **Bước 4: "Vùng vào lệnh (LTF)"**

Vùng hồi = khoảng giữa `ema_fast` và `ema_slow` trên LTF. LONG: giá đã/đang hồi vào vùng này từ phía trên, chưa cắt xuống dưới `ema_slow` (hồi quá sâu → cấu trúc nghi vấn, không vào). SHORT: đối xứng. Nếu `nearest_support` (LONG) / `nearest_resistance` (SHORT) nằm trong hoặc sát vùng EMA → hợp lưu tốt, ghi nhận trong `reasons`.

- [ ] **Bước 5: "Nến xác nhận"**

Bắt buộc có ít nhất một nến LTF đã đóng cho thấy giá bị từ chối ra khỏi vùng hồi theo đúng hướng trend (LONG: đóng trên `ema_fast` hoặc trên vùng, thân nến thể hiện lực mua; SHORT: đối xứng). Loại trừ rõ: nến doji/biên hẹp không tính là xác nhận (nối với điều kiện 5 ở Bước 2).

- [ ] **Bước 6: "Yếu tố phụ" (nuôi confidence)**

Bốn yếu tố, mỗi yếu tố một đoạn ngắn nêu cách đọc và hướng ảnh hưởng tới `confidence` (không gán điểm số cứng): RSI(LTF) không ở vùng cực đoan cùng hướng lệnh; funding rate không cực đoan ngược hướng dự kiến (dấu hiệu quá đông một phía, rủi ro bị squeeze ngược); `orderbook` không có dấu hiệu thanh khoản mỏng bất thường quanh entry; tin tức từ `web_search` thuận chiều hoặc trung lập.

- [ ] **Bước 7: "Đặt SL" — có fallback khi thiếu swing (Trọng tâm review mục 3)**

SL = `nearest_support` (LONG) / `nearest_resistance` (SHORT) trên LTF, trừ/cộng buffer ~0.3–0.5× `atr` (LTF) để tránh bị quét bởi nhiễu giá. **Nếu giá trị đó là `null`** (không có swing phù hợp trong dữ liệu đã lấy): dùng `ema_slow ∓ 1×atr` (LTF) làm fallback, và nêu rõ trong `reasons` rằng SL đang dùng fallback. Nhắc lại nguyên tắc: SL phải nằm ở nơi nếu giá chạm tới, giả thuyết trend-pullback đã sai — không đặt "cho đẹp RR".

- [ ] **Bước 8: "Đặt TP"**

TP1 = `nearest_resistance` (LONG) / `nearest_support` (SHORT) trên **HTF** (mục tiêu gần). TP2 (nếu đủ xa để RR hợp lý): mức mở rộng xa hơn nếu HTF còn swing rõ; nếu không, dùng bội số RR hợp lý (2R–3R) làm TP2. Sau khi có entry/SL/TP, tự tính RR; nếu nằm ngoài khoảng hệ thống cho phép, thử một TP khác hợp lý hơn trước khi bỏ hẳn setup — không gửi signal biết trước sẽ bị từ chối.

- [ ] **Bước 9: "Bắt buộc trong mỗi tín hiệu" — có sàn confidence rõ ràng (Trọng tâm review mục 4)**

`reasons` phải nêu đủ: hướng trend HTF dựa vào đâu, vì sao vùng entry hợp lệ, nến xác nhận là gì, yếu tố phụ nào có mặt/vắng mặt và ảnh hưởng ra sao, điều gì làm ý tưởng SAI (gắn với vị trí SL, nêu rõ nếu SL dùng fallback). `confidence`: nhiều yếu tố phụ thuận + hợp lưu rõ → >0.7; điều kiện bắt buộc đủ nhưng thiếu yếu tố phụ → 0.5–0.7; **nếu đánh giá dưới 0.5, không gửi signal** — chờ setup khác. `method` = `"trend-pullback"`; `htf`/`ltf` lấy theo preset đang chạy (vai trò, không hardcode tên khung giờ). `candle_ts` = `last_closed_ts` của nến LTF xác nhận, lấy từ snapshot — không dùng giờ hiện tại.

- [ ] **Bước 10: Kiểm tra lại toàn bộ nội dung**

Đọc lại toàn file từ đầu tới cuối, xác nhận từng điểm:
- Đủ mọi phần từ Bước 1–9, theo đúng thứ tự.
- Không chỗ nào gọi tên khung giờ theo nghĩa đen (`grep -niE "4h|1h|15m|5m|1d" .claude/skills/trend-pullback/SKILL.md` — kỳ vọng không khớp; regex có thể bắt nhầm vài từ ngẫu nhiên, kiểm tra bằng mắt nếu có kết quả).
- Mọi tên field trong phần "Bắt buộc" khớp chính xác với `shared/schemas.py::SignalPayload` (`symbol, direction, entry, stop_loss, take_profits, rr, confidence, reasons, method, htf, ltf, candle_ts`) — đối chiếu bằng mắt với `shared/schemas.py`.
- Mọi fact file yêu cầu agent đọc (`ema_fast`, `ema_slow`, `atr`, `rsi`, `nearest_resistance`, `nearest_support`, `last_closed_ts`, `funding_rate`, `orderbook`) đều có trong kết quả trả về của `toolkit/market.py::_summarize_timeframe` hoặc `build_snapshot` — đối chiếu bằng mắt với `toolkit/market.py`.
- Fallback khi thiếu swing (Bước 7) và sàn confidence (Bước 9) đều được nêu rõ ràng, không chỉ ngụ ý.
- `config/config.yaml` vẫn load được: `uv run python -c "from shared.config import load_config; load_config()"` — kỳ vọng không in gì ra, không raise lỗi (đây là đúng check mà `load_config()` của Phase 0 đã chạy với chính file này — chỉ xác nhận file tồn tại, không kiểm tra nội dung văn xuôi).

- [ ] **Bước 11: Commit**

```bash
git add .claude/skills/trend-pullback/SKILL.md
git commit -m "docs: write the real trend-pullback method playbook (Phase 1)"
```

---

## Tiêu chí hoàn thành của plan này

`.claude/skills/trend-pullback/SKILL.md` không còn là stub của Phase 0; nó là một playbook đầy đủ, viết chung theo vai trò khung giờ, mà một người đọc không có context nào khác vẫn làm theo được chỉ bằng output của `toolkit/market.py`, cho ra một đề xuất đúng hình dạng `SignalPayload`, có nêu rõ điều gì làm ý tưởng sai và có sàn confidence. `load_config()` vẫn chạy được. Không có code nào bị sửa.

Một bài test hành vi thật — chạy thử agent sống với file này và xem nó đề xuất gì — cần có `agent/prompts/*` và `scripts/local_run.py`, hiện chưa tồn tại (ngoài phạm vi Task này, theo đúng những gì đã chốt trong buổi brainstorm). Đó vẫn là bài test thật của method này, và nên làm trước khi vào Phase 2.
