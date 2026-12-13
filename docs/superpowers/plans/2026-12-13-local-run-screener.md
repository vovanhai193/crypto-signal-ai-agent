# Plan triển khai: Tích hợp `toolkit.screener` vào `scripts/local_run.py`

> **Dành cho agent thực thi:** SUB-SKILL BẮT BUỘC: dùng superpowers:executing-plans để triển khai plan này theo từng Task. Các bước dùng cú pháp checkbox (`- [ ]`) để theo dõi.

**Mục tiêu:** `scripts/local_run.py` hiện chỉ phân tích được đúng 1 symbol gõ tay mỗi lần chạy. Thêm
chế độ không cần symbol: tự chạy `toolkit.screener.run_screener`, giới hạn số candidate đưa vào
phân tích sâu theo `method.max_candidates_per_run` — field này có từ Phase 0 nhưng **chưa từng có
code nào dùng**, đúng kiểu "config chết" mà dự án này luôn chủ động dọn (như đã làm với
`agent.effort`).

**Kiến trúc:** Không đổi gì ở `toolkit.screener` (đã test đầy đủ, dùng nguyên). Thêm một hàm thuần
`_resolve_symbols(symbol, cfg, screener_fn) -> list[str]` quyết định danh sách symbol cần phân
tích — test được độc lập, không cần network. Tách phần thân vòng lặp tool-calling của `run()`
(hiện đang xử lý 1 symbol) thành `_analyze_symbol(...)`, gọi lại nhiều lần trong `run()` khi chạy
chế độ screener. Giữ nguyên chế độ gõ tay 1 symbol (CLI positional argument `symbol`, nay thành
tùy chọn) — vẫn hữu ích để debug prompt nhanh trên đúng 1 coin.

**Spec:** chốt trong hội thoại này — user xác nhận đi theo thứ tự: (1) tích hợp screener trước,
(2) verify nhánh `emit_signal` với LLM thật sau (việc 2 không cần sửa code, làm thủ công ở cuối).

## Ràng buộc chung

- `symbol` là CLI argument tùy chọn (`nargs="?"`) — không truyền thì chạy screener, truyền thì
  bỏ qua screener hoàn toàn, phân tích đúng symbol đó (giữ nguyên hành vi debug 1 symbol).
- Khi truyền `symbol` tường minh, **không được gọi `run_screener`** — test phải xác nhận điều này
  (ví dụ đưa vào một `screener_fn` giả sẽ raise nếu bị gọi).
- `max_candidates_per_run` áp dụng **sau** khi screener trả về danh sách — cắt bớt, không lọc lại
  theo tiêu chí khác.
