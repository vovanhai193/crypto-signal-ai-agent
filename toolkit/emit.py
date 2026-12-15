"""Send a signal payload to the service over HTTP.

The service (service/app.py) is the only place that validates, stores, and
notifies — this module just posts and reports what came back.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass

import httpx

from shared.schemas import SignalPayload


@dataclass
class EmitResult:
    accepted: bool
    status_code: int
    body: dict


def emit_signal(
    base_url: str,
    token: str,
    payload: SignalPayload,
    client: httpx.Client | None = None,
) -> EmitResult:
    # The service fetches a live price + ATR and sends Telegram (with retries)
    # before answering — httpx's 5 s default would time out on a slow path
    # and the agent would report a failure for a signal that was accepted.
    http_client = client or httpx.Client(timeout=60)
    response = http_client.post(
        f"{base_url}/signals",
        json=payload.model_dump(mode="json"),
        headers={"Authorization": f"Bearer {token}"},
    )
    return EmitResult(
        accepted=response.status_code < 400,
        status_code=response.status_code,
        body=response.json(),
    )


if __name__ == "__main__":
    from shared.config import load_config

    if len(sys.argv) < 2:
        print("usage: python -m toolkit.emit <path-to-json-file>", file=sys.stderr)
        sys.exit(1)

    with open(sys.argv[1]) as f:
        raw_payload = json.load(f)
    signal_payload = SignalPayload.model_validate(raw_payload)

    app_cfg = load_config()
    api_token = os.environ["SIGNAL_API_TOKEN"]

    emit_result = emit_signal(app_cfg.service.base_url, api_token, signal_payload)
    print(json.dumps(emit_result.body, indent=2))
    sys.exit(0 if emit_result.accepted else 1)
