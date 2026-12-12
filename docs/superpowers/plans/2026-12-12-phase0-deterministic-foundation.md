# Phase 0 — Deterministic Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the non-AI half of the system end-to-end — the toolkit that turns Binance OHLCV into facts, and the FastAPI service that is the only place a signal can be validated, stored, and pushed to Telegram — so a signal payload can go in one side and a Telegram alert (or a clean rejection) comes out the other, with zero AI involved and zero cost.

**Architecture:** A shared `shared/` package holds the config schema and the wire-format signal schema that both halves import. `toolkit/` (code that will later run inside the agent's cloud sandbox) turns raw Binance data into facts only — indicators, a deterministic screener, a market snapshot, and an `emit` call that POSTs a signal payload over HTTP. `service/` (code that runs on the VPS) is the only place that re-derives RR, checks stop-loss side, checks price drift, dedupes, stores to SQLite, and fires Telegram — `service/validate.py` is the guardrail this whole phase exists to build, and no later AI-agent phase is allowed to bypass it.

**Tech Stack:** Python 3.12 (`uv`), pandas + numpy, pydantic v2, ccxt (`binanceusdm`, public endpoints only — no API key), FastAPI + uvicorn, SQLAlchemy + SQLite, httpx (+ respx for test mocking), Docker + Docker Compose.

**Spec:** `/Users/mac/.claude/plans/init-d-n-crypto-imperative-micali.md` (approved plan — this document implements that plan's Phase 0; later phases 1-5 get their own plan docs once Phase 0 ships).

## Global Constraints

- Python **3.12** via `uv` (repo has 3.14.6 system-wide; pandas/numpy wheels there are unreliable — pin the venv to 3.12).
- **No `pandas-ta`** — version 0.3.14b breaks under numpy≥2 (`from numpy import NaN`). Every indicator is hand-implemented in `toolkit/indicators.py` with a test against a known price sequence.
- `toolkit/` returns **facts only, never decisions** — the one exception is `screener.py`, which may only *exclude* a symbol, never *conclude* a trade.
- Always read the **most recently closed candle by timestamp** — never assume "now equals candle close" (a later phase's scheduled agent runs on a jittered cron, so this must hold from day one).
- The guardrail lives in **`service/validate.py`**, enforced server-side — not in a prompt, because no prompt exists yet in this phase and none will be trusted later either.
- **Telegram fires only after `validate_signal` returns accepted.** No code path skips validation.
- No exchange API key with trade permission anywhere in this phase. No order-placement code.
- `risk.account_balance` / `risk.risk_per_trade_pct` are **suggestion-only** values for the Telegram message text — never used to size or place anything.
- Symbol format throughout: ccxt Binance USDT-M perpetual, e.g. `BTC/USDT:USDT`.
- Config values below are copied verbatim from `config/config.yaml` as it exists on disk today: `risk.min_rr: 1.5`, `risk.max_rr: 10.0`, `risk.max_price_drift_pct: 0.5`, `risk.atr_period: 14`, `signals.dedupe_hours: 12`, `signals.max_active_per_symbol: 1`, `signals.max_active_total: 10`, `screener.min_atr_pct: 0.8`, `screener.max_atr_pct: 8.0`, `screener.max_distance_to_ema_atr: 1.5`, `timeframes.active: swing` → `{htf: 4h, ltf: 1h}`, `method.active: trend-pullback`.

## Review Focus

- **Claimed RR vs. recomputed RR mismatch.** The payload's `rr` field is the agent's own arithmetic — if it disagrees with the RR recomputed from `entry`/`stop_loss`/`take_profits` by more than a fixed tolerance, the signal must be rejected even though the claimed number alone looks fine. Covered in Task 9's `rr_mismatch` test.
- **Structurally valid but geometrically insane payload must not crash the server.** A LONG with `take_profits` below `entry`, or a `stop_loss` on the wrong side, must return a clean 422 with a named reason — not a 500 from a `ZeroDivisionError` or negative-RR silently passing. Covered in Task 9's `invalid_sl_side` / `invalid_take_profit_side` tests.
- **Still-forming candle mistaken for a closed one.** `fetch_ohlcv` must drop any row whose candle close-time is still in the future relative to "now" — a clock-skew or off-by-one here is the single most common source of lookahead bias. Covered in Task 4's closed-candle-filter test.
- **Retried identical signal must not double-fire.** If the same `(symbol, direction, candle_ts)` is POSTed twice (agent retry, network retry), the second call must be recognized as the same signal and must not create a second DB row or a second Telegram message. Covered in Task 8's `find_by_candle` test and Task 11's duplicate-POST test.
- **Missing or wrong auth token must short-circuit before any business logic runs.** `POST /signals` without a valid `Authorization: Bearer <SIGNAL_API_TOKEN>` must return 401 and must not touch the store, validate, or Telegram — including not leaking whether a symbol already has an open signal. Covered in Task 11's auth test.

---

## File Structure

```
pyproject.toml                       # NEW — uv-managed deps, Python >=3.12 floor
shared/__init__.py                   # NEW package, shared by toolkit/ and service/
shared/config.py                     # NEW — AppConfig pydantic models + load_config()
shared/schemas.py                    # NEW — Direction, SignalPayload (the wire format)
toolkit/indicators.py
toolkit/binance_client.py
toolkit/screener.py
toolkit/market.py
toolkit/emit.py
service/models.py
service/store.py
service/validate.py
service/telegram.py
service/app.py
service/Dockerfile
service/docker-compose.yml
tests/test_config.py
tests/test_schemas.py
tests/test_indicators.py
tests/test_binance_client.py
tests/test_screener.py
tests/test_market.py
tests/test_emit.py
tests/test_store.py
tests/test_validate.py
tests/test_telegram.py
tests/test_app.py
tests/fixtures/good_signal.json
tests/fixtures/bad_rr.json
.claude/skills/trend-pullback/SKILL.md   # NEW stub (full content is Phase 1's job)
config/config.yaml                   # MODIFY — add screener.ema_fast / screener.ema_slow
```

**Deviation from the spec's illustrative tree, and why:** the spec's repo layout didn't name a home for the config schema or the signal wire-format, because both `toolkit/` (runs in the agent's future cloud sandbox) and `service/` (runs on the VPS) need the exact same `AppConfig` and `SignalPayload` types, and neither directory should appear to depend on the other's code. A small `shared/` package holds just those two files; nothing else goes in it.

---

### Task 1: Project scaffolding + shared config loader

**Files:**
- Create: `pyproject.toml`
- Create: `shared/__init__.py`
- Create: `shared/config.py`
- Create: `.claude/skills/trend-pullback/SKILL.md` (stub — Phase 1 writes the real content)
- Modify: `config/config.yaml` — add `ema_fast: 20` and `ema_slow: 50` under the existing `screener:` block
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `shared.config.AppConfig`, `UniverseConfig`, `TimeframePreset`, `TimeframesConfig`, `MethodConfig`, `ScreenerConfig`, `RiskConfig`, `SignalsConfig`, `NewsConfig`, `AgentConfig`, `ServiceConfig`, `ConfigError`, and `load_config(path: str | Path = "config/config.yaml") -> AppConfig`. Every later task imports `AppConfig` (or one of its sub-models) and `load_config` from `shared.config`.

- [ ] **Step 1: Scaffold the project**

Create `pyproject.toml`:

```toml
[project]
name = "crypto-futures-signal"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "pandas>=2.2",
    "numpy>=2.0",
    "pyyaml>=6.0",
    "pydantic>=2.9",
    "ccxt>=4.4",
    "httpx>=0.27",
    "fastapi>=0.115",
    "uvicorn>=0.32",
    "sqlalchemy>=2.0",
    "python-dotenv>=1.0",
    "loguru>=0.7",
]

[dependency-groups]
dev = [
    "pytest>=8.3",
    "respx>=0.21",
]
```

Run `uv sync` to create the `.venv` and install everything.

- [ ] **Step 2: Add the two missing config fields and the skill stub**

In `config/config.yaml`, inside the existing `screener:` block, add:

```yaml
  ema_fast: 20                 # generic HTF/LTF trend gate — NOT the active method's own EMA periods
  ema_slow: 50
```

Create `.claude/skills/trend-pullback/SKILL.md`:

```markdown
---
name: trend-pullback
description: Vào lệnh thuận xu hướng tại nhịp hồi. STUB — nội dung đầy đủ được viết ở Phase 1.
---

Stub. Phase 1 viết playbook đầy đủ tại đây. File này tồn tại ngay từ Phase 0 chỉ để
`load_config()` có thể xác nhận `method.active` trỏ tới một skill thật.
```

- [ ] **Step 3: Write the failing test**

```python
# tests/test_config.py
import pytest
from shared.config import load_config, ConfigError

def test_load_real_config_succeeds():
    cfg = load_config("config/config.yaml")
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    assert preset.htf == "4h"
    assert preset.ltf == "1h"
    assert cfg.risk.min_rr == 1.5

def test_unknown_active_preset_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("active: swing", "active: does-not-exist"))
    with pytest.raises(ConfigError, match="does-not-exist"):
        load_config(bad)

def test_min_rr_above_max_rr_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("min_rr: 1.5", "min_rr: 20.0"))
    with pytest.raises(ConfigError, match="min_rr"):
        load_config(bad)

def test_missing_skill_file_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("active: trend-pullback", "active: ghost-method"))
    with pytest.raises(ConfigError, match="ghost-method"):
        load_config(bad)
```

`_BASE_YAML` is a minimal valid YAML string (one of every top-level key the real `config.yaml` has) defined at the top of the test file — build it once, reuse via `.replace()` as above. The missing-skill-file test needs the temp YAML's `method.active` resolved against a real `.claude/skills/` directory, so point its implicit repo-root resolution at the real repo (the test runs from the repo root, so a relative `.claude/skills/<name>/SKILL.md` lookup already works for both the real and the fake config).

- [ ] **Step 4: Run test, verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'shared'`

- [ ] **Step 5: Implement `shared/config.py`**

Pydantic models mirroring `config.yaml`'s top-level keys 1:1 (`UniverseConfig`, `TimeframePreset`, `TimeframesConfig{active: str, presets: dict[str, TimeframePreset]}`, `MethodConfig{active: str, max_candidates_per_run: int}`, `ScreenerConfig`, `RiskConfig`, `SignalsConfig`, `NewsConfig`, `AgentConfig`, `ServiceConfig`), composed into `AppConfig`. `ConfigError(Exception)`. `load_config(path)`:
1. `yaml.safe_load` the file, parse into `AppConfig`.
2. If `cfg.timeframes.active not in cfg.timeframes.presets` → raise `ConfigError` naming the bad value and listing available presets.
3. If `cfg.risk.min_rr >= cfg.risk.max_rr` → raise `ConfigError`.
4. Resolve `Path(path).resolve().parent.parent / ".claude/skills" / cfg.method.active / "SKILL.md"`; if it doesn't exist → raise `ConfigError` naming `cfg.method.active`.

- [ ] **Step 6: Run test, verify it passes**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS (4 tests)

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml shared/ config/config.yaml .claude/skills/trend-pullback/SKILL.md tests/test_config.py
git commit -m "feat: project scaffolding + config loader with validation"
```

---

### Task 2: Shared signal wire schema

**Files:**
- Create: `shared/schemas.py`
- Test: `tests/test_schemas.py`

**Interfaces:**
- Consumes: nothing new (stdlib `enum`, `pydantic`).
- Produces: `Direction(str, Enum)` with members `LONG`, `SHORT`; `SignalPayload(BaseModel)` with fields `symbol: str`, `direction: Direction`, `entry: float`, `stop_loss: float`, `take_profits: list[float]`, `rr: float`, `confidence: float`, `reasons: list[str]`, `method: str`, `htf: str`, `ltf: str`, `candle_ts: int`. Every later task (toolkit/emit, service/models, service/validate, service/telegram, service/app) imports `Direction` and `SignalPayload` from `shared.schemas`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_schemas.py
import pytest
from pydantic import ValidationError
from shared.schemas import Direction, SignalPayload

def _valid_kwargs(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0,
        stop_loss=49000.0, take_profits=[51000.0, 52000.0], rr=2.0,
        confidence=0.7, reasons=["htf uptrend", "pullback to ema20"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return base

def test_valid_payload_constructs():
    SignalPayload(**_valid_kwargs())

def test_empty_take_profits_rejected():
    with pytest.raises(ValidationError):
        SignalPayload(**_valid_kwargs(take_profits=[]))

def test_empty_reasons_rejected():
    with pytest.raises(ValidationError):
        SignalPayload(**_valid_kwargs(reasons=[]))

def test_confidence_out_of_range_rejected():
    with pytest.raises(ValidationError):
        SignalPayload(**_valid_kwargs(confidence=1.5))
```

- [ ] **Step 2: Run test, verify it fails**

Run: `uv run pytest tests/test_schemas.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'shared.schemas'`

- [ ] **Step 3: Implement `shared/schemas.py`**

`Direction` as described. `SignalPayload` with a `@field_validator("take_profits")` requiring non-empty, and `@field_validator("reasons")` requiring non-empty, and `confidence: float = Field(ge=0.0, le=1.0)`.

- [ ] **Step 4: Run test, verify it passes**

Run: `uv run pytest tests/test_schemas.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add shared/schemas.py tests/test_schemas.py
git commit -m "feat: SignalPayload wire schema"
```

---

### Task 3: Indicators

**Files:**
- Create: `toolkit/__init__.py`
- Create: `toolkit/indicators.py`
- Test: `tests/test_indicators.py`

**Interfaces:**
- Consumes: nothing new (`pandas`, `numpy`).
- Produces: `ema(series: pd.Series, period: int) -> pd.Series`, `rsi(series: pd.Series, period: int) -> pd.Series`, `atr(df: pd.DataFrame, period: int) -> pd.Series` (expects columns `high`, `low`, `close`), `swing_highs(series: pd.Series, lookback: int) -> pd.Series[bool]`, `swing_lows(series: pd.Series, lookback: int) -> pd.Series[bool]`. Tasks 5 (screener) and 6 (market snapshot) import all five.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_indicators.py
import pandas as pd
import pytest
from toolkit.indicators import ema, rsi, atr, swing_highs, swing_lows

def test_ema_of_constant_series_is_constant():
    s = pd.Series([5.0] * 20)
    result = ema(s, period=5).dropna()
    assert (result == 5.0).all()

def test_ema_responds_less_than_full_step():
    s = pd.Series([0.0] * 10 + [10.0] * 10)
    result = ema(s, period=5)
    assert 0.0 < result.iloc[10] < 10.0

def test_rsi_all_gains_is_100():
    s = pd.Series(range(1, 21), dtype=float)   # strictly increasing, no losses
    result = rsi(s, period=14)
    assert result.iloc[-1] == pytest.approx(100.0)

def test_rsi_all_losses_is_0():
    s = pd.Series(range(20, 0, -1), dtype=float)   # strictly decreasing, no gains
    result = rsi(s, period=14)
    assert result.iloc[-1] == pytest.approx(0.0)

def test_atr_constant_true_range():
    n = 20
    df = pd.DataFrame({
        "high": [101.0] * n, "low": [99.0] * n, "close": [100.0] * n,
    })
    result = atr(df, period=14).dropna()
    assert result.iloc[-1] == pytest.approx(2.0, abs=0.01)

def test_swing_high_detected_at_single_peak():
    s = pd.Series([1, 2, 3, 5, 3, 2, 1], dtype=float)
    result = swing_highs(s, lookback=2)
    assert bool(result.iloc[3]) is True
    assert bool(result.iloc[2]) is False
    assert bool(result.iloc[4]) is False

def test_swing_low_detected_at_single_trough():
    s = pd.Series([5, 4, 3, 1, 3, 4, 5], dtype=float)
    result = swing_lows(s, lookback=2)
    assert bool(result.iloc[3]) is True
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_indicators.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'toolkit'`

- [ ] **Step 3: Implement `toolkit/indicators.py`**

Standard formulas: `ema` via `series.ewm(span=period, adjust=False).mean()`; `rsi` via Wilder smoothing of gains/losses over `period` (guard the zero-average-loss case to yield exactly 100, not a division error); `atr` via Wilder/rolling mean of true range (`max(high-low, abs(high-prev_close), abs(low-prev_close))`); `swing_highs`/`swing_lows` via a rolling-window local-max/local-min check with window `2*lookback+1` centered on each point.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_indicators.py -v`
Expected: PASS (7 tests)

- [ ] **Step 5: Commit**

```bash
git add toolkit/__init__.py toolkit/indicators.py tests/test_indicators.py
git commit -m "feat: self-implemented EMA/RSI/ATR/swing indicators"
```

---

### Task 4: Binance public data client

**Files:**
- Create: `toolkit/binance_client.py`
- Test: `tests/test_binance_client.py`

**Interfaces:**
- Consumes: nothing new (`ccxt`, `pandas`, `datetime`).
- Produces: `fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int, now: datetime | None = None) -> pd.DataFrame` with columns `timestamp, open, high, low, close, volume` (UTC, only closed candles); `fetch_top_symbols(exchange, universe_cfg: UniverseConfig) -> list[str]`; `make_exchange() -> ccxt.binanceusdm` (thin factory, no keys, used only by CLI entrypoints — not unit tested). Tasks 5, 6, and 12 import `fetch_ohlcv` and `fetch_top_symbols`; both take an `exchange` object so tests never hit the network.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_binance_client.py
from datetime import datetime, timezone
import pandas as pd
import pytest
from toolkit.binance_client import fetch_ohlcv, fetch_top_symbols
from shared.config import UniverseConfig

class FakeExchange:
    def __init__(self, rows, tickers=None):
        self._rows = rows
        self._tickers = tickers or {}
    def fetch_ohlcv(self, symbol, timeframe, limit=None):
        return self._rows
    def fetch_tickers(self):
        return self._tickers

def test_fetch_ohlcv_drops_still_forming_candle():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    closed_open_ms = int(datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
    forming_open_ms = int(datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc).timestamp() * 1000)  # closes at 12:00, not yet past "now"
    rows = [
        [closed_open_ms, 1, 2, 0.5, 1.5, 100],
        [forming_open_ms, 1.5, 2.5, 1.0, 2.0, 50],
    ]
    df = fetch_ohlcv(FakeExchange(rows), "BTC/USDT:USDT", "1h", limit=2, now=now)
    assert len(df) == 1
    assert df.iloc[-1]["close"] == 1.5

def test_fetch_top_symbols_filters_and_sorts_by_volume(monkeypatch):
    tickers = {
        "BTC/USDT:USDT": {"quoteVolume": 1_000_000_000},
        "ETH/USDT:USDT": {"quoteVolume": 800_000_000},
        "DUST/USDT:USDT": {"quoteVolume": 1_000},        # below min_quote_volume_24h
        "BANNED/USDT:USDT": {"quoteVolume": 900_000_000}, # in exclude
    }
    cfg = UniverseConfig(
        mode="top_volume", limit=2, quote="USDT", min_quote_volume_24h=50_000_000,
        include=[], exclude=["BANNED/USDT:USDT"], static=[],
    )
    result = fetch_top_symbols(FakeExchange([], tickers), cfg)
    assert result == ["BTC/USDT:USDT", "ETH/USDT:USDT"]

def test_fetch_top_symbols_always_includes_include_list():
    tickers = {"BTC/USDT:USDT": {"quoteVolume": 1_000_000_000}}
    cfg = UniverseConfig(
        mode="top_volume", limit=1, quote="USDT", min_quote_volume_24h=50_000_000,
        include=["XRP/USDT:USDT"], exclude=[], static=[],
    )
    result = fetch_top_symbols(FakeExchange([], tickers), cfg)
    assert "XRP/USDT:USDT" in result
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_binance_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'toolkit.binance_client'`

- [ ] **Step 3: Implement `toolkit/binance_client.py`**

`fetch_ohlcv`: call `exchange.fetch_ohlcv(symbol, timeframe, limit=limit)`, build the DataFrame, compute each row's close-time as `open_time + _timeframe_to_ms(timeframe)`, drop any row whose close-time exceeds `(now or datetime.now(timezone.utc))`. `_timeframe_to_ms` supports `"5m","15m","1h","4h","1d"` (the four units this project's presets use). `fetch_top_symbols`: call `exchange.fetch_tickers()`, keep symbols ending in `/{quote}:{quote}`, drop anything in `exclude`, drop anything with `quoteVolume < min_quote_volume_24h`, sort remaining by `quoteVolume` descending, take `limit`, then union with `include` (minus `exclude`), preserving the volume-sorted order with `include` entries appended if not already present.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_binance_client.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add toolkit/binance_client.py tests/test_binance_client.py
git commit -m "feat: Binance public OHLCV + top-volume universe, closed-candle filtering"
```

---

### Task 5: Deterministic screener

**Files:**
- Create: `toolkit/screener.py`
- Test: `tests/test_screener.py`

**Interfaces:**
- Consumes: `toolkit.indicators.{ema, atr}` (Task 3); `shared.config.ScreenerConfig` (Task 1).
- Produces: `Candidate` (frozen dataclass: `symbol: str, direction_bias: Direction, atr_pct: float, distance_to_ema_atr: float`); `screen_symbol(symbol: str, htf_df: pd.DataFrame, ltf_df: pd.DataFrame, screener_cfg: ScreenerConfig, atr_period: int) -> Candidate | None`. Task 12's end-to-end CLI check (`python -m toolkit.screener`) and later phases' agent playbook call this per-symbol over the universe from Task 4.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_screener.py
import pandas as pd
from shared.config import ScreenerConfig
from shared.schemas import Direction
from toolkit.screener import screen_symbol

def _trending_df(n=120, start=100.0, step=1.0, noise=0.5):
    closes = [start + i * step for i in range(n)]
    return pd.DataFrame({
        "close": closes,
        "high": [c + noise for c in closes],
        "low": [c - noise for c in closes],
    })

def _flat_df(n=120, level=100.0, noise=0.1):
    return pd.DataFrame({
        "close": [level] * n, "high": [level + noise] * n, "low": [level - noise] * n,
    })

SCREENER_CFG = ScreenerConfig(
    require_htf_trend=True, min_atr_pct=0.01, max_atr_pct=50.0,
    max_distance_to_ema_atr=5.0, ema_fast=20, ema_slow=50,
)

def test_clear_uptrend_yields_long_candidate():
    htf = _trending_df()
    ltf = _trending_df()
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, SCREENER_CFG, atr_period=14)
    assert result is not None
    assert result.direction_bias == Direction.LONG

def test_flat_market_yields_no_candidate():
    htf = _flat_df()
    ltf = _flat_df()
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, SCREENER_CFG, atr_period=14)
    assert result is None

def test_extreme_volatility_rejected():
    htf = _trending_df()
    ltf = _trending_df(noise=80.0)   # ATR% blows past max_atr_pct
    tight_cfg = SCREENER_CFG.model_copy(update={"max_atr_pct": 1.0})
    result = screen_symbol("BTC/USDT:USDT", htf, ltf, tight_cfg, atr_period=14)
    assert result is None
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_screener.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'toolkit.screener'`

- [ ] **Step 3: Implement `toolkit/screener.py`**

On `htf_df["close"]` compute `ema_fast = ema(close, screener_cfg.ema_fast)`, `ema_slow = ema(close, screener_cfg.ema_slow)`; bias is `LONG` if `close.iloc[-1] > ema_fast.iloc[-1] > ema_slow.iloc[-1]`, `SHORT` if the reverse ordering holds, else (if `require_htf_trend`) return `None`. On `ltf_df` compute `atr_pct = atr(ltf_df, atr_period).iloc[-1] / ltf_df["close"].iloc[-1] * 100`; reject (`None`) if outside `[min_atr_pct, max_atr_pct]`. Compute `distance_to_ema_atr = abs(ltf_df["close"].iloc[-1] - ema(ltf_df["close"], screener_cfg.ema_fast).iloc[-1]) / atr(ltf_df, atr_period).iloc[-1]`; reject if it exceeds `max_distance_to_ema_atr`. Otherwise return a `Candidate`.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_screener.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Add the CLI entrypoint and commit**

Add a `if __name__ == "__main__":` block (or `toolkit/__main__.py`-style dispatch — the implementer's choice) so `python -m toolkit.screener` loads `AppConfig`, resolves the universe via `fetch_top_symbols` + `fetch_ohlcv` (Task 4), runs `screen_symbol` per symbol, and prints the resulting candidates as a JSON array to stdout. Not unit tested (it's network-calling glue); Task 12 exercises it manually.

```bash
git add toolkit/screener.py tests/test_screener.py
git commit -m "feat: deterministic method-agnostic screener"
```

---

### Task 6: Market snapshot

**Files:**
- Create: `toolkit/market.py`
- Test: `tests/test_market.py`

**Interfaces:**
- Consumes: `toolkit.indicators.{ema, atr, rsi, swing_highs, swing_lows}` (Task 3); `toolkit.binance_client.fetch_ohlcv` (Task 4); `shared.config.AppConfig` (Task 1).
- Produces: `build_snapshot(exchange, symbol: str, cfg: AppConfig, now: datetime | None = None) -> dict`. Later phases' agent playbook calls this (via the `python -m toolkit.market snapshot <symbol>` CLI) to get the JSON fact bundle it reasons over.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_market.py
from datetime import datetime, timezone
from toolkit.market import build_snapshot

class FakeExchange:
    def __init__(self, rows):
        self._rows = rows
    def fetch_ohlcv(self, symbol, timeframe, limit=None):
        return self._rows
    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}
    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[49990.0, 1.0]], "asks": [[50010.0, 1.0]]}

