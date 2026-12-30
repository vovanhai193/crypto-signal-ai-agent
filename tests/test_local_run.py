from dataclasses import dataclass

import pytest

from scripts.local_run import _build_system_prompt, _call_tool, _resolve_symbols, _warn_if_shadow_missing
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
    # (fetch_ohlcv, snapshot <symbol>) — not the actual registered tool names
    # (get_recent_candles, get_market_snapshot). A
    # model obeying SKILL.md literally would call a tool that isn't there
    # (Critical #2) unless the prompt bridges the names explicitly.
    cfg = load_config("config/config.yaml")
    prompt = _build_system_prompt(cfg)
    assert "get_market_snapshot" in prompt
    assert "get_recent_candles" in prompt
    assert "get_setup_history" in prompt
    assert "get_agent_run_history" in prompt
    assert "record_shadow_setup" in prompt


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
    symbols, total = _resolve_symbols("BTC/USDT:USDT", cfg, _screener_that_must_not_be_called)
    assert symbols == ["BTC/USDT:USDT"]
    assert total == 1


def test_resolve_symbols_treats_empty_string_as_no_symbol():
    # Final review, Minor #5: `python -m scripts.local_run ""` trước đây bị
    # coi là "có symbol tường minh" (symbol is not None), bỏ qua screener và
    # phân tích đúng chuỗi rỗng — một gõ nhầm biến thành bug im lặng.
    cfg = load_config("config/config.yaml")
    candidates = [_FakeCandidate("A/USDT:USDT")]
    symbols, _ = _resolve_symbols("", cfg, lambda c: candidates)
    assert symbols == ["A/USDT:USDT"]


def test_resolve_symbols_runs_screener_when_no_symbol_given():
    cfg = load_config("config/config.yaml")
    candidates = [_FakeCandidate("A/USDT:USDT"), _FakeCandidate("B/USDT:USDT")]
    symbols, total = _resolve_symbols(None, cfg, lambda c: candidates)
    assert symbols == ["A/USDT:USDT", "B/USDT:USDT"]
    assert total == 2


def test_resolve_symbols_caps_at_max_candidates_per_run():
    # Final review, Minor #4: dùng cap tường minh (3) thay vì giá trị thật
    # của config/config.yaml — trước đây test tự tham chiếu
    # cfg.method.max_candidates_per_run nên nếu đổi giá trị thật trong
    # config.yaml, test vẫn xanh mà không còn chứng minh được gì.
    cfg = load_config("config/config.yaml")
    cfg.method.max_candidates_per_run = 3
    candidates = [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(8)]
    symbols, total = _resolve_symbols(None, cfg, lambda c: candidates)
    assert symbols == ["S0/USDT:USDT", "S1/USDT:USDT", "S2/USDT:USDT"]
    assert total == 8  # tổng số candidate trước khi cắt, không bị mất thông tin


def test_resolve_symbols_returns_empty_list_when_screener_finds_nothing():
    cfg = load_config("config/config.yaml")
    symbols, total = _resolve_symbols(None, cfg, lambda c: [])
    assert symbols == []
    assert total == 0


def test_run_continues_to_next_symbol_after_one_analysis_fails(monkeypatch):
    # Final review, Important #1: _analyze_symbol's call to the real
    # OpenRouter client is not wrapped — a transient failure on any one
    # candidate (a timeout or 5xx is routine) must not discard every
    # remaining candidate from a scan that already cost a full market sweep.
    # (A 429 free-tier quota error is the one exception to this — see
    # test_run_breaks_loop_and_alerts_on_rate_limit_error below — because
    # that one is a daily cap, not a transient failure: every remaining
    # candidate would 429 too.)
    import scripts.local_run as local_run_module

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setattr(local_run_module, "check_openrouter_usage", lambda api_key: {"error": "skip in test"})

    fake_candidates = [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(3)]
    monkeypatch.setattr("toolkit.screener.run_screener", lambda cfg, method: fake_candidates)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: object())
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())

    analyzed = []

    def _fake_analyze_symbol(symbol, dry_run, cfg, client, tool_fns, base_url, token, **kwargs):
        analyzed.append(symbol)
        if symbol == "S1/USDT:USDT":
            raise RuntimeError("simulated OpenRouter failure")

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake_analyze_symbol)

    local_run_module.run(None, True)

    # Candidates run in parallel now — order is not guaranteed, membership is.
    assert sorted(analyzed) == ["S0/USDT:USDT", "S1/USDT:USDT", "S2/USDT:USDT"]


