# Plan triển khai Phase 0 — Nền tảng Deterministic

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:subagent-driven-development (khuyến nghị) hoặc superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** Xây xong nửa không-AI của hệ thống, chạy được end-to-end — toolkit biến OHLCV của Binance thành fact, và service FastAPI là nơi duy nhất một signal được validate, lưu, và bắn lên Telegram — sao cho một signal payload đi vào một đầu, một tin Telegram (hoặc một lần từ chối sạch) đi ra đầu kia, không có AI tham gia và không tốn tiền.

**Kiến trúc:** Một package `shared/` chứa config schema và schema wire-format của signal, cả hai nửa đều import. `toolkit/` (code sẽ chạy trong sandbox cloud của agent sau này) chỉ biến dữ liệu thô của Binance thành fact — indicator, một screener deterministic, một market snapshot, và một lệnh `emit` POST signal payload qua HTTP. `service/` (code chạy trên VPS) là nơi duy nhất tính lại RR, kiểm phía stop-loss, kiểm độ trôi giá, dedupe, lưu vào SQLite, và bắn Telegram — `service/validate.py` là guardrail mà cả phase này tồn tại để xây, và không phase AI-agent nào sau này được phép bỏ qua nó.

**Công nghệ:** Python 3.12 (`uv`), pandas + numpy, pydantic v2, ccxt (`binanceusdm`, chỉ dùng endpoint public — không cần API key), FastAPI + uvicorn, SQLAlchemy + SQLite, httpx (+ respx để mock trong test), Docker + Docker Compose.

**Spec:** `/Users/mac/.claude/plans/init-d-n-crypto-imperative-micali.md` (plan đã được duyệt — tài liệu này triển khai Phase 0 của plan đó; các phase 1-5 sau này sẽ có plan riêng khi Phase 0 xong).

## Ràng buộc chung

- Python **3.12** qua `uv` (máy đang có 3.14.6 ở hệ thống; wheel pandas/numpy ở đó chưa ổn định — chốt venv ở 3.12).
- **Không `pandas-ta`** — bản 0.3.14b vỡ với numpy≥2 (`from numpy import NaN`). Mọi indicator tự viết tay trong `toolkit/indicators.py`, có test với chuỗi giá biết trước.
- `toolkit/` chỉ trả **fact, không bao giờ ra quyết định** — ngoại lệ duy nhất là `screener.py`, chỉ được *loại bỏ* một symbol, không bao giờ *kết luận* một lệnh trade.
- Luôn đọc **nến đã đóng gần nhất theo timestamp** — không bao giờ giả định "bây giờ = lúc nến đóng" (agent chạy theo lịch ở phase sau bị jitter, nên quy tắc này phải đúng từ ngày đầu).
- Guardrail nằm ở **`service/validate.py`**, enforce ở phía server — không nằm trong prompt, vì phase này chưa có prompt nào cả, và sau này cũng không prompt nào được tin tưởng.
- **Telegram chỉ bắn sau khi `validate_signal` trả về accepted.** Không đường code nào được bỏ qua validate.
- Không có API key sàn nào có quyền trade trong phase này. Không có code đặt order.
- `risk.account_balance` / `risk.risk_per_trade_pct` chỉ là giá trị **gợi ý** cho nội dung tin Telegram — không bao giờ dùng để tính size hay đặt gì cả.
- Format symbol xuyên suốt: ccxt Binance USDT-M perpetual, ví dụ `BTC/USDT:USDT`.
- Các giá trị config dưới đây chép đúng từ `config/config.yaml` hiện có trên đĩa: `risk.min_rr: 1.5`, `risk.max_rr: 10.0`, `risk.max_price_drift_pct: 0.5`, `risk.atr_period: 14`, `signals.dedupe_hours: 12`, `signals.max_active_per_symbol: 1`, `signals.max_active_total: 10`, `screener.min_atr_pct: 0.8`, `screener.max_atr_pct: 8.0`, `screener.max_distance_to_ema_atr: 1.5`, `timeframes.active: swing` → `{htf: 4h, ltf: 1h}`, `method.active: trend-pullback`.

## Trọng tâm review