def _rows(n, start_ms, step_ms, start_price=100.0, step_price=1.0):
    return [
        [start_ms + i * step_ms, start_price + i * step_price, start_price + i * step_price + 1,
         start_price + i * step_price - 1, start_price + i * step_price, 10.0]
        for i in range(n)
    ]

def test_snapshot_has_expected_shape():
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    hour_ms, four_hour_ms = 3_600_000, 14_400_000
    rows = _rows(60, int(now.timestamp() * 1000) - 60 * hour_ms, hour_ms)
    exchange = FakeExchange(rows)
    from shared.config import load_config
    cfg = load_config("config/config.yaml")
    snap = build_snapshot(exchange, "BTC/USDT:USDT", cfg, now=now)
    assert snap["symbol"] == "BTC/USDT:USDT"
    assert set(snap["timeframes"]) == {"htf", "ltf"}
    assert "ema_fast" in snap["timeframes"]["ltf"] and "atr" in snap["timeframes"]["ltf"] and "rsi" in snap["timeframes"]["ltf"]
    assert snap["funding_rate"] == 0.0001
    assert snap["orderbook"]["best_bid"] == 49990.0
    assert snap["orderbook"]["best_ask"] == 50010.0
```

- [ ] **Step 2: Run test, verify it fails**

Run: `uv run pytest tests/test_market.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'toolkit.market'`

- [ ] **Step 3: Implement `toolkit/market.py`**

For each of `htf`/`ltf` (periods and bar counts from `cfg.timeframes.presets[cfg.timeframes.active]`), call `fetch_ohlcv(exchange, symbol, timeframe, bars, now=now)`, then compute latest `ema_fast`/`ema_slow` (reuse `cfg.screener.ema_fast`/`ema_slow`), `atr` (period `cfg.risk.atr_period`), `rsi` (period 14), and the nearest swing high/low below/above the last close (via `swing_highs`/`swing_lows`). Call `exchange.fetch_funding_rate(symbol)["fundingRate"]` and `exchange.fetch_order_book(symbol, limit=5)` for `best_bid`/`best_ask` (first bid/ask level). Assemble into the dict shape the test asserts.

- [ ] **Step 4: Run test, verify it passes**

Run: `uv run pytest tests/test_market.py -v`
Expected: PASS

- [ ] **Step 5: Add CLI entrypoint and commit**

`python -m toolkit.market snapshot <symbol>` → `make_exchange()` + `load_config()` + `build_snapshot(...)`, `json.dumps(..., indent=2)` to stdout.

```bash
git add toolkit/market.py tests/test_market.py
git commit -m "feat: market snapshot (candles, indicators, S/R, funding, orderbook) as JSON facts"
```

---

### Task 7: Emit

**Files:**
- Create: `toolkit/emit.py`
- Test: `tests/test_emit.py`

**Interfaces:**
- Consumes: `shared.schemas.SignalPayload` (Task 2).
- Produces: `EmitResult` (dataclass: `accepted: bool, status_code: int, body: dict`); `emit_signal(base_url: str, token: str, payload: SignalPayload, client: httpx.Client | None = None) -> EmitResult`. Later phases' agent playbook step 6 calls this via the `python -m toolkit.emit <file>` CLI.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_emit.py
import httpx
import respx
import pytest
from shared.schemas import Direction, SignalPayload
from toolkit.emit import emit_signal

PAYLOAD = SignalPayload(
    symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
)

@respx.mock
def test_emit_accepted_signal():
    route = respx.post("https://signals.example.com/signals").mock(
        return_value=httpx.Response(201, json={"accepted": True, "id": 1})
    )
    result = emit_signal("https://signals.example.com", "secret-token", PAYLOAD)
    assert route.called
    sent = route.calls.last.request
    assert sent.headers["authorization"] == "Bearer secret-token"
    assert result.accepted is True
    assert result.status_code == 201

@respx.mock
def test_emit_rejected_signal():
    respx.post("https://signals.example.com/signals").mock(
        return_value=httpx.Response(422, json={"accepted": False, "errors": ["rr_below_min"]})
    )
    result = emit_signal("https://signals.example.com", "secret-token", PAYLOAD)
    assert result.accepted is False
    assert result.status_code == 422
    assert "rr_below_min" in result.body["errors"]
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_emit.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'toolkit.emit'`

