import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from service.real_messages import (
    edit_prompt, progress_message, reminder_message, signal_keyboard, trade_message,
)

CREATED = datetime(2026, 12, 23, 7, 30, tzinfo=timezone.utc)  # 14:30 in Vietnam


def trade(**over):
    base = dict(id=3, signal_id=57, status="PENDING", symbol="SOL/USDT:USDT", direction="LONG",
                method="trend-pullback", ltf="1h", entry=181.5, stop_loss=178.5, take_profits=[188.0, 194.0],
                risk_usd=20.0, qty=20 / 3, created_at=CREATED, expires_at=CREATED + timedelta(hours=4),
                fill_price=None, fill_source=None, initial_stop=None, edits=[], exits=[], cancel_reason=None,
                exit_price=None, close_reason=None, filled_at=None, closed_at=None, gross_r=None, net_r=None, management=None)
    base.update(over)
    return NS(**base)


BINANCE = ("🔗 Mở SOL trên Binance", "https://www.binance.com/en/futures/SOLUSDT")
OPEN = dict(status="OPEN", fill_price=181.5, fill_source="candle", initial_stop=178.5)
CLOSED = dict(OPEN, status="CLOSED", exit_price=188.0, close_reason="TP", gross_r=13 / 6, net_r=2.1,
              filled_at=CREATED, closed_at=CREATED + timedelta(hours=14, minutes=32))


def text(message):
    return re.sub(r"<[^>]+>", "", message["text"])


def buttons(message):
    return [(b["text"], b.get("callback_data") or b["url"]) for row in message["reply_markup"]["inline_keyboard"] for b in row]


# --- the approved samples (2026-12-26: label first, every level with its R) ---

def test_waiting():
    m = trade_message(trade(), now=CREATED)
    assert text(m) == ("💼 LỆNH REAL · ⏳ CHỜ KHỚP\n🟢 SOL LONG\nEntry 181.5\n"
                       "SL 178.5 (−1.7% · −1.00R)\nTP1 188 (+3.6% · +2.17R)\nTP2 194 (+6.9% · +4.17R)\n"
                       "Volume 6.67 SOL · rủi ro $20\n"
                       "Tự huỷ sau 4h00' nữa nếu chưa khớp (18:30 hôm nay)")
    assert buttons(m) == [("Đã khớp", "r:3:fill"), ("✏️ Sửa", "r:3:edit"), ("Huỷ", "r:3:cancel"), BINANCE]


@pytest.mark.parametrize("left, line", [
    (timedelta(hours=12), "Tự huỷ sau 12h00' nữa nếu chưa khớp (02:30 ngày mai 24/12)"),
    (timedelta(hours=9, minutes=29, seconds=40), "Tự huỷ sau 9h30' nữa nếu chưa khớp (23:59 hôm nay)"),
    (timedelta(hours=40), "Tự huỷ sau 40h00' nữa nếu chưa khớp (06:30 ngày 25/12)"),
    (timedelta(0), "Đã hết hạn chờ, bot sắp huỷ theo dõi lệnh này"), (-timedelta(minutes=5), "Đã hết hạn chờ, bot sắp huỷ theo dõi lệnh này")])
def test_how_long_an_order_still_waits(left, line):
    assert text(trade_message(trade(expires_at=CREATED + left), now=CREATED)).endswith(line)


def test_filled():
    m = trade_message(trade(**OPEN))
    assert text(m) == ("💼 LỆNH REAL · ▶️ ĐÃ KHỚP\n🟢 SOL LONG · giá khớp 181.5\n"
                       "SL 178.5 (−1.7% · −1.00R)\nTP1 188 (+3.6% · +2.17R)\nTP2 194 (+6.9% · +4.17R)\n"
                       "Volume 6.67 SOL · rủi ro $20\n"
                       'Tính theo giá chạm. Nếu lệnh trên sàn chưa khớp, bấm "Chưa khớp".')
    assert buttons(m) == [("Chưa khớp", "r:3:unfill"), ("✏️ Sửa SL/TP", "r:3:edit"), ("Đóng lệnh", "r:3:close"), BINANCE]


