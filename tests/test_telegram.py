import json

import pytest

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
    for expected in ["<b>BTC LONG</b>", "LONG", "50000", "49000", "51500", "52500", "trend-pullback",
                      "htf uptrend", "pullback to ema20"]:
        assert expected in text


def test_format_includes_suggested_volume():
    # PAYLOAD: entry=50000.0, stop_loss=49000.0 -> risk_per_unit=1000
    # risk_per_trade_usd=20 -> volume = 20/1000 = 0.02
    text = format_signal_message(PAYLOAD, risk_per_trade_usd=20.0)
    assert "0.02" in text
    assert "· rủi ro $20" in text  # số tiền rủi ro phải xuất hiện gắn với volume, không chỉ "20" đâu đó


def test_signal_message_shows_the_scorecard_line_escaped():
    card = "Setup 6/7 — chưa đạt ⭐\n✅ pool 2.5/5 <x>"
    text = format_signal_message(PAYLOAD.model_copy(update={"scorecard": card}), 20.0)
    assert "\n\nSetup 6/7 — chưa đạt ⭐\n✅ pool 2.5/5 &lt;x&gt;\n" in text
    assert "Setup" not in format_signal_message(PAYLOAD, 20.0)


def test_signal_message_states_the_expiry_and_labels_a_single_tp():
    one = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [52000.0]}), 20.0, expire_hours=24)
    assert "TP <code>52000</code> (+4.0% · +2.00R)" in one and "TP1" not in one
    # What happens to a trade with one target is said (user, 2026-12-26); with two, only the runner's line has the window.
    from service.management import Plan

    plain = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [52000.0]}), 20.0, Plan(final=52000.0), 48)
    assert "• Chạm TP: đóng hết. Sau 48h chưa chạm thì scanner đóng theo giá lúc đó\n" in plain
    assert "Sau 24h" not in format_signal_message(PAYLOAD, 20.0, expire_hours=24)


def test_prices_have_no_float_tail_and_no_powers():
    long_tail = PAYLOAD.model_copy(update={"take_profits": [51480.136033346438, 52500.0]})
    assert "TP1 <code>51480.14</code>" in format_signal_message(long_tail, 20.0)
    tiny = PAYLOAD.model_copy(update={"entry": 0.00001234, "stop_loss": 0.0000121, "take_profits": [0.000013]})
    assert "Entry <code>0.00001234</code>" in format_signal_message(tiny, 20.0)


def test_at_most_two_ai_lines_and_the_risk_is_kept():
    text = format_signal_message(PAYLOAD.model_copy(update={"reasons": ["a1", "b2", "c3", "⚠️ d4"]}), 20.0)
    assert text.endswith("<b>Nhận định của AI</b>\n• a1\n• ⚠️ d4")


def test_confidence_can_be_left_out():
    assert "tin cậy 70%" in format_signal_message(PAYLOAD, 20.0)
    assert "tin cậy" not in format_signal_message(PAYLOAD, 20.0, show_confidence=False)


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
    assert "<code>50000</code>" in text  # entry
    assert "<code>49000</code>" in text  # stop_loss
    assert "<code>51500</code>" in text  # TP1
    assert "<code>52500</code>" in text  # TP2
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
    send_telegram_message("<code>50000</code>", "token123", "chat1")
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


# --- message ids, replies, close notifications ---------------------------------

@respx.mock
def test_send_telegram_returns_the_message_id_and_can_reply():
    from service.telegram import send_telegram

    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})
    )
    assert send_telegram("hi", "token123", "chat1", reply_to=12) == 77
    body = json.loads(route.calls.last.request.content)
    # Replies to the original signal; still delivered if that message is gone.
    assert body["reply_parameters"] == {"message_id": 12, "allow_sending_without_reply": True}


@respx.mock
def test_send_telegram_without_reply_and_on_failure():
    from service.telegram import send_telegram

    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})
    )
    send_telegram("hi", "token123", "chat1")
    assert "reply_parameters" not in json.loads(route.calls.last.request.content)
    route.mock(return_value=httpx.Response(400, json={"ok": False}))
    assert send_telegram("hi", "token123", "chat1") is None


def _closed(status, outcome_rr, **kw):
    from datetime import datetime
    from types import SimpleNamespace

    base = dict(id=3, symbol="BTW/USDT:USDT", direction="LONG", entry=4.1572, stop_loss=3.6494,
                take_profits=[4.5, 4.945], created_at=datetime(2026, 12, 14, 13, 3),
                closed_at=datetime(2026, 12, 14, 18, 15), status=status, outcome_rr=outcome_rr,
                mfe_r=1.62, mae_r=0.31)
    base.update(kw)
    return SimpleNamespace(**base)


