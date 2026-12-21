# D1 zone check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** trend-pullback and breakout-volume record a setup as shadow `d1_zone` instead of sending it when D1 runs against the trade and entry already sits at a strong D1 zone.

**Architecture:** A pure fact function `toolkit/htf_zones.py::d1_zone_facts` (no network) reads closed D1 bars. Both snapshots fetch D1, attach the facts and add `checks.clear_of_d1_zone` as the **last** check. The SKILLs map a false check to shadow `d1_zone`. A research script replays the rule on cached events of both methods before any deploy.

**Tech Stack:** Python 3.12, pandas, pydantic config, ccxt (public Binance data), pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-d1-zone-check-design.md`

## Global Constraints

- Only **closed** D1 bars feed a decision: `fetch_ohlcv(..., now=now)` live, frames cut at the decision bar in the replay (CLAUDE.md rule 4).
- `toolkit/` returns facts + `checks` only. The SKILL decides. No `if` that sends or blocks a trade in toolkit.
- Check name: `clear_of_d1_zone`. Shadow code: `d1_zone` (one code for both directions). Fact key: `d1_zone`.
- The new check goes **last** in each method's `checks`. Existing check order and existing SkipReason values do not change.
- Short is the exact mirror of long: peaks ↔ troughs, resistance ↔ support, above ↔ below.
- Missing or short D1 data (fewer bars than EMA50 needs) → `counter_trend: None`, `blocked: False`, check passes. Do not block on what you do not know.
- Per-method switch `method.methods.<name>.d1_zone_check` (default `true`). When off, the facts are still computed and returned, but the check is always `true`.
- Not in any screener. Not for liquidity-sweep. Trade Reviewer unchanged. `service/validate.py` unchanged.
- Initial config (calibrated later by the trader from the replay table):
  `bars: 150, swing: 3, lookback_days: 90, below_tol_atr: 0.3, above_tol_atr: 0.3, zone_types: [lower_high, broken_support, ema50], counter_trend: any`.
- Telegram copy, verbatim (the trader approves it at Task 4, step 1):
  - D1 with the trade: `✅ D1 cùng chiều lệnh`
  - D1 against, not at a zone: `✅ D1 đang hồi, cản D1 còn cách {x:.1f} ATR ngày` (SHORT: `hỗ trợ D1`)
  - D1 against, no zone on that side: `✅ D1 đang hồi, chưa có cản D1 phía trước` (SHORT: `hỗ trợ D1`)
  - No D1 data: `➖ Không đủ dữ liệu D1`
- Branch `feat/d1-zone-check`. Commit per task. **Ask before push/deploy.** The trader approves the Telegram copy and the replay result before merging.

## Review Focus

1. **Entry just past the zone (#40 ADA, 0.1342 vs lower high 0.1335):** counts as at the zone while within `above_tol_atr`. Test `test_entry_just_above_lower_high_is_blocked` in Task 1.
2. **D1 uptrend, entry right under an old high (#34–38 winners):** never blocked, however close. Test `test_uptrend_near_high_not_blocked` in Task 1.
3. **The running D1 bar:** a swing or close from the forming day must not count. Fixtures always pass closed bars, and a swing needs `swing` bars on its right. Test `test_unconfirmed_swing_ignored` in Task 1.
4. **A zone far beyond price:** a level the price closed past by more than `above_tol_atr` on D1 is broken and does not block. Test `test_zone_broken_by_close_not_blocked` in Task 1.
5. **Breakout entry differs from the breakout close (orderbook mid):** the check must use `geometry.entry_reference`. Test `test_breakout_d1_zone_uses_live_entry` in Task 3.

---

### Task 1: D1 zone facts + config

**Files:**
- Create: `toolkit/htf_zones.py`
- Modify: `shared/config.py` (new `D1ZonesConfig`; `AppConfig.d1_zones`; `MethodSettings.d1_zone_check: bool = True`; `ResolvedMethod.d1_zone_check: bool = True`, filled in `resolve_method`)
- Modify: `config/config.yaml` (a `d1_zones:` block with the Global Constraints values; no per-method lines needed, default true)
- Test: `tests/test_htf_zones.py`, `tests/test_config.py`

**Interfaces:**
- Produces: `D1ZonesConfig` (pydantic, fields `bars: int = 150`, `swing: int = 3`, `lookback_days: int = 90`, `below_tol_atr: float = 0.3`, `above_tol_atr: float = 0.3`, `zone_types: list[Literal["lower_high","broken_support","ema50"]]`, `counter_trend: Literal["ema50","structure","any"] = "any"`).
- Produces: `d1_zone_facts(d1: pd.DataFrame | None, direction: str, entry: float, cfg: D1ZonesConfig, atr_period: int) -> dict` returning
  `{"counter_trend": bool | None, "counter_reasons": list[str], "atr_d1": float | None, "zones": list[{"type": str, "level": float, "distance_atr": float}], "nearest": dict | None, "at_zone": bool, "blocked": bool}`.
  `d1` has columns `timestamp, open, high, low, close, volume` (the `fetch_ohlcv` frame), closed bars only.

Definitions (LONG; SHORT mirrored). Let `sign = +1` for LONG and `-1` for SHORT:
- EMA50 = `toolkit.indicators.ema(close, 50)`. ATR = `toolkit.indicators.atr(d1, atr_period)` at the last bar.
- Swings: fractal of `cfg.swing` bars on each side. Only bars with `swing` bars after them count (confirmed). Search window: the last `lookback_days` bars.
- `counter_trend` reasons: `"below_ema50"` when the last close < EMA50. `"lh_ll"` when the last two confirmed swing highs fall **and** the last two confirmed swing lows fall. The `counter_trend` setting picks which reasons count: `ema50`, `structure`, or `any` (either one).
- Zones:
  - `lower_high`: the last confirmed swing high, if it is lower than the swing high before it.
  - `broken_support`: every confirmed swing low in the window with a later low below it.
  - `ema50`: the EMA50 value.
- `distance_atr = sign * (level - entry) / atr`. Positive means the zone is still ahead of entry on the resistance side.
- `at_zone` = any zone in `zone_types` with `-above_tol_atr <= distance_atr <= below_tol_atr`.
- A level counts as broken (excluded from `zones`) when a D1 close **after the level formed** sits beyond it by more than `above_tol_atr` ATR on the trade side, i.e. `sign * (close - level) > above_tol_atr * atr`. (This makes Review Focus 4 hold for `lower_high` / `broken_support`; EMA50 is never "broken".)
- `nearest` = the zone with the smallest `distance_atr >= -above_tol_atr`, or `None`.
- `blocked = counter_trend is True and at_zone`.

- [ ] **Step 1: Write the failing tests** in `tests/test_htf_zones.py`. Build D1 frames by hand: a helper takes a list of (high, low, close) rows and adds timestamps one day apart. Each test asserts `blocked`, plus `counter_trend` / the zone `type` where named:
  - `test_downtrend_entry_at_lower_high_is_blocked`: LONG, entry 0.1× ATR under a lower high → `blocked is True`, `nearest["type"] == "lower_high"`.
  - `test_entry_just_above_lower_high_is_blocked`: entry 0.2 ATR above it → `blocked is True`.
  - `test_downtrend_entry_far_below_zone_not_blocked`: nearest zone 1.0 ATR ahead → `blocked is False`, `counter_trend is True`, `nearest["distance_atr"] == pytest.approx(1.0, abs=0.05)`.
  - `test_broken_support_counts`: an old swing low above entry by 0.2 ATR, later broken → `blocked is True`, `nearest["type"] == "broken_support"`.
  - `test_uptrend_near_high_not_blocked`: close above EMA50, HH/HL, entry 0.05 ATR under a swing high → `counter_trend is False`, `blocked is False`.
  - `test_short_mirror`: the first test mirrored (prices negated around a pivot) → `blocked is True`.
  - `test_unconfirmed_swing_ignored`: the highest high sits 2 bars from the end (swing=3) → not a `lower_high`.
  - `test_zone_broken_by_close_not_blocked`: a later D1 close 0.6 ATR beyond the level → that level is not in `zones`.
  - `test_counter_trend_setting`: below EMA50 but rising structure → `counter_trend` is True for `any`/`ema50` and False for `structure`.
  - `test_short_history_never_blocks`: 30 bars → `counter_trend is None`, `blocked is False`. `d1=None` → same.
  - In `tests/test_config.py`: `test_d1_zones_defaults` (the `load_config()` values equal the Global Constraints); `test_method_d1_zone_check_default_true` (`resolve_method("breakout-volume").d1_zone_check is True`).
- [ ] **Step 2: Run them, expect FAIL.** `uv run pytest tests/test_htf_zones.py tests/test_config.py -q`, fails with an ImportError / missing attribute.
- [ ] **Step 3: Implement** `D1ZonesConfig`, the config fields and `d1_zone_facts` per the definitions above. Use `toolkit/indicators.py` (`ema`, `atr`, `swing_highs`/`swing_lows` if their semantics match confirmed fractals; otherwise a local helper).
- [ ] **Step 4: Run them, expect PASS**, then the full suite: `uv run pytest -q` is green.
- [ ] **Step 5: Forward sanity check (no commit of the script).** Fetch D1 for the real trades and print `blocked`. Entry, SL and `candle_ts` come from the VPS DB, already listed in the spec. Expected: blocked = 40, 46, 48, 43; not blocked = 34, 35, 36, 37, 38, 41, 44, 45; 39 either. **On any mismatch, stop and report to the trader before going on.**
- [ ] **Step 6: Commit** `feat: D1 zone facts (counter-trend D1 + strong zone at entry)`.

### Task 2: trend-pullback wiring + SKILL + shadow code

**Files:**
- Modify: `toolkit/market.py` (`build_snapshot` fetches D1 with `cfg.d1_zones.bars`, `now=now`; `review_facts` gets a new keyword `d1: pd.DataFrame | None = None` plus the method's switch, puts `out["d1_zone"]` and appends `"clear_of_d1_zone"` **last** in `out["checks"]`)
- Modify: `shared/schemas.py` (`SkipReason.D1_ZONE = "d1_zone"`, with a dated comment like its neighbours)
- Modify: `toolkit/scorecard.py` (`_TREND_NAMES["clear_of_d1_zone"] = "chưa tới vùng cản D1"`; the line itself comes in Task 4)
- Modify: `.claude/skills/trend-pullback/SKILL.md`
- Test: `tests/test_review_trend.py` (or `tests/test_market.py`, wherever `review_facts` checks are tested), `tests/test_shadow.py`, `tests/test_stats.py`

**Interfaces:**
- Consumes: `d1_zone_facts`, `D1ZonesConfig`, `ResolvedMethod.d1_zone_check` (Task 1).
- Produces: snapshot field `review.d1_zone` (the Task 1 dict) and `review.checks.clear_of_d1_zone: bool`. `scripts/research/review_replay.py` calls `review_facts` positionally and must keep working: the new parameter is keyword-only with a default.

- [ ] **Step 1: Failing tests:**
  - `test_trend_checks_end_with_d1_zone`: `list(review["checks"])[-1] == "clear_of_d1_zone"`, and the earlier keys keep their current order.
  - `test_trend_d1_zone_blocks`: a D1 frame from Task 1's blocked fixture → `checks["clear_of_d1_zone"] is False` and `high_q["passed"] is False`.
  - `test_trend_d1_zone_switch_off`: same frame with the switch off → check `True`, `review["d1_zone"]["blocked"] is True`.
  - `test_trend_no_d1_passes`: `d1=None` → check `True`.
  - In `tests/test_shadow.py`: `POST /shadow-setups` with `skip_reason="d1_zone"` → 200. In `tests/test_stats.py`: it shows under `by_skip_reason["d1_zone"]`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** the wiring above. Entry for the facts is the LTF close (this method's entry).
- [ ] **Step 4: SKILL.md.**
  - Add "Điều kiện bắt buộc 4 — chưa tới vùng cản D1" after condition 3: `review.checks.clear_of_d1_zone` false → shadow `d1_zone`.
  - Explain in trader words: D1 đi ngược là bình thường vì đang ăn nhịp hồi H4; chỉ bỏ khi nhịp hồi đã chạm cản mạnh của D1 (đỉnh thấp hơn gần nhất, đáy cũ đã bị phá, EMA50 D1).
  - Add the line `- d1_zone — review.checks.clear_of_d1_zone là false.` to the shadow-code list. Describe `review.d1_zone` in the field list (agent may cite `nearest` in `reasons`).
  - Check the tool-name map in `scripts/local_run.py::_build_system_prompt` needs no change (no new tool).
- [ ] **Step 5: Run** `uv run pytest -q`, green. Then `uv run python -m toolkit.market snapshot ETH/USDT:USDT | python -c "import json,sys; r=json.load(sys.stdin)['review']; print(r and (list(r['checks'])[-1], r['d1_zone']['blocked']))"` prints `('clear_of_d1_zone', ...)` without error (when `review` is null there is no setup; try another coin from `uv run python -m toolkit.screener`).
- [ ] **Step 6: Commit** `feat: trend-pullback shadows d1_zone at a strong D1 zone against the trade`.

### Task 3: breakout-volume wiring + SKILL

**Files:**
- Modify: `toolkit/breakout.py` (`build_snapshot` fetches D1. After `geometry` is built, call `d1_zone_facts(d1, facts["direction"], geometry["entry_reference"], ...)`, set `facts["d1_zone"]` and `facts["checks"]["clear_of_d1_zone"]` **last**. `breakout_facts` and `screen_symbol` stay D1-free.)
- Modify: `toolkit/scorecard.py` (nothing beyond Task 4)
- Modify: `.claude/skills/breakout-volume/SKILL.md` (a row `| checks.clear_of_d1_zone | chưa tới vùng cản D1 (D1 ngược hướng + entry sát vùng mạnh) | d1_zone |` as the **last** row of the checks table, plus the field description)
- Test: `tests/test_breakout.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: snapshot `breakout.d1_zone` and `breakout.checks.clear_of_d1_zone`.