def test_cancelled_after_the_wait():
    m = trade_message(trade(status="CANCELLED", cancel_reason="TIMEOUT"))
    assert text(m) == ("💼 LỆNH REAL · 🚫 ĐÃ HUỶ THEO DÕI\n🟢 SOL LONG · sau 4 giờ giá chưa về 181.5\n"
                       "Nhớ huỷ lệnh chờ trên Binance.")
    assert buttons(m) == [("Thực ra đã khớp", "r:3:fill")]


def test_closed():
    m = trade_message(trade(**CLOSED))
    assert text(m) == ("💼 LỆNH REAL · 🏆 THẮNG +$42.00 (+2.10R)\n🟢 SOL LONG · chạm TP1\n\nVào 181.5\n"
                       "🎯 Đóng ở TP1 188 (+2.17R)\n\nGiữ 14h32' · đã trừ phí và funding 0.07R")
    assert buttons(m) == [("✏️ Sửa kết quả", "r:3:fix")]


# --- variants --------------------------------------------------------------------

def test_a_loss_and_a_scratch():
    assert text(trade_message(trade(**dict(CLOSED, gross_r=-1.0, net_r=-1.04)))).startswith(
        "💼 LỆNH REAL · ❌ THUA −$20.80 (−1.04R)\n🟢 SOL LONG · ")
    assert text(trade_message(trade(**dict(CLOSED, gross_r=0.04, net_r=0.0)))).startswith(
        "💼 LỆNH REAL · 🤝 HOÀ VỐN (+0.00R)\n🟢 SOL LONG · ")


def test_closed_before_the_costs_are_known():
    assert text(trade_message(trade(**dict(CLOSED, net_r=None)))) == (
        "💼 LỆNH REAL · 🏆 THẮNG +$43.33 (+2.17R)\n🟢 SOL LONG · chạm TP1\n\nVào 181.5\n"
        "🎯 Đóng ở TP1 188 (+2.17R)\n\nGiữ 14h32' · chưa trừ phí (đang tính)")


def test_a_closed_trade_says_why_and_where_each_part_went():
    tp1 = [dict(price=188.0, fraction=0.4, label="TP1", at="x")]
    moved = text(trade_message(trade(**dict(CLOSED, close_reason="STOP", exits=tp1, exit_price=181.95, gross_r=0.96, net_r=0.93))))
    assert "chạm SL đã dời\n" in moved
    assert "\n🎯 40% ở TP1 188 (+2.17R)\n🛑 60% ở SL đã dời 181.95 (+0.15R)\n\nGiữ 14h32'" in moved

    def why(**over):
        return text(trade_message(trade(**dict(CLOSED, **over)))).split("\n")[1]
    assert why(close_reason="STOP", exit_price=178.5) == "🟢 SOL LONG · chạm SL"
    assert why(close_reason="TP", exit_price=194.0) == "🟢 SOL LONG · chạm TP2"
    assert why(take_profits=[188.0]) == "🟢 SOL LONG · chạm TP"
    assert why(close_reason="USER", exit_price=185.0) == "🟢 SOL LONG · bạn chốt sớm, trước TP1"


def test_funding_received_can_outweigh_the_fees():
    assert "phí và funding +0.05R" in text(trade_message(trade(**dict(CLOSED, gross_r=1.0, net_r=1.05))))


def test_other_ways_to_be_cancelled():
    t = text(trade_message(trade(status="CANCELLED", cancel_reason="TP_BEFORE_FILL")))
    assert "giá đã chạm TP1 188 trước khi về 181.5" in t and "Nhớ huỷ lệnh chờ trên Binance." in t
    assert "Nhớ huỷ" in text(trade_message(trade(status="CANCELLED", cancel_reason="USER")))


def test_an_open_trade_reads_its_numbers_back_after_an_edit():
    t = text(trade_message(trade(**dict(OPEN, stop_loss=182.0, edits=[{"at": "x", "stop_loss": 182.0}]))))
    assert "SL 182 (+0.3% · +0.17R)\nTP1 188 (+3.6% · +2.17R)\nTP2 194 (+6.9% · +4.17R)" in t  # 1R stays the one at the fill
    market = text(trade_message(trade(**dict(OPEN, fill_source="market", fill_price=181.2))))
    assert "giá khớp 181.2" in market and "SL 178.5" in market and "Tính theo giá chạm" not in market


