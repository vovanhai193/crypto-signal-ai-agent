# API Reference — Signal Service

Service tự host trên VPS (`service/app.py`, FastAPI). Đây là **nơi duy nhất** một signal được
validate, lưu DB, và gửi Telegram — agent không có đường tắt nào bỏ qua nó. Tài liệu này mô tả
đầy đủ request/response của từng endpoint; tổng quan kiến trúc nằm ở `CLAUDE.md`, hướng dẫn chạy/test
nằm ở `README.md`.

## Auth

Mọi endpoint **trừ `GET /health`** yêu cầu header:

```
Authorization: Bearer <SIGNAL_API_TOKEN>
```

`SIGNAL_API_TOKEN` lấy từ `.env` trên VPS. Thiếu header, token sai, hoặc token rỗng/chưa set ở
server đều trả **401** — không có trường hợp nào "không cần auth" được coi là hợp lệ. Auth được
resolve **trước khi** body request được parse, nên một caller không hợp lệ không bao giờ thấy lỗi
schema của body, dù body đó có đúng hay sai.

```bash
curl localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN"
```

## Lỗi không lường trước

Mọi exception mà route tự xử lý không bắt (bug, lỗi DB...) đều đi qua 1 handler chung
(`@app.exception_handler(Exception)` trong `service/app.py`): luôn log full traceback, luôn trả về
`500 {"error": "internal_error"}` — không bao giờ lộ traceback thật ra response — và luôn thử gửi
1 tin Telegram alert ngắn, mỗi loại lỗi tối đa 1 tin/ngày (`service/alerts.py` → `service/telegram.py::send_error_alert`, dùng chung bot/chat với tin
hiệu signal, không `parse_mode`) để có người thấy ngay thay vì chỉ nằm trong log. `send_error_alert`
tự nó không bao giờ raise (kể cả khi thiếu `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`, hoặc chính
Telegram cũng đang lỗi) — một lỗi khi đang báo lỗi không được phép biến thành crash thứ hai.

## `GET /health`

Không cần auth. Dùng để healthcheck (Docker, uptime monitor).

**Response `200`:**
```json
{"status": "ok"}
```

## `POST /signals`

Agent gọi endpoint này sau khi một setup đạt confluence theo `SKILL.md`. Service **tự tính lại
mọi số học** (RR, phía SL/TP, độ lệch giá) — không tin số agent gửi lên. Trình tự xử lý:
dedupe theo `(symbol, direction, method, candle_ts)` → lấy giá live Binance → `validate_signal` → lưu DB →
gửi Telegram. Telegram chỉ bắn nếu lưu DB thành công, và lưu DB chỉ xảy ra nếu validate pass.

Trước tất cả, service kiểm `method` có trong config (`method.active` hoặc `method.methods`) và
`htf`/`ltf` khớp preset của method đó (lỗi `unknown_method` / `timeframe_mismatch`, `422`). ATR cho
check độ lệch giá lấy theo `ltf` của chính tín hiệu.

**Method ở `mode: shadow`** (`method.methods.<tên>.mode`): chạy cùng guardrail, trừ dedupe/trần số
lệnh. Hợp lệ thì lưu thành shadow `skip_reason: method_shadow_mode`, không vào `signals`, không gửi
Telegram, không chiếm chỗ. Response `201` (`200` nếu đã có shadow ACTIVE cùng symbol/direction/method):
`{"accepted": true, "mode": "shadow", "shadow": {...}, "notified": false}`. `agent_runs.outcome =
"SHADOW"`. Không hợp lệ thì `422` như thường, kèm `"shadow"`.

Tín hiệu hợp lệ nhưng bị **Desk** giữ lại (`service/desk.py`): `201 {"accepted": true, "mode": "shadow", "held_back": "desk_same_time" |
"desk_week_full", "shadow": {...}, "notified": false}` — lưu shadow với đúng `skip_reason` đó, không Telegram, không chiếm trần.
Cùng dạng trả lời với `"held_back": "repeat_not_better"`: method còn lệnh mở cùng coin + hướng và tín hiệu mới không hơn (`service/repeat.py`).
Tốt hơn nhưng còn trong `dedupe_hours` của method: `422` `duplicate_recent_signal` như thường, và lưu thêm shadow `repeat_too_soon`.

Server tự ghi 1 dòng vào bảng `agent_runs` (`outcome = "ACCEPTED"`, `"SHADOW"` hoặc `"REJECTED"`) mỗi lần gọi
endpoint này — trừ trường hợp trùng (`200 duplicate`). Agent không cần biết hay làm gì thêm cho
việc này; xem mục `POST /agent-runs` bên dưới để biết nhánh kết luận còn lại (`NO_SETUP`).

