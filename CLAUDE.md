# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Dự án này là gì

Hệ thống **phát hiện tín hiệu** trading crypto futures (entry / SL / TP kèm lý do), với bộ não là
một **AI agent chạy trên Claude Managed Agents**, tự thức giấc theo lịch mỗi nhịp đóng nến.

**KHÔNG phải trading bot — không bao giờ đặt lệnh.** Ràng buộc kiến trúc, không phải feature chưa
làm: chỉ dùng public market data của Binance, không có API key sàn, không có code đặt order. Khi
thêm tính năng, không được mở đường nào dẫn tới việc gửi order lên sàn.

## Hai nửa của hệ thống

| | Chạy ở đâu | Việc của nó |
|---|---|---|
| **Agent** | Cloud của Anthropic (Managed Agents) | Đọc thị trường, suy luận theo phương pháp, đề xuất tín hiệu |
| **Service** | VPS của chúng ta | Validate, lưu DB, gửi Telegram, theo dõi TP/SL, đồng bộ Google Sheet |

Agent đề xuất — service phán quyết. Agent **không** được tin về mặt số học.

Mỗi run, agent đi theo `agent/prompts/run_playbook.md`:

1. `python -m toolkit.screener` → candidates. **Rỗng → ghi 1 dòng, kết thúc session** (run rẻ nhất).
2. Mỗi candidate: `python -m toolkit.market snapshot <symbol>` → JSON fact (nến, chỉ báo, S/R, funding).
3. Đọc `SKILL.md` của phương pháp đang bật → áp dụng rule, chấm confluence.
4. Setup đạt → `web_search` trong allowlist → rủi ro tin tức lớn thì veto.
5. Đọc memory store: setup tương tự trước đây thắng/thua ra sao.
6. `python -m toolkit.emit` → POST lên service → service validate → lưu → Telegram.
7. Ghi nhật ký run vào memory store (quyết định gì, vì sao, lệnh nào bị từ chối và tại sao).

## Setup

```bash
uv venv --python 3.12 && uv sync
cp .env.example .env                     # secret: TELEGRAM_*, SIGNAL_API_TOKEN, DATABASE_URL
ant auth status                          # hoặc: ant auth login
docker compose -f service/docker-compose.yml up -d
```

Deploy lên EC2 (service + agent loop chạy chung 1 máy, qua `localhost`): `deploy/provision.sh` +
`deploy/README.md`. `service.base_url` trong `config/config.yaml` đang trỏ `http://localhost:8000`
theo đúng kiến trúc này — chỉ đổi sang domain thật khi làm dashboard public (Caddy + TLS, chưa xây).

## Commands

```bash
# Deterministic — không tốn tiền AI
uv run pytest
uv run python -m toolkit.screener                       # candidates hiện tại
uv run python -m toolkit.market snapshot BTC/USDT:USDT  # fact dạng JSON
uv run python -m service.tracker     # chạy 1 lần (local, đọc DATABASE_URL trực tiếp từ shell/.env tự export)
# Trên VPS thật: KHÔNG chạy `uv run` trần ngoài container — service/app.py và
# docker-compose.yml trỏ DATABASE_URL vào /app/data/signals.db bên trong volume,
# còn .env không tự được load bởi tracker/service (không gọi load_dotenv() —
# khác với scripts/local_run.py, vốn là script local nên có gọi) —
# chạy trần sẽ KeyError hoặc mở nhầm 1 DB rỗng khác, nhìn như chạy ổn nhưng không
# đóng signal nào. Phải exec vào đúng container đang chạy, để kế thừa đúng env:
#   */5 * * * * docker compose -f /path/to/repo/service/docker-compose.yml \
#     exec -T app uv run python -m service.tracker >> /path/to/repo/tracker.log 2>&1

# Agent
uv run python -m scripts.local_run <symbol> --dry-run   # chạy agent local qua OpenRouter (đa provider, kể cả Claude) — không POST thật
uv run python -m scripts.local_run <symbol>              # như trên, nhưng POST thật lên service
uv run python -m scripts.local_run --dry-run             # bỏ trống symbol -> tự chạy toolkit.screener, tối đa method.max_candidates_per_run candidate
uv run python -m scripts.local_run                        # như trên, nhưng POST thật lên service
uv run python scripts/setup_agent.py --apply            # tạo/cập nhật env + vault + agent
uv run python scripts/setup_agent.py --session          # 1 session thủ công, stream event
uv run python scripts/setup_agent.py --deploy           # tạo/cập nhật deployment theo cron
uv run python scripts/watchdog.py                       # run lỗi + chi phí cộng dồn

ant beta:deployments run <depl_id>                      # fire 1 lần, không chờ lịch
ant beta:deployments pause <depl_id>                    # TẮT AGENT (dùng cái này, đừng archive)
```

