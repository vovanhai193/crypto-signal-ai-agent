# Trade Reviewer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mỗi tín hiệu live được chấp nhận có review 2 lượt (Analyst mù → Critic) trả lời vào tin Telegram gốc, lưu DB để đo theo verdict.

**Architecture:** Fact thuần ở `toolkit/reviewer.py`; vòng tool-calling ở `scripts/trade_review.py` (dùng lại `_call_tool` của `local_run`); service thêm `POST /signals/{id}/review`, cột `review`/`review_verdict`, tin trả lời, stats, Sheet; cron riêng mỗi 5'.

**Tech Stack:** Python 3.12, pandas/numpy, ccxt, FastAPI, SQLAlchemy, OpenAI SDK → OpenRouter, pytest.

**Spec:** `docs/superpowers/specs/2026-12-19-trade-reviewer-design.md`

## Global Constraints

- toolkit chỉ trả fact, không `if` quyết định; chỉ dùng nến đã đóng (`fetch_ohlcv` mặc định).
- Không đặt lệnh, không API key sàn; Telegram chỉ service gửi; reviewer không sửa entry/SL/TP.
- Mọi tham số ở `config/config.yaml` mục `reviewer`; secret chỉ trong `.env`.
- Tool LLM không bao giờ raise: lỗi → `{"error": ...}`.
- Text LLM vào Telegram phải `html.escape`.

## Review Focus

- Tín hiệu đã đóng trước khi review chạy → vẫn review & trả lời (không crash vì không còn trong GET /signals): cron chỉ lấy tín hiệu đang mở; tín hiệu đóng trước lượt review bị bỏ qua — chấp nhận, ghi trong doc.
- Review gửi 2 lần (2 cron chồng / retry) → endpoint trả 409 lần 2, không gửi Telegram lần 2 (test ở Task 3).
- Model không gọi `submit_*` (trả text) → nhắc tối đa 2 lần, sau đó FAILED (test ở Task 4).
- Thiếu dữ liệu phái sinh / orderbook (Binance lỗi) → field null, phần còn lại vẫn trả (test ở Task 1/2).
- Coin mới ít nến 1d (< 200) → EMA200 null, không lỗi (test ở Task 1).

---

### Task 1: Fact đa khung + mức giá + hình học + odds (`toolkit/reviewer.py`)

**Files:** Create `toolkit/reviewer.py`, `tests/test_reviewer_facts.py`. Modify `shared/config.py` (`ReviewerConfig`, `AppConfig.reviewer` mặc định), `config/config.yaml`.

**Interfaces — Produces:**
- `timeframe_view(df: pd.DataFrame, swing: int) -> dict` — keys: `close, change_pct_10, ema{20,50,200}{value,dist_atr,slope_pct}, rsi14, atr, atr_pct, atr_percentile, structure{highs,lows,sequence,last_break}, range_position_50, rel_volume`.
- `key_levels(frames: dict[str, pd.DataFrame], price: float, atr: float, swing: int, merge_atr: float) -> dict` — `{"above": [...], "below": [...]}` mỗi phần tử `{price, touches, timeframes, dist_pct, dist_atr}`; cộng `period_levels(d1)` (PDH/PDL/PWH/PWL).
- `trade_geometry(trade: dict, frames: dict, levels: dict, live_price: float|None) -> dict`.
- `equal_levels(df, swing: int, tol_atr: float) -> list[dict]` (pool chưa bị quét).
- `orderbook_walls(order_book: dict, band_pct: float, top: int) -> dict`.
- `setup_odds(m15: pd.DataFrame, trade: dict, horizon_bars: int, paths: int, block: int, seed: int) -> dict` — `{p_tp_first, p_sl_first, p_neither, breakeven_winrate, rr}`.
- `return_correlation(a: pd.Series, b: pd.Series) -> dict` — `{corr, beta}`.
- `ReviewerConfig`: `enabled, analyst_model, critic_model, fallback_models, max_turns, max_age_minutes, cron, timeframes, swing, level_merge_atr, odds_paths, odds_block_bars, odds_history_bars`.