def test_run_prints_both_pre_cap_and_post_cap_candidate_counts(monkeypatch):
    # Final review, Important #2: the plan's own spec prints both numbers —
    # without the pre-cap total, nothing tells an operator tuning
    # method.max_candidates_per_run whether the lever is actually biting.
    import scripts.local_run as local_run_module

    cfg = load_config("config/config.yaml")
    cfg.method.max_candidates_per_run = 3
    monkeypatch.setattr(local_run_module, "load_config", lambda: cfg)

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setattr(local_run_module, "check_openrouter_usage", lambda api_key: {"error": "skip in test"})

    fake_candidates = [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(7)]
    monkeypatch.setattr("toolkit.screener.run_screener", lambda cfg, method: fake_candidates)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: object())
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    monkeypatch.setattr(local_run_module, "_analyze_symbol", lambda *a, **k: None)

    printed = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: printed.append(" ".join(str(x) for x in a)))

    local_run_module.run(None, True)

    assert any("7" in line and "3" in line for line in printed)


def test_run_skips_entirely_when_free_tier_quota_exhausted(monkeypatch):
    # User-reported: hit "429 Rate limit exceeded: free-models-per-day" in
    # production. That's a daily cap, not a transient failure — checking
    # usage BEFORE even running the screener avoids wasting a market scan
    # on a run that is certain to 429 on the first LLM call, and alerts so
    # the operator isn't left guessing why no signals showed up all day.
    import scripts.local_run as local_run_module

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")

    monkeypatch.setattr(
        local_run_module, "check_openrouter_usage",
        lambda api_key: {"free_model_daily_requests": {"used": 50, "limit": 50, "remaining": 0}},
    )

    def _screener_that_must_not_be_called(cfg):
        raise AssertionError("screener không nên chạy khi quota free-tier đã hết")

    monkeypatch.setattr("toolkit.screener.run_screener", _screener_that_must_not_be_called)

    alerts = []
    monkeypatch.setattr(
        local_run_module, "send_error_alert", lambda text, bot_token, chat_id, **k: alerts.append(text)
    )

    local_run_module.run(None, True)

    assert len(alerts) == 1


def test_run_sends_warning_alert_when_quota_low_but_still_proceeds(monkeypatch):
    # Low (but nonzero) remaining quota should warn ahead of time, without
    # blocking the run — there's still budget left for this cycle.
    import scripts.local_run as local_run_module

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")

    monkeypatch.setattr(
        local_run_module, "check_openrouter_usage",
        lambda api_key: {"free_model_daily_requests": {"used": 47, "limit": 50, "remaining": 3}},
    )
    screener_called = []
    monkeypatch.setattr("toolkit.screener.run_screener", lambda cfg, method: screener_called.append(True) or [])

    alerts = []
    monkeypatch.setattr(
        local_run_module, "send_error_alert", lambda text, bot_token, chat_id, **k: alerts.append(text)
    )

    local_run_module.run(None, True)

    assert len(alerts) == 1
    assert screener_called == [True]  # cảnh báo nhưng không chặn