### Request body (`SignalPayload`)

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `symbol` | string | ✓ | Format ccxt Binance USDT-M perpetual, ví dụ `BTC/USDT:USDT` |
| `direction` | `"LONG"` \| `"SHORT"` | ✓ | |
| `entry` | float | ✓ | Giá đề xuất vào lệnh |
| `stop_loss` | float | ✓ | Phải đúng phía so với `entry` theo `direction` (LONG: dưới entry; SHORT: trên entry), service tự kiểm |
| `take_profits` | list[float] | ✓, không rỗng | RR được tính từ phần tử **cuối** của list (TP xa nhất) |
| `rr` | float | ✓ | RR mà agent tự tính — chỉ dùng để **đối chiếu** với RR service tự tính lại (dung sai 10%, xem bên dưới), không được tin tuyệt đối |
| `confidence` | float | ✓ | Trong khoảng `[0.0, 1.0]`, pydantic reject ngoài khoảng này |
| `reasons` | list[string] | ✓, không rỗng | Lý do vào lệnh, từ `SKILL.md` |
| `method` | string | ✓ | Tên phương pháp, ví dụ `trend-pullback` |
| `htf` / `ltf` | string | ✓ | Khung giờ dùng, ví dụ `4h` / `1h` |
| `candle_ts` | int | ✓ | Unix timestamp (giây) của nến xác nhận — dùng để dedupe và tránh double-fire |
| `quality_tier` | `"high_q"` \| `"standard"` | | Nhãn High-Q chép từ snapshot (`review.high_q.passed`); Telegram hiện ⭐, Sheet `Summary` có nhóm High-Q riêng |
| `scorecard` | string | | Khối "Phân tích" trên Telegram (mỗi ý một dòng ✅/⚠️/➖; không có ⭐ thì dòng cuối `Chưa đạt ⭐: <lý do>`), `scripts/local_run.py` tự gắn field `scorecard` của snapshot cuối (`toolkit/scorecard.py`, code tạo; LLM không điền). Chỉ hiển thị, không lưu DB |
| `watch_note` | string | | Thân tin THEO DÕI (snapshot của breakout-volume, daily-breakout và wave-pullback tạo, `scripts/local_run.py` tự gắn). Ở `POST /signals` chỉ dùng khi method ở `mode: shadow`; ở `POST /shadow-setups` thì mode nào cũng gửi; đều cần `shadow_watch: true`; không lưu DB |
| `fib_zone` | bool | | trend-pullback: vùng đã chạm chồng lên Fibo 0.5–0.618 của sóng đẩy (`review.ob_fib.in_zone`). `scripts/local_run.py` tự gắn từ snapshot cuối, cả ở `POST /shadow-setups`; LLM không điền. Lưu DB, có ở `GET /signals`, cột `fib_zone` (✓/✗) trên Sheet, `GET /stats` có `by_fib_zone` (`in_zone`/`outside`/`unlabelled`). Chỉ là nhãn để forward test, không phải điều kiện |
| `poc_zone` | bool | | trend-pullback: nến xác nhận phản ứng tại PoC (mức giá nhiều volume nhất) của sóng đẩy (`review.poc.at_poc`). Gắn và lưu như `fib_zone`; có ở `GET /signals`, cột `poc_zone` trên Sheet, `GET /stats` có `by_poc_zone`. `null` = không đo được. Không chặn lệnh; là một điều kiện của nhãn High-Q từ 29/12/2026 |
| `zone_type` | string | | liquidity-sweep: loại pool bị quét (`pool_day`, `pool_week`, `pool_swing`), kèm `+at_d1` / `+off_d1` = cú quét đã tới / chưa tới đỉnh (đáy) cũ D1. trend-pullback: các vùng nến xác nhận đã phản ứng, nối bằng "+" (`order_block`, `prior_high`, `ema50`; `setup_geometry.setup_zone.zone_type`). `scripts/local_run.py` tự gắn từ snapshot cuối như `fib_zone`; LLM không điền. Lưu DB, có ở `GET /signals`, cột `zone_type` trên Sheet (Signals, Shadow, nhóm ở Shadow Summary), `GET /stats` có `by_zone_type` |
| `setup_score` | float | | Điểm setup do code chấm, chỉ so trong cùng method: trend-pullback = số vùng trùng nhau (`setup_zone.confluence`), liquidity-sweep = `review.confidence.score`, wave-pullback không còn gửi (điểm vùng, bỏ 31/12/2026). `scripts/local_run.py` tự gắn từ snapshot cuối; LLM không điền. Lưu DB |
| `pattern` | string | | wave-pullback: nến phản ứng (`engulfing`, `morning_star`/`evening_star`, `hammer`/`shooting_star`, `dragonfly_doji`/`gravestone_doji`, `piercing`/`dark_cloud`). Gắn và lưu như `zone_type`; có ở `GET /signals`, cột `pattern` trên tab Shadow, `GET /stats` có `by_pattern` |
| `context` / `context_lines` | object / string | | wave-pullback: bối cảnh lúc ra tín hiệu (`activity`, `d1`, `btc`, `market`, `strength`, `funding`, `oi`, mỗi mục có `label`; `null` = không có dữ liệu); sweep-shift: `mode` (`trend`/`sideway`, kèm ADX, gap, mức và giờ quét, mức CHoCH) và các dòng chữ của nó cho Telegram. `scripts/local_run.py` tự gắn. `context` lưu DB, có ở `GET /signals`, `GET /stats` có `by_context`; `context_lines` không lưu |
| `invalidation_level` | float | | Mức mà một nến **đã đóng** quay lại vượt qua trong vài nến đầu thì lệnh hỏng (liquidity-sweep: chính pool bị quét). Phải nằm **giữa** `entry` và `stop_loss` (`invalid_invalidation_level`). Chỉ có tác dụng khi plan quản lý lệnh của method có `invalidation_bars` |

Body sai kiểu/thiếu field (lỗi schema pydantic) trả **422** theo format chuẩn của FastAPI
(`{"detail": [...]}`), khác với format `{"accepted": false, "errors": [...]}` ở dưới — đây là hai
loại 422 khác nhau, phân biệt bằng field `detail` so với `accepted`/`errors`.


`GET /signals` trả thêm `mfe_r`/`mae_r` — giá đi thuận/nghịch xa nhất tính bằng R
(`|entry − stop_loss|`), do tracker cập nhật mỗi lần chạy (`null` khi tracker chưa chạy tới).
Cũng có trên `shadow_signals` và các tab Sheet `Signals`/`Shadow`.