- **Claimed RR và RR tính lại không khớp.** Field `rr` trong payload là số agent tự tính — nếu nó lệch khỏi RR tính lại từ `entry`/`stop_loss`/`take_profits` quá một mức sai số cố định, signal phải bị từ chối dù con số agent claim có vẻ ổn. Đã có test ở Task 9 (`rr_mismatch`).
- **Payload đúng cấu trúc nhưng hình học vô lý không được làm sập server.** Một LONG với `take_profits` thấp hơn `entry`, hoặc `stop_loss` sai phía, phải trả về 422 sạch kèm lý do rõ — không phải 500 do `ZeroDivisionError` hoặc RR âm trôi qua lọt lưới. Đã có test ở Task 9 (`invalid_sl_side` / `invalid_take_profit_side`).
- **Nến chưa đóng bị nhầm là đã đóng.** `fetch_ohlcv` phải loại bỏ mọi nến có close-time vẫn còn ở tương lai so với "bây giờ" — lệch đồng hồ hay sai lệch 1 đơn vị ở đây là nguồn phổ biến nhất của lookahead bias. Đã có test ở Task 4 (closed-candle-filter).
- **Signal trùng bị gửi lại không được bắn hai lần.** Nếu cùng `(symbol, direction, candle_ts)` được POST hai lần (agent retry, network retry), lần gọi thứ hai phải được nhận ra là cùng một signal và không được tạo thêm dòng DB hay thêm tin Telegram. Đã có test ở Task 8 (`find_by_candle`) và Task 11 (duplicate-POST).
- **Token auth thiếu hoặc sai phải chặn ngay trước mọi logic.** `POST /signals` không có `Authorization: Bearer <SIGNAL_API_TOKEN>` hợp lệ phải trả về 401 và không được đụng tới store, validate, hay Telegram — kể cả không để lộ việc một symbol đã có signal đang mở hay chưa. Đã có test ở Task 11 (auth test).

---

## Cấu trúc file

```
pyproject.toml                       # MỚI — deps quản lý bằng uv, Python >=3.12
shared/__init__.py                   # Package MỚI, dùng chung bởi toolkit/ và service/
shared/config.py                     # MỚI — model pydantic AppConfig + load_config()
shared/schemas.py                    # MỚI — Direction, SignalPayload (wire format)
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
.claude/skills/trend-pullback/SKILL.md   # Stub MỚI (nội dung đầy đủ là việc của Phase 1)
config/config.yaml                   # SỬA — thêm screener.ema_fast / screener.ema_slow
```

**Khác với cây thư mục minh hoạ trong spec, và vì sao:** cây thư mục trong spec không chỉ rõ chỗ ở cho config schema hay wire-format của signal, vì cả `toolkit/` (chạy trong sandbox cloud của agent sau này) và `service/` (chạy trên VPS) đều cần đúng cùng một kiểu `AppConfig` và `SignalPayload`, và không directory nào nên có vẻ như phụ thuộc vào code của bên kia. Một package `shared/` nhỏ chỉ chứa 2 file đó; không có gì khác nằm trong nó.

---

### Task 1: Scaffold project + config loader dùng chung

**File:**
- Tạo: `pyproject.toml`
- Tạo: `shared/__init__.py`
- Tạo: `shared/config.py`
- Tạo: `.claude/skills/trend-pullback/SKILL.md` (stub — Phase 1 viết nội dung thật)
- Sửa: `config/config.yaml` — thêm `ema_fast: 20` và `ema_slow: 50` vào block `screener:` đã có
- Test: `tests/test_config.py`

**Interface:**
- Tạo ra: `shared.config.AppConfig`, `UniverseConfig`, `TimeframePreset`, `TimeframesConfig`, `MethodConfig`, `ScreenerConfig`, `RiskConfig`, `SignalsConfig`, `NewsConfig`, `AgentConfig`, `ServiceConfig`, `ConfigError`, và `load_config(path: str | Path = "config/config.yaml") -> AppConfig`. Mọi Task sau import `AppConfig` (hoặc một model con của nó) và `load_config` từ `shared.config`.

- [ ] **Bước 1: Scaffold project**

Tạo `pyproject.toml`:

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

Chạy `uv sync` để tạo `.venv` và cài hết.

- [ ] **Bước 2: Thêm 2 field config còn thiếu và stub skill**

Trong `config/config.yaml`, bên trong block `screener:` đã có, thêm:

```yaml
  ema_fast: 20                 # generic HTF/LTF trend gate — NOT the active method's own EMA periods
  ema_slow: 50
```

Tạo `.claude/skills/trend-pullback/SKILL.md`:

```markdown
---
name: trend-pullback
description: Vào lệnh thuận xu hướng tại nhịp hồi. STUB — nội dung đầy đủ được viết ở Phase 1.
---

Stub. Phase 1 viết playbook đầy đủ tại đây. File này tồn tại ngay từ Phase 0 chỉ để
`load_config()` có thể xác nhận `method.active` trỏ tới một skill thật.
```

- [ ] **Bước 3: Viết test thất bại**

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