def test_run_breaks_loop_and_alerts_on_rate_limit_error(monkeypatch):
    # User-reported: once 429 actually hits mid-scan, every remaining
    # candidate is certain to 429 too (daily cap) — continuing to the next
    # candidate wastes a Binance call for nothing. Must break, not continue.
    import httpx2
    import openai

    import scripts.local_run as local_run_module

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    monkeypatch.setattr(local_run_module, "check_openrouter_usage", lambda api_key: {"error": "skip in test"})
    # One worker: the sequential case, where "S2 is never started" is exact.
    cfg = load_config("config/config.yaml")
    cfg.agent.max_parallel = 1
    monkeypatch.setattr(local_run_module, "load_config", lambda: cfg)

    fake_candidates = [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(3)]
    monkeypatch.setattr("toolkit.screener.run_screener", lambda cfg, method: fake_candidates)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: object())
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())

    analyzed = []

    def _fake_analyze_symbol(symbol, dry_run, cfg, client, tool_fns, base_url, token, **kwargs):
        analyzed.append(symbol)
        if symbol == "S1/USDT:USDT":
            resp = httpx2.Response(429, request=httpx2.Request("POST", "https://openrouter.ai/x"))
            raise openai.RateLimitError("Rate limit exceeded: free-models-per-day", response=resp, body=None)

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake_analyze_symbol)

    alerts = []
    monkeypatch.setattr(
        local_run_module, "send_error_alert", lambda text, bot_token, chat_id, **k: alerts.append(text)
    )

    local_run_module.run(None, True)

    assert analyzed == ["S0/USDT:USDT", "S1/USDT:USDT"]  # S2 không bao giờ được phân tích
    assert len(alerts) == 1


def test_missing_openrouter_key_fails_fast_before_running_screener(monkeypatch):
    # Final review, Minor #7: a missing API key is a one-line .env mistake —
    # it should not cost a full market scan before telling the user.
    import scripts.local_run as local_run_module

    # run() calls load_dotenv() first — the real .env on this machine may
    # genuinely have a key, which would reload it right back after delenv
    # below. Stub load_dotenv so this test actually simulates "no key set",
    # regardless of what the developer's own .env contains.
    monkeypatch.setattr(local_run_module, "load_dotenv", lambda: None)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")

    def _screener_that_must_not_be_called(cfg):
        raise AssertionError("screener không nên chạy khi thiếu OPENROUTER_API_KEY")

    monkeypatch.setattr("toolkit.screener.run_screener", _screener_that_must_not_be_called)

    with pytest.raises(SystemExit):
        local_run_module.run(None, True)


def test_analyze_symbol_logs_no_setup_when_model_never_emits(monkeypatch):
    import scripts.local_run as local_run_module

    class _FakeMessage:
        content = "Không có setup."
        tool_calls = None

    class _FakeChoice:
        message = _FakeMessage()

    class _FakeResponse:
        choices = [_FakeChoice()]
        usage = None

    class _FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _FakeResponse()

    logged = []
    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool",
        lambda symbol, method, summary, base_url, token, **kwargs: logged.append((symbol, summary)) or {},
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", False, cfg, _FakeClient(), {}, "x", "y",
    )
    assert logged == [("BTC/USDT:USDT", "Không có setup.")]


def test_analyze_symbol_does_not_log_no_setup_when_emit_signal_was_called(monkeypatch):
    import scripts.local_run as local_run_module

    class _FakeFunctionCall:
        name = "emit_signal"
        arguments = "{}"

    class _FakeToolCall:
        id = "call_1"
        function = _FakeFunctionCall()

        def model_dump(self, **kwargs):
            return {"id": self.id, "function": {"name": self.function.name, "arguments": self.function.arguments}}

    class _FakeMessageWithTool:
        content = None
        tool_calls = [_FakeToolCall()]

        def model_dump(self, **kwargs):
            return {"content": None, "tool_calls": []}

    class _FakeMessageNoTool:
        content = "Đã gửi tín hiệu."
        tool_calls = None

    responses = iter([_FakeMessageWithTool(), _FakeMessageNoTool()])

    class _FakeResponse:
        usage = None

        def __init__(self, message):
            self.choices = [type("C", (), {"message": message})()]

    class _FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _FakeResponse(next(responses))

    logged = []
    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool",
        lambda *a, **k: logged.append(a) or {},
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", True, cfg,
        _FakeClient(),
        {"emit_signal": lambda **k: {"dry_run": True}},
        "x", "y",
    )
    assert logged == []


class _OneShotNoToolMessage:
    content = "Không có setup."
    tool_calls = None


class _OneShotNoToolResponse:
    usage = None
    choices = [type("C", (), {"message": _OneShotNoToolMessage()})()]


class _OneShotNoToolClient:
    class chat:
        class completions:
            @staticmethod
            def create(**kwargs):
                return _OneShotNoToolResponse()


