

import pytest as _pytest


@_pytest.fixture(autouse=True)
def _no_telegram_retry_sleep(monkeypatch):
    # send_telegram backs off between retries; tests never need real waiting.
    import service.telegram as tg

    monkeypatch.setattr(tg, "_sleep", lambda seconds: None)


@_pytest.fixture
def sent_as_a_candle_opens():
    """Records are created at the start of a 15-minute candle, so the fake
    candles of the tracker tests are the trade's from the first second."""
    from datetime import datetime, timezone

    from sqlalchemy import event

    from service.models import ShadowSignalRecord, SignalRecord

    def floor(_mapper, _connection, record):
        if record.created_at is None:
            now = datetime.now(timezone.utc)
            record.created_at = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)

    for model in (SignalRecord, ShadowSignalRecord):
        event.listen(model, "before_insert", floor)
    yield
    for model in (SignalRecord, ShadowSignalRecord):
        event.remove(model, "before_insert", floor)