Kèm `last_price` (giá gần nhất tracker thấy), `price_at` (lúc lấy giá, ISO giờ UTC không kèm offset — giống `created_at`, SQLite không lưu múi giờ) và `current_r`
(lời/lỗ hiện tại theo R, có dấu theo hướng: `+0.8` = đang lời 0.8R, `-1` = đang ở SL) — `null`
khi tracker chưa chạy tới. Chỉ để hiển thị, chậm tối đa 1 nhịp tracker (`*/5`; trên Google Sheet thêm tối đa 30 phút).
`current_r` là cả vị thế: phần đã chốt ở các mức chốt từng phần + phần còn lại theo giá hiện tại.

Quản lý lệnh theo **plan lưu cùng lệnh** (`management`, JSON: `exits` [{price, fraction, label}],
`final`, `stop_to_entry_after_exit`, `lock_trigger`/`lock_stop`, `trail`, `trail_distance` (SL cách giá tốt nhất chừng này từ lúc vào; `final` = null là không chốt ở TP), `invalidation_level`/
`invalidation_bars`) — giải từ `method.methods.<tên>.management` lúc service nhận lệnh
(`service/management.py`); lệnh cũ không có plan dùng luật cũ (50% ở TP1 / 3R, SL về entry, 2R).
`tp1_hit_at` = lần đầu chốt phần đầu tiên; `partials_hit` = số phần đã chốt; `be_hit_at` = lần đầu
chạm mức khoá (SL dời về entry + `lock_stop`); `close_reason` (khi đã đóng) = `STOP` | `TP` |
`INVALIDATED` | `EXPIRED`; `null` nếu chưa.

`model` (tùy chọn, string): model OpenRouter **thực sự** sinh ra tín hiệu — `scripts/local_run.py`
lấy từ response (kể cả khi OpenRouter chuyển sang `agent.fallback_models`) và tự gắn vào; không
có trong tool schema nên LLM không khai được. Lưu vào `signals.model` và dòng `agent_runs`
tương ứng; cũng có ở `POST /shadow-setups`, `POST /agent-runs`, `GET /signals`, `GET /agent-runs`.
`GET /stats` có `by_model` (cùng dạng `by_method`: `total`, `active`, `wins`, `losses`, `expired`, `breakeven`, `win_rate`, `overall_avg_rr`, `total_rr`;
bản ghi cũ chưa có model nằm ở `unknown`).
### Response

**`201` — signal mới, được chấp nhận:**
```json
{"accepted": true, "id": 42, "notified": true}
```
`notified` là `false` nếu Telegram gửi thất bại (mất kết nối, token sai...) — signal **vẫn đã được
lưu DB** trong trường hợp này, chỉ là không có tin nhắn. Không retry tự động tin nhắn gốc, nhưng
service tự gửi thêm 1 tin nhắn plain-text ngắn (cùng bot/chat, không `parse_mode`) báo rằng tin
nhắn tín hiệu cho signal đó đã gửi thất bại — để không phải chỉ dựa vào việc có ai đó chủ động đọc
lại `telegram_notified` trong DB mới biết. Tin alert này cũng có thể thất bại (nếu bot thật sự chết
hẳn) — khi đó chỉ còn log của service là nơi thấy được.

**`200` — trùng signal đã mở** (cùng `symbol` + `direction` + `candle_ts` với một signal đang có):
```json
{"duplicate": true, "id": 17}
```
`id` là id của signal đã tồn tại, không phải signal mới. Không validate lại, không gửi Telegram lại.

**`422` — bị guardrail từ chối:**
```json
{"accepted": false, "errors": ["rr_below_min", "price_drift_exceeded"]}
```
`errors` có thể chứa nhiều mã cùng lúc (trừ `invalid_sl_side`/`invalid_take_profit_side`, hai mã
này luôn trả về một mình vì các check sau đó giả định hình học đã đúng phía). Xem bảng mã lỗi bên dưới.

**`503` — không lấy được giá live từ Binance** (timeout, symbol delisted, giá trả về không hợp lệ):
```json
{"accepted": false, "errors": ["live_price_unavailable"]}
```
Tương tự với `["live_atr_unavailable"]` khi không tính được ATR LTF từ nến Binance (cần cho
check `price_drift_exceeded`) — fail closed, không bỏ qua check.
Không phải lỗi của signal — agent nên thử lại ở run sau, không phải sửa payload.

**`401` — thiếu/sai token.**

### Mã lỗi của `errors` (từ `service/validate.py`)

| Mã | Khi nào | Dừng ở đây (không check tiếp)? |
|---|---|---|
| `invalid_sl_side` | SL nằm sai phía so với entry (LONG: SL phải < entry; SHORT: SL phải > entry) | ✓ |
| `invalid_take_profit_side` | Có TP nằm sai phía so với entry | ✓ |
| `take_profits_not_in_order` | TP sau không xa entry hơn TP trước | |
| `stale_candle` | Nến `candle_ts` chưa đóng, hoặc đã đóng quá `risk.max_candle_age_bars` nến LTF | |
| `rr_mismatch` | RR agent khai lệch > 10% so với RR tính lại từ `entry`/`stop_loss`/TP cuối | |
| `rr_below_min` | RR của TP1 (hoặc TP duy nhất) < `risk.min_rr` | |
| `tp2_rr_below_min` | Có TP từ TP2 trở đi với RR < `risk.min_rr_tp2` | |
| `rr_above_max` | RR tính lại > `risk.max_rr` — RR đẹp bất thường thường là agent tính sai | |
| `price_drift_exceeded` | `|entry − giá live|` vượt `risk.max_price_drift_atr` lần ATR LTF (**service tự tính** từ nến Binance, không lấy từ payload) **hoặc** vượt trần cứng `risk.max_price_drift_pct` (% giá live) | |
| `duplicate_recent_signal` | Đã có signal **cùng method** + `symbol` + `direction` mở trong vòng `method.methods.<tên>.dedupe_hours` giờ qua (không khai thì `signals.dedupe_hours`) (method khác cùng coin không tính là trùng) | |
| `max_active_per_symbol_exceeded` | Symbol này đã có ≥ `signals.max_active_per_symbol` signal đang mở, **mọi method** | |
| `max_active_total_exceeded` | Toàn hệ thống đã có ≥ `signals.max_active_total` signal đang mở, **mọi method** | |
| `max_active_method_exceeded` | Method này đã có ≥ `method.methods.<tên>.max_active` signal đang mở (chỉ khi có cấu hình) | |
| `unknown_method` | `method` không có trong `method.active`/`method.methods` (kiểm trước mọi thứ, không sinh shadow) | ✓ |
| `timeframe_mismatch` | `htf`/`ltf` khác preset của method (kiểm trước mọi thứ, không sinh shadow) | ✓ |
| `invalid_invalidation_level` | Có `invalidation_level` nhưng nó không nằm giữa `entry` và `stop_loss` | |