def test_skipped_can_still_be_entered():
    assert buttons(trade_message(trade(status="SKIPPED"))) == [("Vào lệnh", "s:57:enter")]


def test_warnings_are_shown():
    assert text(trade_message(trade(), ["TP1 chỉ được 0.50R"])).endswith("\n⚠️ TP1 chỉ được 0.50R")


def test_symbols_are_escaped():
    for status in (dict(), OPEN, CLOSED, dict(status="CANCELLED", cancel_reason="TIMEOUT"), dict(status="SKIPPED")):
        assert "<B&D" not in trade_message(trade(symbol="<B&D/USDT:USDT", **status))["text"]


def test_tiny_prices_are_never_written_as_powers():
    t = trade(entry=0.00001234, stop_loss=0.0000121, take_profits=[0.000013], qty=83333333.0)
    assert "0.00001234" in text(trade_message(t)) and "e-0" not in trade_message(t)["text"]
    assert "Volume 83333333 SOL" in text(trade_message(t))
    assert "entry 0.00001234 sl 0.0000121 tp 0.000013 risk 20" in text(edit_prompt(t, 20))


def test_every_real_message_opens_with_its_label():
    t = trade(**OPEN)
    tp1 = dict(price=188.0, fraction=0.4, label="TP1", at="x")
    messages = [trade_message(trade(**s)) for s in (dict(), OPEN, CLOSED, dict(status="CANCELLED", cancel_reason="USER"),
                                                    dict(status="SKIPPED"))]
    messages += [edit_prompt(t, 20), progress_message(t, 181.5, [tp1]), progress_message(t, 185.0, []),
                 reminder_message(t, "invalidation")]
    assert all(m["text"].startswith("💼 <b>LỆNH REAL</b> · ") and "SCANNER" not in m["text"] for m in messages)


def test_signal_buttons():
    own, link = signal_keyboard(57, "1000PEPE/USDT:USDT")["inline_keyboard"]
    assert [b["callback_data"] for b in own] == ["s:57:enter", "s:57:edit", "s:57:skip"]
    assert link == [{"text": "🔗 Mở 1000PEPE trên Binance", "url": "https://www.binance.com/en/futures/1000PEPEUSDT"}]
    assert signal_keyboard(57, "SOL/USDT:USDT", can_enter=False)["inline_keyboard"] == [
        [{"text": BINANCE[0], "url": BINANCE[1]}]]  # nobody listens to the others


def test_edit_prompt_offers_the_current_numbers_to_copy():
    sig = NS(id=57, status="ACTIVE", symbol="SOL/USDT:USDT", direction="LONG", entry=181.5, stop_loss=178.5,
             take_profits=[188.0, 194.0])
    m = edit_prompt(sig, 20)
    assert "entry 181.5 sl 178.5 tp 188,194 risk 20" in text(m) and m["reply_markup"]["force_reply"] is True
    assert "risk 35" in text(edit_prompt(trade(risk_usd=35.0), 20))
    o = text(edit_prompt(trade(**OPEN), 20))
    assert "sl 178.5 tp 188,194" in o and "risk" not in o and "khớp 181.5" in o
    assert "đóng 188" in text(edit_prompt(trade(**CLOSED), 20))
    assert "khớp 181.5" in text(edit_prompt(trade(status="CANCELLED"), 20))


def test_progress_says_what_was_taken_and_where_the_stop_goes():
    t = trade(**OPEN)
    tp1 = dict(price=188.0, fraction=0.4, label="TP1", at="x")
    assert text(progress_message(t, 181.5, [tp1])) == (
        "💼 LỆNH REAL · 🎯 CHẠM TP1\n🟢 SOL LONG · giá 188 (+2.17R)\nChốt 40% · dời SL về entry 181.5")
    assert text(progress_message(t, 185.0, [])) == "💼 LỆNH REAL · 🛡 DỜI SL\n🟢 SOL LONG · dời SL lên 185 (+1.17R)"
    second = dict(price=189.0, fraction=0.4, label="2.5R", at="x")
    assert text(progress_message(t, None, [second])) == "💼 LỆNH REAL · 🎯 CHẠM 2.5R\n🟢 SOL LONG · giá 189 (+2.50R)\nChốt 40%"
    short = trade(**dict(OPEN, direction="SHORT", initial_stop=184.5))
    assert "dời SL xuống 180" in text(progress_message(short, 180.0, []))


