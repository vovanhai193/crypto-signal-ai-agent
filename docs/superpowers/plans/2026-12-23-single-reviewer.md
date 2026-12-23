# Single Reviewer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** One reviewer that reads candles and volume blind, commits to its own trade, then judges the scanner's.

**Architecture:** Pure rules (`shared/review.py`) and candle tables (`toolkit/candle_table.py`) feed one two-question conversation
(`scripts/chart_review.py`). A replay script runs that same code on closed signals. The old reviewer is replaced only after the
trader has seen the replay (tasks 5-6).

**Spec:** `docs/superpowers/specs/2026-12-23-single-reviewer-design.md`

## Global Constraints
- Advisory only: nothing here changes a signal, blocks it or sends Telegram.
- Question 1 never contains the coin's name, the trade, the method, or a hint that a trade exists.
- Question 2 never contains the scanner's reasons, confidence or star.
- Candles are cut at the signal's `created_at`, live and in replay.
- All parameters in `config.yaml` (`reviewer`), no secrets in prompts.

## Review Focus
- Tiny prices (0.00001234) must stay distinguishable in the tables -> test in task 1.
- A coin listed recently has fewer D1 candles than asked -> task 1.
- The coin is BTC itself -> no BTC table, task 3.
- `null` for the price fields when the answer is NONE -> task 2.
- Provider refuses the account (402/429) mid review -> StopRun, nothing stored, task 3.

### Task 1: `toolkit/candle_table.py`
Produces `closed_candles(exchange, symbol, timeframe, bars, at) -> DataFrame` (last `bars` closed before `at`, plus column `atr`),
`table(df) -> str` (rows `-n..-1`, O H L C, volume / table mean).
### Task 2: `shared/submission.py` (moved from `scripts/trade_review.py`), `shared/review.py`
Produces `READ_SCHEMA`, `REVIEW_SCHEMA`, `check_read(read, frames) -> Problems(hard, soft)`, `check_review(review, read, trade,
frames)`, `repair_read`, `repair_review`, `compare(trade, read) -> dict`, `relation(trade, read)`.
### Task 3: SKILL `trade-review`, config `model/candles/btc_candles`, `scripts/chart_review.py`
Produces `review_signal(signal, cfg, client, exchange, out, model=None, effort=None) -> dict`; `StopRun`, `ReviewFailed`.
### Task 4: `scripts/research/reviewer_replay.py` (`run`, `report`), the trial, `docs/research/single-reviewer.md`
**Gate: the trader decides here.**
### Task 5: service side (payload, message, stats, Sheet) - after the gate
### Task 6: switch `scripts/trade_review.py`, delete the old reviewer, docs, whole-branch check - after the gate