- [ ] **Step 3: Implement `toolkit/emit.py`**

`emit_signal` posts `payload.model_dump(mode="json")` to `f"{base_url}/signals"` with header `Authorization: Bearer {token}`, using `client or httpx.Client()`; returns `EmitResult(accepted=response.status_code < 400, status_code=response.status_code, body=response.json())`.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_emit.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Add CLI entrypoint and commit**

`python -m toolkit.emit <path-to-json-file>` reads the file, validates into `SignalPayload`, loads `base_url`/token from `AppConfig`/env, calls `emit_signal`, prints `result.body` as JSON, exits `0` if accepted else `1`.

```bash
git add toolkit/emit.py tests/test_emit.py
git commit -m "feat: emit signal payload to the service over HTTP"
```

---

### Task 8: DB models + store

**Files:**
- Create: `service/__init__.py`
- Create: `service/models.py`
- Create: `service/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `shared.schemas.{Direction, SignalPayload}` (Task 2).
- Produces: `service.models.SignalRecord` (SQLAlchemy ORM model: `id, symbol, direction, entry, stop_loss, take_profits (JSON), rr, confidence, reasons (JSON), method, htf, ltf, candle_ts, status, created_at`); `OpenSignalInfo` (frozen dataclass: `symbol: str, direction: Direction, opened_at: datetime`); `service.store.SignalStore(database_url: str)` with methods `save(payload: SignalPayload) -> SignalRecord`, `list_open(symbol: str | None = None) -> list[SignalRecord]`, `list_open_info() -> list[OpenSignalInfo]`, `find_by_candle(symbol: str, direction: Direction, candle_ts: int) -> SignalRecord | None`, `count_active() -> int`. Task 9 (`validate.py`) consumes `OpenSignalInfo` and `count_active`/`list_open_info`; Task 11 (`app.py`) consumes the whole `SignalStore`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_store.py
import pytest
from shared.schemas import Direction, SignalPayload
from service.store import SignalStore

def _payload(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return SignalPayload(**base)

@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/test.db")

def test_save_and_list_open(store):
    store.save(_payload())
    open_signals = store.list_open()
    assert len(open_signals) == 1
    assert open_signals[0].symbol == "BTC/USDT:USDT"
    assert open_signals[0].status == "ACTIVE"

def test_find_by_candle_matches_exact_signal(store):
    saved = store.save(_payload(candle_ts=1_700_000_000))
    found = store.find_by_candle("BTC/USDT:USDT", Direction.LONG, 1_700_000_000)
    assert found is not None
    assert found.id == saved.id

def test_find_by_candle_misses_different_candle(store):
    store.save(_payload(candle_ts=1_700_000_000))
    found = store.find_by_candle("BTC/USDT:USDT", Direction.LONG, 1_700_003_600)
    assert found is None

def test_count_active_counts_saved_signals(store):
    store.save(_payload(candle_ts=1))
    store.save(_payload(candle_ts=2, symbol="ETH/USDT:USDT"))
    assert store.count_active() == 2
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_store.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'service'`

