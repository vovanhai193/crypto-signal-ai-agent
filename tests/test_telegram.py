import json

import httpx
import respx

from shared.schemas import Direction, SignalPayload
from service.telegram import format_signal_message, send_error_alert, send_telegram_message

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


def test_format_drops_the_advisory_only_phrase():
    # User-requested simplification: drop "chỉ tham khảo, không phải lệnh
    # thật" from the message body.
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "chỉ tham khảo" not in text
    assert "không phải lệnh thật" not in text


def test_format_drops_the_lot_size_disclaimer():
    # User-requested simplification: they already understand suggested_volume
    # ignores exchange lot-size/step-size rules (explained once in CLAUDE.md),
    # so the message itself no longer needs to repeat it every time.
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "lot-size" not in text
    assert "step-size" not in text


def test_format_includes_both_coin_quantity_and_usdt_notional():
    # User asked to show both: the coin quantity (what you type into an
    # exchange's "Qty" field) and the USDT notional (what you'd type into a
    # "Cost"/USDT-denominated size field).
    # PAYLOAD: entry=50000.0, stop_loss=49000.0, risk=20 -> volume=0.02 coin,
    # notional = 0.02 * 50000 = 1000 USDT.
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "<code>0.02</code>" in text      # coin quantity
    assert "<code>$1000</code>" in text     # USDT notional


def test_format_wraps_entry_sl_tp_and_volume_in_code_tags():
    # Telegram renders <code>...</code> (HTML parse mode) as monospace with
    # tap-to-copy on mobile — user asked for this on entry/SL/TP/volume so
    # those four numbers can be copied straight into an exchange UI without
    # retyping.
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "<code>50000.0</code>" in text  # entry
    assert "<code>49000.0</code>" in text  # stop_loss
    assert "<code>51500.0</code>" in text  # TP1
    assert "<code>52500.0</code>" in text  # TP2
    assert "<code>0.02</code>" in text     # suggested_volume


def test_format_escapes_html_special_characters_in_reasons():
    # Reasons are free text the agent writes from SKILL.md — with HTML parse
    # mode now in use, an unescaped "<"/"&" in a reason would either break
    # Telegram's HTML parsing (silent send failure) or render as a stray tag.
    payload = SignalPayload(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7,
        reasons=["price < ema20 & rising"], method="trend-pullback",
        htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    text = format_signal_message(payload, risk_per_trade_usd=20.0)
    assert "price &lt; ema20 &amp; rising" in text
    assert "price < ema20 & rising" not in text


@respx.mock
def test_send_returns_true_on_success():
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    assert send_telegram_message("hello", "token123", "chat1") is True


@respx.mock
def test_send_uses_html_parse_mode_so_code_tags_render():
    # format_signal_message now emits <code> tags for tap-to-copy; Telegram
    # only interprets those as HTML (instead of showing the literal tags) if
    # the request sets parse_mode=HTML.
    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    send_telegram_message("<code>50000.0</code>", "token123", "chat1")
    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body["parse_mode"] == "HTML"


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


@respx.mock
def test_send_error_alert_posts_a_short_message():
    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    send_error_alert("something broke", "token123", "chat1")
    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body["chat_id"] == "chat1"
    assert "something broke" in sent_body["text"]


def test_send_error_alert_does_not_raise_when_credentials_missing():
    # Called from inside an exception handler — must never itself raise,
    # or an alert about a crash becomes a second crash.
    send_error_alert("something broke", None, None)
    send_error_alert("something broke", "", "")


@respx.mock
def test_send_error_alert_does_not_raise_when_telegram_send_fails():
    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        side_effect=httpx.ConnectError("down")
    )
    send_error_alert("something broke", "token123", "chat1")
