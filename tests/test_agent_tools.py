import httpx
import respx

from shared.schemas import SignalPayload
from scripts.agent_tools import (
    TOOL_SCHEMAS,
    emit_signal_tool,
    get_agent_run_history_tool,
    get_market_snapshot_tool,
    get_recent_candles_tool,
    get_setup_history_tool,
    log_no_setup_tool,
)


class _FakeExchange:
    def __init__(self, rows):
        self._rows = rows

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        return self._rows

    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[99.0, 1.0]], "asks": [[101.0, 1.0]]}


def _rows(n, start_ms=0, step_ms=3_600_000):
    return [[start_ms + i * step_ms, 100.0, 101.0, 99.0, 100.0, 10.0] for i in range(n)]


def test_tool_schemas_emit_signal_matches_signal_payload_fields():
    emit_schema = next(t for t in TOOL_SCHEMAS if t["function"]["name"] == "emit_signal")
    schema_fields = set(emit_schema["function"]["parameters"]["properties"])
    # `model` is stamped by scripts/local_run.py from the API response, so it
    # is deliberately NOT something the LLM can fill in; so is `scorecard`
    # (the latest snapshot's score line), nor `chart` / `fib_zone` / `poc_zone` / `zone_type` / `setup_score` (its labels).
    payload_fields = set(SignalPayload.model_fields) - {"model", "scorecard", "watch_note", "chart", "fib_zone", "poc_zone", "zone_type",
                                                       "setup_score", "pattern", "context", "context_lines"}
    assert schema_fields == payload_fields


def test_get_market_snapshot_tool_returns_snapshot_shape():
    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    exchange = _FakeExchange(_rows(60))
    result = get_market_snapshot_tool("BTC/USDT:USDT", exchange, cfg)
    assert result["symbol"] == "BTC/USDT:USDT"
    assert "htf" in result["timeframes"] and "ltf" in result["timeframes"]


def test_get_market_snapshot_tool_returns_error_not_raise_on_failure():
    class _BrokenExchange:
        def fetch_ohlcv(self, *a, **k):
            raise RuntimeError("boom")

    from shared.config import load_config

    cfg = load_config("config/config.yaml")
    result = get_market_snapshot_tool("BTC/USDT:USDT", _BrokenExchange(), cfg)
    assert "error" in result


def test_get_recent_candles_tool_returns_json_serializable_candles():
    import json

    exchange = _FakeExchange(_rows(10))
    result = get_recent_candles_tool("BTC/USDT:USDT", "1h", exchange, limit=10)
    assert len(result["candles"]) == 10
    json.dumps(result)  # không raise -> JSON serializable
    assert isinstance(result["candles"][0]["timestamp"], str)


@respx.mock
def test_get_setup_history_tool_calls_stats_with_filters():
    route = respx.get("https://signals.example.com/stats").mock(
        return_value=httpx.Response(200, json={"win_rate": 0.5, "recent_outcomes": []})
    )
    result = get_setup_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "LONG", "https://signals.example.com", "tok"
    )
    assert route.called
    assert route.calls.last.request.url.params["symbol"] == "BTC/USDT:USDT"
    assert result["win_rate"] == 0.5


@respx.mock
def test_get_setup_history_tool_returns_error_on_failure_without_raising():
    respx.get("https://signals.example.com/stats").mock(side_effect=httpx.ConnectError("down"))
    result = get_setup_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "LONG", "https://signals.example.com", "tok"
    )
    assert "error" in result


@respx.mock
def test_get_setup_history_tool_returns_error_on_non_json_response_without_raising():
    # Final review (local-agent-run plan), Important #2: a 200 with a
    # non-JSON body (reverse proxy / captive portal / HTML error page) is
    # not an httpx.HTTPError — response.json()'s decode error must still
    # be caught, not propagate out of the tool.
    respx.get("https://signals.example.com/stats").mock(
        return_value=httpx.Response(200, text="<html>not json</html>")
    )
    result = get_setup_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "LONG", "https://signals.example.com", "tok"
    )
    assert "error" in result