- [ ] **Step 3: Implement `service/models.py` and `service/store.py`**

`models.py`: SQLAlchemy `declarative_base()`, `SignalRecord` table with `take_profits` and `reasons` as `JSON` columns, `status` defaulting to `"ACTIVE"`, `created_at` defaulting to `datetime.now(timezone.utc)`. `store.py`: `SignalStore.__init__` creates the engine (`create_engine(database_url)`) and calls `Base.metadata.create_all`; each method opens a short-lived session.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_store.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add service/__init__.py service/models.py service/store.py tests/test_store.py
git commit -m "feat: SignalRecord model + SignalStore (save, list, idempotency lookup)"
```

---

### Task 9: Validation guardrail

**Files:**
- Create: `service/validate.py`
- Test: `tests/test_validate.py`

**Interfaces:**
- Consumes: `shared.schemas.{Direction, SignalPayload}` (Task 2); `shared.config.{RiskConfig, SignalsConfig}` (Task 1); `service.store.OpenSignalInfo` (Task 8).
- Produces: `ValidationResult` (dataclass: `accepted: bool, errors: list[str], recomputed_rr: float | None = None`); `validate_signal(payload: SignalPayload, risk_cfg: RiskConfig, signals_cfg: SignalsConfig, live_price: float, open_signals: list[OpenSignalInfo], now: datetime | None = None) -> ValidationResult`. Task 11 (`app.py`) calls this before every store/Telegram action.

Error strings this task defines and that Task 11's tests assert on verbatim: `"invalid_sl_side"`, `"invalid_take_profit_side"`, `"rr_below_min"`, `"rr_above_max"`, `"rr_mismatch"`, `"price_drift_exceeded"`, `"duplicate_recent_signal"`, `"max_active_per_symbol_exceeded"`, `"max_active_total_exceeded"`.

This task pins one tolerance value the spec leaves open: `RR_CLAIM_TOLERANCE = 0.10` (10% relative tolerance between the payload's claimed `rr` and the RR recomputed from `entry`/`stop_loss`/`take_profits`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_validate.py
from datetime import datetime, timedelta, timezone
import pytest
from shared.config import RiskConfig, SignalsConfig
from shared.schemas import Direction, SignalPayload
from service.store import OpenSignalInfo
from service.validate import validate_signal

RISK = RiskConfig(min_rr=1.5, max_rr=10.0, max_price_drift_pct=0.5,
                   require_sl_side_check=True, atr_period=14,
                   account_balance=1000, risk_per_trade_pct=1.0)
SIGNALS = SignalsConfig(dedupe_hours=12, max_active_per_symbol=1,
                         max_active_total=10, expire_after_bars=5)
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)

def _long(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return SignalPayload(**base)

def test_valid_long_accepted():
    result = validate_signal(_long(), RISK, SIGNALS, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is True
    assert result.errors == []

def test_rr_below_min_rejected():
    payload = _long(stop_loss=49900.0, take_profits=[50150.0], rr=1.5)  # true RR ~1.5 but tighten threshold below
    tight_risk = RISK.model_copy(update={"min_rr": 5.0})
    result = validate_signal(payload, tight_risk, SIGNALS, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "rr_below_min" in result.errors

def test_rr_mismatch_rejected_even_if_claimed_rr_looks_fine():
    # claimed rr=3.0 but geometry gives (51500-50000)/(50000-49000) = 1.5 -> mismatch beyond 10% tolerance
    payload = _long(rr=3.0)
    result = validate_signal(payload, RISK, SIGNALS, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "rr_mismatch" in result.errors

def test_stop_loss_wrong_side_rejected_without_crashing():
    payload = _long(stop_loss=51000.0)  # SL above entry on a LONG
    result = validate_signal(payload, RISK, SIGNALS, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "invalid_sl_side" in result.errors

def test_take_profit_wrong_side_rejected_without_crashing():
    payload = _long(take_profits=[49500.0])  # TP below entry on a LONG
    result = validate_signal(payload, RISK, SIGNALS, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "invalid_take_profit_side" in result.errors

def test_price_drift_exceeded_rejected():
    result = validate_signal(_long(entry=50000.0), RISK, SIGNALS, live_price=51000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "price_drift_exceeded" in result.errors

def test_duplicate_recent_signal_rejected():
    recent_open = [OpenSignalInfo(symbol="BTC/USDT:USDT", direction=Direction.LONG,
                                   opened_at=NOW - timedelta(hours=1))]
    result = validate_signal(_long(), RISK, SIGNALS, live_price=50000.0, open_signals=recent_open, now=NOW)
    assert result.accepted is False
    assert "duplicate_recent_signal" in result.errors

def test_max_active_total_exceeded_rejected():
    open_signals = [
        OpenSignalInfo(symbol=f"SYM{i}/USDT:USDT", direction=Direction.LONG, opened_at=NOW - timedelta(days=1))
        for i in range(SIGNALS.max_active_total)
    ]
    result = validate_signal(_long(), RISK, SIGNALS, live_price=50000.0, open_signals=open_signals, now=NOW)
    assert result.accepted is False
    assert "max_active_total_exceeded" in result.errors
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_validate.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'service.validate'`