def test_close_message_for_a_win():
    from service.telegram import format_close_message

    text = format_close_message(_closed("CLOSED_WIN", 1.551), 20.0)
    lines = text.splitlines()
    assert lines[:3] == ["📡 <b>SCANNER</b> · 🏆 <b>THẮNG</b> #3", "🟢 <b>BTW LONG</b> · <b>+1.55R</b> (giả định +$31.02)",
                         "Chạm TP <code>4.945</code> (+1.55R)"]
    assert "SL <code>3.6494</code> (−1.00R)" in lines[3]
    assert "Có lúc lãi tới +1.62R" in text and "MAE" not in text and "giữ 5h12'" in text


def test_close_message_for_a_loss_and_an_expiry():
    from service.telegram import format_close_message

    loss = format_close_message(_closed("CLOSED_LOSS", -1.0), 20.0)
    assert loss.startswith("📡 <b>SCANNER</b> · ❌ <b>THUA</b> #3\n")
    assert "−1.00R</b> (giả định −$20.00)" in loss and loss.count("3.6494") == 1
    assert "Chạm SL <code>3.6494</code> (−1.00R)\nEntry <code>4.1572</code>\n" in loss
    assert "Chưa lúc nào có lãi" in format_close_message(_closed("CLOSED_LOSS", -1.0, mfe_r=0.0), 20.0)
    exp = format_close_message(_closed("EXPIRED", 0.35, mfe_r=None, mae_r=None), 20.0)
    assert "⌛ <b>HẾT HẠN</b>" in exp and "+0.35R</b> (giả định +$7.00)" in exp and "Có lúc" not in exp
    assert "đóng theo giá" in exp


@pytest.mark.parametrize("status, r, head", [("CLOSED_WIN", 0.8, "🏆 <b>THẮNG</b>"), ("CLOSED_BE", 0.3, "🤝 <b>HOÀ</b>"),
                                             ("CLOSED_LOSS", -0.4, "❌ <b>THUA</b>")])
def test_close_message_of_a_trade_out_of_time_names_its_result_and_why(status, r, head):
    from service.telegram import format_close_message

    text = format_close_message(_closed(status, r, close_reason="EXPIRED"), 20.0)
    assert text.startswith(f"📡 <b>SCANNER</b> · {head} · hết giờ giữ #3\n")
    assert "Không chạm SL/TP, đóng theo giá lúc hết giờ" in text
    assert "hạm SL <code>" not in text and "dừng ở SL" not in text
    half = format_close_message(_two_tp_record("CLOSED_WIN", 0.8, close_reason="EXPIRED"), 20.0)
    assert "· hết giờ giữ" in half and "50% còn lại đóng theo giá lúc hết giờ" in half


def test_close_message_money_follows_the_configured_risk_and_sign():
    from service.telegram import format_close_message

    assert "+$77.55" in format_close_message(_closed("CLOSED_WIN", 1.551), 50.0)
    assert "(giả định −$5.00)" in format_close_message(_closed("EXPIRED", -0.25), 20.0)
    # Rounds to zero: never "−$0.00".
    assert "(giả định +$0.00)" in format_close_message(_closed("EXPIRED", -0.0001), 20.0)


@respx.mock
@pytest.mark.parametrize("extra, warned", [({}, True), ({"reply_to_message": {"message_id": 12}}, False)])
def test_send_logs_when_telegram_dropped_the_reply(extra, warned):
    # allow_sending_without_reply delivers the message unthreaded, with a 200,
    # when the original is not found — must be visible in the log.
    from loguru import logger

    from service.telegram import send_telegram

    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 77, **extra}})
    )
    logs = []
    sink = logger.add(logs.append, level="WARNING")
    try:
        assert send_telegram("hi", "token123", "chat1", reply_to=12) == 77
    finally:
        logger.remove(sink)
    assert any("not attached" in line for line in logs) is warned


def test_close_message_escapes_the_symbol():
    from service.telegram import format_close_message

    assert "&lt;x&gt;" in format_close_message(_closed("CLOSED_WIN", 1.0, symbol="<x>"), 20.0)


