# Review toàn bộ codebase + lộ trình làm sạch

Ngày review: 2026-12-15 (commit `811b893`). Tiêu chí: tài liệu, AI skill, agent, cấu trúc code,
convention, pattern, bảo mật, hiệu năng, testing. Mục tiêu: nền tảng đủ sạch để mở rộng nhiều
tính năng và có thể publish cho cộng đồng.

Trạng thái lúc review: `uv run pytest` → 318 passed / 4.8s; `ruff check` (luật mặc định, repo chưa
có config) → 114 cảnh báo, đa số style.

## Điểm mạnh — giữ nguyên

- Ranh giới "agent đề xuất, service phán quyết" rõ ràng: guardrail ở `validate.py`, RR/ATR/giá
  live do server tự tính, Telegram chỉ sau validate, text agent được HTML-escape.
- Số học do code tính (`setup_geometry`), LLM dùng thẳng — đúng cách dùng AI.
- Shadow setups + MFE/MAE + `model` thực trả lời → có dữ liệu để chỉnh phương pháp.
- Hàm thuần tách khỏi I/O (`check_signal`, `evaluate_*`) → test nhanh, không cần mạng.
- Config tập trung, validate chặt, giá trị chưa triển khai bị chặn ngay khi load.

## Bảng điểm

| Tiêu chí | Mức | Vấn đề chính |
|---|---|---|
| Tài liệu | 🟡 | CLAUDE.md dày đặc (kiến trúc + lịch sử + runbook lẫn lộn); `docs/superpowers/plans/` ~4k dòng plan cũ dễ làm AI hiểu sai thiết kế hiện tại |
| AI skill | 🟡 | Skill nằm trong `.claude/skills/` (Claude Code nạp như skill dev); nhiều luật if/else giao cho LLM; data contract SKILL ↔ code không được kiểm |
| Agent | 🟡 | Kết thúc bằng regex `KẾT LUẬN:`; không eval; không `temperature`; không lưu chi phí |
| Cấu trúc | 🔴 | `toolkit/market.py` + screener gắn chặt trend-pullback; agent production nằm trong `scripts/` |
| Convention | 🟡 | Comment trộn Anh/Việt, tham chiếu "final review #2"/"Task 9"/"Phase 0"; status là string literal |
| Pattern | 🟡 | Engine DB + ccxt client tạo mới mỗi request; logic nghiệp vụ nằm trong route |
| Bảo mật | 🟢 | Ổn cho giai đoạn này; cần làm cứng trước khi public |
| Hiệu năng | 🟡 | `POST /signals` gọi `load_markets` Binance 2 lần mỗi request |
| Testing | 🟡 | Test tốt nhưng chưa có CI/lint/type-check/coverage, vòng lặp agent chưa được test |

## P0 — Bug / hygiene thật (sửa ngay)

- [ ] `service/app.py` (`create_signal`, dòng ~166): comment nói chặn `inf` nhưng
  `inf > 0 and inf == inf` lọt qua. Dùng lại `_usable()` (hoặc `math.isfinite`).
- [ ] `shared/config.py::load_config`: mặc định `"config/config.yaml"` là đường dẫn tương đối
  theo cwd, trong khi `local_run.py` ghi là "neo theo vị trí module". Neo theo `__file__`.
- [ ] `service/app.py::get_store`: tạo engine + `create_all` + `PRAGMA table_info` **mỗi request**.
  Tạo 1 store cho cả vòng đời app (FastAPI `lifespan`), migration chỉ chạy lúc khởi động.
- [ ] `service/app.py::get_live_price` / `get_ltf_atr`: mỗi hàm `make_exchange()` riêng → ccxt
  `load_markets()` (tải toàn bộ exchangeInfo) 2 lần mỗi `POST /signals`. Dùng chung 1 exchange.
- [ ] `httpx.Client()` tạo mà không đóng/tái dùng: `scripts/agent_tools.py` (4 chỗ),
  `toolkit/emit.py`, `scripts/openrouter_usage.py`, `service/telegram.py::send_error_alert`,
  `service/app.py::get_telegram_client`.
- [ ] `GET /agent-runs`: `limit` không có trần trên (`Query(20, ge=1, le=200)`).
- [ ] Dead code: `send_telegram_message`, `SignalStore.count_active` (chỉ test dùng);
  `toolkit/indicators.py` biến `window` không dùng; `screen_symbol` nhánh
  `elif require_htf_trend: return None / else: return None` thừa.

## P1 — Cấu trúc (trước khi thêm phương pháp/tính năng lớn)

### Plugin theo phương pháp (điểm nghẽn lớn nhất)

`toolkit/market.py::setup_geometry`/`pullback_leg` là logic riêng của trend-pullback; screener
chỉ giữ coin có trend. Skill `liquidity-sweep` (chưa commit) định nghĩa contract khác hẳn
(`rel_volume`, `taker_buy_ratio`, `choch` M15) — chưa có code cung cấp. Đổi `method.active` sang
đó thì screener loại đúng các coin cần, agent nhận snapshot không khớp skill.

- [ ] Mỗi phương pháp là một plugin `methods/<tên>/`: `SKILL.md`, `facts.py` (snapshot riêng),
  `screen.py` (bộ lọc thô, chỉ loại), `contract` (danh sách field skill dùng).
- [ ] `toolkit/` chỉ giữ phần dùng chung: OHLCV, indicators, S/R, funding, orderbook.

### Vị trí skill