`min_rr`/`min_rr_tp2` có thể đặt riêng cho từng method (`method.methods.<tên>.min_rr`, `min_rr_tp2`),
chỉ được **chặt hơn** giá trị chung `risk.*` (config bị từ chối lúc load nếu lỏng hơn).

Tất cả ngưỡng (`min_rr`, `min_rr_tp2`, `max_rr`, `max_price_drift_atr`, `max_price_drift_pct`, `dedupe_hours`, `max_active_per_symbol`,
`max_active_total`) đọc từ `config/config.yaml`, không hardcode — xem giá trị hiện tại trong
`CLAUDE.md`. Các cap `max_active_*` tự giải phóng theo thời gian nhờ `service/tracker.py` (đóng
signal khi chạm SL/TP hoặc hết hạn), không cần xóa tay trong DB.

### Ví dụ

```bash
curl -XPOST localhost:8000/signals \
  -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" \
  -d '{
    "symbol": "BTC/USDT:USDT", "direction": "LONG",
    "entry": 50000.0, "stop_loss": 49000.0, "take_profits": [51500.0, 52500.0],
    "rr": 1.5, "confidence": 0.7,
    "reasons": ["htf uptrend", "pullback to ema20"],
    "method": "trend-pullback", "htf": "4h", "ltf": "1h", "candle_ts": 1700000000
  }'
```

## `POST /agent-runs`

Agent gọi endpoint này khi tự kết luận **không có setup** — nhánh duy nhất `POST /signals` không
bao giờ thấy, vì không có gì được gửi tới đó cả. Ghi 1 dòng vào `agent_runs` với
`outcome = "NO_SETUP"`. Đây là cách duy nhất "nhật ký" này thấy được phần lớn các lần agent chạy
(đa số kết luận là không có setup).

**Request body (`AgentRunPayload`):**

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `symbol` | string | ✓ | |
| `method` | string | ✓ | |
| `summary` | string | ✓ | Lý do/kết luận cuối cùng, thường là câu trả lời text của model |

**Response `201`:** `{"id": <agent_run id>}`

```bash
curl -XPOST localhost:8000/agent-runs \
  -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"symbol": "BTC/USDT:USDT", "method": "trend-pullback", "summary": "HTF không có xu hướng rõ"}'
```

Đọc lại qua `GET /agent-runs` bên dưới, hoặc thủ công qua `docker exec` (image `python:3.12-slim`
không có sẵn `sqlite3` CLI, nên dùng module `sqlite3` của Python):
```bash
docker compose -f service/docker-compose.yml exec -T app python3 -c \
  "import sqlite3; print(sqlite3.connect('/app/data/signals.db').execute('SELECT outcome, symbol, errors, signal_id FROM agent_runs').fetchall())"
```

## `GET /agent-runs`

Lịch sử kết luận của agent — `ACCEPTED`/`REJECTED` (service tự ghi trong `POST /signals`) và
`NO_SETUP` (agent tự báo qua `POST /agent-runs` ở trên). Đây là chỗ `scripts/local_run.py` cho
agent đọc lại qua tool `get_agent_run_history`, trước khi kết luận — để không đề xuất lại một
setup vừa bị từ chối vì lý do chưa khắc phục. Khác `GET /stats` (số liệu tổng hợp winrate/RR):
endpoint này trả nguyên văn từng lần chạy, mới nhất trước, agent tự đọc và diễn giải.

**Query params:** `method`, `symbol` (optional, lọc AND), `limit` (optional, mặc định 20).

**Response `200`:**
```json
[
  {
    "id": 7,
    "symbol": "BTC/USDT:USDT",
    "method": "trend-pullback",
    "outcome": "REJECTED",
    "signal_id": null,
    "errors": ["rr_below_min"],
    "summary": null,
    "ran_at": "2026-12-13T06:50:45.519071+00:00"
  }
]
```

```bash
curl -s "localhost:8000/agent-runs?method=trend-pullback&symbol=BTC/USDT:USDT&limit=10" \
  -H "Authorization: Bearer $SIGNAL_API_TOKEN"
```

## `POST /shadow-setups`

Ghi một **shadow setup**: setup agent đã tính ra `entry`/SL/TP nhưng tự bỏ (RR, SL ngoài khoảng,
confidence thấp...). Service theo dõi nó bằng đúng luật của tracker (chạm SL/TP cuối, hết hạn sau
`expire_after_bars`) để đánh giá quy tắc đã loại nó. **Không** gửi Telegram, **không** nằm trong
`GET /signals`, trần số lệnh, chặn trùng hay `GET /stats` mặc định — lưu ở bảng riêng
`shadow_signals`. Đọc kết quả qua `GET /stats?source=shadow`.