def _two_tp_record(status="ACTIVE", outcome_rr=None, tp1=True, **kw):
    from datetime import datetime
    from types import SimpleNamespace

    base = dict(id=10, symbol="SOL/USDT:USDT", direction="SHORT", entry=57.06, stop_loss=58.17,
                take_profits=[55.93, 51.74], created_at=datetime(2026, 12, 14, 20, 7),
                closed_at=datetime(2026, 12, 15, 2, 0), status=status, outcome_rr=outcome_rr,
                mfe_r=2.24, mae_r=0.1, tp1_hit_at=datetime(2026, 12, 14, 21, 0) if tp1 else None)
    base.update(kw)
    return SimpleNamespace(**base)


def test_tp1_message():
    from service.telegram import format_tp1_message

    text = format_tp1_message(_two_tp_record(), 20.0)
    assert text.splitlines()[:2] == ["📡 <b>SCANNER</b> · 🎯 CHẠM TP1 #10", "🔴 <b>SOL SHORT</b> · giá <code>55.93</code> (+1.02R)"]
    # (57.06 − 55.93) / (58.17 − 57.06) = 1.018R, half of it banked.
    assert "Chốt 50%: <b>+0.51R</b> (giả định +$10.18)" in text
    assert "SL dời về entry <code>57.06</code>" in text and "<code>51.74</code> (+4.79R)" in text


def test_close_message_after_tp1_explains_both_halves():
    from service.telegram import format_close_message

    full = format_close_message(_two_tp_record("CLOSED_WIN", 0.5 * 1.13 / 1.11 + 0.5 * 5.32 / 1.11), 20.0)
    assert "Chạm TP1 <code>55.93</code> (+1.02R) + TP2 <code>51.74</code> (+4.79R)" in full
    be = format_close_message(_two_tp_record("CLOSED_WIN", 0.509), 20.0)
    assert "Chốt 50% ở TP1 <code>55.93</code> (+1.02R), 50% còn lại về entry" in be
    exp = format_close_message(_two_tp_record("EXPIRED", 0.8), 20.0)
    assert "Chốt 50% ở TP1" in exp and "đóng theo giá lúc hết giờ" in exp


def test_signal_message_states_the_tp1_rule_only_with_two_tps():
    from service.telegram import format_signal_message

    two = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [51000.0, 52000.0]}), 20.0)
    assert "Chạm TP1: chốt 50%, dời SL về entry" in two
    one = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [52000.0]}), 20.0)
    assert "chốt 50%" not in one


def _single_tp(status="ACTIVE", outcome_rr=None, **kw):
    from datetime import datetime

    base = dict(symbol="TAO/USDT:USDT", entry=100.0, stop_loss=105.0, take_profits=[76.0],
                tp1_hit_at=None, be_hit_at=datetime(2026, 12, 14, 21, 0))
    return _two_tp_record(status, outcome_rr, **{**base, **kw})


def test_2r_message():
    from service.telegram import format_be_message

    text = format_be_message(_single_tp())
    assert text.splitlines()[:2] == ["📡 <b>SCANNER</b> · 🛡 DỜI SL #10", "🔴 <b>TAO SHORT</b> · chạm 2R <code>90</code>"]
    assert "Dời SL về entry <code>100</code>" in text
    assert "3R <code>85</code>: chốt 50%" in text and "Chạm TP <code>76</code> (+4.80R): đóng phần còn lại" in text
    assert "3R" not in format_be_message(_single_tp(take_profits=[88.0]))


def test_messages_for_two_tps_with_a_far_tp1():
    from service.telegram import format_be_message, format_tp1_message

    rec = _single_tp(take_profits=[80.0, 70.0])  # 4R, 6R
    text = format_be_message(rec)
    assert "Chạm TP1 <code>80</code> (+4.00R): chốt 50%" in text and "3R" not in text and "<code>70</code> (+6.00R)" in text
    # 2R and TP1 can be crossed between two runs (2R message skipped): still an instruction.
    assert "Dời SL về entry <code>100</code> nếu chưa dời" in format_tp1_message(rec, 20.0)
    signal = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [54000.0, 56000.0]}), 20.0)
    assert "• Chạm 2R <code>52000</code>: dời SL về entry\n• Chạm TP1: chốt 50%\n" in signal


def test_3r_message_for_a_single_tp():
    from service.telegram import format_tp1_message

    text = format_tp1_message(_single_tp(tp1_hit_at=1), 20.0)
    assert text.startswith("📡 <b>SCANNER</b> · 🎯 CHẠM 3R #10\n") and "TP1" not in text
    assert "giá <code>85</code> (+3.00R)" in text and "+$30.00" in text