Endpoint của service (đều yêu cầu `Authorization: Bearer <SIGNAL_API_TOKEN>` trừ `/health`):
`POST /signals` (nhận signal, agent gọi), `GET /signals` (danh sách signal đang mở),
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

`config/config.yaml` là nguồn sự thật cho **mọi** tham số, dùng chung bởi toolkit (trong sandbox),
service (validate trên VPS) và `scripts/setup_agent.py` (render manifest cho agent).

| Muốn đổi | Sửa ở |
|---|---|
| Danh sách cặp trade | `universe` — `mode`, `limit`, `include`, `exclude` |
| Cặp khung giờ | `timeframes.active` → preset (`swing` H4–H1, `intraday` H1–M15, `position` D1–H4). Đổi cái này thì cron của deployment cũng tự đổi theo. |
| Phương pháp trade | `method.active` → trỏ tới `.claude/skills/<tên>/SKILL.md` |
| Tỷ lệ RR và guardrail | `risk` — `min_rr`, `max_rr`, `max_price_drift_pct` |
| Độ chặt của bộ lọc / chi phí | `screener`, `method.max_candidates_per_run` |
| Model/provider của agent | `agent.model` — chuỗi OpenRouter tự do (`vendor/model[:free]`, xem openrouter.ai/models); đổi provider (kể cả sang/từ Claude) chỉ cần đổi dòng này, không đổi code |
| Nguồn tin agent được đọc | `news.allowed_domains` |
| Trần số dòng hiển thị trên Google Sheet | `sheets.max_rows` (mặc định 500) — DB vẫn giữ full lịch sử, chỉ Sheet bị cắt để tránh phình vô hạn |

Secret **không bao giờ** nằm trong YAML: trên VPS dùng `.env`, trên cloud dùng vault. Không đặt key
vào system prompt hay user message — chúng nằm lại vĩnh viễn trong event history của session.
`scripts/local_run.py` cần `OPENROUTER_API_KEY` trong `.env` (tự load qua `python-dotenv`, không
cần `export` tay).

**Phạm vi v1 của `scripts/local_run.py`** (chủ ý, không phải thiếu sót): chạy được Bước 1-3, 5, 6
của playbook gốc ở trên, nhưng **chưa** đọc tin tức (Bước 4 — `web_search` là hosted tool riêng
của Claude API, OpenRouter không có). Bước 5 (đọc lại kết quả quá khứ) nay có 2 nguồn: winrate/RR
tổng hợp qua `get_setup_history` (`GET /stats`), và lịch sử kết luận gần đây (kể cả lý do bị từ
chối) qua `get_agent_run_history` (`GET /agent-runs`) — xem đoạn `agent_runs` ở trên. Bước 7 (ghi
nhật ký định tính, kiểu "bài học rút ra") vẫn **chưa** làm — memory store dạng journal tự do thật
chưa tồn tại, mới chỉ có lịch sử có cấu trúc (outcome/errors/summary) qua `agent_runs`. Agent có 5
tool: `get_market_snapshot`, `get_recent_candles`, `get_setup_history` (đọc `GET /stats`),
`get_agent_run_history` (đọc `GET /agent-runs`), `emit_signal` (`POST /signals`).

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
không dịch thành `if ema50 > ema200`. Agent đọc file này mỗi session (repo được mount qua
`github_repository`, Managed Agents quét `.claude/skills/` lúc session khởi động).