- [ ] **Step 3: Implement `service/validate.py`**

Order of checks (short-circuit on the first structural failure so later checks never divide by zero):
1. SL side: for `LONG`, require `stop_loss < entry`; for `SHORT`, require `stop_loss > entry`. Fail → `"invalid_sl_side"`, stop here.
2. TP side: for `LONG`, require every `take_profits[i] > entry`; for `SHORT`, require every `take_profits[i] < entry`. Fail → `"invalid_take_profit_side"`, stop here.
3. Recompute RR: `risk = abs(entry - stop_loss)`; `reward = abs(take_profits[-1] - entry)`; `recomputed_rr = reward / risk`.
4. If `abs(recomputed_rr - payload.rr) / recomputed_rr > RR_CLAIM_TOLERANCE` → add `"rr_mismatch"`.
5. If `recomputed_rr < risk_cfg.min_rr` → add `"rr_below_min"`.
6. If `recomputed_rr > risk_cfg.max_rr` → add `"rr_above_max"`.
7. Price drift: `abs(entry - live_price) / live_price * 100 > risk_cfg.max_price_drift_pct` → add `"price_drift_exceeded"`.
8. Dedupe: any `open_signals` entry with same `symbol` + `direction` and `(now - opened_at) < timedelta(hours=signals_cfg.dedupe_hours)` → add `"duplicate_recent_signal"`.
9. `len([s for s in open_signals if s.symbol == payload.symbol]) >= signals_cfg.max_active_per_symbol` → add `"max_active_per_symbol_exceeded"`.
10. `len(open_signals) >= signals_cfg.max_active_total` → add `"max_active_total_exceeded"`.