def test_emit_signal_tool_rejects_bad_schema_without_raising():
    result = emit_signal_tool({"symbol": "BTC/USDT:USDT"}, "https://signals.example.com", "tok", dry_run=True)
    assert "error" in result


def test_emit_signal_tool_dry_run_does_not_post():
    payload = dict(
        symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    with respx.mock:
        route = respx.post("https://signals.example.com/signals")
        result = emit_signal_tool(payload, "https://signals.example.com", "tok", dry_run=True)
        assert not route.called
        assert result["dry_run"] is True


@respx.mock
def test_emit_signal_tool_posts_for_real_when_not_dry_run():
    route = respx.post("https://signals.example.com/signals").mock(
        return_value=httpx.Response(201, json={"accepted": True, "id": 1})
    )
    payload = dict(
        symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    result = emit_signal_tool(payload, "https://signals.example.com", "tok", dry_run=False)
    assert route.called
    assert result["accepted"] is True


@respx.mock
def test_emit_signal_tool_returns_error_on_connection_failure_without_raising():
    # Final review, Critical #1: a down service (the most likely failure on
    # a dev box — exactly what the plan names) must not crash the loop.
    respx.post("https://signals.example.com/signals").mock(side_effect=httpx.ConnectError("down"))
    payload = dict(
        symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    result = emit_signal_tool(payload, "https://signals.example.com", "tok", dry_run=False)
    assert "error" in result


@respx.mock
def test_emit_signal_tool_returns_error_on_non_json_response_without_raising():
    respx.post("https://signals.example.com/signals").mock(
        return_value=httpx.Response(502, text="<html>bad gateway</html>")
    )
    payload = dict(
        symbol="BTC/USDT:USDT", direction="LONG", entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    result = emit_signal_tool(payload, "https://signals.example.com", "tok", dry_run=False)
    assert "error" in result


def test_tool_schemas_reject_additional_properties():
    # Defense in depth for Critical #2 (dispatch loop crashing on
    # model-supplied extra args) — nudging compliant models away from
    # sending args the dispatcher wasn't built to receive.
    for schema in TOOL_SCHEMAS:
        assert schema["function"]["parameters"]["additionalProperties"] is False


@respx.mock
def test_get_agent_run_history_tool_calls_agent_runs_with_filters():
    route = respx.get("https://signals.example.com/agent-runs").mock(
        return_value=httpx.Response(
            200, json=[{"outcome": "REJECTED", "errors": ["rr_below_min"], "summary": None}]
        )
    )
    result = get_agent_run_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "https://signals.example.com", "tok"
    )
    assert route.called
    assert route.calls.last.request.url.params["symbol"] == "BTC/USDT:USDT"
    assert route.calls.last.request.url.params["method"] == "trend-pullback"
    assert result["runs"][0]["outcome"] == "REJECTED"


@respx.mock
def test_get_agent_run_history_tool_returns_error_on_failure_without_raising():
    respx.get("https://signals.example.com/agent-runs").mock(side_effect=httpx.ConnectError("down"))
    result = get_agent_run_history_tool(
        "trend-pullback", "BTC/USDT:USDT", "https://signals.example.com", "tok"
    )
    assert "error" in result


@respx.mock
def test_log_no_setup_tool_posts_to_agent_runs():
    route = respx.post("https://signals.example.com/agent-runs").mock(
        return_value=httpx.Response(201, json={"id": 1})
    )
    result = log_no_setup_tool(
        "BTC/USDT:USDT", "trend-pullback", "không có setup", "https://signals.example.com", "tok"
    )
    assert route.called
    assert "error" not in result


@respx.mock
def test_log_no_setup_tool_returns_error_on_failure_without_raising():
    respx.post("https://signals.example.com/agent-runs").mock(side_effect=httpx.ConnectError("down"))
    result = log_no_setup_tool(
        "BTC/USDT:USDT", "trend-pullback", "không có setup", "https://signals.example.com", "tok"
    )
    assert "error" in result
