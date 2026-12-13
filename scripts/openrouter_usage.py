"""Kiểm tra quota/usage của API key OpenRouter — đặc biệt là
`free_model_daily_requests` (giới hạn request/ngày cho model free), nguồn
gốc thực tế của lỗi `429 free-models-per-day`. Không bao giờ raise — một
lần check usage lỗi (mạng, key sai...) không được phép làm hỏng cả lượt
chạy agent, giống quy ước mọi tool wrapper khác trong scripts/.
"""

from __future__ import annotations

import httpx


def check_openrouter_usage(api_key: str, client: httpx.Client | None = None) -> dict:
    try:
        http_client = client or httpx.Client(timeout=10)
        response = http_client.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        response.raise_for_status()
        return response.json()["data"]
    except Exception as exc:
        return {"error": str(exc)}