`_BASE_YAML` là một chuỗi YAML hợp lệ tối thiểu (đủ mỗi top-level key mà `config.yaml` thật có), định nghĩa ở đầu file test — viết một lần, dùng lại qua `.replace()` như trên. Test missing-skill-file cần `method.active` trong YAML tạm được resolve đúng một thư mục `.claude/skills/` thật, nên để nó resolve repo-root theo cách ngầm định trùng với repo thật (test chạy từ repo root, nên một lookup tương đối `.claude/skills/<name>/SKILL.md` đã đúng cho cả config thật và config giả).

- [ ] **Bước 4: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_config.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'shared'`

- [ ] **Bước 5: Implement `shared/config.py`**

Model pydantic khớp 1:1 với top-level key của `config.yaml` (`UniverseConfig`, `TimeframePreset`, `TimeframesConfig{active: str, presets: dict[str, TimeframePreset]}`, `MethodConfig{active: str, max_candidates_per_run: int}`, `ScreenerConfig`, `RiskConfig`, `SignalsConfig`, `NewsConfig`, `AgentConfig`, `ServiceConfig`), ghép lại thành `AppConfig`. `ConfigError(Exception)`. `load_config(path)`:
1. `yaml.safe_load` file, parse vào `AppConfig`.
2. Nếu `cfg.timeframes.active not in cfg.timeframes.presets` → raise `ConfigError` nêu rõ giá trị sai và liệt kê preset có sẵn.
3. Nếu `cfg.risk.min_rr >= cfg.risk.max_rr` → raise `ConfigError`.
4. Resolve `Path(path).resolve().parent.parent / ".claude/skills" / cfg.method.active / "SKILL.md"`; nếu không tồn tại → raise `ConfigError` nêu rõ `cfg.method.active`.

- [ ] **Bước 6: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_config.py -v`
Kỳ vọng: PASS (4 test)

- [ ] **Bước 7: Commit**

```bash
git add pyproject.toml shared/ config/config.yaml .claude/skills/trend-pullback/SKILL.md tests/test_config.py
git commit -m "feat: project scaffolding + config loader with validation"
```

---

### Task 2: Schema wire-format của signal

**File:**
- Tạo: `shared/schemas.py`
- Test: `tests/test_schemas.py`

**Interface:**
- Tiêu thụ: không có gì mới (stdlib `enum`, `pydantic`).
- Tạo ra: `Direction(str, Enum)` với 2 member `LONG`, `SHORT`; `SignalPayload(BaseModel)` với các field `symbol: str`, `direction: Direction`, `entry: float`, `stop_loss: float`, `take_profits: list[float]`, `rr: float`, `confidence: float`, `reasons: list[str]`, `method: str`, `htf: str`, `ltf: str`, `candle_ts: int`. Mọi Task sau (toolkit/emit, service/models, service/validate, service/telegram, service/app) import `Direction` và `SignalPayload` từ `shared.schemas`.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_schemas.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'shared.schemas'`

- [ ] **Bước 3: Implement `shared/schemas.py`**

`Direction` như mô tả trên. `SignalPayload` có `@field_validator("take_profits")` yêu cầu không rỗng, và `@field_validator("reasons")` yêu cầu không rỗng, và `confidence: float = Field(ge=0.0, le=1.0)`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_schemas.py -v`
Kỳ vọng: PASS (4 test)

- [ ] **Bước 5: Commit**

```bash
git add shared/schemas.py tests/test_schemas.py
git commit -m "feat: SignalPayload wire schema"
```

---

### Task 3: Indicator

**File:**
- Tạo: `toolkit/__init__.py`
- Tạo: `toolkit/indicators.py`
- Test: `tests/test_indicators.py`

**Interface:**
- Tiêu thụ: không có gì mới (`pandas`, `numpy`).
- Tạo ra: `ema(series: pd.Series, period: int) -> pd.Series`, `rsi(series: pd.Series, period: int) -> pd.Series`, `atr(df: pd.DataFrame, period: int) -> pd.Series` (cần cột `high`, `low`, `close`), `swing_highs(series: pd.Series, lookback: int) -> pd.Series[bool]`, `swing_lows(series: pd.Series, lookback: int) -> pd.Series[bool]`. Task 5 (screener) và Task 6 (market snapshot) import cả 5 hàm này.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_indicators.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'toolkit'`

- [ ] **Bước 3: Implement `toolkit/indicators.py`**

Công thức chuẩn: `ema` qua `series.ewm(span=period, adjust=False).mean()`; `rsi` qua Wilder smoothing của gain/loss theo `period` (xử lý riêng trường hợp avg-loss bằng 0 để ra đúng 100, không chia-cho-0); `atr` qua Wilder/rolling mean của true range (`max(high-low, abs(high-prev_close), abs(low-prev_close))`); `swing_highs`/`swing_lows` qua kiểm local-max/local-min trên cửa sổ trượt rộng `2*lookback+1` canh giữa mỗi điểm.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_indicators.py -v`
Kỳ vọng: PASS (7 test)