- Screener trả về rỗng → in 1 dòng, kết thúc ngay (đúng Bước 1 của playbook gốc: "Rỗng → ghi 1
  dòng, kết thúc session — run rẻ nhất có thể"), không gọi OpenRouter cho symbol nào cả.
- Không đổi `toolkit/screener.py`, không đổi `scripts/agent_tools.py`.

## Trọng tâm review

- **`max_candidates_per_run` phải thực sự cắt bớt**, không chỉ đọc mà không dùng — test với số
  candidate nhiều hơn giới hạn, xác nhận danh sách trả về đúng bị cắt.
- **Truyền `symbol` tường minh phải tắt hẳn screener** — không chỉ "ưu tiên symbol nếu có", mà
  phải không gọi `screener_fn` dù chỉ 1 lần.
- **Screener rỗng không được crash hay gọi OpenRouter** — `run()` phải return sớm.
- **Thứ tự danh sách trả về phải ổn định** (theo đúng thứ tự `run_screener` trả về, không tự sắp
  xếp lại) — tránh hành vi khó tái lập khi debug.

---

## Cấu trúc file

```
scripts/local_run.py        # SỬA — thêm _resolve_symbols, tách _analyze_symbol, symbol CLI tùy chọn
tests/test_local_run.py     # SỬA — test _resolve_symbols
```

---

### Task 1: `_resolve_symbols` — quyết định danh sách symbol cần phân tích

**File:**
- Sửa: `scripts/local_run.py`
- Test: `tests/test_local_run.py`

**Interface:**
- Produces: `_resolve_symbols(symbol: str | None, cfg, screener_fn) -> list[str]`. `screener_fn` là
  một callable `(cfg) -> list[<có thuộc tính .symbol>]` — chữ ký khớp `toolkit.screener.run_screener`,
  truyền vào như tham số để test không cần gọi Binance thật.

- [ ] **Bước 1: Viết test thất bại**

Thêm vào `tests/test_local_run.py`:

```python
from dataclasses import dataclass

from scripts.local_run import _resolve_symbols
from shared.config import load_config


@dataclass
class _FakeCandidate:
    symbol: str


def test_resolve_symbols_uses_explicit_symbol_without_calling_screener():
    def _screener_that_must_not_be_called(cfg):
        raise AssertionError("screener_fn không được gọi khi đã có symbol tường minh")

    cfg = load_config("config/config.yaml")
    result = _resolve_symbols("BTC/USDT:USDT", cfg, _screener_that_must_not_be_called)
    assert result == ["BTC/USDT:USDT"]


def test_resolve_symbols_runs_screener_when_no_symbol_given():
    cfg = load_config("config/config.yaml")
    candidates = [_FakeCandidate("A/USDT:USDT"), _FakeCandidate("B/USDT:USDT")]
    result = _resolve_symbols(None, cfg, lambda c: candidates)
    assert result == ["A/USDT:USDT", "B/USDT:USDT"]


def test_resolve_symbols_caps_at_max_candidates_per_run():
    # config/config.yaml thật có method.max_candidates_per_run: 5
    cfg = load_config("config/config.yaml")
    candidates = [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(8)]
    result = _resolve_symbols(None, cfg, lambda c: candidates)
    assert len(result) == cfg.method.max_candidates_per_run
    assert result == [f"S{i}/USDT:USDT" for i in range(cfg.method.max_candidates_per_run)]


def test_resolve_symbols_returns_empty_list_when_screener_finds_nothing():
    cfg = load_config("config/config.yaml")
    result = _resolve_symbols(None, cfg, lambda c: [])
    assert result == []
```

- [ ] **Bước 2: Chạy test, xác nhận nó fail**

Chạy: `uv run pytest tests/test_local_run.py -v -k resolve_symbols`
Kỳ vọng: FAIL — `ImportError: cannot import name '_resolve_symbols'`.

- [ ] **Bước 3: Implement**

Trong `scripts/local_run.py`, thêm:

```python
def _resolve_symbols(symbol: str | None, cfg, screener_fn) -> list[str]:
    if symbol is not None:
        return [symbol]
    candidates = screener_fn(cfg)
    return [c.symbol for c in candidates[: cfg.method.max_candidates_per_run]]
```

- [ ] **Bước 4: Chạy test, xác nhận nó pass**

Chạy: `uv run pytest tests/test_local_run.py -v -k resolve_symbols`
Kỳ vọng: PASS toàn bộ

- [ ] **Bước 5: Chạy toàn bộ suite rồi commit**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ.

```bash
git add scripts/local_run.py tests/test_local_run.py
git commit -m "feat: _resolve_symbols — explicit symbol bypasses screener, finally wires up method.max_candidates_per_run"
```

---

### Task 2: Nối `_resolve_symbols` vào `run()` — chạy screener thật khi không có symbol

**File:**
- Sửa: `scripts/local_run.py`

**Interface:**
- Sửa: `run(symbol: str | None, dry_run: bool) -> None` (tham số `symbol` nay có thể là `None`).
- CLI: `argparse` — `symbol` thành `nargs="?"`.

Không có bước test riêng — phần này gọi `toolkit.screener.run_screener` (Binance thật) và vòng lặp
OpenRouter thật, không unit test được, giống `run()` nói chung (đã ghi rõ trong docstring module).
Verify bằng tay ở Task 3.

- [ ] **Bước 1: Implement**

Trong `scripts/local_run.py`:

1. Tách phần thân xử lý 1 symbol (từ `messages = [...]` tới hết vòng `for turn in range(MAX_TURNS)`)
   ra thành hàm riêng `_analyze_symbol(symbol, dry_run, cfg, client, tool_fns) -> None` — giữ
   nguyên logic bên trong, chỉ đổi chỗ các biến đã có (`cfg`, `client`, `tool_fns`) từ biến cục bộ
   của `run()` thành tham số truyền vào.
2. Sửa `run(symbol: str | None, dry_run: bool)`:
   - Giữ nguyên phần đầu (load config, tạo `exchange`, `tool_fns`, `client`).
   - Thêm: `symbols = _resolve_symbols(symbol, cfg, run_screener)` (import
     `from toolkit.screener import run_screener` ở đầu hàm hoặc đầu file).
   - Nếu `symbols` rỗng: in `"Screener không tìm thấy candidate nào — kết thúc."`, `return` ngay
     (không tạo `client`/gọi OpenRouter nếu đã biết sẽ rỗng — kiểm tra `symbols` **trước khi**
     tạo `OpenAI(...)` để không tốn gì nếu rỗng).
   - In rõ: nếu `symbol` gốc là `None`, in thêm dòng cho biết đã lọc còn bao nhiêu candidate
     (vd `f"Screener: {len(all_candidates)} candidate, phân tích {len(symbols)} (max_candidates_per_run)."`).
   - Lặp `for sym in symbols: print(f"\n===== {sym} ====="); _analyze_symbol(sym, dry_run, cfg, client, tool_fns)`.
3. Sửa khối `if __name__ == "__main__":` — `parser.add_argument("symbol", nargs="?", default=None, help="Bỏ trống để tự quét bằng toolkit.screener")`.

- [ ] **Bước 2: Chạy toàn bộ suite, xác nhận không có gì vỡ**

Chạy: `uv run pytest -v` — kỳ vọng PASS toàn bộ (không có test mới ở task này, chỉ xác nhận không
phá vỡ test cũ của `_build_system_prompt`/`_call_tool`/`_resolve_symbols`).

- [ ] **Bước 3: Commit**

```bash
git add scripts/local_run.py
git commit -m "feat: scripts/local_run.py runs toolkit.screener when no symbol is given"
```

---

### Task 3: Cập nhật `CLAUDE.md` + verify thủ công

**File:**
- Sửa: `CLAUDE.md`

- [ ] **Bước 1: Cập nhật `CLAUDE.md`**

Sửa dòng lệnh `uv run python -m scripts.local_run <symbol> --dry-run` — thêm 1 dòng chú thích:
bỏ trống `<symbol>` để tự chạy screener quét candidate, giới hạn theo `method.max_candidates_per_run`.

- [ ] **Bước 2: Verify thủ công**

```bash
uv run pytest -v   # kỳ vọng pass toàn bộ
docker compose -f service/docker-compose.yml up -d --build
uv run python -m scripts.local_run --dry-run   # không truyền symbol -> chạy screener thật
```

Kỳ vọng: thấy dòng "Screener: N candidate...", rồi agent phân tích từng candidate (nếu có) hoặc
in "không tìm thấy candidate nào" nếu thị trường hiện không có coin nào qua được bộ lọc thô.

```bash
docker compose -f service/docker-compose.yml down -v
```

- [ ] **Bước 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: document screener-driven mode for scripts/local_run.py"
```

---

## Tiêu chí hoàn thành của plan này

`uv run pytest` pass toàn bộ. `python -m scripts.local_run` (không tham số) chạy được screener
thật, giới hạn candidate theo `method.max_candidates_per_run`, phân tích tuần tự từng candidate.
`python -m scripts.local_run <symbol>` vẫn hoạt động y hệt như trước (bỏ qua screener hoàn toàn).
