# crypto-futures-signal

Hệ thống **phát hiện tín hiệu** trading crypto futures (entry / SL / TP kèm lý do). Bộ não
là một AI agent, phần còn lại là code deterministic kiểm chứng mọi đề xuất của agent trước
khi nó tới tay người dùng.

**KHÔNG phải trading bot — không bao giờ đặt lệnh.** Chỉ dùng public market data của Binance,
không có API key sàn, không có code đặt order. Chi tiết đầy đủ về kiến trúc, quy tắc, và quy
ước code nằm ở [`CLAUDE.md`](./CLAUDE.md) — đọc file đó trước khi sửa code.

## Kiến trúc tóm tắt

| | Chạy ở đâu | Việc của nó |
|---|---|---|
| **Agent** | `scripts/local_run.py` qua OpenRouter, cron mỗi giờ trên VPS | Đọc thị trường, suy luận theo phương pháp, đề xuất tín hiệu |
| **Service** | Docker trên cùng VPS (`localhost:8000`) | Validate, lưu DB, gửi Telegram, theo dõi TP/SL, đồng bộ Google Sheet |

Agent đề xuất — service phán quyết. Mọi ràng buộc kiểm chứng được (RR, phía SL, độ trôi
giá, dedupe, trần số lệnh) được enforce ở `service/validate.py`, không nằm trong prompt.

## Cài đặt

```bash
uv sync
cp .env.example .env
```

Điền tối thiểu vào `.env` để chạy local:

```
SIGNAL_API_TOKEN=bất-kỳ-chuỗi-nào-bạn-tự-đặt
TELEGRAM_BOT_TOKEN=            # để trống vẫn chạy được, chỉ không gửi được tin thật
TELEGRAM_CHAT_ID=
DATABASE_URL=sqlite:///signals.db
OPENROUTER_API_KEY=            # cần cho scripts/local_run.py (agent)
GOOGLE_SERVICE_ACCOUNT_JSON=   # để trống nếu chưa dùng Google Sheet
```

## Chạy & test

**Test (không tốn tiền, không cần mạng):**

```bash
uv run pytest           # chạy toàn bộ suite
uv run pytest -v        # xem tên từng test
uv run pytest tests/test_validate.py -v   # chỉ 1 file — hữu ích khi debug guardrail
```

**Thử phần deterministic riêng lẻ** (gọi Binance public API thật, không cần key):

```bash
uv run python -m toolkit.screener                        # quét top-30 coin, in candidate
uv run python -m toolkit.market snapshot BTC/USDT:USDT   # xem fact JSON của 1 coin
```

**Chạy service thật** (API nhận/validate/lưu signal + Telegram):

```bash
docker compose -f service/docker-compose.yml up -d --build
curl localhost:8000/health

curl -XPOST localhost:8000/signals \
  -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" \
  -d @tests/fixtures/good_signal.json

curl localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN"
curl localhost:8000/stats   -H "Authorization: Bearer $SIGNAL_API_TOKEN"

docker compose -f service/docker-compose.yml down   # thêm -v để xoá luôn dữ liệu
```

Chi tiết đầy đủ request/response của từng endpoint, mã lỗi guardrail, và status code: xem
[`docs/api.md`](./docs/api.md).

**Chạy agent** (gọi LLM thật qua OpenRouter, tốn credit):

```bash
uv run python -m scripts.local_run BTC/USDT:USDT --dry-run   # 1 symbol, không POST lên service
uv run python -m scripts.local_run --dry-run                 # tự chạy screener
uv run python -m scripts.local_run                           # POST thật — đúng lệnh cron trên VPS
```

**Chạy tracker** (đóng signal đã chạm SL/TP/hết hạn) — phải chạy **bên trong container**, vì
container dùng DB trong volume riêng, không phải file mà `.env` ở host trỏ tới:

```bash
docker compose -f service/docker-compose.yml exec -T app uv run python -m service.tracker
```

