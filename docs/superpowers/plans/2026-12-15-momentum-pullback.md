# Momentum Pullback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chạy paper phương pháp `momentum-pullback` song song với `trend-pullback`, ra đúng các lệnh như replay, không ảnh hưởng phương pháp cũ.

**Architecture:** `toolkit/momentum.py` tính fact, `service/momentum_rules.py` quyết định (hàm thuần), `service/momentum.py` chạy cron 15 phút trong container: lưu kế hoạch chờ vào bảng `entry_plans`, M15 xác nhận thì gọi luồng nhận tín hiệu dùng chung. AI chấm kèm chạy riêng trên host, không chặn lệnh.

**Tech Stack:** Python 3.12, uv, pandas, pydantic, SQLAlchemy + SQLite, FastAPI, ccxt, OpenRouter (SDK `openai`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-15-momentum-pullback-design.md`

## Global Constraints

- Không code đặt lệnh, không API key sàn; chỉ public market data.
- Telegram tín hiệu chỉ gửi sau khi `validate_signal` chấp nhận.
- Hành vi của `trend-pullback` (trần, chặn trùng, hạn lệnh, shadow) không đổi. 405 test hiện có phải luôn xanh; chỉ được sửa chữ ký hàm trong test cũ, không sửa kỳ vọng.
- Mọi ngưỡng ở mục 2 của spec nằm trong `config.yaml` khối `momentum`; `enabled: false` mặc định.
- LONG và SHORT dùng chung một đường code qua `sg`, không viết hai bản. Mọi test luật ở Task 2, 3, 4 chạy cho cả hai chiều bằng fixture `mirror(frame)` (`giá → 2000 − giá`, đổi high/low) trong `tests/momentum_helpers.py`; bảng đối chiếu ở mục 2.7.1 của spec là chuẩn.
- Quyết định chỉ dùng nến đã đóng. Không `pandas-ta`.
- Tên phương pháp: `momentum-pullback`. Tên nhánh chấm (`track`): `live`, `extreme_market`, `extreme_coin`, `weak_push`, `deep_pullback`, `h1_loose_strong`. Mọi track trừ `live` là shadow và dùng làm `skip_reason`.
- Quy ước hướng: `sg = 1` LONG, `-1` SHORT. Thời gian trong DB và plan là epoch giây của **giờ mở nến**.
- Commit ở mỗi task chỉ thực hiện trên nhánh riêng `feat/momentum-pullback`; push và deploy phải hỏi người dùng.

## Review Focus

1. **Cron trễ hoặc mất một lượt**: M15 đã xác nhận từ nến cũ thì không vào theo giá cũ; plan đóng với lý do `missed_trigger` (Task 4).
2. **Binance lỗi một phần universe**: không đủ 80% coin thì không kết luận được "thị trường tăng điên"; bỏ lượt quét, không vào lệnh, không coi là thị trường bình thường (Task 6).
3. **Hai phương pháp cùng coin, cùng giờ**: cả hai đều được lưu, không bên nào báo trùng (Task 5).
4. **Container khởi động lại khi đang có plan chờ**: plan tiếp tục từ DB, không tạo lệnh lần hai (Task 6).
5. **AI trả về chữ lạ, HTML, hoặc không phải JSON**: không chấm, không gửi tin hỏng, tín hiệu giữ nguyên (Task 8).

## File Structure

| File | Trách nhiệm |
|---|---|
| `scripts/research/momentum_pullback.py` (mới) | Replay tham chiếu độc lập; xuất danh sách lệnh chuẩn |
| `docs/research/momentum-pullback.md` (mới) | Kết quả nghiên cứu |
| `toolkit/momentum.py` (mới) | Fact: xu hướng, nhịp đẩy, độ hồi, nến H1/M15, mức TP, trạng thái thị trường |
| `service/momentum_rules.py` (mới) | Chọn track, tạo plan, xét plan, SL/TP. Không I/O |
| `service/plans.py` (mới) | Đọc/ghi `entry_plans` |
| `service/intake.py` (mới) | validate → lưu → Telegram, và lưu shadow; dùng chung cho API và cron |
| `service/migrate_signals_unique.py` (mới) | Đổi ràng buộc duy nhất của `signals`, có sao lưu |
| `service/momentum.py` (mới) | Cron: tải dữ liệu, trạng thái thị trường, vòng lặp plan và quét |
| `scripts/momentum_review.py` (mới) | AI chấm kèm |
| `.claude/skills/momentum-pullback/SKILL.md` (mới) | Cách AI chấm |
| Sửa | `shared/config.py`, `shared/schemas.py`, `config/config.yaml`, `service/{app,models,store,validate,tracker,telegram,stats,sheets_sync}.py`, `scripts/monitor.py`, `deploy/{provision.sh,README.md}`, `.dockerignore`, `CLAUDE.md`, `docs/api.md` |

---

### Task 1: Replay tham chiếu và danh sách lệnh chuẩn

Dữ liệu và script gốc nằm ở `data/research/` (gitignore): `data.pkl`, `m15.pkl`, `reference_replay.py`, `reference_trades.pkl`.

**Files:**
- Create: `scripts/research/momentum_pullback.py`, `docs/research/momentum-pullback.md`, `tests/fixtures/momentum_golden.csv`
- Modify: `.dockerignore` (thêm `data/`)

**Interfaces:**
- Produces: `python -m scripts.research.momentum_pullback --out tests/fixtures/momentum_golden.csv`. CSV có cột `symbol,direction,x_ts,h1_ts,trigger_ts,entry,stop_loss,tp1,tp2,tier,r_net` (`tp2` trống khi một TP; `r_net` đã trừ phí 0.1% notional).
- Script **không** import `toolkit/momentum.py` hay `service/`: nó là bản đối chứng độc lập. Được dùng `toolkit.indicators` và `htf_levels_factory` (`HTF_LB=8`).

- [ ] **Step 1:** Rút gọn `reference_replay.py` thành script trên, chỉ giữ bộ luật cuối của spec và các track shadow (`--track <tên>`). Bỏ mọi biến thể khác.
- [ ] **Step 2:** Chạy `RESEARCH_DIR=data/research uv run python -m scripts.research.momentum_pullback --out tests/fixtures/momentum_golden.csv`.
  Expected: `623 trades, win 44%, +0.176R, total +110R, maxDD 41R`; đúng các cặp (coin, hướng, giờ H1) trong `reference_trades.pkl` và `r_net` lệch dưới 1e-6.
- [ ] **Step 3:** Chạy từng track shadow, ghi bảng số lệnh / thắng / R ± sai số vào `docs/research/momentum-pullback.md`, kèm mục 3 của spec và câu "số chọn sau nhiều lần thử trên cùng dữ liệu".
- [ ] **Step 4:** Commit `research: reference replay and golden trades for momentum-pullback`.

### Task 2: Config và fact

**Files:**
- Create: `toolkit/momentum.py`, `tests/test_momentum_facts.py`
- Modify: `shared/config.py`, `config/config.yaml`, `tests/test_config.py`

**Interfaces:**
- Produces, `MomentumConfig` ở `AppConfig.momentum` (mặc định như sau, `config.yaml` ghi đủ):
  `enabled=False`, `min_trend_gap_atr=0.5`, `min_atr_pct=0.8`, `push_lookback_bars=30`, `push_min_hours=6`, `push_max_hours=48`, `push_min_atr=4.0`, `medium_speed=0.27`, `strong_speed=0.49`, `strong_zone=[0.382,0.618]`, `medium_zone=[0.5,0.786]`, `weak_zone=[0.618,0.786]`, `max_depth=0.786`, `near_low_atr=0.1`, `small_body_atr=0.3`, `small_bars=3`, `long_wick_ratio=0.5`, `pending_hours=4`, `touch_atr=0.15`, `engulf_bars=3`, `sl_buffer_atr=0.3`, `min_risk_atr=0.25`, `max_risk_atr=5.0`, `old_low_buffer_atr=0.2`, `tp2_extension=0.272`, `fixed_tp1_r=1.25`, `min_tp2_r=2.0`, `max_tp_r=9.99`, `max_level_r=10.0`, `extreme_speed=1.0`, `extreme_push_pct=25`, `extreme_atr_pct=4`, `extreme_btc_range_pct=5`, `extreme_breadth_share=0.30`, `extreme_breadth_move_pct=10`, `min_breadth_coverage=0.8`, `spacing_hours=12`, `max_active_per_symbol=1`, `max_active_total=20`, `expire_hours=24`, `review_deadline_minutes=15`, `stale_minutes=40`.
- Produces, `toolkit/momentum.py` (frame có cột `timestamp, open, high, low, close, volume`; `t`, `j` là vị trí nến):

```python
@dataclass(frozen=True)
class Push:
    sg: int; x_i: int; x: float; o: float; speed: float
    @property
    def leg(self) -> float: ...        # abs(x - o)
    @property
    def pct(self) -> float: ...        # leg / o * 100

@dataclass(frozen=True)
class H1Reaction:
    near_low: bool; swallow50: bool; small3: bool
    ref_one: float                     # SHORT: high của nến t; LONG: low
    ref_three: float                   # cực trị của 3 nến cuối

def trend_4h(h4, price: float, min_gap_atr: float) -> int                 # 1 | -1 | 0
def find_push(h1, atr_h1, t: int, sg: int, cfg) -> Push | None            # None: không có đoạn >= push_min_atr, hoặc X là nến t
def pullback_depth(h1, push: Push, t: int) -> float                       # nến x_i+1..t
def h1_reaction(h1, push: Push, t: int, atr: float, cfg) -> H1Reaction
def m15_rejection(m15, j: int, start: int, ref: float, sg: int, atr: float, cfg) -> str | None   # "wick" | "engulf"
def swing_levels(h4, sg: int, lookback: int, window: int = 400) -> list[float]   # LONG: swing high; SHORT: swing low
def btc_range_pct(btc_h1) -> float                                        # 6 nến cuối: (max high - min low) / close cuối
def breadth_share(closes: dict[str, pd.Series], move_pct: float) -> float # đổi giá so với 24 nến trước
```

Chi tiết dễ làm sai: giá bằng nhau thì `x_i` là nến **đầu tiên**; ATR của lực đẩy lấy tại `x_i`, ATR của mọi phép khác lấy tại `t`; lực dùng `High[x_i − w]` (SHORT), còn `O` là cực trị của `[x_i − w, x_i)`.

- [ ] **Step 1: Viết test fail** trong `tests/test_momentum_facts.py`. Mỗi test tham số hóa SHORT và bản gương LONG (`giá → 2000 − giá`, đổi high/low):

```python
def test_speed_uses_the_fastest_window_not_the_flat_hours_before_it():
    # 40 nến ngang ở 1100, rồi giảm 100 trong 10 nến, ATR = 10 -> 1.0 ATR/giờ
    p = find_push(h1, atr, t, -1, CFG)
    assert p.speed == pytest.approx(1.0, rel=0.05)

def test_no_push_below_four_atr(): assert find_push(flat, atr, t, -1, CFG) is None
def test_depth_ignores_the_candle_that_made_x(): assert pullback_depth(h1, push, t) == pytest.approx(0.45)
def test_near_low_accepts_a_close_a_tenth_of_atr_above_the_previous_low(): ...  # low+0.09*ATR True, low+0.11*ATR False
def test_swallow50_uses_the_midpoint_including_wicks_and_any_previous_colour(): ...
def test_long_wick_counts_as_a_small_body(): ...      # thân 0.6 ATR, râu trên 55% -> small3 True
def test_small3_needs_three_bars_after_x(): ...
def test_wick_rejection_needs_a_close_back_under_ref(): ...   # cách ref 0.14 ATR "wick", 0.16 ATR None
def test_engulf_within_three_candles_of_the_false_break(): ...   # nến thứ 3 "engulf", thứ 4 None
def test_engulf_ignores_candles_before_start(): ...
```

  Trong `tests/test_config.py`: `test_momentum_tiers_must_ascend` (đặt `strong_speed` < `medium_speed` → `ConfigError`), `test_momentum_zones_must_ascend`, `test_momentum_block_is_optional_and_off`.
- [ ] **Step 2:** `uv run pytest tests/test_momentum_facts.py tests/test_config.py -q` → FAIL vì chưa có module.
- [ ] **Step 3:** Viết `MomentumConfig`, kiểm tra trong `load_config()`, và các hàm trên.
- [ ] **Step 4:** Chạy lại → PASS; `uv run pytest -q` xanh.
- [ ] **Step 5:** Commit `feat: momentum facts and config`.

### Task 3: Luật tạo plan

**Files:**
- Create: `service/momentum_rules.py`, `tests/test_momentum_rules.py`

**Interfaces:**
- Consumes: Task 2.
- Produces:

```python
@dataclass(frozen=True)
class MarketState:
    h1_ts: int; btc_range_pct: float; breadth: float
    def extreme(self, cfg: MomentumConfig) -> bool: ...

@dataclass(frozen=True)
class PlanDraft:
    symbol: str; direction: Direction; track: str; tier: str      # strong | medium | weak
    x: float; x_ts: int; o: float; atr: float; zone_hi: float
    ref: float; h1_ts: int; levels: list[float]; facts: dict

def scan_symbol(symbol: str, h1, h4, market: MarketState, cfg: AppConfig) -> list[PlanDraft]   # xét nến H1 cuối của frame
```

- `facts` có: `speed, push_pct, depth, h1_signal, atr_pct, btc_range_pct, breadth, skip_reasons`.
- Cách chọn: tier → vùng → phải chạm vùng → điều kiện H1 theo tier → track là lý do đầu tiên theo thứ tự ở mục 2.9 của spec, không có lý do nào thì `live`. Mỗi lần quét một coin trả về tối đa một draft.
- `zone_hi`: mạnh 0.618; `deep_pullback`, vừa và yếu 0.786.

- [ ] **Step 1: Viết test fail:**

```python
def test_h1_signal_before_the_zone_is_ignored():        # lực yếu, hồi 0.5, nến nhấn chìm
    assert scan_symbol(...) == []
def test_signal_candle_may_have_left_the_zone():        # đỉnh hồi 0.55, nến tín hiệu nằm ở 0.40, lực vừa
    assert [d.track for d in scan_symbol(...)] == ["live"]
def test_strong_push_needs_near_low():                  # chỉ swallow50 -> ["h1_loose_strong"]
def test_strong_push_at_055_is_live():                  # zone_hi == 0.618
def test_strong_push_past_0618_is_deep_pullback():      # zone_hi == 0.786
def test_small3_alone_uses_the_highest_of_three_highs():
def test_small3_with_swallow50_uses_the_signal_candle_high():
def test_extreme_market_outranks_extreme_coin():        # track extreme_market, facts["skip_reasons"] có cả hai
def test_beyond_0786_creates_nothing():
def test_sui_2026_12_15_is_strong_touched_zone_but_not_pending():
    # fixture tests/fixtures/sui_2026_12_15.json: H1/H4 tới nến 20:00 giờ VN
    assert tier == "strong" and 0.44 < depth < 0.46 and scan_symbol(...) không có track "live"
def test_mirrored_candles_give_the_opposite_direction_and_the_same_track(): ...   # x, o, ref phản chiếu; tier, depth bằng nhau
```

- [ ] **Step 2:** Chạy → FAIL. Fixture SUI tải bằng `fetch_ohlcv` từ Binance public, cắt đúng tới nến 13:00 UTC.
- [ ] **Step 3:** Viết `scan_symbol`.
- [ ] **Step 4:** Chạy → PASS. **Step 5:** Commit `feat: momentum plan selection`.

### Task 4: Xét plan trên M15, SL/TP, khớp replay

**Files:**
- Modify: `service/momentum_rules.py`, `tests/test_momentum_rules.py`
- Create: `tests/test_momentum_parity.py`, `tests/fixtures/momentum_candles.json.gz`, `scripts/research/momentum_parity.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class PlanResult:
    status: str                 # PENDING | TRIGGERED | CANCELLED | EXPIRED
    reason: str | None          # new_extreme | too_deep | timeout | risk_out_of_range | missed_trigger
    trigger_ts: int | None = None; trigger: str | None = None
    entry: float | None = None; stop_loss: float | None = None
    take_profits: list[float] | None = None

def evaluate_plan(plan, m15, cfg: AppConfig) -> PlanResult       # plan: PlanDraft hoặc dòng DB cùng tên thuộc tính
def targets(plan, entry: float, stop_loss: float, cfg) -> list[float]
```

- `m15` bắt đầu từ `x_ts + 3600`. Nến được xét: giờ mở trong `[h1_ts + 3600, h1_ts + 3600 + 4h)`. Trên mỗi nến, theo thứ tự: tạo cực trị mới → hủy; vượt `zone_hi` → hủy; trigger bằng `m15_rejection`.
- SL dùng cực trị M15 từ `x_ts + 3600` tới hết nến trigger.
- `missed_trigger`: nến trigger không phải nến cuối của `m15`. Parity gọi hàm với frame cắt tới từng nến, nên không gặp trường hợp này.
- `targets`: `n1 = (khoảng cách tới X)/R − 0.2·ATR/R`. `n1 ≥ 9.8` → một TP tại `n1`, kẹp 9.99R. `1 ≤ n1 < 9.8` → TP2 = `min(max(X + 27.2% leg, 2R, n1 + 0.1R), 9.99R)`. `n1 < 1` → 1.25R và mức gần nhất trong **3 swing gần entry nhất** cùng `X`, thỏa `mức − 0.2 ATR ≥ 2R` và `mức ≤ 10R`.

- [ ] **Step 1: Viết test fail:**

```python
def test_rising_m15_stays_pending(): ...
def test_new_low_cancels_before_a_trigger_on_the_same_candle(): ...      # reason == "new_extreme"
def test_trigger_on_an_older_candle_is_missed(): ...                     # status CANCELLED, reason "missed_trigger"
def test_sixteenth_candle_counts_and_seventeenth_expires(): ...
def test_stop_is_above_the_current_pullback_top_plus_buffer(): ...
def test_targets_before_and_beyond_the_old_low():
    # SHORT entry 0.5510, SL 0.5568, X 0.5316, O 0.5835, ATR 0.0064
    assert tps == pytest.approx([0.53288, 0.51748], abs=1e-4)
def test_long_mirror_gives_the_same_r_for_sl_tp1_tp2(): ...
def test_near_old_low_falls_back_to_1_25r(): ...
def test_no_second_level_means_single_target(): ...
def test_no_target_exceeds_validate_limits(): ...                        # quét n1 từ 0.2 tới 15: geometry_rr <= 10, TP2 >= 2R, TP1 >= 1R
```

- [ ] **Step 2:** Chạy → FAIL. **Step 3:** Viết hai hàm. **Step 4:** Chạy → PASS.
- [ ] **Step 5: Test khớp replay.** `scripts/research/momentum_parity.py` chạy `scan_symbol` + `evaluate_plan` thật trên `data/research/*.pkl` với frame cắt đúng độ dài live (H1 499, H4 400), gồm luật một lệnh mỗi nhịp, cách 12 giờ và kiểm tra thị trường lúc trigger; so với `momentum_golden.csv`.
  Expected: `623/623 matched, 0 extra`; entry/SL/TP lệch tương đối dưới 1e-4. Lệch do EMA/ATR khởi động từ lịch sử ngắn phải được in từng dòng và giải thích trong `docs/research/momentum-pullback.md`; không được nới ngưỡng để qua.
  `tests/test_momentum_parity.py` chạy cùng phép so trên fixture nhỏ: 3 coin có nhiều lệnh nhất, 30 ngày, phải có ít nhất 5 LONG và 5 SHORT, kèm breadth/BTC đã tính sẵn (dưới 1 MB).
- [ ] **Step 6: Test không nhìn trước:** `test_results_do_not_change_when_future_candles_are_appended` — so draft và kết quả tại 50 thời điểm khi có và không có 20 nến phía sau bị cắt đi.
- [ ] **Step 7:** Commit `feat: momentum entry evaluation, verified against the replay`.

### Task 5: DB, chống trùng và trần theo phương pháp, hạn lệnh, luồng nhận tín hiệu chung

**Files:**
- Create: `service/intake.py`, `service/plans.py`, `service/migrate_signals_unique.py`, `tests/test_intake.py`, `tests/test_plans.py`, `tests/test_migrate_signals_unique.py`
- Modify: `service/models.py`, `service/store.py`, `service/validate.py`, `service/app.py`, `service/tracker.py`, `shared/schemas.py`

**Interfaces:**
- Produces:

```python
# shared/schemas.py
MOMENTUM_METHOD = "momentum-pullback"
# SignalPayload, ShadowSetupPayload: facts: dict | None = None. SkipReason thêm mọi track shadow.

# service/store.py
OpenSignalInfo(symbol, direction, opened_at, method)
SignalStore.find_by_candle(symbol, direction, candle_ts, method)
SignalStore.has_active_shadow(symbol, direction, method, skip_reason=None)
SignalStore.last_signal_at(symbol: str, method: str) -> datetime | None

# service/validate.py
@dataclass(frozen=True)
class SignalLimits: dedupe_hours: float; max_active_per_symbol: int; max_active_total: int
def limits_for(method: str, cfg: AppConfig) -> SignalLimits
validate_signal(payload, risk_cfg, limits, live_price, open_signals, now=None, *, ltf_atr)   # chỉ đếm open_signals cùng method

# service/intake.py
@dataclass(frozen=True)
class IntakeResult: status: str; signal_id: int | None; errors: list[str]; notified: bool = False   # accepted | duplicate | rejected | unavailable
def accept_signal(payload, store, cfg, price_fetcher, atr_fetcher, telegram_client=None, journal=True) -> IntakeResult
def record_shadow(store, payload, errors=None) -> tuple[int, dict]

# service/plans.py
class PlanStore:
    def __init__(self, store: SignalStore)
    def add(self, draft: PlanDraft) -> bool                     # False nếu đã có
    def pending(self) -> list[EntryPlanRecord]
    def resolve(self, plan_id: int, status: str, reason: str | None, signal_id=None, shadow_id=None) -> None
    def push_used(self, symbol: str, direction: str, x_ts: int, track: str) -> bool    # đã có lệnh ở track này
    def cancel_siblings(self, plan) -> int                      # plan chờ còn lại cùng nhịp, cùng track
    def recent(self, limit: int = 50) -> list[EntryPlanRecord]

# service/tracker.py
def expiry_for(record, cfg: AppConfig) -> tuple[str, int]       # trend: (ltf của preset, expire_after_bars); momentum: ("15m", expire_hours * 4)
```

- Bảng `entry_plans`: các trường của `PlanDraft` + `status, reason, created_at, resolved_at, signal_id, shadow_id`; duy nhất `(symbol, direction, x_ts, h1_ts, track)`.
- `signals`: thêm `facts`, `ai_verdict`, `ai_confidence`, `ai_reason`, `ai_reviewed_at`; `shadow_signals`: thêm `facts`. Ràng buộc mới `uq_signal_candle_method (method, symbol, direction, candle_ts)`.
- Lệnh momentum: `htf="4h"`, `ltf="15m"`, `candle_ts` = giờ mở nến M15 xác nhận. Nhờ vậy cửa sổ 96 nến của tracker bắt đầu ngay sau lúc vào lệnh, giống replay.
- Shadow momentum: một dòng mở mỗi (coin, hướng, track), **không** bị lệnh thật đang mở chặn. Shadow `trend-pullback` giữ luật cũ, chỉ nhìn bản ghi cùng phương pháp.
- `POST /signals`, `POST /shadow-setups`, `POST /agent-runs` trả 422 `method_not_allowed` khi `method == MOMENTUM_METHOD`: agent không tự nhận được là momentum.
- `accept_signal(journal=False)` không ghi `agent_runs`; cron momentum dùng giá trị này để lịch sử của agent không lẫn.

- [ ] **Step 1: Viết test fail:**

```python
def test_same_candle_same_coin_two_methods_are_both_stored(): ...
def test_momentum_open_signal_does_not_block_trend(): ...          # và chiều ngược lại; cả trần tổng 20/20
def test_rejected_momentum_goes_to_shadow_without_agent_run(): ...
def test_momentum_shadow_recorded_while_live_is_open(): ...
def test_two_tracks_do_not_block_each_other(): ...
def test_agent_cannot_post_as_momentum(): ...                      # 422 ["method_not_allowed"]
def test_momentum_expires_exactly_24h_after_entry(): ...           # H1 tín hiệu cách entry 3 giờ 45 phút
def test_trend_expiry_unchanged(): ...
def test_plan_add_is_idempotent_and_survives_reopen(): ...
def test_migration_keeps_every_row_and_id(): ...                   # DB dựng bằng schema cũ, gồm cả dòng đã đóng
def test_migration_twice_is_a_noop(): ...
def test_migration_failure_leaves_the_original_table(): ...        # lỗi giữa chừng -> rollback
```

- [ ] **Step 2:** Chạy → FAIL.
- [ ] **Step 3:** Chuyển phần thân `create_signal` và `_record_shadow` sang `service/intake.py` trước, chạy `tests/test_app.py` và `tests/test_shadow.py` xanh, rồi mới thêm `method`.
- [ ] **Step 4:** Viết migration `python -m service.migrate_signals_unique`: sao lưu bằng `sqlite3.Connection.backup` thành `signals-before-momentum.db` cạnh DB (đã có file thì dừng, không ghi đè), `BEGIN IMMEDIATE`, tạo `signals_new` từ DDL của model, chép cột chung, so số dòng và tổng `id`, đổi tên, commit. Đã có ràng buộc mới thì in `nothing to do`.
- [ ] **Step 5:** `uv run pytest -q` → xanh. **Step 6:** Commit `feat: per-method limits, entry plans, shared signal intake`.

### Task 6: Cron momentum

**Files:**
- Create: `service/momentum.py`, `tests/test_momentum_runner.py`
- Modify: `service/telegram.py`, `tests/test_telegram.py`

**Interfaces:**
- Consumes: Task 3–5.
- Produces: `run_once(cfg, store, plans, exchange, now: datetime, state_path: Path, dry_run=False, send=...) -> RunSummary` (`pending, triggered, cancelled, created, errors`); CLI `python -m service.momentum [--dry-run]`.
- Thứ tự mỗi lượt:
  1. `enabled: false` và không `--dry-run` → in `disabled`, thoát 0.
  2. DB còn ràng buộc cũ → báo lỗi, không chạy.
  3. Đầu giờ: tải H1 (499 nến) của universe → tính `MarketState`, ghi nguyên tử vào `state_path` (`/app/data/momentum_state.json`). Giờ khác: đọc lại; nếu không phải của nến H1 vừa đóng thì tính lại.
  4. Mỗi plan đang chờ: tải M15 → `evaluate_plan`. `TRIGGERED` track `live`: kiểm tra cách 12 giờ và nhịp đã dùng; thị trường cực đoan thì chuyển thành shadow `extreme_market`; còn lại gọi `accept_signal`. Được nhận → `cancel_siblings`. Bị từ chối không chiếm nhịp. Track khác: `record_shadow`.
  5. Đầu giờ: tải H4 (400 nến), `scan_symbol`, `plans.add`. Bỏ nhịp đã dùng ở track đó.
  6. Phút 46: làm mới universe (`fetch_top_symbols`) vào `state_path`; lượt đầu giờ dùng lại danh sách này, chỉ tải mới khi thiếu hoặc cũ hơn 3 giờ. Cách này tránh dồn request vào phút `:02` của agent.
- Một dòng log cuối mỗi lượt: `2026-12-16T01:01:20Z momentum ok pending=3 triggered=0 cancelled=1 created=2` hoặc `... momentum failed <lý do>`.
- `reasons` trong tin: lực đẩy + mức, độ hồi, tín hiệu H1, kiểu phản ứng M15 + đỉnh H1, đáy cũ. Dòng đầu tin: `🧪 MOMENTUM · <symbol> <hướng>`; tin 2R/TP1/đóng lệnh của momentum cũng có `🧪`.

- [ ] **Step 1: Viết test fail** với exchange giả trả frame cố định:

```python
def test_h1_signal_creates_a_plan_and_sends_nothing(): ...
def test_m15_rejection_sends_one_signal_and_cancels_siblings(): ...        # tham số hóa LONG và SHORT, kiểm cả phía SL/TP
def test_running_twice_on_the_same_candle_changes_nothing(): ...
def test_restart_between_runs_keeps_the_plan_and_never_enters_twice(): ...
def test_market_turning_extreme_before_the_trigger_goes_to_shadow(): ...
def test_below_80_percent_coverage_skips_entries_and_scan(): ...      # plan vẫn PENDING, log "failed"
def test_one_coin_failing_does_not_stop_the_others(): ...
def test_twelve_hours_between_trades_on_a_coin(): ...
def test_rejected_signal_does_not_use_up_the_push(): ...
def test_disabled_does_nothing_and_dry_run_never_writes(): ...
def test_trend_message_has_no_momentum_label(): ...
```

- [ ] **Step 2:** Chạy → FAIL. **Step 3:** Viết runner và nhãn tin. **Step 4:** `uv run pytest -q` → xanh.
- [ ] **Step 5:** Chạy thử thật, không ghi: `DATABASE_URL=sqlite:///./tmp_momentum.db uv run python -m service.momentum --dry-run`. Expected: in danh sách draft hoặc `created=0`, không có dòng lỗi, không tạo file DB.
- [ ] **Step 6:** Commit `feat: momentum cron runner`.

### Task 7: Thống kê, Sheet, monitor, cron

**Files:**
- Modify: `service/stats.py`, `service/sheets_sync.py`, `service/app.py`, `scripts/monitor.py`, `deploy/provision.sh`, `deploy/README.md` và test tương ứng

**Interfaces:**
- Produces:
  - `compute_stats()["by_method"][m]` thêm `total, active, expired, breakeven, overall_avg_rr`; khóa cũ giữ nguyên.
  - Tab `Summary`: cột `Metric, Value` giữ nguyên, thêm một cột cho mỗi phương pháp. Tab `Shadow Summary`: thêm cột `method`, nhóm theo (phương pháp, lý do).
  - `GET /signals` trả thêm `facts, ai_verdict, ai_confidence, ai_reason`; `GET /entry-plans?limit=50`, có token.
  - `evaluate_momentum_log(name: str, text: str, now: datetime, cfg) -> Check`: quá `momentum.stale_minutes` → `fail`; dòng cuối `failed` → `warn`. Chỉ gọi khi `momentum.enabled`.
  - "Kết luận agent" của monitor không đổi, vì momentum không ghi `agent_runs`.
- Cron (trong `provision.sh`, cùng logrotate cho hai log mới):

```
1,16,31,46 * * * * ... exec -T app flock -n -E 0 /tmp/momentum.lock uv run python -m service.momentum >> $APP_DIR/momentum.log 2>&1
4,19,34,49 * * * * ... cd $APP_DIR && flock -n -E 0 $APP_DIR/.momentum_review.lock uv run python -m scripts.momentum_review >> $APP_DIR/momentum_review.log 2>&1
```

- [ ] **Step 1: Viết test fail:** `test_summary_has_one_column_per_method`, `test_shadow_summary_separates_methods`, `test_entry_plans_requires_token`, `test_stale_momentum_log_is_a_failure`, `test_momentum_check_absent_when_disabled`.
- [ ] **Step 2:** FAIL → **Step 3:** viết → **Step 4:** `uv run pytest -q` xanh và `bash -n deploy/provision.sh`. Thêm `.momentum_review.lock` vào `.gitignore`.
- [ ] **Step 5:** Commit `feat: report momentum separately in stats, Sheet and monitor`.

### Task 8: AI chấm kèm

**Files:**
- Create: `.claude/skills/momentum-pullback/SKILL.md`, `scripts/momentum_review.py`, `tests/test_momentum_review.py`
- Modify: `service/app.py`, `service/store.py`, `service/telegram.py`, `shared/schemas.py`

**Interfaces:**
- Produces:

```python
class ReviewPayload(BaseModel):
    verdict: Literal["nên", "không nên"]; confidence: float   # 0..1
    reasons: list[str]                                        # 1..3 ý, mỗi ý tối đa 200 ký tự
    model: str | None = None

# POST /signals/{id}/review: 201; 404 không có; 409 đã chấm hoặc không phải momentum; 410 quá 15 phút
def parse_review(text: str) -> ReviewPayload | None           # None nếu không phải JSON hợp lệ
def build_prompt(signal: dict, skill: str) -> list[dict]
def review_pending(client, http, cfg, now) -> int
```

- Script đọc `GET /signals`, lấy lệnh momentum chưa chấm và còn trong hạn, gọi model theo `agent.model` + `fallback_models` (dùng `_completion_kwargs` của `scripts/local_run.py`). Service gửi nhận xét dạng trả lời vào tin gốc, escape HTML.
- `build_prompt` chỉ đưa vào: coin, hướng, entry/SL/TP, `facts`, `reasons`. Không đưa `last_price, current_r, mfe_r, mae_r, status`.
- SKILL.md gồm: khi nào KHÔNG nên theo, cách đọc lực đẩy/độ hồi/H1/M15, định dạng JSON trả về, và câu "không được đổi entry/SL/TP".

- [ ] **Step 1: Viết test fail:** `test_prompt_contains_no_price_after_entry`, `test_invalid_json_or_html_is_never_posted`, `test_late_review_is_410`, `test_second_review_is_409`, `test_review_text_is_escaped_and_replies_to_the_signal`, `test_llm_error_leaves_signal_untouched_and_exits_zero`, `test_trend_signal_cannot_be_reviewed`.
- [ ] **Step 2:** FAIL → **Step 3:** viết → **Step 4:** `uv run pytest -q` xanh. **Step 5:** Commit `feat: AI review of momentum signals, advisory only`.

### Task 9: Tài liệu và đưa lên VPS

**Files:**
- Modify: `CLAUDE.md`, `docs/api.md`, `deploy/README.md`

- [ ] **Step 1:** `CLAUDE.md`: thêm mục cho `momentum-pullback`; ghi rõ ngoại lệ "luật vào lệnh nằm trong `service/momentum_rules.py`, SKILL chỉ dạy cách chấm"; thêm khối `momentum` vào bảng config, hai cron mới, trần và shadow theo phương pháp. `docs/api.md`: endpoint và mã lỗi mới.
- [ ] **Step 2:** Chạy lại `momentum_parity.py` (623/623) và `uv run pytest -q`; commit `docs: momentum-pullback`.
- [ ] **Step 3: Hỏi người dùng trước khi push và deploy.** Khi được đồng ý:
  1. Sao chép `signals.db` từ volume về máy, chạy migration trên **bản sao**, và chạy tracker trên bản sao: lệnh cũ cho cùng `status` và `outcome_rr`.
  2. Trên VPS: tắt cron (`/etc/cron.d/crypto-futures-signal` → đổi tên có dấu chấm), `git pull`, build container với `enabled: false`, chạy migration, kiểm tra `/health` và `GET /signals`, rồi chạy `provision.sh` để cài cron.
  3. `service.momentum --dry-run` trong container qua ít nhất một đầu giờ: không lỗi, thời gian chạy dưới 60 giây.
  4. Đổi `enabled: true`, commit, pull, build lại. Theo dõi `momentum.log` qua 4 lượt và một lượt agent `:02`, không có 429.
- [ ] **Step 4:** Ghi ngày giờ bật vào `docs/research/momentum-pullback.md` làm mốc tính 100 lệnh.

**Quay lui:** đặt `momentum.enabled: false` và build lại. Lệnh momentum đang mở vẫn được tracker đóng bình thường. Không cần khôi phục DB, trừ khi migration báo sai số dòng.