- [ ] **Step 1: Failing tests** (fake exchange / monkeypatched `fetch_ohlcv`, as existing `test_breakout.py` snapshot tests do):
  - `test_breakout_checks_end_with_d1_zone`: the last key is `clear_of_d1_zone`; `range_break, volume, volatility` keep their order.
  - `test_breakout_d1_zone_uses_live_entry`: breakout close not at the zone, orderbook mid at the zone → check `False` (and the reverse case → `True`).
  - `test_screen_symbol_ignores_d1`: `screen_symbol` makes no D1 call and has no `clear_of_d1_zone` key.
  - `test_breakout_d1_zone_switch_off`: the method switch off → check `True`.
  - The existing "no method blocks another" invariant test stays green.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: SKILL row + field text.**
- [ ] **Step 5:** `uv run pytest -q` green. `uv run python -m toolkit.breakout snapshot ETH/USDT:USDT` runs; when `breakout` is non-null, its checks end with `clear_of_d1_zone`.
- [ ] **Step 6: Commit** `feat: breakout-volume shadows d1_zone at a strong D1 zone against the trade`.

### Task 4: Telegram line (scorecard)

**Files:**
- Modify: `toolkit/scorecard.py` (`_d1_line(d1: dict | None, direction: str | None) -> str`; appended in `trend_pullback` (from `review["d1_zone"]`, marked shown) and in `breakout_volume` (from `facts["d1_zone"]`))
- Test: the scorecard tests (`tests/test_telegram.py` or wherever `scorecard.trend_pullback` / `breakout_volume` are tested)