- [ ] **Bước 5: Commit**

```bash
git add toolkit/__init__.py toolkit/indicators.py tests/test_indicators.py
git commit -m "feat: self-implemented EMA/RSI/ATR/swing indicators"
```

---

### Task 4: Client dữ liệu public của Binance

**File:**
- Tạo: `toolkit/binance_client.py`
- Test: `tests/test_binance_client.py`

**Interface:**
- Tiêu thụ: không có gì mới (`ccxt`, `pandas`, `datetime`).
- Tạo ra: `fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int, now: datetime | None = None) -> pd.DataFrame` với cột `timestamp, open, high, low, close, volume` (UTC, chỉ nến đã đóng); `fetch_top_symbols(exchange, universe_cfg: UniverseConfig) -> list[str]`; `make_exchange() -> ccxt.binanceusdm` (factory mỏng, không key, chỉ dùng trong CLI entrypoint — không có unit test). Task 5, 6, và 12 import `fetch_ohlcv` và `fetch_top_symbols`; cả hai nhận một object `exchange` để test không bao giờ đụng network.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_binance_client.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'toolkit.binance_client'`

- [ ] **Bước 3: Implement `toolkit/binance_client.py`**

`fetch_ohlcv`: gọi `exchange.fetch_ohlcv(symbol, timeframe, limit=limit)`, dựng DataFrame, tính close-time mỗi dòng bằng `open_time + _timeframe_to_ms(timeframe)`, loại mọi dòng có close-time vượt `(now hoặc datetime.now(timezone.utc))`. `_timeframe_to_ms` hỗ trợ `"5m","15m","1h","4h","1d"` (4 đơn vị mà preset của dự án này dùng). `fetch_top_symbols`: gọi `exchange.fetch_tickers()`, giữ symbol kết thúc bằng `/{quote}:{quote}`, loại mọi symbol trong `exclude`, loại mọi symbol có `quoteVolume < min_quote_volume_24h`, sort phần còn lại theo `quoteVolume` giảm dần, lấy `limit`, rồi hợp với `include` (trừ `exclude`), giữ thứ tự theo volume và thêm các entry trong `include` nếu chưa có.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_binance_client.py -v`
Kỳ vọng: PASS (3 test)

- [ ] **Bước 5: Commit**

```bash
git add toolkit/binance_client.py tests/test_binance_client.py
git commit -m "feat: Binance public OHLCV + top-volume universe, closed-candle filtering"
```

---

### Task 5: Screener deterministic

**File:**
- Tạo: `toolkit/screener.py`
- Test: `tests/test_screener.py`

**Interface:**
- Tiêu thụ: `toolkit.indicators.{ema, atr}` (Task 3); `shared.config.ScreenerConfig` (Task 1).
- Tạo ra: `Candidate` (dataclass frozen: `symbol: str, direction_bias: Direction, atr_pct: float, distance_to_ema_atr: float`); `screen_symbol(symbol: str, htf_df: pd.DataFrame, ltf_df: pd.DataFrame, screener_cfg: ScreenerConfig, atr_period: int) -> Candidate | None`. CLI end-to-end của Task 12 (`python -m toolkit.screener`) và playbook agent ở phase sau gọi hàm này cho từng symbol trong universe lấy từ Task 4.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_screener.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'toolkit.screener'`

- [ ] **Bước 3: Implement `toolkit/screener.py`**

Trên `htf_df["close"]` tính `ema_fast = ema(close, screener_cfg.ema_fast)`, `ema_slow = ema(close, screener_cfg.ema_slow)`; bias là `LONG` nếu `close.iloc[-1] > ema_fast.iloc[-1] > ema_slow.iloc[-1]`, `SHORT` nếu thứ tự ngược lại, ngược lại (nếu `require_htf_trend`) trả về `None`. Trên `ltf_df` tính `atr_pct = atr(ltf_df, atr_period).iloc[-1] / ltf_df["close"].iloc[-1] * 100`; loại (`None`) nếu nằm ngoài `[min_atr_pct, max_atr_pct]`. Tính `distance_to_ema_atr = abs(ltf_df["close"].iloc[-1] - ema(ltf_df["close"], screener_cfg.ema_fast).iloc[-1]) / atr(ltf_df, atr_period).iloc[-1]`; loại nếu vượt `max_distance_to_ema_atr`. Nếu không thì trả về một `Candidate`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_screener.py -v`
Kỳ vọng: PASS (3 test)

- [ ] **Bước 5: Thêm CLI entrypoint và commit**