def test_analyze_symbol_does_not_call_log_no_setup_tool_when_dry_run(monkeypatch):
    # Final review, Important #2: CLAUDE.md documents --dry-run as "không
    # POST thật" and emit_signal_tool honors that, but log_no_setup_tool
    # was called for real regardless of dry_run — the overwhelmingly common
    # no-setup case was writing real rows to the production journal while
    # someone iterated on SKILL.md locally.
    import scripts.local_run as local_run_module

    called = []
    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool", lambda *a, **k: called.append(a) or {}
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", True, cfg, _OneShotNoToolClient(), {}, "x", "y",
    )
    assert called == []


def test_analyze_symbol_prints_warning_when_log_no_setup_tool_fails(monkeypatch, capsys):
    # Final review, Important #3: the plan's own constraint says a failed
    # journal report should at least print a warning. The return value was
    # being silently discarded at both call sites.
    import scripts.local_run as local_run_module

    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool", lambda *a, **k: {"error": "service down"}
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", False, cfg, _OneShotNoToolClient(), {}, "x", "y",
    )
    assert "service down" in capsys.readouterr().out


def test_analyze_symbol_logs_no_setup_when_emit_signal_call_itself_errors(monkeypatch):
    # Final review, Important #5: `emitted` was set the moment the model
    # *called* emit_signal, before the tool result was known. A locally
    # rejected payload (bad schema) or an unreachable service both return
    # {"error": ...} without ever POSTing — so neither ACCEPTED/REJECTED
    # (service never saw it) nor NO_SETUP (emitted was wrongly True) gets
    # journaled. The flag must track whether the POST actually reached the
    # service, not whether the model attempted the call.
    import scripts.local_run as local_run_module

    class _FakeFunctionCall:
        name = "emit_signal"
        arguments = "{}"

    class _FakeToolCall:
        id = "call_1"
        function = _FakeFunctionCall()

        def model_dump(self, **kwargs):
            return {"id": self.id, "function": {"name": self.function.name, "arguments": self.function.arguments}}

    class _FakeMessageWithTool:
        content = None
        tool_calls = [_FakeToolCall()]

        def model_dump(self, **kwargs):
            return {"content": None, "tool_calls": []}

    class _FakeMessageNoTool:
        content = "Dừng sau khi emit_signal báo lỗi.\nKẾT LUẬN: không gửi được tín hiệu."
        tool_calls = None

    responses = iter([_FakeMessageWithTool(), _FakeMessageNoTool()])

    class _FakeResponse:
        usage = None

        def __init__(self, message):
            self.choices = [type("C", (), {"message": message})()]

    class _FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _FakeResponse(next(responses))

    logged = []
    monkeypatch.setattr(
        local_run_module, "log_no_setup_tool",
        lambda *a, **k: logged.append(a) or {},
    )

    cfg = load_config("config/config.yaml")
    local_run_module._analyze_symbol(
        "BTC/USDT:USDT", False, cfg,
        _FakeClient(),
        {"emit_signal": lambda **k: {"error": "schema đầu vào sai: ..."}},
        "x", "y",
    )
    assert len(logged) == 1


def test_system_prompt_states_risk_limits_from_config():
    # In production the agent had no way to read config/config.yaml and
    # guessed min_rr ("thường ≥ 1.0", "~1.5 từ lịch sử"). The numbers the
    # service will enforce must be in the prompt itself.
    cfg = load_config("config/config.yaml")
    prompt = _build_system_prompt(cfg)
    assert f"min_rr = {cfg.risk.min_rr}" in prompt
    assert f"max_rr = {cfg.risk.max_rr}" in prompt
    assert f"max_price_drift_pct = {cfg.risk.max_price_drift_pct}" in prompt
    assert f"max_price_drift_atr = {cfg.risk.max_price_drift_atr}" in prompt