def test_the_early_exit_reminder_offers_to_close_or_keep():
    m = reminder_message(trade(**OPEN), "invalidation")
    assert buttons(m) == [("Đóng lệnh", "r:3:close"), ("Giữ tiếp", "r:3:keep")]


def test_what_is_read_back_after_an_immediate_fill_includes_the_size():
    t = trade(**dict(OPEN, fill_source="market", risk_usd=400.0, qty=133.333))
    assert "Volume 133 SOL · rủi ro $400" in text(trade_message(t))


def test_targets_already_taken_are_not_offered_again():
    taken = [dict(price=188.0, fraction=0.4, label="TP1", at="x")]
    t = trade(**dict(OPEN, stop_loss=181.5, exits=taken, edits=[{"at": "x", "stop_loss": 181.5}]))
    assert "sl 181.5 tp 194" in text(edit_prompt(t, 20)) and "188" not in text(edit_prompt(t, 20))
    assert "TP2 194 (+6.9% · +4.17R)" in text(trade_message(t)) and "188" not in text(trade_message(t))
    runner = trade(**dict(OPEN, take_profits=[188.0], exits=taken))
    assert "sl 178.5" in text(edit_prompt(runner, 20)) and "tp" not in text(edit_prompt(runner, 20))
    runner.edits = [{"at": "x", "stop_loss": 180.0}]
    assert "Đã chốt 40% ở TP1\nSL 178.5" in text(trade_message(runner)) and "\nTP" not in text(trade_message(runner))


def test_a_small_profit_reads_as_a_breakeven_with_its_money():
    small = trade(**dict(CLOSED, gross_r=0.36, net_r=0.3))
    assert text(trade_message(small, min_win_r=0.5)).startswith(
        "💼 LỆNH REAL · 🤝 HOÀ, lãi $6.00 (+0.30R)\n🟢 SOL LONG · ")
    assert "🏆 THẮNG +$6.00" in text(trade_message(small))


def test_a_plan_that_ends_before_the_last_target_says_so():
    """TP1 worth under 1R at the real fill: everything closes there (tp1_bank_r)."""
    from service.management import Plan

    all_at_tp1 = Plan(final=188.0).to_json()
    line = "\nChạm TP1: đóng hết, không chờ TP2"
    assert line in text(trade_message(trade(**OPEN, management=all_at_tp1)))
    assert "đóng hết" not in text(trade_message(trade(**OPEN, management=Plan(final=194.0).to_json())))
    assert "đóng hết" not in text(trade_message(trade(**OPEN, management=all_at_tp1, take_profits=[188.0])))
    # The last edit of the targets is what counts.
    edits = [{"at": "x", "exits": [], "final": 194.0}, {"at": "y", "stop_loss": 180.0}]
    assert "đóng hết" not in text(trade_message(trade(**{**OPEN, "edits": edits}, management=all_at_tp1)))
    edits = [{"at": "x", "exits": [], "final": 188.0}]
    assert line in text(trade_message(trade(**{**OPEN, "edits": edits}, management=Plan(final=194.0).to_json())))


# --- /lenh ---------------------------------------------------------------------------

def listed(*trades, prices, now=CREATED + timedelta(hours=3, minutes=5)):
    from service.real_messages import list_message

    return list_message(trades, prices, now)