Thêm một block `if __name__ == "__main__":` (hoặc dispatch kiểu `toolkit/__main__.py` — tùy người triển khai chọn) để `python -m toolkit.screener` load `AppConfig`, resolve universe qua `fetch_top_symbols` + `fetch_ohlcv` (Task 4), chạy `screen_symbol` cho từng symbol, và in các candidate ra stdout dạng JSON array. Không có unit test (đây là glue gọi network); Task 12 chạy thử bằng tay.

```bash
git add toolkit/screener.py tests/test_screener.py
git commit -m "feat: deterministic method-agnostic screener"
```

---

### Task 6: Market snapshot

**File:**
- Tạo: `toolkit/market.py`
- Test: `tests/test_market.py`

**Interface:**
- Tiêu thụ: `toolkit.indicators.{ema, atr, rsi, swing_highs, swing_lows}` (Task 3); `toolkit.binance_client.fetch_ohlcv` (Task 4); `shared.config.AppConfig` (Task 1).
- Tạo ra: `build_snapshot(exchange, symbol: str, cfg: AppConfig, now: datetime | None = None) -> dict`. Playbook agent ở phase sau gọi hàm này (qua CLI `python -m toolkit.market snapshot <symbol>`) để lấy bó fact JSON mà nó dựa vào để suy luận.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_market.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'toolkit.market'`

- [ ] **Bước 3: Implement `toolkit/market.py`**

Với mỗi khung `htf`/`ltf` (chu kỳ và số nến lấy từ `cfg.timeframes.presets[cfg.timeframes.active]`), gọi `fetch_ohlcv(exchange, symbol, timeframe, bars, now=now)`, rồi tính `ema_fast`/`ema_slow` mới nhất (dùng lại `cfg.screener.ema_fast`/`ema_slow`), `atr` (chu kỳ `cfg.risk.atr_period`), `rsi` (chu kỳ 14), và swing high/low gần nhất dưới/trên giá đóng cuối (qua `swing_highs`/`swing_lows`). Gọi `exchange.fetch_funding_rate(symbol)["fundingRate"]` và `exchange.fetch_order_book(symbol, limit=5)` để lấy `best_bid`/`best_ask` (mức đầu tiên của bid/ask). Ghép lại thành dict đúng hình dạng mà test assert.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_market.py -v`
Kỳ vọng: PASS

- [ ] **Bước 5: Thêm CLI entrypoint và commit**

`python -m toolkit.market snapshot <symbol>` → `make_exchange()` + `load_config()` + `build_snapshot(...)`, `json.dumps(..., indent=2)` ra stdout.

```bash
git add toolkit/market.py tests/test_market.py
git commit -m "feat: market snapshot (candles, indicators, S/R, funding, orderbook) as JSON facts"
```

---

### Task 7: Emit

**File:**
- Tạo: `toolkit/emit.py`
- Test: `tests/test_emit.py`

**Interface:**
- Tiêu thụ: `shared.schemas.SignalPayload` (Task 2).
- Tạo ra: `EmitResult` (dataclass: `accepted: bool, status_code: int, body: dict`); `emit_signal(base_url: str, token: str, payload: SignalPayload, client: httpx.Client | None = None) -> EmitResult`. Bước 6 của playbook agent ở phase sau gọi hàm này qua CLI `python -m toolkit.emit <file>`.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_emit.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'toolkit.emit'`

- [ ] **Bước 3: Implement `toolkit/emit.py`**

`emit_signal` POST `payload.model_dump(mode="json")` tới `f"{base_url}/signals"` với header `Authorization: Bearer {token}`, dùng `client or httpx.Client()`; trả về `EmitResult(accepted=response.status_code < 400, status_code=response.status_code, body=response.json())`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_emit.py -v`
Kỳ vọng: PASS (2 test)

- [ ] **Bước 5: Thêm CLI entrypoint và commit**

`python -m toolkit.emit <đường-dẫn-file-json>` đọc file, validate vào `SignalPayload`, load `base_url`/token từ `AppConfig`/env, gọi `emit_signal`, in `result.body` ra JSON, exit `0` nếu accepted, `1` nếu không.

```bash
git add toolkit/emit.py tests/test_emit.py
git commit -m "feat: emit signal payload to the service over HTTP"
```

---

### Task 8: Model DB + store

**File:**
- Tạo: `service/__init__.py`
- Tạo: `service/models.py`
- Tạo: `service/store.py`
- Test: `tests/test_store.py`

