# `evaluation/` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native, one session). Steps use checkbox syntax.

**Goal:** one hand-run command that measures the Trade Reviewer (process, stability, spread of answers, cost) on a frozen set of closed signals.

**Architecture:** `freeze` stores closed signals with the candles the reviewer would have been given; `run` puts them through the live
`scripts.chart_review.review_signal` N times; `graders` (pure) turns the answers into numbers; `compare` sets two runs side by side.

**Tech Stack:** Python 3.12, stdlib, the OpenAI client already used, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-27-reviewer-evaluation-design.md`

## Global Constraints

- The live review code is called, never copied. No write to the DB, the service or Telegram; no cron.
- The outcome of a signal never reaches the model.
- Defaults: 30 cases, 3 repeats, `--max-cost 0.60`, at least $2 left on the key afterwards.
- Warnings: submitted < 95%, same verdict < 70%, one verdict or decision > 80%.
- No real model call, no VPS access and no deploy while building.

## Review Focus

1. The run dies half way: the same label carries on, and pays for nothing twice.
2. The prompt changed between two halves of one label: refused, not mixed.
3. The model is blocked or the network is down: stop early, and do not count it as a bad answer.
4. The provider reports no cost: stop, since the ceiling would be blind.
5. A trial of 2 cases: no warnings drawn from it.

### Task 1: the case set (`evaluation/cases.py`, `export_signals.py`, `freeze.py`)

**Interfaces, produces:**
- `cases.Case(id: int, signal: dict, outcome: dict, candles: dict)`, `cases.FrozenExchange(candles)`, `cases.Recorder(exchange)`,
  `cases.save(path, case)`, `cases.load_set(name) -> list[Case]`, `cases.set_hash(name) -> str`
- `freeze.pick(signals, total, now) -> list[dict]`, `freeze.freeze(signals, name, total, exchange, cfg, now) -> list[Case]`

- [x] Tests: `pick` takes the newest closed ones half per method, fills from the other, ignores results, open ones, other methods and signals
  younger than 48h (a young one that is already closed is a quick one: they would tilt the set); a saved case gives back the frames of the live loader; a request
  older than what is stored raises; the candle still open at the signal is not stored; an existing set is refused; a coin without candles is replaced.
- [x] Implement; tests pass; commit.

### Task 2: the numbers (`evaluation/graders.py`)

**Interfaces, produces:** `measure(rows, cases, repeats) -> dict`, `warnings(m) -> list[str]`, `majority(rows) -> dict[int, str | None]`,
`report(meta, rows, cases) -> str`. A row: `{case, repeat, kind: "ok"|"answer"|"call", cost, seconds, sent_back: [str], error, review}`;
`answer` = the model handed in nothing usable, `call` = it was never properly asked (left out of every number but cost).

- [x] Tests with rows worked out by hand: each measure; repeats folded per case for Brier and net_r; tie = no majority; warnings at the exact limits; none
  under 10 cases; empty input.
- [x] Implement; tests pass; commit.

### Task 3: running (`evaluation/run.py`)

**Interfaces, produces:** `run(label, cases, cfg, client, exchange_of, meta, repeats, max_cost, parallel, out) -> list[dict]`, `load_run(label) -> (meta, rows)`,
`Meter(client)` (real cost of every call, failed reviews included), `room_on_key(usage, max_cost) -> str | None`.

- [x] Tests, against the scripted fake LLM of `tests/test_chart_review.py`: the five Review Focus lines; the outcome is in no request; the ceiling stops
  before it is passed; 402/429 stops; a half-written last line is ignored; an unsafe label is refused.
- [x] Implement; tests pass; commit.

### Task 4: comparing, docs, removal

- [x] `compare.compare(a, b) -> str`: shared cases only, refused for two different sets, lists cases whose majority changed. Tests; implement.
- [x] `evaluation/README.md`; `.dockerignore` gets `evaluation/`; `scripts/research/reviewer_replay.py` removed; `CLAUDE.md`, `config/config.yaml`,
  `docs/research/single-reviewer.md` point here.
- [x] Smoke test: freeze 3 old signals from public Binance candles into the scratchpad, run them with a fake model.
- [x] Full test suite, review of the whole branch, fixes, commit. Then stop: exporting from the server and the first paid run need the trader's yes.