- [ ] **Step 1: Show the trader the four copy lines from Global Constraints and wait for approval.** Use whatever wording they give.
- [ ] **Step 2: Failing tests** `test_d1_line_with_trend`, `test_d1_line_counter_with_distance` (`"✅ D1 đang hồi, cản D1 còn cách 1.4 ATR ngày"` for LONG with `nearest.distance_atr=1.42`; `hỗ trợ D1` for SHORT), `test_d1_line_counter_no_zone`, `test_d1_line_no_data` (`"➖ Không đủ dữ liệu D1"`); and both scorecards contain the line. The trend `Setup n/m` header counts the new check (n/m grows by one).
- [ ] **Step 3: Implement.** Only signals with the check passed get sent, so there is no ⚠️ variant.
- [ ] **Step 4:** `uv run pytest -q` green.
- [ ] **Step 5: Commit** `feat: Telegram scorecard line for the D1 context`.

### Task 5: Replay + research note

**Files:**
- Create: `scripts/research/d1_zone_replay.py`
- Create: `docs/research/d1-zone.md`
- Data (not committed): `data/research/hist/d1/<coin>.pkl`

**Interfaces:**
- Consumes: `d1_zone_facts`, `D1ZonesConfig` (Task 1); cached events `data/research/hist/review/trend_events.pkl` and `data/research/hist/review/breakout_events.pkl`; `review_replay.load_coin`, `dedupe`, `line`, `SPLIT`, `_recompute_crowding`.