**Interface:**
- Tiêu thụ: `shared.schemas.{Direction, SignalPayload}` (Task 2).
- Tạo ra: `service.models.SignalRecord` (model ORM SQLAlchemy: `id, symbol, direction, entry, stop_loss, take_profits (JSON), rr, confidence, reasons (JSON), method, htf, ltf, candle_ts, status, created_at`); `OpenSignalInfo` (dataclass frozen: `symbol: str, direction: Direction, opened_at: datetime`); `service.store.SignalStore(database_url: str)` với các method `save(payload: SignalPayload) -> SignalRecord`, `list_open(symbol: str | None = None) -> list[SignalRecord]`, `list_open_info() -> list[OpenSignalInfo]`, `find_by_candle(symbol: str, direction: Direction, candle_ts: int) -> SignalRecord | None`, `count_active() -> int`. Task 9 (`validate.py`) tiêu thụ `OpenSignalInfo` và `count_active`/`list_open_info`; Task 11 (`app.py`) tiêu thụ toàn bộ `SignalStore`.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_store.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service'`

- [ ] **Bước 3: Implement `service/models.py` và `service/store.py`**

`models.py`: SQLAlchemy `declarative_base()`, table `SignalRecord` với `take_profits` và `reasons` là cột `JSON`, `status` mặc định `"ACTIVE"`, `created_at` mặc định `datetime.now(timezone.utc)`. `store.py`: `SignalStore.__init__` tạo engine (`create_engine(database_url)`) và gọi `Base.metadata.create_all`; mỗi method mở một session ngắn.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_store.py -v`
Kỳ vọng: PASS (4 test)

- [ ] **Bước 5: Commit**

```bash
git add service/__init__.py service/models.py service/store.py tests/test_store.py
git commit -m "feat: SignalRecord model + SignalStore (save, list, idempotency lookup)"
```

---

### Task 9: Guardrail validate

**File:**
- Tạo: `service/validate.py`
- Test: `tests/test_validate.py`

**Interface:**
- Tiêu thụ: `shared.schemas.{Direction, SignalPayload}` (Task 2); `shared.config.{RiskConfig, SignalsConfig}` (Task 1); `service.store.OpenSignalInfo` (Task 8).
- Tạo ra: `ValidationResult` (dataclass: `accepted: bool, errors: list[str], recomputed_rr: float | None = None`); `validate_signal(payload: SignalPayload, risk_cfg: RiskConfig, signals_cfg: SignalsConfig, live_price: float, open_signals: list[OpenSignalInfo], now: datetime | None = None) -> ValidationResult`. Task 11 (`app.py`) gọi hàm này trước mọi hành động lưu/Telegram.

Các chuỗi lỗi Task này định nghĩa và test của Task 11 assert đúng nguyên văn: `"invalid_sl_side"`, `"invalid_take_profit_side"`, `"rr_below_min"`, `"rr_above_max"`, `"rr_mismatch"`, `"price_drift_exceeded"`, `"duplicate_recent_signal"`, `"max_active_per_symbol_exceeded"`, `"max_active_total_exceeded"`.

Task này chốt một giá trị sai số mà spec để mở: `RR_CLAIM_TOLERANCE = 0.10` (sai số tương đối 10% giữa `rr` agent claim và RR tính lại từ `entry`/`stop_loss`/`take_profits`).

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_validate.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service.validate'`

- [ ] **Bước 3: Implement `service/validate.py`**

Thứ tự check (short-circuit ngay khi gặp lỗi cấu trúc đầu tiên, để các check sau không bao giờ chia cho 0):
1. Phía SL: với `LONG`, cần `stop_loss < entry`; với `SHORT`, cần `stop_loss > entry`. Fail → `"invalid_sl_side"`, dừng tại đây.
2. Phía TP: với `LONG`, cần mọi `take_profits[i] > entry`; với `SHORT`, cần mọi `take_profits[i] < entry`. Fail → `"invalid_take_profit_side"`, dừng tại đây.
3. Tính lại RR: `risk = abs(entry - stop_loss)`; `reward = abs(take_profits[-1] - entry)`; `recomputed_rr = reward / risk`.
4. Nếu `abs(recomputed_rr - payload.rr) / recomputed_rr > RR_CLAIM_TOLERANCE` → thêm `"rr_mismatch"`.
5. Nếu `recomputed_rr < risk_cfg.min_rr` → thêm `"rr_below_min"`.
6. Nếu `recomputed_rr > risk_cfg.max_rr` → thêm `"rr_above_max"`.
7. Độ trôi giá: `abs(entry - live_price) / live_price * 100 > risk_cfg.max_price_drift_pct` → thêm `"price_drift_exceeded"`.
8. Dedupe: nếu có entry nào trong `open_signals` cùng `symbol` + `direction` và `(now - opened_at) < timedelta(hours=signals_cfg.dedupe_hours)` → thêm `"duplicate_recent_signal"`.
9. `len([s for s in open_signals if s.symbol == payload.symbol]) >= signals_cfg.max_active_per_symbol` → thêm `"max_active_per_symbol_exceeded"`.
10. `len(open_signals) >= signals_cfg.max_active_total` → thêm `"max_active_total_exceeded"`.