def test_warns_when_no_setup_talks_about_rr_without_a_shadow():
    assert _warn_if_shadow_missing("ZEC/USDT:USDT", "Bỏ vì RR = 0.21 < min_rr", shadow_recorded=False)
    assert not _warn_if_shadow_missing("ZEC/USDT:USDT", "Bỏ vì RR = 0.21", shadow_recorded=True)
    assert not _warn_if_shadow_missing("ZEC/USDT:USDT", "Chưa có nến xác nhận", shadow_recorded=False)
    # Real false positive from a dry run: stopped at the HTF check, no numbers.
    assert not _warn_if_shadow_missing(
        "SOXL/USDT:USDT", "dừng ở HTF — không kiểm tra LTF, SL/TP, không tính RR", shadow_recorded=False
    )
    assert _warn_if_shadow_missing("NEAR/USDT:USDT", "RR (entry→TP1) **0.75**", shadow_recorded=False)


def test_emit_counts_as_journaled_only_when_the_service_decided():
    # A 503 (live price / ATR unavailable) writes no agent_run and no shadow
    # server-side — counting it as emitted would erase the setup everywhere.
    from scripts.local_run import _emit_reached_journal

    assert _emit_reached_journal({"accepted": True, "status_code": 201, "body": {}})
    assert _emit_reached_journal({"accepted": False, "status_code": 422, "body": {}})
    assert _emit_reached_journal({"dry_run": True, "payload": {}})
    assert not _emit_reached_journal({"accepted": False, "status_code": 503, "body": {}})
    assert not _emit_reached_journal({"error": "connection refused"})



def _patch_run_basics(monkeypatch, local_run_module, n_candidates, max_parallel):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat1")
    monkeypatch.setattr(local_run_module, "check_openrouter_usage", lambda api_key: {"error": "skip in test"})
    cfg = load_config("config/config.yaml")
    cfg.agent.max_parallel = max_parallel
    cfg.method.max_candidates_per_run = n_candidates
    monkeypatch.setattr(local_run_module, "load_config", lambda: cfg)
    fake_candidates = [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(n_candidates)]
    monkeypatch.setattr("toolkit.screener.run_screener", lambda cfg, method: fake_candidates)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: object())
    return cfg


def test_run_analyzes_candidates_concurrently(monkeypatch):
    # Sequential analysis made the 5th coin's entry ~15 min stale; with
    # agent.max_parallel workers candidates overlap in time.
    import threading
    import time

    import scripts.local_run as local_run_module

    _patch_run_basics(monkeypatch, local_run_module, n_candidates=4, max_parallel=4)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    lock = threading.Lock()
    state = {"running": 0, "peak": 0}

    def _fake(symbol, *args, **kwargs):
        with lock:
            state["running"] += 1
            state["peak"] = max(state["peak"], state["running"])
        time.sleep(0.05)
        with lock:
            state["running"] -= 1

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake)
    local_run_module.run(None, True)
    assert state["peak"] >= 2


def test_rate_limit_in_parallel_alerts_once_and_skips_unstarted_candidates(monkeypatch):
    import httpx2
    import openai

    import scripts.local_run as local_run_module

    _patch_run_basics(monkeypatch, local_run_module, n_candidates=4, max_parallel=2)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    import threading

    analyzed = []
    both_started = threading.Barrier(2, timeout=5)  # S0 and S1 are both in flight before either 429s

    def _fake(symbol, *args, **kwargs):
        analyzed.append(symbol)
        both_started.wait()
        resp = httpx2.Response(429, request=httpx2.Request("POST", "https://openrouter.ai/x"))
        raise openai.RateLimitError("Rate limit exceeded: free-models-per-day", response=resp, body=None)

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake)
    alerts = []
    monkeypatch.setattr(
        local_run_module, "send_error_alert", lambda text, bot_token, chat_id, **k: alerts.append(text)
    )
    local_run_module.run(None, True)
    assert sorted(analyzed) == ["S0/USDT:USDT", "S1/USDT:USDT"]
    assert len(alerts) == 1


def test_each_candidate_log_is_printed_as_one_block(monkeypatch):
    # Interleaved lines from parallel workers would make agent_run.log
    # unreadable; each candidate's output is buffered and printed at once.
    import time

    import scripts.local_run as local_run_module

    _patch_run_basics(monkeypatch, local_run_module, n_candidates=3, max_parallel=3)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())

    def _fake(symbol, *args, out, **kwargs):
        out(f"{symbol} line 1")
        time.sleep(0.03)
        out(f"{symbol} line 2")

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake)
    printed = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: printed.append(" ".join(str(x) for x in a)))
    local_run_module.run(None, True)
    for i in range(3):
        sym = f"S{i}/USDT:USDT"
        assert any(f"===== {sym}" in p and f"{sym} line 1" in p and f"{sym} line 2" in p for p in printed)