Body giống `SignalPayload` nhưng **không có `rr`** (service tự tính từ hình học, theo TP cuối),
`confidence` tùy chọn, thêm `skip_reason`: `rr_below_min` | `rr_above_max` | `sl_out_of_range` |
`low_confidence` | `pullback_not_reached` (luật đã bỏ 15/12/2026, agent không còn gửi) | `pullback_too_young` |
trend-pullback từ 20/12/2026: `no_setup_zone` | `shallow_pullback` | `no_confirmation` | `far_from_zone` |
(`no_order_block_touch`, `no_ltf_reaction`, `weak_reaction`: luật cũ thay ngày 20/12, agent không còn gửi) |
luật từ `docs/strategies-review.md` (19/12/2026): `weak_trend` |
`volatility_out_of_band` | `crowded_futures` | `weak_sweep` | `no_internal_fvg` | `closed_back_beyond_pool` | `weekend` |
(`choch_too_fast`: luật đã bỏ 22/12/2026, agent không còn gửi) |
`small_breakout` | `weak_breakout_volume` | `weak_breakout_candle` | `against_htf_trend` (breakout-volume) |
`low_volume` | `below_fast_ema` | `d1_adx_high` (wave-pullback, do `scripts/prefilter.py` đặt) |
(`low_ob_score`, `low_pool_score`, `entry_far_from_pool`, `no_room_to_pool`: luật đã bỏ sau replay 19/12, agent không còn gửi) |
`rejected_by_service` | `method_shadow_mode` (hai mã cuối do service đặt) | `other`.
Mỗi (symbol, direction, **method**) chỉ có 1 shadow ACTIVE; ngoại lệ: tín hiệu hợp lệ của method `mode: shadow`
(`method_shadow_mode`) được lưu cạnh một shadow có lý do khác, để nến yếu trước đó không che mất nó; và shadow `d1_adx_high` có tin THEO DÕI được lưu thêm cạnh shadow lý do khác (chỉ shadow cùng loại hoặc tín hiệu đang mở mới che nó).
`watch_note` (tùy chọn, không lưu): thân tin THEO DÕI do code viết; method có `shadow_watch: true` thì gửi khi shadow vừa được lưu.

Signal bị `POST /signals` từ chối (`422`) cũng được service **tự** lưu thành shadow với
`skip_reason: rejected_by_service` và `errors` của guardrail — trừ khi sai hình học
(`invalid_sl_side`/`invalid_take_profit_side`). Riêng lỗi `price_drift_exceeded`: `entry` của
shadow được **thay bằng giá live** lúc từ chối (entry của agent khi đó không khớp được nữa);
nếu giá live đã vượt SL/TP thì không lưu. Response `503` không sinh shadow.

| Code | Body | Khi nào |
|---|---|---|
| `201` | `{"id": 7}` | Đã lưu (thêm `"notified": true` khi đã gửi tin THEO DÕI) |
| `200` | `{"duplicate": true}` | Đã có shadow ACTIVE, hoặc signal thật ACTIVE, cùng `symbol`+`direction` — một setup lặp lại mỗi giờ chỉ tính 1 lần |
| `422` | `{"recorded": false, "errors": ["invalid_sl_side"]}` | Sai hình học — không theo dõi được |

## `POST /signals/{id}/review`

Trade Reviewer (`scripts/trade_review.py`, cron `reviewer.cron`) nộp nhận xét về một signal đã được nhận: `read` là cách nó tự đọc chart
khi chưa biết có lệnh, `review` là nhận xét sau khi xem lệnh. **Chỉ tư vấn**: service lưu vào `signals.review` (JSON) +
`signals.review_verdict`, gửi tin **trả lời vào tin tín hiệu gốc**, không đổi gì của signal. Mỗi signal chỉ nhận 1 review.

Body (`ReviewPayload`; field của `read`/`review` ở `shared/review.py`):
```json
{
  "version": 3,
  "verdict": "CAUTION",
  "relation": "none",
  "lean_relation": "same",
  "read": {"decision": "NONE", "lean": "LONG", "regime": "range", "resistance": 68.4, "support": 66.9,
           "entry_low": 67.0, "entry_high": 67.2, "stop_loss": 66.3, "take_profits": [68.4], "would_act_if": "...", "timeframes": [], "observations": []},
  "review": {"verdict": "CAUTION", "comparison": "...", "strengths": [{"timeframe": "1h", "bars": [-1], "price": 67.7, "text": "..."}],
             "risks": [], "main_risk": "chasing", "tp1_chance": 42, "wrong_if": "...", "wait_for": "nến H1 đóng trên 68.4"},
  "breakeven_pct": 40.0,
  "barrier_r": 0.4,
  "model": "openai/gpt-6-luna",
  "cost_usd": 0.0052,
  "resubmits": 0,
  "error": null
}
```
`relation`: `decision` so với hướng của signal (`same`/`opposite`/`none` = đứng ngoài). `lean_relation`: phía nó nghiêng về (`same`/`opposite`).
`tp1_chance`: % khả năng chạm TP1 trước khi lệnh đóng; `breakeven_pct`: mức cần để hoà vốn nếu đóng hết ở TP1, chưa trừ phí. `barrier_r`: từ entry tới mức cản
gần nhất reviewer nêu, tính bằng R (`null` = không có).
Khác `FAILED` thì bắt buộc có `read`, `review`, `lean_relation`.

`verdict`: `CONFIRM` | `CAUTION` | `REJECT` | `FAILED`. `FAILED` (không có bài dùng được, kể cả từ model dự phòng)
được lưu để cron không thử lại mãi, **không** gửi Telegram.

| Code | Khi nào |
|---|---|
| `200` | `{"stored": true, "notified": <bool>}` |
| `404` | `{"errors": ["signal_not_found"]}` |
| `409` | `{"errors": ["already_reviewed"]}` — không gửi Telegram lần 2 |
| `422` | Body sai schema (vd `verdict` lạ) |