Thêm phương pháp mới = thêm thư mục skill + đổi `method.active`. Mỗi skill phải nêu rõ:
**khi nào KHÔNG dùng được**, cách đọc HTF, vùng entry, cách chấm confluence, cách đặt SL/TP, và
danh sách thông tin bắt buộc phải có trong tín hiệu.

Vì commit được vào repo là sửa được hành vi agent (agent có `bash` và `web_search`), repo này
**để private và không merge PR từ ngoài**.

## Quy tắc không được vi phạm

1. **Guardrail nằm ở `service/validate.py`, không nằm trong prompt.** Mọi ràng buộc kiểm chứng được
   (RR, phía của SL, độ lệch giá, dedupe, trần số lệnh) phải được enforce server-side. Prompt có thể
   bị hallucinate hoặc bị injection từ một trang tin agent đọc; `validate.py` thì không.
2. **Telegram chỉ bắn sau khi validate pass.** Không có đường tắt nào từ agent thẳng tới Telegram.
3. **`toolkit/` chỉ trả fact, không ra quyết định.** Nếu đang viết `if` để quyết định có vào lệnh
   hay không trong `toolkit/`, nghĩa là logic đó thuộc về `SKILL.md`. Ngoại lệ duy nhất là
   `screener.py` — bộ lọc thô để tiết kiệm tiền, và nó chỉ được loại bỏ, không được kết luận.
4. **Luôn dùng "nến đã đóng gần nhất" theo timestamp.** Lịch chạy bị jitter tới 9 phút, không bao
   giờ giả định "bây giờ là đúng lúc nến đóng".
5. **Agent tạo 1 lần, không tạo lại.** `agents.create()` nằm trong `scripts/setup_agent.py`, không
   bao giờ nằm trong đường chạy nóng. Sửa hành vi = update agent (tăng version), không tạo agent mới.
6. **Đừng archive** agent / environment / deployment / memory store để dọn dẹp — archive là **vĩnh
   viễn, không undo được**. Tắt agent thì dùng `deployments pause`.
7. **Indicator tự implement** trong `toolkit/indicators.py`; không thêm `pandas-ta` (0.3.14b vỡ với
   numpy≥2). Mỗi hàm có test với chuỗi giá biết trước.
8. **Không thêm code đặt order**, không thêm API key có quyền trade.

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

Sheet chỉ được `service/tracker.py` ghi một chiều, mỗi lần chạy — agent không bao giờ có
credential này.

## Về backtest

`scripts/replay.py` chạy agent trên snapshot lịch sử, nhưng **kết quả của nó không chứng minh được
phương pháp có lãi**: model đã đọc lịch sử crypto tới cutoff của nó, nên nó có thể đã biết giá chạy
đi đâu. Replay chỉ để kiểm tra agent có chạy đúng quy trình. Thước đo thật là **forward paper test** —
cho chạy live, ghi tín hiệu, không bỏ tiền, đọc winrate sau vài tuần. Khi số liệu xấu, sửa `SKILL.md`,
đừng nới `risk` guardrail.

## Ghi chú

Symbol dùng format ccxt Binance USDT-M perpetual: `BTC/USDT:USDT`.
`risk.risk_per_trade_usd` (mặc định $20): 1R = số tiền này. Hệ thống tự tính volume gợi ý theo
2 đơn vị — số coin (`risk_per_trade_usd / |entry - stop_loss|`) và USDT notional (số coin đó ×
`entry`) — hiện trong tin Telegram, `GET /signals` (`suggested_volume`/`suggested_volume_usdt`),
và Google Sheet. Chỉ là tham khảo, không theo lot-size/step-size của sàn, hệ thống không vào lệnh.