def test_openrouter_client_gets_timeout_and_retries_from_config(monkeypatch):
    import scripts.local_run as local_run_module

    cfg = _patch_run_basics(monkeypatch, local_run_module, n_candidates=1, max_parallel=1)
    captured = {}
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: captured.update(k) or object())
    monkeypatch.setattr(local_run_module, "_analyze_symbol", lambda *a, **k: None)
    local_run_module.run(None, True)
    assert captured["timeout"] == cfg.agent.request_timeout_seconds
    assert captured["max_retries"] == cfg.agent.max_retries


def test_stop_event_ends_analysis_before_the_next_llm_call():
    # A 429 elsewhere sets the stop event: an in-flight candidate must not
    # spend another request (each would 429 too).
    import threading

    from scripts.local_run import _analyze_symbol

    class _ClientThatMustNotBeCalled:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise AssertionError("LLM must not be called after stop")

    stop = threading.Event()
    stop.set()
    lines = []
    cfg = load_config("config/config.yaml")
    _analyze_symbol("S0/USDT:USDT", True, cfg, _ClientThatMustNotBeCalled, {}, "http://x", "t",
                    out=lines.append, stop=stop)
    assert any("dừng" in line for line in lines)



def test_transient_429_skips_only_that_candidate(monkeypatch):
    # On a paid model a 429 is usually a per-minute/upstream limit, not a
    # daily cap: it must not cancel the other candidates or alert as one.
    import httpx2
    import openai

    import scripts.local_run as local_run_module

    _patch_run_basics(monkeypatch, local_run_module, n_candidates=3, max_parallel=1)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    analyzed = []

    def _fake(symbol, *args, **kwargs):
        analyzed.append(symbol)
        if symbol == "S0/USDT:USDT":
            resp = httpx2.Response(429, request=httpx2.Request("POST", "https://openrouter.ai/x"))
            raise openai.RateLimitError("Provider returned error: rate limited upstream", response=resp, body=None)

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake)
    alerts = []
    monkeypatch.setattr(
        local_run_module, "send_error_alert", lambda text, bot_token, chat_id, **k: alerts.append(text)
    )
    local_run_module.run(None, True)
    assert analyzed == ["S0/USDT:USDT", "S1/USDT:USDT", "S2/USDT:USDT"]
    # Not a "daily cap / run stopped" alert — one summary of skipped symbols.
    assert len(alerts) == 1 and "S0/USDT:USDT" in alerts[0] and "dừng" not in alerts[0]


def test_is_daily_rate_limit_recognizes_openrouter_daily_cap():
    from scripts.local_run import _is_daily_rate_limit

    assert _is_daily_rate_limit(Exception("Error code: 429 - Rate limit exceeded: free-models-per-day. Add 10 credits"))
    assert not _is_daily_rate_limit(Exception("Error code: 429 - Provider returned error: rate limited upstream"))


def test_transient_429s_send_one_summary_alert(monkeypatch):
    # Not cancelling the run on a transient 429 must not mean silence: if
    # candidates were skipped for 429, the operator hears about it once.
    import httpx2
    import openai

    import scripts.local_run as local_run_module

    _patch_run_basics(monkeypatch, local_run_module, n_candidates=3, max_parallel=1)
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())

    def _fake(symbol, *args, **kwargs):
        if symbol != "S2/USDT:USDT":
            resp = httpx2.Response(429, request=httpx2.Request("POST", "https://openrouter.ai/x"))
            raise openai.RateLimitError("Provider returned error: rate limited upstream", response=resp, body=None)

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake)
    alerts = []
    monkeypatch.setattr(
        local_run_module, "send_error_alert", lambda text, bot_token, chat_id, **k: alerts.append(text)
    )
    local_run_module.run(None, True)
    assert len(alerts) == 1
    assert "S0/USDT:USDT" in alerts[0] and "S1/USDT:USDT" in alerts[0]