## `GET /signals`

Danh sách signal đang `ACTIVE` (chưa đóng). Dùng để kiểm tra nhanh, không phải nơi agent đọc lại
hiệu quả quá khứ (đó là `GET /stats`).

**Response `200`:**
```json
[
  {
    "id": 42,
    "symbol": "BTC/USDT:USDT",
    "direction": "LONG",
    "entry": 50000.0,
    "stop_loss": 49000.0,
    "take_profits": [51500.0, 52500.0],
    "rr": 1.5,
    "confidence": 0.7,
    "reasons": ["htf uptrend", "pullback to ema20"],
    "method": "trend-pullback",
    "htf": "4h",
    "ltf": "1h",
    "candle_ts": 1700000000,
    "status": "ACTIVE",
    "created_at": "2026-12-13T06:50:45.519071+00:00",
    "suggested_volume": 0.02,
    "suggested_volume_usdt": 1000.0,
    "quality_tier": "standard",
    "fib_zone": true,
    "poc_zone": false,
    "zone_type": "order_block+ema50",
    "pattern": null,
    "context": null,
    "review_verdict": "CAUTION",
    "invalidation_level": null,
    "partials_hit": 0,
    "management": {"exits": [{"price": 51500.0, "fraction": 0.4, "label": "TP1"}], "final": 52500.0, "...": "..."}
  }
]
```

`suggested_volume` = `risk.risk_per_trade_usd / |entry - stop_loss|` (mặc định 1R = $20, settable
trong `config/config.yaml`) — số lượng coin gợi ý (base asset), dùng cho ô "Qty" khi đặt lệnh.
`suggested_volume_usdt` = `suggested_volume × entry` — cùng khối lượng đó tính theo USDT (quote
asset), dùng cho ô "Cost"/USDT trên các sàn hỗ trợ nhập theo giá trị USDT (ví dụ Binance Futures).
Cả hai chỉ là **tham khảo**, không theo lot-size/step-size của sàn, không lưu thành cột DB riêng
(luôn tính lại tại thời điểm hiển thị từ `entry`/`stop_loss`), hệ thống **không vào lệnh**.

`status` luôn là `ACTIVE` ở endpoint này — xem `GET /stats` để biết phân phối trạng thái khác
(`CLOSED_WIN`/`CLOSED_LOSS`/`CLOSED_BE`).

## `GET /stats`

Thống kê trên signal (mọi trạng thái) — đây là chỗ agent đọc lại hiệu quả quá khứ của chính nó
trước khi ra tín hiệu mới, không phải qua Google Sheet.

**Query param (tất cả tùy chọn, lọc kiểu AND, so sánh string thô):**

| Param | Ý nghĩa |
|---|---|
| `method` | Chỉ tính trên signal có `method` khớp đúng chuỗi này |
| `symbol` | Chỉ tính trên signal có `symbol` khớp đúng chuỗi này (ví dụ `BTC/USDT:USDT`) |
| `direction` | Chỉ tính trên signal có `direction` khớp đúng chuỗi này (`LONG`/`SHORT`) |
| `source` | `real` → `{"trades": ..., "choice": ...}`: lệnh trader thật sự vào (`fill_rate`, `win_rate` theo `net_r`, `total_net_usd`, `by_method`) và so tín hiệu `entered`/`skipped`/`no_answer` theo `net_r` của tín hiệu gốc. `live` (mặc định) hoặc `shadow` — xem `POST /shadow-setups`. Với `shadow`, response có thêm `by_skip_reason` và `by_service_error` (theo từng mã lỗi guardrail; một shadow có nhiều lỗi được đếm ở mỗi mã), cùng shape stats. Giá trị khác → `422` |

Không truyền param nào → tính trên **toàn bộ** lịch sử, y hệt hành vi trước khi có filter. Giá
trị không khớp signal nào (symbol lạ, gõ sai) → trả về `200` với stats rỗng hợp lệ (`closed: 0`,
`recent_outcomes: []`...), không phải lỗi. Dùng 3 param cùng lúc để hỏi "đúng setup này (cùng
coin, cùng hướng, cùng phương pháp) trước đây ra sao" — xem `.claude/skills/trend-pullback/SKILL.md`
mục "Đọc lại lịch sử của đúng setup này".

```bash
curl -s "localhost:8000/stats?method=trend-pullback&symbol=BTC/USDT:USDT&direction=LONG" \
  -H "Authorization: Bearer $SIGNAL_API_TOKEN"
```

**Response `200`:**
```json
{
  "total_signals": 23,
  "active": 3,
  "closed": 15,
  "expired": 4,
  "breakeven": 1,
  "wins": 9,
  "losses": 6,
  "win_rate": 0.6,
  "avg_win_rr": 2.1,
  "avg_loss_rr": -1.0,
  "avg_expired_rr": 0.3,
  "overall_avg_rr": 0.72,
  "expectancy_rr": 0.86,
  "total_rr": 14.4,
  "total_net_r": 13.1,
  "net_count": 19,
  "by_method": {
    "trend-pullback": {"total": 23, "active": 3, "wins": 9, "losses": 6, "expired": 4, "breakeven": 1,
                       "win_rate": 0.6, "overall_avg_rr": 0.72, "total_rr": 14.4}
  },
  "recent_outcomes": [
    {"symbol": "BTC/USDT:USDT", "status": "CLOSED_LOSS", "outcome_rr": -1.0, "closed_at": "2026-12-12T08:00:00+00:00"},
    {"symbol": "BTC/USDT:USDT", "status": "CLOSED_WIN", "outcome_rr": 2.0, "closed_at": "2026-12-11T04:00:00+00:00"}
  ]
}
```