def test_close_messages_for_a_managed_single_tp():
    from service.telegram import format_close_message

    be = format_close_message(_single_tp("CLOSED_BE", 0.0), 20.0)
    assert "🤝 <b>HOÀ</b>" in be and "(giả định $0.00)" in be and "Đạt 2R rồi về entry" in be
    half = format_close_message(_single_tp("CLOSED_WIN", 1.5, tp1_hit_at=1), 20.0)
    assert "(giả định +$30.00)" in half and "Chốt 50% ở 3R <code>85</code>, 50% còn lại về entry" in half
    full = format_close_message(_single_tp("CLOSED_WIN", 3.9, tp1_hit_at=1), 20.0)
    assert "3R <code>85</code> + TP <code>76</code> (+4.80R)" in full


def test_signal_message_states_the_single_tp_rule():
    far = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [54000.0]}), 20.0)
    assert "Chạm 2R <code>52000</code>: dời SL về entry" in far
    assert "Chạm 3R <code>53000</code>: chốt 50%" in far
    mid = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [52500.0]}), 20.0)
    assert "Chạm 2R" in mid and "Chạm 3R" not in mid
    near = format_signal_message(PAYLOAD.model_copy(update={"take_profits": [51500.0]}), 20.0)
    assert "dời SL" not in near


def test_signal_message_shows_rr_per_tp_and_rounds_the_stop():
    # UNI, seen live: one unrounded RR line, for the final TP only.
    text = format_signal_message(PAYLOAD.model_copy(update=dict(
        symbol="UNI/USDT:USDT", direction=Direction.SHORT, entry=3.784, stop_loss=3.841205354944707,
        take_profits=[3.645, 3.37], rr=7.237084716984255)), 20.0)
    assert "TP1 <code>3.645</code> (−3.7% · +2.43R)\nTP2 <code>3.37</code> (−10.9% · +7.24R)" in text
    assert "SL <code>3.841205</code> (+1.5% · −1.00R)" in text
    assert "\nRR:" not in text and "7.237084716984255" not in text


# --- retries ---------------------------------------------------------------------

@pytest.fixture
def no_sleep(monkeypatch):
    import service.telegram as tg

    waits = []
    monkeypatch.setattr(tg, "_sleep", waits.append)
    return waits


@respx.mock
def test_send_retries_a_failed_connect_and_succeeds(no_sleep):
    from service.telegram import send_telegram

    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(side_effect=[
        httpx.ConnectError("[Errno 104] Connection reset by peer"),  # during connect
        httpx.Response(200, json={"ok": True, "result": {"message_id": 9}}),
    ])
    assert send_telegram("hi", "token123", "chat1") == 9
    assert route.call_count == 2 and no_sleep == [1]


@respx.mock
def test_send_retries_5xx_then_gives_up(no_sleep):
    from service.telegram import send_telegram

    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(502, text="bad gateway"))
    assert send_telegram("hi", "token123", "chat1") is None
    assert route.call_count == 3 and no_sleep == [1, 3]


@respx.mock
def test_send_does_not_retry_a_bad_request(no_sleep):
    from service.telegram import send_telegram

    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(400, json={"ok": False, "description": "can't parse entities"}))
    assert send_telegram("hi", "token123", "chat1") is None
    assert route.call_count == 1 and no_sleep == []


@respx.mock
def test_send_honours_a_short_retry_after_on_429(no_sleep):
    from service.telegram import send_telegram

    respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(side_effect=[
        httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 2}}),
        httpx.Response(200, json={"ok": True, "result": {"message_id": 3}}),
    ])
    assert send_telegram("hi", "token123", "chat1") == 3 and no_sleep == [2]



@respx.mock
def test_send_does_not_retry_when_the_outcome_is_unknown(no_sleep):
    # Seen live: a read timeout whose message had been delivered — resending
    # duplicated it. Once the request went out, never resend.
    from service.telegram import send_telegram

    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        side_effect=httpx.ReadTimeout("The read operation timed out"))
    assert send_telegram("hi", "token123", "chat1") is None
    assert route.call_count == 1 and no_sleep == []



def test_signal_path_client_uses_the_telegram_timeouts():
    from service.app import get_telegram_client
    from service.telegram import TELEGRAM_TIMEOUT

    client = get_telegram_client()
    assert client.timeout.read == TELEGRAM_TIMEOUT.read == 20.0 and client.timeout.connect == 5.0