Script layout (CLI like the other replays):
- `fetch`: for each coin in `review_replay._coins()`, fetch D1 from 2023-06-01 with public ccxt `binanceusdm` (no key, `fetch_ohlcv` paging) and cache it to `data/research/hist/d1/<coin>.pkl`. Map the coin file name to the ccxt symbol the same way `review_replay` / `fetch_orderflow` do.
- `report`: per method, take the **live-rule population**, attach D1 facts per event, print tables.
  - trend: the "CHOSEN rules (2026-12-19)" mask of `review_replay.report_trend`, scored with `new_review_r`. This approximates the live 20/12 zone + confirmation rules; say so in the note.
  - breakout: `ev.brk55 & (ev.break_atr >= 1) & (ev.rv >= 2) & atr_pct in screener band`, scored with `atr_fixed24_r`. First check that it reproduces the live-rule numbers in `docs/research/breakout-volume.md` (about +0.11R/trade); if not, find the right mask before going on.
  - Entry per event = the H1 close of the decision bar. Read how `ts` is set in `trend_events` / `coin_events` (bar open vs close) and match it. D1 frame = the D1 bars whose close ≤ the decision time.
  - Variants: `counter_trend` ∈ {ema50, structure, any} × tol (both sides) ∈ {0.2, 0.3, 0.5} × zone_types ∈ {all, each one alone}.
  - For each variant and each split (dev < 2025-07-01 ≤ val), after `dedupe`: number of trades kept / blocked; winrate and mean R after fees with day-clustered SE (`line`) for **blocked** and **kept**; total R.
