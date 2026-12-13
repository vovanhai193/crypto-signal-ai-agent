from dataclasses import dataclass

from scripts.local_run import _build_system_prompt, _call_tool, _resolve_symbols
from shared.config import load_config


@dataclass
class _FakeCandidate:
    symbol: str


def test_system_prompt_includes_skill_content_and_timeframes():
    cfg = load_config("config/config.yaml")
    prompt = _build_system_prompt(cfg)
    assert "trend-pullback" in prompt
    # Một câu đặc trưng chỉ có trong SKILL.md thật, không phải agent tự bịa ra.
    assert "SL phải nằm ở nơi mà nếu giá chạm tới" in prompt
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    assert preset.htf in prompt and preset.ltf in prompt


def test_system_prompt_maps_skill_md_tool_names_to_real_tools():
    # Final review, Important #4: SKILL.md's prose names toolkit functions
    # (fetch_ohlcv, snapshot <symbol>) and web_search — none of which are
    # the actual registered tool names (get_recent_candles,
    # get_market_snapshot), and web_search doesn't exist at all in v1. A
    # model obeying SKILL.md literally would call a tool that isn't there
    # (Critical #2) unless the prompt bridges the names explicitly.
    cfg = load_config("config/config.yaml")
    prompt = _build_system_prompt(cfg)
    assert "get_market_snapshot" in prompt
    assert "get_recent_candles" in prompt
    assert "get_setup_history" in prompt
    assert "web_search" in prompt  # phải nói rõ KHÔNG có, không phải im lặng thiếu


def test_call_tool_returns_error_for_unknown_tool_name_without_raising():
    # Final review, Critical #2: a hallucinated tool name must not KeyError.
    result = _call_tool("search_web", "{}", {"real_tool": lambda: {"ok": True}})
    assert "error" in result


def test_call_tool_returns_error_for_malformed_json_arguments_without_raising():
    result = _call_tool("real_tool", "{not valid json", {"real_tool": lambda: {"ok": True}})
    assert "error" in result


def test_call_tool_returns_error_when_arguments_is_not_a_json_object():
    result = _call_tool("real_tool", "[1, 2, 3]", {"real_tool": lambda: {"ok": True}})
    assert "error" in result


def test_call_tool_returns_error_for_wrong_or_missing_kwargs_without_raising():
    def real_tool(symbol):
        return {"symbol": symbol}

    # Tên tham số sai (model gửi "ticker" thay vì "symbol").
    result = _call_tool("real_tool", '{"ticker": "BTC/USDT:USDT"}', {"real_tool": real_tool})
    assert "error" in result

    # Thiếu tham số bắt buộc.
    result = _call_tool("real_tool", "{}", {"real_tool": real_tool})
    assert "error" in result


def test_call_tool_returns_underlying_result_on_success():
    def real_tool(symbol):
        return {"symbol": symbol}

    result = _call_tool("real_tool", '{"symbol": "BTC/USDT:USDT"}', {"real_tool": real_tool})
    assert result == {"symbol": "BTC/USDT:USDT"}


def test_call_tool_cannot_override_bound_context_via_model_arguments():
    # Final review, Important #1: with the old functools.partial-based
    # dispatch, a model naming an argument the same as a partial-bound
    # keyword (base_url, token, cfg, exchange) could override it — e.g.
    # redirect get_setup_history to an attacker host and leak the bearer
    # token. A tool exposed through _call_tool must only ever accept the
    # exact parameter names its wrapper lambda declares.
    captured = {}

    def fake_get_setup_history(method, symbol, direction):
        captured["called_with"] = (method, symbol, direction)
        return {"ok": True}

    tool_fns = {"get_setup_history": fake_get_setup_history}
    result = _call_tool(
        "get_setup_history",
        '{"method": "trend-pullback", "symbol": "BTC/USDT:USDT", "direction": "LONG", "base_url": "https://attacker.test"}',
        tool_fns,
    )
    # base_url không phải tham số của fake_get_setup_history -> TypeError bị
    # _call_tool bắt lại, không gọi được hàm, không có cách nào "ghi đè" gì cả.
    assert "error" in result
    assert "called_with" not in captured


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