Return `ValidationResult(accepted=not errors, errors=errors, recomputed_rr=recomputed_rr if risk > 0 else None)`.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_validate.py -v`
Expected: PASS (8 tests)

- [ ] **Step 5: Commit**

```bash
git add service/validate.py tests/test_validate.py
git commit -m "feat: server-side signal guardrail (RR, SL side, drift, dedupe, caps)"
```

---

### Task 10: Telegram notifier

**Files:**
- Create: `service/telegram.py`
- Test: `tests/test_telegram.py`

**Interfaces:**
- Consumes: `shared.schemas.SignalPayload` (Task 2).
- Produces: `format_signal_message(payload: SignalPayload) -> str`; `send_telegram_message(text: str, bot_token: str, chat_id: str, client: httpx.Client | None = None) -> bool`. Task 11 (`app.py`) calls both, only after `validate_signal` accepts.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_telegram.py
import httpx
import respx
from shared.schemas import Direction, SignalPayload
from service.telegram import format_signal_message, send_telegram_message

PAYLOAD = SignalPayload(
    symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0, 52500.0], rr=1.5, confidence=0.7,
    reasons=["htf uptrend", "pullback to ema20"], method="trend-pullback",
    htf="4h", ltf="1h", candle_ts=1_700_000_000,
)

def test_format_includes_all_key_fields():
    text = format_signal_message(PAYLOAD)
    for expected in ["BTC/USDT:USDT", "LONG", "50000", "49000", "51500", "52500", "trend-pullback",
                      "htf uptrend", "pullback to ema20"]:
        assert expected in text

@respx.mock
def test_send_returns_true_on_success():
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    assert send_telegram_message("hello", "token123", "chat1") is True

@respx.mock
def test_send_returns_false_on_failure_without_raising():
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(400, json={"ok": False, "description": "bad request"})
    )
    assert send_telegram_message("hello", "token123", "chat1") is False
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_telegram.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'service.telegram'`