| Field | Ý nghĩa |
|---|---|
| `active` / `closed` | Đếm theo `status`: `ACTIVE`, (`CLOSED_WIN` + `CLOSED_LOSS`) |
| `expired` | Lệnh đóng vì hết giờ giữ (`close_reason` = `EXPIRED`). **Đếm chồng** lên `wins`/`losses`/`breakeven`: kết quả của nó xếp theo R như mọi lệnh |
| `breakeven` | Số signal `CLOSED_BE`: về entry, hoặc lãi không quá `signals.min_win_r` (0.5R) — không tính là thắng hay thua, nhưng R vẫn cộng vào `total_rr` / `overall_avg_rr` |
| `win_rate`, `expectancy_rr` | **Chỉ** tính trên WIN/LOSS, gồm cả lệnh hết giờ giữ (từ 26/12/2026); không gồm `CLOSED_BE` |
| `avg_win_rr` / `avg_loss_rr` / `avg_expired_rr` | RR trung bình theo từng nhóm — RR ở đây là RR **thực đạt được**, tính lại bởi `service/tracker.py` khi đóng signal, không phải RR agent khai lúc gửi |
| `overall_avg_rr` | RR trung bình gộp cả WIN + LOSS + BE — cái nhìn toàn cảnh hơn `expectancy_rr` |
| `total_rr` | Tổng R của mọi lệnh đã đóng (WIN + LOSS + BE). × `risk.risk_per_trade_usd` = lời/lỗ USD, chưa trừ phí/funding (tab `Summary` có dòng `total_pnl_usd`) |
| `by_method` | Theo từng `method` (cùng định nghĩa với field tổng): `total`, `active`, `wins`, `losses`, `expired`, `breakeven`, `win_rate`, `overall_avg_rr`, `total_rr`. `by_model` cùng dạng |
| `by_review_read` | Cách reviewer đọc chart **khi chưa biết lệnh** so với signal: `enter_same`/`enter_opposite` (nó cũng vào lệnh), `aside_same`/`aside_opposite` (đứng ngoài, chỉ nghiêng về). Cùng dạng với `by_review_verdict` |
| `by_review_risk` | Theo rủi ro chính reviewer nêu (`chasing`, `target_blocked`...). Sheet: tab `Review Read` có đủ các bảng |
| `by_review_regime` | Theo kiểu thị trường reviewer đọc được: `trend_up`, `trend_down`, `range`, `turning` |
| `review_odds` | Lệnh đã đóng, gom theo % khả năng chạm TP1 reviewer đoán: `total`, `predicted_pct` (đoán trung bình), `reached_pct` (thực tế, theo `mfe_r`) |
| `by_review_verdict` | Theo verdict của Trade Reviewer (`CONFIRM`/`CAUTION`/`REJECT`/`FAILED`/`unreviewed`; `old` = review của các bản trước, `version` < 3): `total`, `wins`, `losses`, `win_rate`, `overall_avg_rr` — để đo reviewer có đúng không trước khi tính tới việc dùng nó để chặn |
| `recent_outcomes` | Tối đa 5 signal **đã resolved** gần nhất trong tập đã lọc (gồm cả `CLOSED_BE`, khác với `win_rate`), mới nhất trước — cho thấy pattern gần đây mà một con số trung bình dài hạn có thể che mất |

Mọi field RR/win_rate có thể là `null` nếu chưa có dữ liệu thuộc nhóm đó (ví dụ chưa có signal nào
đóng → `win_rate: null`), không phải `0` — tránh đọc nhầm "chưa có dữ liệu" thành "thắng 0%".

## Response status code — tóm tắt

| Code | Khi nào |
|---|---|
| `200` | GET thành công; hoặc POST trùng signal đã mở (`duplicate: true`) |
| `201` | POST signal mới, được guardrail chấp nhận |
| `401` | Thiếu/sai `Authorization` |
| `404` / `409` | `POST /signals/{id}/review`: signal không tồn tại / đã có review |
| `422` | Body sai schema (lỗi pydantic, format `{"detail": [...]}`) **hoặc** bị guardrail từ chối (format `{"accepted": false, "errors": [...]}`) — phân biệt bằng key `detail` vs `accepted` |
| `503` | Không lấy được giá live hoặc ATR LTF từ Binance — thử lại sau, không phải lỗi payload |

## Lệnh real

Lệnh trader tự đặt trên sàn theo một tín hiệu; service chỉ theo dõi, **không gửi gì lên sàn**. Container `bot` gọi các route này;
luật ở `service/real_trades.py`. Tất cả cần token. Gọi lặp lại an toàn: lệnh đã ở trạng thái được yêu cầu thì trả về nguyên trạng.

Body số (`Edit`, field nào không gửi thì giữ nguyên): `entry`, `stop_loss`, `take_profits` (list), `risk_usd`, `fill_price`; đều > 0,
field lạ → `422`.

