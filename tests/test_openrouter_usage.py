import httpx
import respx

from scripts.openrouter_usage import check_openrouter_usage


@respx.mock
def test_check_openrouter_usage_returns_free_model_daily_requests():
    respx.get("https://openrouter.ai/api/v1/key").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "label": "test-key",
                    "is_free_tier": True,
                    "free_model_daily_requests": {"used": 45, "limit": 50, "remaining": 5},
                }
            },
        )
    )
    result = check_openrouter_usage("sk-or-xxx")
    assert result["free_model_daily_requests"] == {"used": 45, "limit": 50, "remaining": 5}


@respx.mock
def test_check_openrouter_usage_sends_bearer_auth_header():
    route = respx.get("https://openrouter.ai/api/v1/key").mock(
        return_value=httpx.Response(200, json={"data": {}})
    )
    check_openrouter_usage("sk-or-xxx")
    assert route.calls.last.request.headers["authorization"] == "Bearer sk-or-xxx"


@respx.mock
def test_check_openrouter_usage_returns_error_on_connection_failure_without_raising():
    respx.get("https://openrouter.ai/api/v1/key").mock(side_effect=httpx.ConnectError("down"))
    result = check_openrouter_usage("sk-or-xxx")
    assert "error" in result


@respx.mock
def test_check_openrouter_usage_returns_error_on_non_200_without_raising():
    respx.get("https://openrouter.ai/api/v1/key").mock(
        return_value=httpx.Response(401, json={"error": "bad key"})
    )
    result = check_openrouter_usage("sk-or-xxx")
    assert "error" in result