- [ ] Chuyển skill khỏi `.claude/skills/` sang `methods/`. Hiện Claude Code nạp
  `trend-pullback`/`liquidity-sweep` như skill dev trong mọi phiên — đây là prompt production,
  không phải skill cho công cụ dev.

### Agent thành package

- [ ] `scripts/local_run.py` thực chất là agent production → `agent/loop.py`, `agent/prompt.py`,
  `agent/tools.py`, `agent/quota.py`. `scripts/` chỉ còn CLI phụ + research.

### Service

- [ ] Tách orchestration khỏi route `create_signal` sang `service/signals.py` (domain service);
  route chỉ còn HTTP.
- [ ] Bỏ `cfg = load_config()` ở cấp module; store/exchange/config khởi tạo qua `lifespan`.
- [ ] Enum cho status: `SignalStatus`, `AgentOutcome` thay vì `"ACTIVE"`, `"CLOSED_WIN"`... rải rác.
- [ ] Khi lên Postgres/có người dùng thật: thay `_ensure_columns` bằng Alembic.

### Convention

- [ ] Thêm `ruff` (lint + format) và `mypy`/`pyright` vào `pyproject.toml`, kèm pre-commit.
- [ ] Chốt ngôn ngữ: code/docstring tiếng Anh; log và tin nhắn người dùng tiếng Việt.
- [ ] Bỏ tham chiếu lịch sử trong comment ("final review, Important #2", "Task 9", "Phase 0");
  lý do thiết kế quan trọng → ADR trong `docs/adr/`.
- [ ] Không import hàm private chéo module (`_timeframe_to_ms` dùng ở tracker/test) → public hoá.

## P1 — Dùng AI hiệu quả hơn

- [ ] Thay regex `KẾT LUẬN:` + nudge bằng tool kết thúc, vd `conclude_no_setup(reason, stage)`:
  kết thúc tất định, có dữ liệu cấu trúc (bỏ ở bước nào); xoá được `_has_conclusion`, `_NUDGE`,
  `_warn_if_shadow_missing`.
- [ ] Code tự điền `method`/`htf`/`ltf`/`candle_ts` như đang làm với `model`; service kiểm
  `candle_ts` đúng là nến LTF đã đóng gần nhất.
- [ ] Luật cứng → fact boolean (vẫn không ra quyết định): `ema_gap_atr ≥ 0.5`,
  `|close_to_ema_fast_atr| ≤ 1`, `sl_distance_atr ∈ [0.5, 2.5]`, nến chạm vùng hồi... trả về dạng
  `checks: {htf_trend: true, ...}` trong snapshot. LLM chỉ chấm confidence + viết lý do → rẻ và
  nhất quán hơn. *Làm sau khi có đủ dữ liệu forward test, không đổi SKILL giữa chừng.*
- [ ] **Eval harness** (thiếu lớn nhất): lưu snapshot thật làm fixture + quyết định mong đợi;
  mỗi lần sửa SKILL.md hoặc đổi model chạy lại, so tỉ lệ khớp + chi phí.
- [ ] `temperature=0` (+ `seed` nếu provider hỗ trợ).
- [ ] Lưu `usage` (tokens, cost) vào `agent_runs` — cần cho unit economics khi thương mại hoá.
- [ ] Prompt caching cho system prompt (cùng SKILL dài gửi lại tới 10 lượt × N candidate).
- [ ] Contract test: parse SKILL.md, assert mọi field được nhắc tới tồn tại trong snapshot.

## Bảo mật — làm cứng trước khi public

- [ ] So token bằng `hmac.compare_digest` (`require_api_token`).
- [ ] Dockerfile: thêm `USER` non-root; pin digest `python:3.12-slim` và version `uv`;
  `.dockerignore` loại `tests/`, `.claude/`.
- [ ] `deploy/provision.sh`: `curl | sh` cài uv → pin version / checksum.
- [ ] `sheets.spreadsheet_id` chuyển từ YAML sang `.env` trước khi repo public.
- [ ] Khi có người dùng thật: multi-tenant, rate limit, audit log, backup DB, disclaimer
  "không phải lời khuyên đầu tư".

## Testing

- [ ] GitHub Actions: pytest + ruff + mypy + coverage.
- [ ] Fake OpenAI client chạy theo kịch bản để test `run()`/`_analyze_symbol` end-to-end không
  tốn tiền: tool lạ, JSON hỏng, 429 ngày vs tạm thời, không kết luận, emit lỗi 5xx.
- [ ] Test `run_screener` với exchange giả.

## Tài liệu

- [ ] Rút gọn CLAUDE.md về: mục đích, quy tắc bất biến, lệnh thường dùng, chỗ tìm thêm.
- [ ] `docs/ARCHITECTURE.md` (luồng agent → service → tracker → Sheet) + `docs/adr/`.
- [ ] Chuyển plan đã xong vào `docs/archive/plans/` để AI không đọc nhầm thiết kế cũ.
- [ ] README cho người ngoài (khi public); runbook vận hành ở `deploy/README.md`.

## Lộ trình

1. **Ngay (không đụng SKILL):** P0, ruff/mypy/CI, Enum status, fake-LLM test.
2. **Trước phương pháp thứ hai:** plugin `methods/`, chuyển skill, package `agent/`, tool kết
   thúc, contract test.
3. **Sau khi đủ dữ liệu forward test:** eval harness, luật cứng → `checks`, lưu chi phí,
   prompt caching.
4. **Trước khi public:** tài liệu, làm cứng bảo mật, Postgres + Alembic.