def test_the_list_shows_each_trade_with_the_price_now_best_first():
    tp1 = [dict(price=188.0, fraction=0.4, label="TP1", at="x")]
    a = trade(**dict(OPEN, id=1, filled_at=CREATED))
    b = trade(**dict(OPEN, id=2, symbol="ETH/USDT:USDT", filled_at=CREATED, exits=tp1, stop_loss=181.5))
    w = trade(id=5, symbol="XRP/USDT:USDT")
    m = listed(a, w, b, prices={"SOL/USDT:USDT": 180.0, "ETH/USDT:USDT": 187.5, "XRP/USDT:USDT": 183.315})
    assert text(m) == (
        "💼 LỆNH REAL · 2 đang mở, 1 chờ khớp\nTạm tính: +$31.33 (chưa trừ phí)\nNếu mọi lệnh cùng chạm SL: −$2.67 · cả 2 đều LONG\n\n"
        "🟢 ETH LONG · 💰 +2.07R (+$41.33)\nGiá hiện tại 187.5 (+3.3%)\nVào 181.5 · đã chốt 40% ở TP1\n"
        "SL 181.5 (+0.00R) · TP2 194 (+4.17R)\nGiữ 3h05'\n\n"
        "🟢 SOL LONG · 🩸 −0.50R (−$10.00)\nGiá hiện tại 180 (−0.8%)\nVào 181.5\n"
        "SL 178.5 (−1.00R) · TP1 188 (+2.17R)\nGiữ 3h05'\n\n"
        "🟢 XRP LONG · ⏳ chờ khớp\nGiá hiện tại 183.315\nEntry chờ 181.5 (−1.0% so với giá hiện tại)\n"
        "Tự huỷ sau 0h55' nữa nếu chưa khớp (18:30 hôm nay)")
    assert buttons(m) == [("ETH", "r:2:show"), ("SOL", "r:1:show"), ("XRP", "r:5:show")]


def test_a_missing_price_is_said_and_left_out_of_the_total():
    a = trade(**dict(OPEN, id=1, filled_at=CREATED))
    b = trade(**dict(OPEN, id=2, symbol="ETH/USDT:USDT", filled_at=CREATED))
    t = text(listed(b, a, prices={"SOL/USDT:USDT": 184.5, "ETH/USDT:USDT": None}))
    assert "Tạm tính: +$20.00 (chưa trừ phí, thiếu 1 lệnh chưa có giá)" in t
    assert "🟢 ETH LONG\nGiá hiện tại: chưa lấy được\nVào 181.5" in t
    assert "Tạm tính" not in text(listed(b, prices={"ETH/USDT:USDT": None}))


def test_an_empty_and_a_very_long_list():
    assert text(listed(prices={})) == "💼 LỆNH REAL\nKhông có lệnh real nào đang mở."
    m = listed(*(trade(**dict(OPEN, id=i, symbol=f"C{i}/USDT:USDT", filled_at=CREATED)) for i in range(20)),
               prices={f"C{i}/USDT:USDT": 184.5 for i in range(20)})
    assert "20 đang mở" in text(m) and "Còn 5 lệnh nữa" in text(m) and len(text(m)) < 4096
    assert [len(row) for row in m["reply_markup"]["inline_keyboard"]] == [4, 4, 4, 3]


def test_a_short_and_a_single_target():
    s = trade(**dict(OPEN, direction="SHORT", initial_stop=184.5, stop_loss=184.5, take_profits=[175.5], filled_at=CREATED))
    t = text(listed(s, prices={"SOL/USDT:USDT": 178.5}))
    assert "🔴 SOL SHORT · 💰 +1.00R (+$20.00)" in t and "(−1.7%)" in t and "· TP 175.5 (+2.00R)" in t


def detail(t, price):
    from service.real_messages import detail_message

    return detail_message(t, price, CREATED + timedelta(hours=3, minutes=5))


def test_the_detail_of_an_open_trade():
    tp1 = [dict(price=188.0, fraction=0.4, label="TP1", at="x")]
    t = trade(**dict(OPEN, filled_at=CREATED, exits=tp1, stop_loss=181.5))
    m = detail(t, 187.5)
    assert text(m) == (
        "💼 LỆNH REAL · 📊 ĐANG MỞ\n🟢 SOL LONG · 💰 +2.07R (+$41.33)\nGiá hiện tại 187.5 (+3.3%)\nVào 181.5 · giữ 3h05'\n\n"
        "Đã chốt 40% ở TP1, còn chạy 60%\nSL 181.5 (+0.00R) · còn cách 3.2%\nTP2 194 (+4.17R) · còn cách 3.5%\n"
        "Volume 6.67 SOL · rủi ro $20")
    keys = buttons(m)
    assert [b["text"] for b in m["reply_markup"]["inline_keyboard"][-1]] == ["🧐 Review", "🔗 Mở SOL trên Binance"]
    assert [k for k in keys if k[1] != "r:3:review"] == buttons(trade_message(t))