| Route | Body | Kết quả |
|---|---|---|
| `POST /signals/{id}/real` | `{"action": "enter" \| "skip", ...Edit}` | `201` lệnh mới, `200` đã có (kèm số thì sửa lệnh đang có). Khớp ngay nếu giá đã bằng/tốt hơn entry |
| `PATCH /real-trades/{id}` | `Edit` | Đang chờ: sửa được tất cả. Đang mở: SL, TP (TP đã chốt được giữ nguyên), `risk_usd`, `fill_price` |
| `POST /real-trades` | `{"coin", "direction", "stop_loss", "take_profits" (1–2), "entry"?, "reason"?, "message_id"}` | `/vao`: lệnh trader tự nhập, lưu ở trạng thái `DRAFT` và bắt đầu review (kết quả là tin riêng). `201`; cùng `message_id` lần nữa → `200`, không tạo gì thêm. Không nhận `risk_usd`. `404 unknown_coin`, `422 risk_fixed`/`too_many_targets`/`setup_over`..., `503 markets_unavailable` |
| `POST /real-trades/{id}/enter` | | Vào lệnh nháp ở giá lúc này: `OPEN` nếu entry để trống hoặc giá đã tới, không thì `PENDING`. `422 setup_over`, `422 draft_expired` |
| `POST /real-trades/{id}/skip` | | Bỏ qua lệnh nháp |
| `POST /real-trades/close` | `{"coin"?, "price"?}` | `/dong`: đóng lệnh đang mở duy nhất của coin (mặc định giá hiện tại); không rõ lệnh nào → `{"message"}` để chọn. `404 trade_not_found`, `409 several_trades` |
| `POST /real-trades/{id}/fill` | `{"price"?}` | Đã khớp (mặc định ở `entry`); trên lệnh đang mở là sửa giá khớp; dùng được cho lệnh đã huỷ |
| `POST /real-trades/{id}/unfill` | | Về lại chờ khớp, kể cả khi lệnh đã được ghi là đóng |
| `POST /real-trades/{id}/cancel` | | Thôi theo dõi lệnh đang chờ |
| `POST /real-trades/{id}/close` | `{"price"?}` | Đóng phần còn lại (mặc định giá hiện tại); trên lệnh đã đóng là sửa giá thoát |
| `GET /real-trades?status=` | | Danh sách |
| `GET /real-trades/find` | `?coin=` | Lệnh mà `/sua` nói tới: `{"trade", "message"}` khi coin chỉ có đúng một lệnh đang mở/chờ khớp, không thì `{"message"}` để chọn. `404 trade_not_found` |
| `GET /real-trades/overview` | | `{"message"}`: mọi lệnh đang mở / chờ khớp kèm giá hiện tại (lệnh `/lenh`) |
| `GET /real-trades/{id}/message` | | Chi tiết một lệnh kèm giá hiện tại; lệnh đã đóng thì là kết quả |
| `POST /held-reviews` | `{"trade_id"?, "signal_id"?, "coin"?, "reply_to"?}` | `/review`: AI đọc lại chart cho một lệnh real đang mở, một lệnh nháp (`trade_id`), hoặc một tín hiệu chưa vào **ở giá hiện tại**; trả lời ngay, kết quả gửi bằng tin riêng sau khoảng 1 phút, trả lời vào tin tín hiệu gốc (`reply_to` chỉ dùng khi không có tin gốc). Không rõ lệnh nào → `{"message"}` để chọn. `409 wrong_state`/`busy`/`no_target`/`setup_over`, `404 trade_not_found`, `429 daily_limit`, `503 live_price_unavailable` |
| `GET /held-reviews/{kind}/{id}/message` | | `{"trade" \| "signal": {"id"}, "message"}`: bản đầy đủ của một `/review` đã làm (nút "Xem đầy đủ"); `kind` = `trade` (lệnh real), `signal` (tín hiệu chưa vào), `entry` (lệnh tự nhập). `404 review_not_found` |
| `GET /open-signals/message` | | `{"message"}`: tín hiệu còn mở mà trader chưa vào, kèm giá hiện tại (lệnh `/tinhieu`) |
| `GET /shadow-setups/{id}/message` | | `{"message"}`: lệnh shadow của một tin THEO DÕI lúc này (nút 👻 View Shadow) |
| `GET /signals/{id}/message` | | `{"message", "reply_to"}`: một tín hiệu lúc này, kèm nút Vào lệnh; `reply_to` = tin tín hiệu gốc |
| `GET /report/message` | `?about=` (`day`, `week`, `last`, `weeks`, hoặc chữ gõ sau `/thongke`), `?source=real\|signal` | `{"message"}`: thống kê lệnh đã đóng. `404 unknown_report` |
| `GET /signals/{id}/review/message` | | `{"message"}`: review đầy đủ của tín hiệu (nút "Xem đầy đủ"). `404 review_not_found` |
| `POST /scans` | `{"method", "found", "coins"}` | Agent lưu những gì lượt quét thấy (`toolkit/scan.py`), giữ 90 ngày |
| `GET /scan`, `GET /scan?full=true`, `GET /scan?coin=SOL` | | `{"message"}`: lượt quét gần nhất (rút gọn hoặc đủ mọi coin), hoặc một coin đọc ngay lúc này. `404 unknown_coin`, `503 market_data_unavailable` |
| `GET /signals/{id}/edit-prompt`, `GET /real-trades/{id}/edit-prompt` | | `{"message"}` hỏi số mới |
| `POST /telegram-messages` | `{"message_id", "signal_id"?, "real_trade_id"?}` | `201`: nhớ tin này nói về lệnh nào |
| `GET /telegram-messages/{message_id}` | | `{"signal_id", "real_trade_id"}`, `404` nếu không biết |

Các route sửa trả `{"trade": {...}, "message": {"text", "reply_markup"}}`; `message` gửi thẳng lên Telegram được. Lỗi:
`{"errors": [mã], "message": "câu cho trader"}`.

| Code | Mã |
|---|---|
| `404` | `signal_not_found`, `trade_not_found`, `unknown_message` |
| `409` | `signal_closed`, `wrong_state`, `active_trade_exists`, `busy` (tracker đang ghi, thử lại), `real_disabled` |
| `422` | `invalid_sl_side`, `invalid_take_profit_side`, `too_far_from_price` (nghi gõ nhầm), `nothing_to_change` |
| `503` | `live_price_unavailable` |

Trạng thái: `SKIPPED`, `PENDING`, `OPEN`, `CLOSED`, `CANCELLED`. `net_r` có sau khi đóng tối đa vài phút.