- [ ] Test chuỗi nến biết trước: xu hướng tăng → `sequence` có HH/HL, `last_break.direction == "up"`; 150 nến → `ema200` null; `key_levels` gộp 2 swing cách < `merge_atr` thành 1 mức `touches=2`; `trade_geometry` LONG có mức cản giữa entry và TP → liệt kê với `r` đúng; `setup_odds` trên chuỗi tăng đều → `p_tp_first > p_sl_first`, cùng seed → cùng kết quả; `orderbook_walls` tìm đúng mức lớn nhất.
- [ ] Chạy fail → implement → pass → `uv run pytest` xanh → commit.

### Task 2: Tool cho LLM (`scripts/review_tools.py`)

**Files:** Create `scripts/review_tools.py`, `tests/test_review_tools.py`.

**Interfaces — Produces:** `REVIEW_TOOL_SCHEMAS: list`, `ANALYST_SUBMIT_SCHEMA`, `CRITIC_SUBMIT_SCHEMA`, `make_review_tool_fns(cfg, exchange, trade: dict) -> dict` với key `get_mtf_view(symbol)`, `get_key_levels()`, `get_trade_geometry()`, `get_liquidity_map()`, `get_derivatives()`, `get_market_context()`, `get_setup_odds()`, `get_candles(symbol, timeframe, limit=60)`.

- [ ] Test với exchange giả: mỗi tool trả dict; exchange raise → `{"error"}`; `get_derivatives` khi funding lỗi → `funding: null` còn OI vẫn có; `get_candles` cắt `limit` ≤ 150; schema submit có `required` đúng.
- [ ] Implement → pass → commit.

### Task 3: Service — lưu review, endpoint, Telegram, stats, Sheet

**Files:** Modify `service/models.py` (`review` JSON, `review_verdict` String), `service/store.py` (`set_review(signal_id, review, verdict) -> SignalRecord|None`), `shared/schemas.py` (`ReviewPayload`), `service/app.py` (`POST /signals/{id}/review`, `review_verdict` trong GET /signals), `service/telegram.py` (`format_review_message(record, review) -> str`), `service/stats.py` (`by_review_verdict`), `service/sheets_sync.py` (cột + Summary). Tests: `tests/test_review_service.py`.

- [ ] Test: POST lần 1 → 200, lưu, gửi Telegram `reply_to=telegram_message_id`; lần 2 → 409, không gửi; id lạ → 404; verdict FAILED → lưu, không gửi; message escape `<`; `compute_stats` có `by_review_verdict`; Sheet header có `review_verdict`.
- [ ] Implement → pass → commit.

### Task 4: Vòng 2 lượt (`scripts/trade_review.py`) + SKILLs + cron

**Files:** Create `scripts/trade_review.py`, `.claude/skills/trade-review-analyst/SKILL.md`, `.claude/skills/trade-review-critic/SKILL.md`, `deploy/run_review.sh`, `tests/test_trade_review.py`. Modify `scripts/deploy_cron.py` (dòng reviewer), `deploy/provision.sh` (log), `tests/test_deploy_cron.py`.

**Interfaces — Produces:** `run_pass(client, model_kwargs, system: str, user: str, tools, tool_fns, submit_name: str, max_turns: int, out) -> dict|None`; `review_signal(signal: dict, cfg, client, exchange, out) -> dict` (trả `{"verdict", "analyst", "critic", ...}`); `pending(signals: list, max_age_minutes, now) -> list`; CLI `python -m scripts.trade_review [--signal-id N] [--dry-run]` và `--trade SYMBOL DIR ENTRY SL TP[,TP]`.

- [ ] Test với client LLM giả: Analyst gọi tool rồi `submit_analysis` → trả dict; user message của Analyst không chứa `reasons`/`method`; Critic nhận được bản Analyst + reasons; model trả text không submit → nhắc, hết lượt → None → verdict FAILED; `pending` lọc đã review / quá tuổi.
- [ ] Implement → pass → commit.

### Task 5: Docs + dry-run thật

- [ ] Cập nhật CLAUDE.md, `docs/api.md`, `deploy/README.md`.
- [ ] `uv run python -m scripts.trade_review --trade ... --dry-run` 1 lần thật (tốn ít credit), đọc log.
- [ ] `uv run pytest` xanh, tự review (`code-review`), sửa, commit.
