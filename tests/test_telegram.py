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
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    for expected in ["BTC/USDT:USDT", "LONG", "50000", "49000", "51500", "52500", "trend-pullback",
                      "htf uptrend", "pullback to ema20"]:
        assert expected in text


def test_format_includes_suggested_volume():
    # PAYLOAD: entry=50000.0, stop_loss=49000.0 -> risk_per_unit=1000
    # risk_per_trade_usd=20 -> volume = 20/1000 = 0.02
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "0.02" in text
    assert "$20/lệnh" in text  # số tiền rủi ro phải xuất hiện gắn với volume, không chỉ "20" đâu đó


def test_format_includes_lot_size_disclaimer():
    # Final review (position-sizing plan), Important #1: plan's bolded global
    # constraint is "phải nói rõ [không theo lot-size/step-size] ở bất kỳ đâu
    # volume xuất hiện" — the shipped Telegram text covered "not a real order"
    # but never mentioned lot-size/step-size at all.
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "lot-size" in text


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


@respx.mock
def test_send_returns_false_on_connection_error_without_raising():
    # Bug thật phát hiện khi test với Telegram token thật: một lỗi KẾT NỐI
    # (DNS/network/timeout — không có response nào cả) văng thẳng qua hàm
    # này thành ConnectError chưa bắt, làm POST /signals trả 500 dù signal
    # đã lưu DB thành công trước đó. send_telegram_message phải "không bao
    # giờ raise" cho CẢ hai loại lỗi: có response xấu, và không có response.
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        side_effect=httpx.ConnectError("Cannot assign requested address")
    )
    assert send_telegram_message("hello", "token123", "chat1") is False