def test_429_counts_as_daily_cap_when_the_quota_check_says_so(monkeypatch):
    # Don't rely only on the error wording: if OpenRouter rewords the daily
    # message, the key's own quota (remaining <= 0) still identifies it.
    import scripts.local_run as local_run_module

    monkeypatch.setattr(
        local_run_module, "check_openrouter_usage",
        lambda api_key: {"free_model_daily_requests": {"used": 50, "limit": 50, "remaining": 0}},
    )
    assert local_run_module._is_daily_rate_limit(Exception("429 limit for today reached"), api_key="k")

    monkeypatch.setattr(local_run_module, "check_openrouter_usage", lambda api_key: {"error": "down"})
    assert not local_run_module._is_daily_rate_limit(Exception("429 upstream busy"), api_key="k")


def _scripted_client(contents, calls=None):
    """Fake OpenAI client returning text-only messages in order (last one repeats)."""
    from types import SimpleNamespace

    seen = calls if calls is not None else []

    def create(**kwargs):
        seen.append([dict(m) for m in kwargs["messages"]])
        text = contents[min(len(seen) - 1, len(contents) - 1)]
        return SimpleNamespace(model="m", usage=None, choices=[
            SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=None))])

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_agent_stopping_mid_analysis_is_nudged_to_finish(monkeypatch):
    # Seen live: the model answered "Đã có dữ liệu snapshot. Hãy phân tích
    # từng bước." with no tool call and the loop took it as the conclusion.
    import scripts.local_run as local_run_module

    logged = []
    monkeypatch.setattr(local_run_module, "log_no_setup_tool",
                        lambda symbol, method, summary, *a, **k: logged.append(summary) or {})
    calls = []
    client = _scripted_client(
        ["Đã có dữ liệu snapshot. Hãy phân tích từng bước.", "Phân tích...\nKẾT LUẬN: không có setup vì RR 0.8"],
        calls,
    )
    local_run_module._analyze_symbol("X/USDT:USDT", False, load_config("config/config.yaml"),
                                     client, {}, "x", "y", out=lambda *_: None)
    assert len(calls) == 2
    assert calls[1][-1]["role"] == "user" and "KẾT LUẬN" in calls[1][-1]["content"]
    assert logged == ["Phân tích...\nKẾT LUẬN: không có setup vì RR 0.8"]


def test_nudges_are_capped(monkeypatch):
    import scripts.local_run as local_run_module

    logged = []
    monkeypatch.setattr(local_run_module, "log_no_setup_tool",
                        lambda symbol, method, summary, *a, **k: logged.append(summary) or {})
    calls = []
    local_run_module._analyze_symbol("X/USDT:USDT", False, load_config("config/config.yaml"),
                                     _scripted_client(["hmm"], calls), {}, "x", "y", out=lambda *_: None)
    assert len(calls) == 1 + local_run_module.MAX_CONCLUSION_NUDGES
    assert logged == ["hmm"]


def test_prompt_asks_for_the_conclusion_marker():
    from scripts.local_run import _build_system_prompt

    assert "KẾT LUẬN:" in _build_system_prompt(load_config("config/config.yaml"))


@pytest.mark.parametrize("text", [
    "KẾT LUẬN: không có setup",
    "**KẾT LUẬN**: không có setup",       # seen live: bold marker was missed
    "## Kết luận: không có setup",
    "**Kết luận:** không có setup",
])
def test_conclusion_marker_tolerates_markdown_and_case(text):
    from scripts.local_run import _has_conclusion

    assert _has_conclusion("phân tích...\n" + text)


def test_text_without_a_conclusion_is_not_one():
    from scripts.local_run import _has_conclusion

    assert not _has_conclusion("Đã có dữ liệu snapshot. Hãy phân tích từng bước.")