def test_signal_message_leads_with_the_strategy_and_confidence():
    from shared.schemas import SignalPayload

    payload = SignalPayload(
        symbol="ETH/USDT:USDT", direction="SHORT", entry=3000.0, stop_loss=3030.0, take_profits=[2950.0],
        rr=50 / 30, confidence=0.55, reasons=["r"], method="liquidity-sweep", htf="4h", ltf="15m",
        candle_ts=1_700_000_000,
    )
    head, *lines = format_signal_message(payload, 20.0, signal_id=70).split("\n")
    assert head == "📡 <b>SCANNER</b> · TÍN HIỆU MỚI #70"
    assert lines[0] == "🔴 <b>ETH SHORT</b> · liquidity-sweep · tin cậy 55%"
    assert lines[2:5] == ["Entry <code>3000</code>", "SL <code>3030</code> (+1.0% · −1.00R)",
                          "TP <code>2950</code> (−1.7% · +1.67R)"]
    assert lines[5].startswith("Volume <code>0.666667</code> ETH (~<code>$2000</code>)")


def test_signal_message_describes_each_method_plan():
    from service.management import resolve
    from shared.config import load_config
    from shared.schemas import SignalPayload

    cfg = load_config()

    def message(method, tps, inv=None, tier=None):
        rm = cfg.resolve_method(method)
        p = SignalPayload(symbol="ETH/USDT:USDT", direction="LONG", entry=100.0, stop_loss=95.0, take_profits=tps,
                          rr=(tps[-1] - 100) / 5, confidence=0.7, reasons=["a"], method=method, htf=rm.preset.htf,
                          ltf=rm.preset.ltf, candle_ts=1, quality_tier=tier, invalidation_level=inv)
        return format_signal_message(p, 20.0, resolve("LONG", 100, 95, tps, rm.management, invalidation_level=inv))

    trend = message("trend-pullback", [107.5, 115.0], tier="high_q")
    assert "⭐ High-Q" in trend and "Chạm TP1: chốt 67%, dời SL về entry" in trend
    assert "33% còn lại: kéo SL theo đáy swing 1h, chạy tới TP2" in trend
    single = message("trend-pullback", [107.5])
    assert "chốt" not in single and "còn lại" not in single  # all of it closes at the TP
    assert "Chạm TP1: đóng hết\n" in message("trend-pullback", [104.0, 115.0])  # 0.8R: too near to bank 1R
    # A runner past a single TP: the plan trades stored before 2026-12-26 still have.
    old = cfg.resolve_method("trend-pullback").management.model_copy(
        update=dict(partials_one_tp=[("tp", 0.7)], one_tp_runner=True))
    p = SignalPayload(symbol="ETH/USDT:USDT", direction="SHORT", entry=100.0, stop_loss=105.0, take_profits=[90.0],
                      rr=2.0, confidence=0.7, reasons=["a"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1)
    short = format_signal_message(p, 20.0, resolve("SHORT", 100, 105, [90.0], old), expire_hours=24)
    assert "Chạm TP: chốt 70%" in short and "• 30% còn lại: kéo SL theo đỉnh swing 1h, giữ tối đa 24h\n" in short
    sweep = message("liquidity-sweep", [108.5, 115.0], inv=97.0)
    assert "dời SL về <code>100.75</code> (entry +0.15R)" in sweep and "Chạm TP1: chốt 59%\n" in sweep
    assert "Thoát sớm nếu nến 15' đóng lại dưới <code>97</code> trong 4 nến đầu" in sweep
    breakout = message("breakout-volume", [110.0])
    assert ("Không chốt ở TP, đó chỉ là mốc tham khảo. Mỗi giờ dời SL theo giá cao nhất, cách <code>7.5</code> (1.5R)"
            in breakout) and "đóng hết" not in breakout


from service.telegram import send_telegram  # noqa: E402

BUTTONS = {"inline_keyboard": [[{"text": "Vào lệnh", "callback_data": "s:1:enter"}]]}


@respx.mock
def test_buttons_are_sent_with_the_message():
    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 9}}))
    assert send_telegram("hi", "token123", "chat1", reply_markup=BUTTONS) == 9
    assert json.loads(route.calls[0].request.content)["reply_markup"] == BUTTONS


