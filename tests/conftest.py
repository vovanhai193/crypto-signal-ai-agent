

import pytest as _pytest


@_pytest.fixture(autouse=True)
def _no_telegram_retry_sleep(monkeypatch):
    # send_telegram backs off between retries; tests never need real waiting.
    import service.telegram as tg

    monkeypatch.setattr(tg, "_sleep", lambda seconds: None)