def test_empty_answer_is_nudged_without_sending_an_empty_assistant_message(monkeypatch):
    # Reasoning-only replies come back with content None; several providers
    # 400 on an empty assistant text block, so it must not be echoed back.
    import scripts.local_run as local_run_module

    monkeypatch.setattr(local_run_module, "log_no_setup_tool", lambda *a, **k: {})
    calls = []
    client = _scripted_client([None, "KẾT LUẬN: không có setup"], calls)
    local_run_module._analyze_symbol("X/USDT:USDT", False, load_config("config/config.yaml"),
                                     client, {}, "x", "y", out=lambda *_: None)
    assert len(calls) == 2
    second = calls[1]
    assert not any(m["role"] == "assistant" and not m.get("content") and not m.get("tool_calls") for m in second)
    assert second[-1]["role"] == "user"


# --- several methods (--method) ---------------------------------------------

def test_system_prompt_for_another_method_uses_its_skill_and_timeframes():
    cfg = load_config("config/config.yaml")
    sweep = cfg.resolve_method("liquidity-sweep")
    prompt = _build_system_prompt(cfg, sweep)
    assert "method=liquidity-sweep" in prompt
    assert "quét thanh khoản" in prompt  # from that SKILL.md, not trend-pullback's
    assert "SL phải nằm ở nơi mà nếu giá chạm tới" not in prompt
    assert "htf = 4h, mid = 1h, ltf = 15m" in prompt


def test_run_with_method_uses_that_methods_screener_cap_and_tools(monkeypatch):
    import scripts.local_run as local_run_module

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("SIGNAL_API_TOKEN", "test-token")
    monkeypatch.setattr(local_run_module, "check_openrouter_usage", lambda api_key: {"error": "skip in test"})
    monkeypatch.setattr("toolkit.screener.run_screener", lambda cfg, method: (_ for _ in ()).throw(AssertionError("trend screener")))
    seen_method = []
    monkeypatch.setattr("toolkit.sweep.run_screener",
                        lambda cfg, method: seen_method.append(method.name) or [_FakeCandidate(f"S{i}/USDT:USDT") for i in range(9)])
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: object())
    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())
    analyzed = []

    def _fake(symbol, dry_run, cfg, client, tool_fns, base_url, token, method=None, **kwargs):
        analyzed.append((symbol, method.name))

    monkeypatch.setattr(local_run_module, "_analyze_symbol", _fake)
    local_run_module.run(None, True, "liquidity-sweep")
    cap = load_config("config/config.yaml").resolve_method("liquidity-sweep").max_candidates_per_run
    assert seen_method == ["liquidity-sweep"]
    assert len(analyzed) == cap and {m for _, m in analyzed} == {"liquidity-sweep"}


def test_snapshot_tool_dispatches_on_method(monkeypatch):
    from scripts.agent_tools import get_market_snapshot_tool

    cfg = load_config("config/config.yaml")
    monkeypatch.setattr("toolkit.sweep.build_snapshot", lambda ex, sym, cfg, method, now=None: {"kind": "sweep"})
    monkeypatch.setattr("toolkit.market.build_snapshot",
                        lambda ex, sym, cfg, method, now=None: {"kind": "trend", "tf": method.preset_name})
    assert get_market_snapshot_tool("X", object(), cfg, cfg.resolve_method("liquidity-sweep")) == {"kind": "sweep"}
    trend = {"kind": "trend", "tf": cfg.resolve_method().preset_name}
    assert get_market_snapshot_tool("X", object(), cfg, cfg.resolve_method()) == trend
    assert get_market_snapshot_tool("X", object(), cfg) == trend


def test_a_method_with_max_parallel_1_keeps_the_screeners_order(monkeypatch):
    import time

    import scripts.local_run as local_run_module

    monkeypatch.setattr("openai.OpenAI", lambda *a, **k: object())

    cfg = _patch_run_basics(monkeypatch, local_run_module, n_candidates=4, max_parallel=4)
    cfg.method.methods[cfg.method.active].max_parallel = 1
    started, finished = [], []

    def fake_analyze(symbol, *args, **kwargs):
        started.append(symbol)
        time.sleep(0.03 if len(started) == 1 else 0)      # the first is the slowest: the others must still wait
        finished.append(symbol)

    monkeypatch.setattr(local_run_module, "_analyze_symbol", fake_analyze)
    local_run_module.run(symbol=None, dry_run=True)
    assert finished == started == [f"S{i}/USDT:USDT" for i in range(4)]