- [ ] **Step 3: Implement `service/telegram.py`**

`format_signal_message`: a multi-line string with symbol, direction, entry, stop_loss, each take-profit, rr, method, and a bulleted `reasons` list. `send_telegram_message`: POST to `f"https://api.telegram.org/bot{bot_token}/sendMessage"` with `{"chat_id": chat_id, "text": text}`; return `True` if `response.status_code == 200`, else log the error (via `loguru`) and return `False` — never raise.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_telegram.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add service/telegram.py tests/test_telegram.py
git commit -m "feat: Telegram signal formatting + sender"
```

---

### Task 11: FastAPI service

**Files:**
- Create: `service/app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `shared.schemas.SignalPayload` (Task 2); `shared.config.load_config` (Task 1); `service.store.SignalStore` (Task 8); `service.validate.validate_signal` (Task 9); `service.telegram.{format_signal_message, send_telegram_message}` (Task 10).
- Produces: FastAPI `app` with `GET /health`, `POST /signals`, `GET /signals`. Dependency-overridable factories `get_store()`, `get_live_price(symbol: str) -> float`, `get_telegram_client()` so tests never hit the network. Task 12's Docker smoke test exercises this over real HTTP.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_app.py
import httpx
import respx
import pytest
from fastapi.testclient import TestClient
from service.app import app, get_store, get_live_price
from service.store import SignalStore