@respx.mock
def test_refused_buttons_never_cost_the_message():
    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(side_effect=[
        httpx.Response(400, json={"ok": False, "description": "BUTTON_DATA_INVALID"}),
        httpx.Response(200, json={"ok": True, "result": {"message_id": 10}})])
    assert send_telegram("hi", "token123", "chat1", reply_to=5, reply_markup=BUTTONS) == 10
    body = json.loads(route.calls[1].request.content)
    assert "reply_markup" not in body and body["reply_parameters"]["message_id"] == 5


@respx.mock
def test_a_message_refused_twice_is_given_up():
    route = respx.post("https://api.telegram.org/bottoken123/sendMessage").mock(
        return_value=httpx.Response(400, json={"ok": False}))
    assert send_telegram("hi", "token123", "chat1", reply_markup=BUTTONS) is None
    assert route.call_count == 2


def test_close_message_of_a_small_profit_says_breakeven_and_what_it_made():
    from service.telegram import format_close_message

    locked = format_close_message(_single_tp("CLOSED_BE", 0.15), 20.0)
    assert "🤝 <b>HOÀ</b>" in locked and "+0.15R</b> (giả định +$3.00)" in locked
    assert "dừng ở SL đã dời (+0.15R)" in locked and "về entry" not in locked


def test_messages_name_the_target_the_plan_ends_at():
    """Two TPs, TP1 at 1R: the plan closes everything there, TP2 is never aimed at."""
    from service.management import resolve
    from service.telegram import format_be_message, format_close_message
    from shared.config import load_config

    plan = resolve("LONG", 100.0, 95.0, [105.0, 115.0], load_config().resolve_method("trend-pullback").management)
    r = _closed("CLOSED_WIN", 1.0, entry=100.0, stop_loss=95.0, take_profits=[105.0, 115.0], close_reason="TP",
                management=plan.to_json(), partials_hit=None, tp1_hit_at=None)
    text = format_close_message(r, 20.0)
    assert "Chạm TP <code>105" in text and "115" not in text
    locked = resolve("LONG", 100.0, 95.0, [105.0, 115.0], load_config().resolve_method("liquidity-sweep").management)
    r.management = locked.to_json()
    assert "Chạm TP1 <code>105</code> (+1.00R): đóng hết" in format_be_message(r)


@pytest.mark.parametrize("status, r, reason, how", [
    ("CLOSED_WIN", 2.5, "STOP", "Dừng ở SL đã dời (+2.50R)"), ("CLOSED_WIN", 2.0, "STOP", "Dừng ở SL đã dời (+2.00R)"),
    ("CLOSED_BE", 0.2, "STOP", "Dừng ở SL đã dời (+0.20R)"), ("CLOSED_LOSS", -0.4, "STOP", "Dừng ở SL đã dời (−0.40R)"),
    ("CLOSED_LOSS", -1.0, "STOP", "Chạm SL <code>3.6494</code> (−1.00R)"),
    ("CLOSED_WIN", 1.2, "EXPIRED", "Không chạm SL, đóng theo giá lúc hết giờ")])
def test_close_message_of_a_trade_without_a_target(status, r, reason, how):
    from service.management import resolve
    from service.telegram import format_close_message
    from shared.config import load_config

    record = _closed(status, r, close_reason=reason)
    record.take_profits = [record.entry + 2 * (record.entry - record.stop_loss)]
    record.management = resolve(record.direction, record.entry, record.stop_loss, list(record.take_profits),
                                load_config().resolve_method("breakout-volume").management).to_json()
    text = format_close_message(record, 20.0)
    assert text.splitlines()[2] == how and "None" not in text and "Chạm TP" not in text


def test_after_a_lock_the_tp1_message_keeps_the_locked_stop():
    """liquidity-sweep: the stop is at entry +0.15R by then and never goes back to the entry."""
    from types import SimpleNamespace

    from service.management import resolve
    from service.telegram import format_tp1_message
    from shared.config import load_config

    plan = resolve("SHORT", 100.0, 102.0, [96.6, 93.0], load_config().resolve_method("liquidity-sweep").management)
    r = SimpleNamespace(id=1, symbol="SOL/USDT:USDT", direction="SHORT", entry=100.0, stop_loss=102.0, take_profits=[96.6, 93.0],
                        management=plan.to_json(), ltf="15m", invalidation_level=None)
    text = format_tp1_message(r, 20.0)
    assert "Dời SL về <code>99.7</code> (entry +0.15R) nếu chưa dời" in text
    assert "chạy tới TP2 <code>93</code> (+3.50R)" in text
