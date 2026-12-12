import httpx
import respx

from shared.schemas import Direction, SignalPayload
from service.telegram import format_signal_message, send_telegram_message

PAYLOAD = SignalPayload(
    symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
    take_profits=[51500.0, 52500.0], rr=1.5, confidence=0.7,
    reasons=["htf uptrend", "pullback to ema20"], method="trend-pullback",
    htf="4h", ltf="1h", candle_ts=1_700_000_000,
)


def test_format_includes_all_key_fields():
    text = format_signal_message(PAYLOAD)
    for expected in ["BTC/USDT:USDT", "LONG", "50000", "49000", "51500", "52500", "trend-pullback",
                      "htf uptrend", "pullback to ema20"]:
        assert expected in text


@respx.mock
def test_send_returns_true_on_success():
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    assert send_telegram_message("hello", "token123", "chat1") is True


@respx.mock
def test_send_returns_false_on_failure_without_raising():
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(400, json={"ok": False, "description": "bad request"})
    )
    assert send_telegram_message("hello", "token123", "chat1") is False
