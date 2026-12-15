import httpx
import respx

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


def test_emit_signal_default_client_waits_long_enough_for_the_service(monkeypatch):
    # POST /signals fetches a live price + ATR and sends Telegram (with
    # retries) before answering: httpx's 5 s default would cut it off.
    import httpx
    import toolkit.emit as emit

    seen = {}

    class Client:
        def __init__(self, timeout=None):
            seen["timeout"] = timeout

        def post(self, *a, **k):
            return httpx.Response(201, json={"accepted": True})

    monkeypatch.setattr(emit.httpx, "Client", Client)
    emit.emit_signal("http://svc", "tok", PAYLOAD)
    assert seen["timeout"] >= 60
