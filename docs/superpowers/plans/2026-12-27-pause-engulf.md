# Pause engulfing + pullback-break watch Implementation Plan

**Goal:** the two rules and the Binance button of the spec.
**Architecture:** facts in `toolkit/setup_zones.py`; the snapshot's `review` carries them; `toolkit/watch.py` and `scripts/watch.py` send the note.
**Spec:** `docs/superpowers/specs/2026-12-27-pause-engulf-design.md`

## Global Constraints
- Facts only in toolkit; no order code; plain Vietnamese in messages; SHORT mirrors LONG.

## Review Focus
- price already back in the wait zone: no "wait" line
- a break already made by the previous candle: no second note
- no swing inside the pullback: no break, no crash
- an old pattern on the same candle: keeps its old name, no watch note
- two watches of one coin in one message: one button

- [ ] 1. `confirmation_candle` returns `pattern="engulfing_after_pause"`, `pause_bars`; `pullback_break(df, direction, bars_since_extreme) -> dict | None`; `wait_zone(df, direction) -> [low, high]`; config `engulf_max_pause`, `pullback_break`. Tests in `tests/test_setup_zones.py`, PUMP fixture.
- [ ] 2. `review_facts` adds `pullback_break`, `wait_zone`; scorecard lines; `/scan` name; `zone_type` suffix; SKILL text.
- [ ] 3. `watch.facts` kind `reversal`/`break`; text; separate dedupe key; buttons there and on the breakout-volume note.
- [ ] 4. Research script on the live functions must reproduce the numbers; docs; CLAUDE.md.