- [ ] **Step 1:** `uv run python -m scripts.research.d1_zone_replay fetch` caches every coin (print count).
- [ ] **Step 2:** `uv run python -m scripts.research.d1_zone_replay report` prints both tables.
- [ ] **Step 3:** Write `docs/research/d1-zone.md`:
  - why (the spec's forward table) and the method;
  - both tables;
  - verdict per method against the spec's bar: blocked expectancy clearly below kept (ideally < 0) in dev **and** val, and kept not worse than the current rule;
  - a **recommended** variant per method, plus `d1_zone_check` on/off per method.
  - Do not change `config.yaml` beyond Task 1's defaults: the trader picks.
- [ ] **Step 4: Commit** `research: D1 zone replay for trend-pullback and breakout-volume`.
- [ ] **Step 5: Stop and show the trader** the tables and the recommendation. The trader picks the variant and the per-method switch. Then set those values in `config/config.yaml` (and adjust the Task 1 config test), run `uv run pytest -q`, and commit `config: D1 zone variant chosen from the replay`.

### Task 6: Docs + hand-off

**Files:**
- Modify: `CLAUDE.md`. In "Bản rà soát chiến lược": a short paragraph on `d1_zone` (both methods, last check, shadow code, per-method switch, link to `docs/research/d1-zone.md`). In the config table: a row for `d1_zones`.
- Modify: `docs/strategies-review.md` (one line pointing at the new check)

- [ ] **Step 1:** Write the docs.
- [ ] **Step 2:** `uv run pytest -q` green.
- [ ] **Step 3: Commit** `docs: D1 zone check`.
- [ ] **Step 4:** Use superpowers:finishing-a-development-branch. **Ask the trader** before merge/push/deploy. On the VPS, after `git pull`, no cron change is needed (no new cron).