Trả về `ValidationResult(accepted=not errors, errors=errors, recomputed_rr=recomputed_rr if risk > 0 else None)`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_validate.py -v`
Kỳ vọng: PASS (8 test)

- [ ] **Bước 5: Commit**

```bash
git add service/validate.py tests/test_validate.py
git commit -m "feat: server-side signal guardrail (RR, SL side, drift, dedupe, caps)"
```

---

### Task 10: Notifier Telegram

**File:**
- Tạo: `service/telegram.py`
- Test: `tests/test_telegram.py`

**Interface:**
- Tiêu thụ: `shared.schemas.SignalPayload` (Task 2).
- Tạo ra: `format_signal_message(payload: SignalPayload) -> str`; `send_telegram_message(text: str, bot_token: str, chat_id: str, client: httpx.Client | None = None) -> bool`. Task 11 (`app.py`) gọi cả hai, chỉ sau khi `validate_signal` đã accept.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_telegram.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service.telegram'`

- [ ] **Bước 3: Implement `service/telegram.py`**

`format_signal_message`: một chuỗi nhiều dòng gồm symbol, direction, entry, stop_loss, từng take-profit, rr, method, và một list `reasons` dạng bullet. `send_telegram_message`: POST tới `f"https://api.telegram.org/bot{bot_token}/sendMessage"` với `{"chat_id": chat_id, "text": text}`; trả `True` nếu `response.status_code == 200`, nếu không thì log lỗi (qua `loguru`) và trả `False` — không bao giờ raise.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_telegram.py -v`
Kỳ vọng: PASS (3 test)

- [ ] **Bước 5: Commit**

```bash
git add service/telegram.py tests/test_telegram.py
git commit -m "feat: Telegram signal formatting + sender"
```

---

### Task 11: Service FastAPI

**File:**
- Tạo: `service/app.py`
- Test: `tests/test_app.py`

**Interface:**
- Tiêu thụ: `shared.schemas.SignalPayload` (Task 2); `shared.config.load_config` (Task 1); `service.store.SignalStore` (Task 8); `service.validate.validate_signal` (Task 9); `service.telegram.{format_signal_message, send_telegram_message}` (Task 10).
- Tạo ra: `app` FastAPI với `GET /health`, `POST /signals`, `GET /signals`. Các factory có thể override qua dependency: `get_store()`, `get_live_price(symbol: str) -> float`, `get_telegram_client()`, để test không bao giờ đụng network. Smoke test Docker ở Task 12 chạy thử phần này qua HTTP thật.

- [ ] **Bước 1: Viết test thất bại**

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

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_app.py -v`
Kỳ vọng: FAIL với `ModuleNotFoundError: No module named 'service.app'`

- [ ] **Bước 3: Implement `service/app.py`**

Ở cấp module: `cfg = load_config()` (load một lần lúc import, từ `shared.config`). `get_store()`: `SignalStore(os.environ["DATABASE_URL"])` (dependency, override được). `get_live_price(symbol: str) -> float`: bản production gọi `toolkit.binance_client` để lấy giá live; bị override trong mọi test. `require_api_token(authorization: str = Header(None))`: trả 401 nếu thiếu hoặc `authorization != f"Bearer {os.environ['SIGNAL_API_TOKEN']}"`.

Handler `POST /signals`, theo thứ tự: (1) chạy `require_api_token` như một dependency — FastAPI resolve cái này trước khi đụng tới body; (2) parse body vào `SignalPayload`; (3) `store.find_by_candle(payload.symbol, payload.direction, payload.candle_ts)` — nếu có rồi, trả `200 {"duplicate": True, "id": existing.id}` và dừng; (4) `live_price = get_live_price(payload.symbol)`; (5) `result = validate_signal(payload, cfg.risk, cfg.signals, live_price, store.list_open_info())`; (6) nếu `result.accepted` là False, trả `422 {"accepted": False, "errors": result.errors}`; (7) `record = store.save(payload)`; (8) `send_telegram_message(format_signal_message(payload), os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"])`; (9) trả `201 {"accepted": True, "id": record.id}`.