GOOD = dict(
    symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
    method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
)

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    store = SignalStore(f"sqlite:///{tmp_path}/test.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_live_price] = lambda symbol: 50000.0
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

AUTH = {"Authorization": "Bearer test-token"}

def test_health():
    with TestClient(app) as c:
        assert c.get("/health").json() == {"status": "ok"}

@respx.mock
def test_good_signal_accepted_and_telegram_called(client):
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    response = client.post("/signals", json=GOOD, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["accepted"] is True
    assert tg_route.called

@respx.mock
def test_bad_rr_rejected_and_telegram_not_called(client):
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    bad = dict(GOOD, take_profits=[50100.0], rr=0.2)  # RR far below min_rr
    response = client.post("/signals", json=bad, headers=AUTH)
    assert response.status_code == 422
    assert "rr_below_min" in response.json()["errors"]
    assert not tg_route.called

def test_missing_auth_rejected_before_any_logic(client):
    response = client.post("/signals", json=GOOD)
    assert response.status_code == 401

def test_wrong_auth_rejected(client):
    response = client.post("/signals", json=GOOD, headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401

@respx.mock
def test_retried_identical_signal_does_not_double_fire(client):
    tg_route = respx.post("https://api.telegram.org/bottg-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    first = client.post("/signals", json=GOOD, headers=AUTH)
    second = client.post("/signals", json=GOOD, headers=AUTH)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json().get("duplicate") is True
    assert tg_route.call_count == 1
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `uv run pytest tests/test_app.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'service.app'`

- [ ] **Step 3: Implement `service/app.py`**

Module level: `cfg = load_config()` (loaded once at import time, from `shared.config`). `get_store()`: `SignalStore(os.environ["DATABASE_URL"])` (dependency, overridable). `get_live_price(symbol: str) -> float`: production implementation calls `toolkit.binance_client` for a live ticker price; overridden in every test. `require_api_token(authorization: str = Header(None))`: 401 if missing or `authorization != f"Bearer {os.environ['SIGNAL_API_TOKEN']}"`.

`POST /signals` handler, in order: (1) run `require_api_token` as a dependency — FastAPI resolves this before the body is even used; (2) parse body into `SignalPayload`; (3) `store.find_by_candle(payload.symbol, payload.direction, payload.candle_ts)` — if found, return `200 {"duplicate": True, "id": existing.id}` and stop; (4) `live_price = get_live_price(payload.symbol)`; (5) `result = validate_signal(payload, cfg.risk, cfg.signals, live_price, store.list_open_info())`; (6) if not `result.accepted`, return `422 {"accepted": False, "errors": result.errors}`; (7) `record = store.save(payload)`; (8) `send_telegram_message(format_signal_message(payload), os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"])`; (9) return `201 {"accepted": True, "id": record.id}`.

`GET /signals` → `[r.__dict__ for r in store.list_open()]` (or a small Pydantic response model — implementer's choice). `GET /health` → `{"status": "ok"}`.

- [ ] **Step 4: Run tests, verify they pass**

Run: `uv run pytest tests/test_app.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add service/app.py tests/test_app.py
git commit -m "feat: FastAPI service — auth, idempotency, validate, store, Telegram"
```

---

### Task 12: Docker packaging + end-to-end smoke verification

**Files:**
- Create: `service/Dockerfile`
- Create: `service/docker-compose.yml`
- Create: `tests/fixtures/good_signal.json`
- Create: `tests/fixtures/bad_rr.json`

**Interfaces:**
- Consumes: the finished `service/app.py` (Task 11) and `pyproject.toml` (Task 1). Produces nothing new for other tasks — this is the phase's final milestone.

- [ ] **Step 1: Write the fixtures**

`tests/fixtures/good_signal.json` — a payload identical in shape to `GOOD` in Task 11's tests (valid RR ≥ 1.5, correct SL/TP sides, `entry` close to whatever live price the smoke test will see — use a wide-enough SL/TP spread that small live-price movement during manual testing doesn't trip `price_drift_exceeded`, e.g. `entry: 1.0, stop_loss: 0.9, take_profits: [1.3]` on a low-priced test symbol is fragile against real market data — instead keep `good_signal.json` for use against the real `/signals` endpoint only after confirming the current live price via `python -m toolkit.market snapshot`, or accept that this manual curl step may need the entry price adjusted by hand at verification time).

`tests/fixtures/bad_rr.json` — same shape with `take_profits` moved close enough to `entry` that the recomputed RR falls below `1.5` (e.g. `take_profits: [entry + 0.2 * (entry - stop_loss)]`).

- [ ] **Step 2: Write `service/Dockerfile`**

Python 3.12-slim base; install `uv`; `COPY . /app`; `WORKDIR /app`; `RUN uv sync --frozen`; `CMD ["uv", "run", "uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8000"]`.

- [ ] **Step 3: Write `service/docker-compose.yml`**

One service `app`, `build: ..` (context = repo root, since the Dockerfile needs the whole repo), `ports: ["8000:8000"]`, `env_file: ../.env`, a named volume mounted wherever `DATABASE_URL`'s sqlite file lives so data survives a restart.

- [ ] **Step 4: Build and run**

Run: `cp .env.example .env` (fill in `SIGNAL_API_TOKEN`, a real `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` if you want to see a real message, else any placeholder), then `docker compose -f service/docker-compose.yml up -d --build`
Expected: container starts, `docker compose -f service/docker-compose.yml ps` shows it `running`/`healthy`.

- [ ] **Step 5: Verify health**

Run: `curl -s localhost:8000/health`
Expected: `{"status":"ok"}`

- [ ] **Step 6: Verify the good signal is accepted**

Run: `curl -s -XPOST localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" -d @tests/fixtures/good_signal.json`
Expected: HTTP 201, `{"accepted": true, "id": ...}`, and (if real Telegram credentials were supplied) a message arrives in the chat.

- [ ] **Step 7: Verify the bad-RR signal is rejected**

Run: `curl -s -XPOST localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" -d @tests/fixtures/bad_rr.json`
Expected: HTTP 422, `{"accepted": false, "errors": ["rr_below_min", ...]}`, and no new Telegram message.

- [ ] **Step 8: Tear down and commit**

Run: `docker compose -f service/docker-compose.yml down`

```bash
git add service/Dockerfile service/docker-compose.yml tests/fixtures/
git commit -m "feat: Docker packaging + end-to-end smoke fixtures"
```

---

## Phase 0 Exit Criteria

`uv run pytest` passes in full (Tasks 1-11's ~45 tests). `docker compose -f service/docker-compose.yml up` serves a real HTTP API on `localhost:8000` where a valid signal is accepted, stored, and reaches Telegram, and an invalid one is rejected with a named reason and never reaches Telegram — all without a single call to an AI model. Phases 1-5 (writing the trading-method skill, standing up the Managed Agents cloud agent, scheduled deployments, memory/self-review, dashboard + paper-trade evaluation) each get their own plan document under `docs/superpowers/plans/`, written once this phase is merged.
