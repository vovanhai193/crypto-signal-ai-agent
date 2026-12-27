# daily-breakout Implementation Plan

> **For agentic workers:** executed inline (superpowers:executing-plans), one branch `feat/daily-breakout`.

**Goal:** a shadow method that records the BTC/ETH daily range + volume breakout and sends a THEO DÕI note.

**Architecture:** a normal registered method (toolkit module + SKILL + config). The service is unchanged. The monitor learns that a method may run once a day.

**Spec:** `docs/superpowers/specs/2026-12-27-daily-breakout-design.md`

## Global Constraints
- `break_ratio` 0.4, `min_rel_volume` 1.2 over 20 bars including the breakout bar, SL 1.5%, one TP at 9.5R, 5 D1 bars, cron `8 0 * * *`.
- `mode: shadow`, `shadow_watch: true`. No entry/SL/TP and no replay remark in the note. `risk.*` untouched.

## Review Focus
- A run hours after the daily close (by hand, also with a symbol on the command line): nothing recorded.
- A missing daily candle: no facts, instead of a breakout against the wrong day.
- One coin's request fails in the screener: the other coin is still screened.
- Live price already past the stop at 00:08: the stop follows the live price, so the trade stays valid.
- Daily cron: the monitor must not call it stale at noon, and must when a day was missed.

### Task 1: facts, geometry, screener, snapshot
Files: `toolkit/daily_breakout.py`, `toolkit/scorecard.py`, `toolkit/strategies.py`, `shared/config.py`, `config/config.yaml`,
`.claude/skills/daily-breakout/SKILL.md`; test `tests/test_daily_breakout.py`.
Produces: `daily_facts(d1, cfg, now) -> dict | None` with `checks` `range_break`, `volume`, `fresh`;
`daily_geometry(facts, entry, cfg, source) -> dict | None` (None unless every check holds); `computed_setup`, `run_screener`, `build_snapshot`;
`scorecard.daily_breakout(facts)`, `scorecard.daily_watch(facts, hold_days)`.
- [x] failing tests, code, passing tests; compare with the replay's signals on real BTC/ETH candles.

### Task 2: monitor
Files: `scripts/monitor.py`, `tests/test_monitor.py`. Produces: `agent_stale_minutes(cron, cfg, now) -> float`.
- [x] failing test, code, passing test.

### Task 3: docs and whole suite
`CLAUDE.md`, `README.md`, `deploy/README.md`, `docs/api.md`; existing tests that list the methods; one real dry run of screen + snapshot.