def test_the_detail_of_a_short_shows_every_target_and_a_level_already_reached():
    s = trade(**dict(OPEN, direction="SHORT", initial_stop=184.5, stop_loss=184.5, take_profits=[175.5, 170.0], filled_at=CREATED))
    t = text(detail(s, 175.0))
    assert "SL 184.5 (−1.00R) · còn cách 5.4%" in t and "TP1 175.5 (+2.00R) · giá đã tới" in t and "TP2 170 (+3.83R) · còn cách 2.9%" in t
    assert "đã chốt" not in t.lower()
    assert "còn cách" not in text(detail(s, None)) and "chưa lấy được" in text(detail(s, None))


def test_the_detail_of_a_waiting_order():
    t = text(detail(trade(), 183.315))
    assert t.startswith("💼 LỆNH REAL\n🟢 SOL LONG · ⏳ chờ khớp\nGiá hiện tại 183.315\nEntry chờ 181.5 (−1.0% so với giá hiện tại)")
    assert "SL 178.5 (−1.7% · −1.00R)" in t and buttons(detail(trade(), None))[0] == ("Đã khớp", "r:3:fill")


def closed(**over):
    return text(trade_message(trade(**dict(CLOSED, close_reason="USER", **over)), min_win_r=0.5))


def test_closed_by_hand_in_profit_before_the_last_target():
    tp1 = [dict(price=188.0, fraction=0.4, label="TP1", at="x")]
    assert closed(exits=tp1, exit_price=187.5, gross_r=2.07, net_r=2.04) == (
        "💼 LỆNH REAL · 🏆 THẮNG +$40.80 (+2.04R)\n🟢 SOL LONG · bạn chốt sớm, trước TP2\n\nVào 181.5\n"
        "🎯 40% ở TP1 188 (+2.17R)\n✋ 60% đóng tay ở 187.5 (+2.00R)\n\nGiữ 14h32' · đã trừ phí và funding 0.03R")
    assert "\n✋ Đóng tay ở 184.5 (+1.00R)\n" in closed(exit_price=184.5, gross_r=1.0, net_r=0.97)


@pytest.mark.parametrize("over, why", [
    (dict(exit_price=184.5), "bạn chốt sớm, trước TP1"), (dict(exit_price=184.5, take_profits=[188.0]), "bạn chốt sớm, trước TP"),
    (dict(exit_price=180.0, stop_loss=178.5), "bạn cắt lỗ sớm, trước SL"), (dict(exit_price=181.5), "bạn đóng tay"),
    (dict(exit_price=178.0, stop_loss=178.5), "bạn đóng tay"), (dict(exit_price=189.0), "bạn đóng tay"),
    (dict(exit_price=181.0, exits=[dict(price=188.0, fraction=0.4, label="TP1", at="x")]), "bạn đóng phần còn lại"),
    (dict(exit_price=178.5, direction="SHORT", initial_stop=184.5, stop_loss=184.5, take_profits=[175.5]), "bạn chốt sớm, trước TP"),
])
def test_why_a_trade_closed_by_hand(over, why):
    assert closed(**over).split("\n")[1].endswith(f" · {why}")


def test_a_trade_all_out_at_its_parts_has_no_line_for_the_rest():
    tps = [dict(price=188.0, fraction=1.0, label="TP1", at="x")]
    assert text(trade_message(trade(**dict(CLOSED, exits=tps)))).count("🎯") == 1


def test_green_and_red_only_ever_mean_the_side():
    from service.telegram import _CLOSE_HEAD

    assert not {"🟢", "🔴"} & {icon for icon, _ in _CLOSE_HEAD.values()}
    short = trade(**dict(CLOSED, direction="SHORT", initial_stop=184.5, stop_loss=184.5, take_profits=[175.5], exit_price=175.5))
    assert "🟢" not in text(trade_message(short)) and "🔴 SOL SHORT" in text(trade_message(short))