Trên VPS thật, lệnh này chạy bằng cron mỗi 15' (chi tiết + lý do không chạy trần ngoài container:
xem mục "Commands" trong `CLAUDE.md`).

**Deploy lên EC2** (service + agent loop chạy chung 1 máy, cron thay cho chạy tay): xem
[`deploy/README.md`](./deploy/README.md) — có sẵn `deploy/provision.sh` tự cài Docker/`uv`,
clone repo qua deploy key, dựng service, cài cron cho tracker + agent loop.

**Bật đồng bộ Google Sheet** (tuỳ chọn): xem mục "Setup Google Sheet" trong `CLAUDE.md` —
cần tạo service account, share Sheet, điền `GOOGLE_SERVICE_ACCOUNT_JSON` và
`config/config.yaml`'s `sheets.spreadsheet_id` + `sheets.enabled: true`.

## Cấu trúc thư mục

```
config/config.yaml      # nguồn sự thật cho mọi tham số — không hardcode số trong code
shared/                 # config schema + wire-format signal, dùng chung toolkit/ và service/
toolkit/                # chạy trong sandbox của agent — chỉ trả fact, không ra quyết định
service/                # chạy trên VPS — validate, lưu DB, Telegram, tracker, Google Sheet
.claude/skills/         # phương pháp trading, viết dạng playbook (không phải code)
scripts/                # agent loop (local_run.py qua OpenRouter) + tool wrappers + check quota — chạy cron trên EC2
deploy/                 # provision.sh + runbook để dựng lại service/agent trên 1 EC2 instance mới
tests/                  # pytest, 1 file test cho mỗi module tương ứng
docs/superpowers/plans/ # plan triển khai từng phase, có ledger quyết định đi kèm
```

## Trạng thái dự án

- ✅ Nền deterministic (toolkit, service, guardrail, Docker)
- ✅ Phương pháp `trend-pullback` (`.claude/skills/trend-pullback/SKILL.md`)
- ✅ Theo dõi outcome signal (`service/tracker.py`) + thống kê (`GET /stats`) + Google Sheet
- ✅ Agent loop local qua OpenRouter (`scripts/local_run.py`) — đa provider (kể cả Claude), verify thật với model free
- ✅ Error handler toàn cục + alert Telegram khi service lỗi hoặc tự nó gửi Telegram thất bại
- ✅ Deploy thật lên EC2 (`t3.small`, Ubuntu) — service + cron chạy production, verify end-to-end
- ✅ Agent chạy theo lịch (cron, mỗi giờ phút `:02`) + tracker (cron, mỗi 15') — qua OpenRouter +
  cron thường trên VPS tự host (hướng Claude Managed Agents trong spec gốc đã bỏ, chưa từng xây)
- 🚫 Agent đọc tin tức — đã bỏ khỏi phạm vi; phương pháp chỉ dựa trên fact thị trường
- ✅ Memory feedback loop (giai đoạn 1): `GET /agent-runs` + tool `get_agent_run_history` — agent
  đọc lại lịch sử kết luận gần đây (kể cả lý do bị từ chối) cho đúng symbol+method trước khi
  quyết định, không chỉ ghi một chiều như trước. Còn thiếu: nhật ký định tính ("bài học rút ra"
  dạng text) — mới có lịch sử có cấu trúc (outcome/errors/summary)
- 🔄 Đang forward paper test — đọc winrate sau vài tuần, chỉnh `SKILL.md` chứ không nới guardrail
- ⬜ Backup định kỳ cho `signals.db` (hiện chỉ nằm trong 1 Docker volume, 1 EBS duy nhất)
- ⬜ Thêm phương pháp trading thứ hai (ví dụ breakout-retest)
- ⬜ Dashboard public (cần domain + Caddy + TLS, chưa xây)

Xem [`CLAUDE.md`](./CLAUDE.md) để biết đầy đủ quy tắc không được vi phạm, cách thêm phương
pháp mới, và các giới hạn đã biết hiện tại.
