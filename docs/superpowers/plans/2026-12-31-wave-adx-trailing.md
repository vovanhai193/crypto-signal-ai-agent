# wave-pullback v2: ADX D1, delta entry, new stop, no zone score — Implementation Plan

**Status: approved by the user on 2026-12-31 and built on `feat/wave-delta`. Merge, push and deploy still need a yes.**

**Goal:** wave-pullback enters on order flow instead of a candle shape, only with D1 ADX ≤ 30, and lets winners run. Only this method changes.

**Replay (fee 0.07%, ADX ≤ 30, stop today's, 10 days, one open trade per coin and side):**

| wave rule, entry delta + volume | BTC 4 years | All coins, per trade |
|---|---|---|
| today's | 66 trades, +40.9R | +0.131 ± 0.054R |
| **the user's leg (pullback ≥ 0.382 makes the old low)** | **75, +52.3R** | **+0.149 ± 0.054R** |
| 30-candle window | 63, +36.6R | +0.135 ± 0.060R |

Not proven: many variants were tried on this data, and BTC without its 5 best trades is about zero.

## Rules

1. **ADX:** Wilder 14 on closed D1 candles, ≤ 30. Above: no signal, no note, shadow `d1_adx_high`. D1 unreadable: nothing this run, logged.
2. **Entry:** the last closed H1 candle has ≥ 55% of its volume traded by aggressive buyers (SHORT: sellers) and volume ≥ 1.4× the median of
   the 12 before. A candle pattern is no longer required; when there is one, the message says so (`pattern` stays stored).
3. **Zones:** still at least one of OB, BB, PoC, old high + Fibo, old low. The score, the grade and their line in the message go.
4. **Repeats:** no second signal on a coin and side while one of this method is open.
5. **Stop:** 3 x ATR(14) H1 from the entry (changed by the user later the same day, was: under the last 6 H1 candles). At +1.5R it moves to +0.5R (ends HÒA after fees). From +3.5R it stays 3R behind the best price of closed H1
   candles. No target, no partial exit, 10 days. The 3R price stays in `take_profits` as a reference, since `validate.py` needs one.
6. **Wave:** the user's leg rule (`leg_depth` 0.382).
7. Stored trades keep their stored plan.
8. **Coins:** only the 20 in `wave.symbols`.
9. **⭐:** a candle pattern on top of the delta. An entry without delta is `no_confirmation`; the ADX check comes last.

## Out of scope

Stop 3 ATR, 20 days (no clear gain, and the tracker reads at most 1,500 M15 candles), dropping OB, the 40% win-rate work.

## Tasks

### 1. ADX
`toolkit/indicators.py`, `toolkit/wave.py`, `shared/config.py`, `shared/schemas.py`, `toolkit/strategies.py`, config
- [x] Tests: `adx` against a hand-worked series; an open D1 candle is not used; 30.0 passes, 30.1 does not; missing or short D1 sends nothing.
- [x] `wave.max_d1_adx: 30`. D1 is asked for only when every other setup check holds. Checked last.

### 2. Delta entry
- [x] H1 candles with taker volume (as `toolkit/sweep.py` reads them), in one request, not one more per coin.
- [x] `wave.min_delta: 0.55`; check `delta` replaces `pattern`; shadow `no_confirmation`.
- [x] Tests: LONG and SHORT mirrored; exactly 55%; no taker data → no signal, logged; no pattern still signals.

### 3. Wave
- [x] `find_wave` by the user's leg rule. Tests: BTC 25/10/2026 13h → 84,875 → 79,178, pullback 0.32, no entry; BTC 28/10 20h → 0.46;
  the STRK waves of 9/9, 8/10, 1/11, 22/12.

### 4. No score
- [x] Remove the score from config, facts, message, screener order (now by delta), repeat rule, shadows. Columns stay; old rows keep theirs.
- [x] `repeat_by: never`: refused while one is open, stored as shadow `repeat_not_better`.

### 5. Stop
- [x] Config only: `lock_at_r: 1.5`, `lock_stop_r: 0.5`, `one_tp_runner: true`, `trail: distance`, `trail_r: 3.0` (3R behind the best passes +0.5R
  exactly at +3.5R, so no new code).
- [x] Tests through the real config: +1.5R then back → HÒA; +10R then back → +7R; signal tracker and real tracker agree; an old plan is untouched.

### 6. What the trader reads
- [x] Signal, chart, note, `/lenh`, stop-move and close messages, `/review`, `/scan`: no message says to take profit at 3R. SKILL.md, CLAUDE.md, docs.

### 7. Check and release
- [x] Live code replayed on BTC gives the table (±1 trade); all tests; dry run on live data; own review of the diff.
- [ ] Sample messages to the user. **Ask before merge, push and deploy.** DB backup, then `provision.sh` between two runs.

## Review focus

1. A signal with ADX > 30, or read from an open D1, H4 or H1 candle.
2. An open trade changes its exit after the deploy.
3. A pivot used before the 3 H4 candles after it closed; a pullback low taken before the top.
4. A data error silently stops every signal of the method.