`GET /signals` → `[r.__dict__ for r in store.list_open()]` (hoặc một response model Pydantic nhỏ — tùy người triển khai chọn). `GET /health` → `{"status": "ok"}`.

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_app.py -v`
Kỳ vọng: PASS (6 test)

- [ ] **Bước 5: Commit**

```bash
git add service/app.py tests/test_app.py
git commit -m "feat: FastAPI service — auth, idempotency, validate, store, Telegram"
```

---

### Task 12: Đóng gói Docker + smoke test end-to-end

**File:**
- Tạo: `service/Dockerfile`
- Tạo: `service/docker-compose.yml`
- Tạo: `tests/fixtures/good_signal.json`
- Tạo: `tests/fixtures/bad_rr.json`

**Interface:**
- Tiêu thụ: `service/app.py` đã hoàn thiện (Task 11) và `pyproject.toml` (Task 1). Không tạo ra gì cho Task khác — đây là mốc cuối cùng của phase.

- [ ] **Bước 1: Viết fixture**

`tests/fixtures/good_signal.json` — một payload cùng hình dạng với `GOOD` trong test của Task 11 (RR hợp lệ ≥ 1.5, phía SL/TP đúng, `entry` gần với giá live mà smoke test sẽ thấy — dùng khoảng cách SL/TP đủ rộng để giá live dịch nhẹ lúc test tay không trúng `price_drift_exceeded`, ví dụ `entry: 1.0, stop_loss: 0.9, take_profits: [1.3]` trên một symbol giá thấp sẽ dễ vỡ với dữ liệu thị trường thật — thay vào đó, chỉ dùng `good_signal.json` với `/signals` thật sau khi đã xác nhận giá live hiện tại qua `python -m toolkit.market snapshot`, hoặc chấp nhận là bước curl tay này có thể cần sửa lại entry lúc verify).

`tests/fixtures/bad_rr.json` — cùng hình dạng nhưng `take_profits` kéo sát lại `entry` đủ để RR tính lại tụt dưới `1.5` (ví dụ `take_profits: [entry + 0.2 * (entry - stop_loss)]`).

- [ ] **Bước 2: Viết `service/Dockerfile`**

Base Python 3.12-slim; cài `uv`; `COPY . /app`; `WORKDIR /app`; `RUN uv sync --frozen`; `CMD ["uv", "run", "uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8000"]`.

- [ ] **Bước 3: Viết `service/docker-compose.yml`**

Một service `app`, `build: ..` (context = repo root, vì Dockerfile cần cả repo), `ports: ["8000:8000"]`, `env_file: ../.env`, một named volume mount vào đúng chỗ file sqlite của `DATABASE_URL` nằm, để data sống sót qua restart.

- [ ] **Bước 4: Build và chạy**

Chạy: `cp .env.example .env` (điền `SIGNAL_API_TOKEN`, `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` thật nếu muốn thấy tin nhắn thật, không thì dùng placeholder), rồi `docker compose -f service/docker-compose.yml up -d --build`
Kỳ vọng: container chạy, `docker compose -f service/docker-compose.yml ps` hiện `running`/`healthy`.

- [ ] **Bước 5: Verify health**

Chạy: `curl -s localhost:8000/health`
Kỳ vọng: `{"status":"ok"}`

- [ ] **Bước 6: Verify signal tốt được accept**

Chạy: `curl -s -XPOST localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" -d @tests/fixtures/good_signal.json`
Kỳ vọng: HTTP 201, `{"accepted": true, "id": ...}`, và (nếu có credential Telegram thật) một tin nhắn tới chat.

- [ ] **Bước 7: Verify signal RR xấu bị từ chối**

Chạy: `curl -s -XPOST localhost:8000/signals -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" -d @tests/fixtures/bad_rr.json`
Kỳ vọng: HTTP 422, `{"accepted": false, "errors": ["rr_below_min", ...]}`, và không có tin Telegram mới.

- [ ] **Bước 8: Dọn dẹp và commit**

Chạy: `docker compose -f service/docker-compose.yml down`

```bash
git add service/Dockerfile service/docker-compose.yml tests/fixtures/
git commit -m "feat: Docker packaging + end-to-end smoke fixtures"
```

---

## Tiêu chí hoàn thành Phase 0

`uv run pytest` pass toàn bộ (~45 test của Task 1-11). `docker compose -f service/docker-compose.yml up` phục vụ một HTTP API thật tại `localhost:8000`, nơi một signal hợp lệ được accept, lưu, và tới Telegram, còn một signal không hợp lệ bị từ chối kèm lý do rõ và không bao giờ tới Telegram — tất cả không cần gọi một model AI nào. Phase 1-5 (viết skill phương pháp trading, dựng agent cloud trên Managed Agents, scheduled deployment, memory/self-review, dashboard + đánh giá paper-trade) mỗi phase sẽ có plan riêng dưới `docs/superpowers/plans/`, viết khi Phase 0 đã merge.
