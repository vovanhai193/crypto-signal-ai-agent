import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from service.management import Plan
from service.real_trades import (
    Edit, RealTradeError, cancel, close, confirm_fill, edit_trade, new_trade, skipped, unfill, warnings,
)
from shared.config import load_config

NOW = datetime(2026, 12, 23, 10, 0, 30, tzinfo=timezone.utc)
def _three_steps(cfg):
    """trend-pullback with the plan it had until 2026-12-26 (40% at TP1, 40% at
    2.5R, a trailing runner): trades opened then still follow it."""
    cfg = cfg.model_copy(deep=True)
    m = cfg.method.methods["trend-pullback"]
    m.management = m.management.model_copy(update=dict(
        partials_two_tp=[("tp1", 0.4), (2.5, 0.4)], partials_one_tp=[("tp", 0.7)], one_tp_runner=True, tp1_bank_r=None))
    return cfg


LIVE = load_config()
CFG = _three_steps(LIVE)


def signal(**over):
    base = dict(id=57, status="ACTIVE", symbol="SOL/USDT:USDT", direction="LONG", method="trend-pullback", ltf="1h",
                entry=100.0, stop_loss=98.0, take_profits=[104.0, 108.0], invalidation_level=None)
    base.update(over)
    return NS(**base)


SHORT = dict(direction="SHORT", stop_loss=102.0, take_profits=[96.0, 92.0])
BLANK = dict(filled_at=None, fill_price=None, fill_source=None, initial_stop=None, management=None, edits=[], exits=[],
             partials_hit=0, closed_at=None, gross_r=None, notified={}, cancel_reason=None, close_reason=None,
             exit_price=None)


def trade(values, **over):
    """What the store would hand back after writing `values`."""
    return NS(**{**BLANK, "id": 1, "version": 1, **values, **over})


def after(t, values):
    return NS(**{**vars(t), **values})


def pending(sig=None, price=101.0, edit=Edit()):
    return trade(new_trade(sig or signal(), edit, price, CFG, NOW))


def opened(sig=None, price=100.0):
    sig = sig or signal()
    wait = 101.0 if sig.direction == "LONG" else 99.0
    t = pending(sig, wait)
    return after(t, confirm_fill(t, price, NOW, "candle", CFG, sig))


def code(fn, *a):
    with pytest.raises(RealTradeError) as e:
        fn(*a)
    assert e.value.message  # always something to show the trader
    return e.value.code


# --- entering ------------------------------------------------------------------

def test_enter_copies_the_signal_and_waits():
    v = new_trade(signal(), Edit(), 101, CFG, NOW)
    assert v["status"] == "PENDING" and v["signal_id"] == 57
    assert (v["entry"], v["stop_loss"], v["take_profits"]) == (100.0, 98.0, [104.0, 108.0])
    assert v["risk_usd"] == 20 and v["qty"] == 10
    assert v["expires_at"] == NOW + timedelta(hours=4) and v["fill_scan_from"] == NOW


@pytest.mark.parametrize("method", ["liquidity-sweep", "breakout-volume"])
def test_fast_methods_wait_one_hour(method):
    assert new_trade(signal(method=method), Edit(), 101, CFG, NOW)["expires_at"] == NOW + timedelta(hours=1)


def test_enter_with_the_traders_numbers():
    v = new_trade(signal(), Edit(entry=99, stop_loss=97, take_profits=[109, 103], risk_usd=40), 101, CFG, NOW)
    assert (v["entry"], v["stop_loss"], v["take_profits"], v["qty"]) == (99, 97, [103, 109], 20)


def test_enter_at_a_better_market_price_fills_now():
    v = new_trade(signal(), Edit(), 99.5, CFG, NOW)
    assert (v["status"], v["fill_price"], v["fill_source"], v["filled_at"]) == ("OPEN", 99.5, "market", NOW)
    s = new_trade(signal(**SHORT), Edit(), 100.5, CFG, NOW)
    assert (s["status"], s["fill_price"]) == ("OPEN", 100.5)
    assert new_trade(signal(**SHORT), Edit(), 99.5, CFG, NOW)["status"] == "PENDING"


def test_enter_with_a_known_fill_price():
    v = new_trade(signal(), Edit(fill_price=100.2), 101, CFG, NOW)
    assert (v["status"], v["fill_price"], v["fill_source"]) == ("OPEN", 100.2, "user")


def test_price_already_past_the_stop_is_refused():
    assert code(new_trade, signal(), Edit(), 97.9, CFG, NOW) == "invalid_sl_side"


def test_a_closed_signal_cannot_be_entered():
    assert code(new_trade, signal(status="CLOSED_WIN"), Edit(), 101, CFG, NOW) == "signal_closed"


def test_wrong_sides_and_typos_are_refused():
    assert code(new_trade, signal(), Edit(stop_loss=100.5), 101, CFG, NOW) == "invalid_sl_side"
    assert code(new_trade, signal(), Edit(take_profits=[99.0]), 101, CFG, NOW) == "invalid_take_profit_side"
    assert code(new_trade, signal(), Edit(stop_loss=80.0), 101, CFG, NOW) == "too_far_from_price"
    assert code(new_trade, signal(), Edit(entry=10.0), 101, CFG, NOW) == "too_far_from_price"
    assert code(new_trade, signal(), Edit(take_profits=[1040.0]), 101, CFG, NOW) == "too_far_from_price"
    assert new_trade(signal(), Edit(take_profits=[141.0]), 101, CFG, NOW)["take_profits"] == [141.0]  # 40%: fine


def test_the_signals_own_far_levels_are_never_called_a_typo():
    v = new_trade(signal(stop_loss=80.0, take_profits=[170.0]), Edit(), 101, CFG, NOW)
    assert v["stop_loss"] == 80.0


def test_skipping_keeps_a_row_with_the_signals_numbers():
    v = skipped(signal(), NOW)
    assert (v["status"], v["signal_id"], v["entry"]) == ("SKIPPED", 57, 100.0)


# --- filling -------------------------------------------------------------------

def test_the_plan_is_made_from_the_real_fill():
    t = opened(price=99.0)
    plan = Plan.from_json(t.management)
    assert t.status == "OPEN" and t.initial_stop == 98.0
    # 1R is 1 now (99 - 98): 2.5R comes before TP1.
    assert [(e.label, e.fraction, e.price) for e in plan.exits] == [("2.5R", 0.4, 101.5), ("TP1", 0.4, 104.0)]


def test_a_fill_on_the_wrong_side_of_the_stop_is_refused():
    assert code(confirm_fill, pending(), 97.0, NOW, "user", CFG, signal()) == "invalid_sl_side"


def test_a_cancelled_trade_can_turn_out_filled():
    t = pending()
    t = after(t, cancel(t, "TIMEOUT", NOW))
    assert (t.status, t.cancel_reason) == ("CANCELLED", "TIMEOUT")
    t = after(t, confirm_fill(t, 100.0, NOW, "user", CFG, signal()))
    assert (t.status, t.cancel_reason) == ("OPEN", None)


def test_correcting_the_fill_price_keeps_its_time_and_the_stop():
    t = opened()
    later = NOW + timedelta(hours=1)
    v = confirm_fill(t, 100.4, later, "user", CFG, signal())
    t = after(t, v)
    assert (t.fill_price, t.filled_at, t.initial_stop) == (100.4, NOW, 98.0)


def test_unfill_waits_again_until_the_old_deadline():
    t = opened()
    later = NOW + timedelta(minutes=30)
    u = after(t, unfill(t, later))
    assert (u.status, u.fill_price, u.management, u.fill_scan_from) == ("PENDING", None, None, later)
    assert u.expires_at == t.expires_at


def test_the_invalidation_level_only_counts_between_stop_and_entry():
    sweep = signal(method="liquidity-sweep", invalidation_level=99.0)
    assert Plan.from_json(opened(sweep).management).invalidation_level == 99.0
    t = pending(sweep, edit=Edit(stop_loss=99.2))
    v = confirm_fill(t, 100.0, NOW, "candle", CFG, sweep)
    assert Plan.from_json(v["management"]).invalidation_level is None


# --- editing -------------------------------------------------------------------

def test_editing_a_waiting_order_resizes_it_and_restarts_the_scan():
    t = pending()
    later = NOW + timedelta(minutes=10)
    e = after(t, edit_trade(t, Edit(entry=99.0), 101, CFG, signal(), later))
    assert (e.entry, e.qty, e.fill_scan_from, e.expires_at) == (99.0, 20.0, later, t.expires_at)
    e = after(t, edit_trade(t, Edit(stop_loss=96.0), 101, CFG, signal(), later))
    assert (e.qty, e.fill_scan_from) == (5.0, NOW)  # entry untouched: a touch since then still counts


def test_moving_the_entry_through_the_market_fills_at_market():
    t = pending()
    e = after(t, edit_trade(t, Edit(entry=101.5), 101, CFG, signal(), NOW))
    assert (e.status, e.fill_price, e.fill_source) == ("OPEN", 101, "market")


def test_one_r_is_fixed_at_the_fill_stop():
    t = opened()
    t = after(t, edit_trade(t, Edit(stop_loss=101.0), 103, CFG, signal(), NOW))
    assert (t.stop_loss, t.initial_stop) == (101.0, 98.0)
    assert t.edits == [{"at": NOW.isoformat(), "stop_loss": 101.0}]
    assert close(t, 104.0, "USER", NOW)["gross_r"] == pytest.approx(2.0)


def test_open_stop_may_lock_profit_but_not_cross_price():
    t = opened()
    assert edit_trade(t, Edit(stop_loss=101.0), 103, CFG, signal(), NOW)["stop_loss"] == 101.0
    assert code(edit_trade, t, Edit(stop_loss=103.5), 103, CFG, signal(), NOW) == "invalid_sl_side"
    assert code(edit_trade, t, Edit(take_profits=[102.0]), 103, CFG, signal(), NOW) == "invalid_take_profit_side"
    s = opened(signal(**SHORT))
    assert edit_trade(s, Edit(stop_loss=99.0), 97, CFG, signal(**SHORT), NOW)["stop_loss"] == 99.0
    assert code(edit_trade, s, Edit(stop_loss=96.5), 97, CFG, signal(**SHORT), NOW) == "invalid_sl_side"


def test_new_targets_split_what_is_still_open_by_the_methods_rules():
    t = opened()
    [edit] = edit_trade(t, Edit(take_profits=[104.0, 112.0]), 101, CFG, signal(), NOW)["edits"]
    assert edit["exits"] == [[104.0, 0.4, "TP1"], [105.0, 0.4, "2.5R"]] and edit["final"] == 112.0
    # Price already beyond 2.5R: that exit is gone, its part runs on to the target.
    [edit] = edit_trade(t, Edit(take_profits=[106.0, 112.0]), 105.5, CFG, signal(), NOW)["edits"]
    assert edit["exits"] == [[106.0, 0.4, "TP1"]] and edit["final"] == 112.0


def test_the_entry_is_fixed_once_filled():
    assert code(edit_trade, opened(), Edit(entry=99.0), 101, CFG, signal(), NOW) == "wrong_state"


def test_a_mistyped_risk_can_be_corrected_after_the_fill():
    """Orders often fill at once; it changes the size, never the R."""
    t = trade(new_trade(signal(), Edit(risk_usd=400), 100, CFG, NOW))
    v = edit_trade(t, Edit(risk_usd=40), 100.5, CFG, signal(), NOW)
    assert v == {"risk_usd": 40, "qty": 20}


def test_nothing_or_finished_trades_cannot_be_edited():
    assert code(edit_trade, pending(), Edit(), 101, CFG, signal(), NOW) == "nothing_to_change"
    assert code(edit_trade, trade(skipped(signal(), NOW)), Edit(entry=99.0), 101, CFG, signal(), NOW) == "wrong_state"


def test_edits_do_not_touch_the_signal():
    sig = signal()
    before = copy.deepcopy(vars(sig))
    t = pending(sig)
    edit_trade(t, Edit(entry=99.0, stop_loss=97.0, take_profits=[103.0]), 101, CFG, sig, NOW)
    t = opened(sig)
    edit_trade(t, Edit(stop_loss=99.0, take_profits=[107.0]), 101, CFG, sig, NOW)
    assert vars(sig) == before


def test_an_edit_leaves_the_stored_lists_alone():
    t = opened()
    edit_trade(t, Edit(stop_loss=99.0), 101, CFG, signal(), NOW)
    assert t.edits == []


# --- ending --------------------------------------------------------------------

def test_only_a_waiting_order_can_be_cancelled_and_only_an_open_one_unfilled():
    assert code(cancel, opened(), "USER", NOW) == "wrong_state"
    assert code(unfill, pending(), NOW) == "wrong_state"
    assert code(close, pending(), 100.0, "USER", NOW) == "wrong_state"


BANKED = [{"price": 104.0, "fraction": 0.4, "at": NOW.isoformat(), "label": "TP1"}]


def test_close_counts_banked_parts():
    v = close(after(opened(), dict(exits=BANKED)), 100.0, "USER", NOW)
    assert (v["status"], v["close_reason"], v["exit_price"]) == ("CLOSED", "USER", 100.0)
    assert v["gross_r"] == pytest.approx(0.8) and v["net_r"] is None


def test_correcting_a_closed_result_keeps_its_time_and_clears_the_costs():
    t = after(opened(), dict(exits=BANKED))
    t = after(t, close(t, 100.0, "STOP", NOW))
    t.fee_r = t.funding_r = t.net_r = 0.1
    v = close(t, 102.0, "USER", NOW + timedelta(hours=2))
    assert v["gross_r"] == pytest.approx(0.8 + 0.6) and v["closed_at"] == NOW
    assert (v["fee_r"], v["funding_r"], v["net_r"]) == (None, None, None)


def test_correcting_a_trade_closed_wholly_by_partials_reprices_the_last_one():
    full = BANKED + [{"price": 105.0, "fraction": 0.6, "at": NOW.isoformat(), "label": "2.5R"}]
    t = after(opened(), dict(exits=full, status="CLOSED", closed_at=NOW))
    v = close(t, 106.0, "USER", NOW)
    assert v["gross_r"] == pytest.approx(0.4 * 2 + 0.6 * 3) and v["exits"] == BANKED


def test_low_reward_warns_but_is_allowed():
    t = pending(edit=Edit(take_profits=[101.5]))
    assert any("0.75R" in w for w in warnings(t, CFG))
    assert warnings(pending(edit=Edit(take_profits=[104.0])), CFG) == []


def test_a_method_removed_from_config_still_works():
    t = opened(signal(method="gone"))
    assert t.status == "OPEN"


def test_a_wrongly_recorded_win_can_be_unfilled():
    """The price only touched the entry, never filled on the exchange, and ran to TP."""
    t = opened()
    t = after(t, close(t, 104.0, "TP", NOW))
    u = after(t, unfill(t, NOW))
    assert (u.status, u.gross_r, u.closed_at, u.exit_price, u.close_reason) == ("PENDING", None, None, None, None)


def test_a_typed_fill_or_exit_price_far_off_is_a_typo():
    t = opened()
    assert code(confirm_fill, t, 60.0, NOW, "user", CFG, signal()) == "too_far_from_price"
    assert code(confirm_fill, pending(), 118.0, NOW, "user", CFG, signal()) == "too_far_from_price"
    assert code(close, t, 1040.0, "USER", NOW, CFG) == "too_far_from_price"
    assert close(t, 140.0, "USER", NOW, CFG)["gross_r"] == pytest.approx(20)


def test_correcting_the_fill_after_new_targets_keeps_the_original_exits():
    """The path is scored again from the fill: exits already taken must not move."""
    t = opened()
    t = after(t, edit_trade(t, Edit(take_profits=[106.0, 112.0]), 101, CFG, signal(), NOW))
    before = t.management
    assert "management" not in confirm_fill(t, 100.2, NOW, "user", CFG, signal())
    assert t.management == before


def test_tiny_prices_are_written_out_in_errors():
    pepe = signal(entry=0.00001234, stop_loss=0.000012, take_profits=[0.000013])
    with pytest.raises(RealTradeError) as e:
        new_trade(pepe, Edit(stop_loss=0.0000125), 0.0000124, CFG, NOW)
    assert "0.00001234" in e.value.message


def test_correcting_a_market_fill_keeps_it_a_market_fill():
    """Its fee is the taker one, whatever the exact price was."""
    t = trade(new_trade(signal(), Edit(), 99.5, CFG, NOW))
    assert confirm_fill(t, 99.6, NOW, "user", CFG, signal())["fill_source"] == "market"


TP1_TAKEN = [{"price": 104.0, "fraction": 0.4, "at": NOW.isoformat(), "label": "TP1"}]


@pytest.mark.parametrize("tps", [[104.0, 108.0], [108.0], [104.0]])
@pytest.mark.parametrize("price", [103, 105])
def test_targets_sent_back_unchanged_change_nothing(tps, price):
    t = after(opened(), dict(exits=TP1_TAKEN, partials_hit=1, stop_loss=100.0))
    v = edit_trade(t, Edit(stop_loss=101.0, take_profits=tps), price, CFG, signal(), NOW)
    assert v["edits"] == [{"at": NOW.isoformat(), "stop_loss": 101.0}] and "take_profits" not in v
    assert edit_trade(t, Edit(take_profits=tps), price, CFG, signal(), NOW) == {}


@pytest.mark.parametrize("tps", [[104.0, 112.0], [112.0]])
def test_a_new_last_target_keeps_the_rest_of_the_plan(tps):
    t = after(opened(), dict(exits=TP1_TAKEN, partials_hit=1))
    v = edit_trade(t, Edit(take_profits=tps), 103, CFG, signal(), NOW)
    [edit] = v["edits"]
    # 40% of the whole at 2.5R as planned = two thirds of the 60% still open.
    assert [(p, pytest.approx(f), label) for p, f, label in edit["exits"]] == [(105.0, 0.4 / 0.6, "2.5R")]
    assert edit["final"] == 112.0 and v["take_profits"] == [104.0, 112.0]


def test_tp1_banks_1r_at_the_real_fill():
    plan = Plan.from_json(after(pending(), confirm_fill(pending(), 100.0, NOW, "user", LIVE, signal())).management)
    assert [(e.label, e.fraction) for e in plan.exits] == [("TP1", 0.5)] and plan.final == 108.0
    # A worse fill: TP1 is 0.6R away now, too near to bank 1R, so all of it closes there.
    sig = signal(take_profits=[102.2, 108.0])
    t = pending(sig, edit=Edit(take_profits=[102.2, 108.0]))
    plan = Plan.from_json(confirm_fill(t, 100.6, NOW, "user", LIVE, sig)["management"])
    assert plan.exits == () and plan.final == 102.2


def test_new_targets_after_a_tp1_worth_under_1r_go_to_the_new_one():
    """The new plan would end at TP1, which is taken: the rest runs on."""
    taken = [{"price": 101.5, "fraction": 0.4, "at": NOW.isoformat(), "label": "TP1"}]
    t = after(opened(signal(take_profits=[101.5, 108.0])), dict(exits=taken, partials_hit=1))
    [edit] = edit_trade(t, Edit(take_profits=[110.0]), 103, LIVE, signal(), NOW)["edits"]
    assert edit["exits"] == [] and edit["final"] == 110.0


def test_a_target_nearer_than_the_one_taken():
    t = after(opened(), dict(exits=TP1_TAKEN, partials_hit=1))
    [edit] = edit_trade(t, Edit(take_profits=[102.0]), 101, CFG, signal(), NOW)["edits"]
    assert edit["exits"] == [[102.0, 0.7, "TP"]] and edit["final"] is None


def test_correcting_the_fill_after_tp1_keeps_what_was_taken():
    """The share at TP1 follows from the fill; what is already closed does not."""
    t = pending(signal(take_profits=[103.0, 108.0]))
    t = after(t, confirm_fill(t, 100.0, NOW, "user", LIVE, signal()))
    taken = [{"price": 103.0, "fraction": 0.67, "at": NOW.isoformat(), "label": "TP1"}]
    for price in (100.2, 100.6):  # 100.6: TP1 is worth under 1R, a new plan would close all of it there
        v = confirm_fill(after(t, dict(exits=taken, partials_hit=1)), price, NOW, "user", LIVE, signal())
        assert v["fill_price"] == price and "management" not in v
    assert "management" in confirm_fill(t, 100.2, NOW, "user", LIVE, signal())  # nothing taken yet: a new plan


# --- a method without a target (breakout-volume, 2026-12-27) --------------------

def test_a_runner_without_target_ends_at_a_tp_the_trader_types():
    sig = signal(method="breakout-volume", take_profits=[104.0])
    t = opened(sig)
    plan = Plan.from_json(t.management)
    assert plan.final is None and plan.trail_distance == pytest.approx(3.0)  # 1.5 x the 2.0 of risk
    edited = edit_trade(t, Edit(take_profits=(106.0,)), 101.0, CFG, sig, NOW)
    assert edited["edits"][-1]["exits"] == [] and edited["edits"][-1]["final"] == 106.0
    before = pending(sig, edit=Edit(take_profits=(107.0,)))
    filled = Plan.from_json(confirm_fill(before, 100.0, NOW, "candle", CFG, sig)["management"])
    assert filled.final == 107.0 and filled.trail_distance == pytest.approx(3.0)


def test_a_waiting_trade_already_says_it_has_no_target():
    """The trader sets the orders from this message: no TP order at the mark."""
    import re

    from service.real_messages import trade_message

    def text(t):
        shown = NS(**{**vars(t), "last_price": None, "price_at": None, "net_r": None, "telegram_message_id": None})
        return re.sub("<[^>]+>", "", trade_message(shown)["text"])

    sig = signal(method="wave-pullback", take_profits=[106.0])
    waiting = pending(sig)
    assert "Mốc 106" in text(waiting) and "\nTP " not in text(waiting)
    assert "Không đặt TP" in text(waiting) and "Đạt +1.5R thì SL lên +0.5R" in text(waiting)
    moved = after(waiting, edit_trade(waiting, Edit(entry=99.0), 101.0, LIVE, sig, NOW))
    assert moved.status == "PENDING" and "Đạt +1.5R thì SL lên +0.5R" in text(moved)
    typed = after(waiting, edit_trade(waiting, Edit(take_profits=(105.0,)), 101.0, LIVE, sig, NOW))
    assert "TP 105" in text(typed) and "Mốc" not in text(typed) and "Không đặt TP" not in text(typed)
    back = after(typed, edit_trade(typed, Edit(take_profits=(106.0,)), 101.0, LIVE, sig, NOW))
    assert "Mốc 106" in text(back)
    filled = after(waiting, confirm_fill(waiting, 100.0, NOW, "candle", LIVE, sig))
    assert "Mốc 106" in text(after(filled, unfill(filled, NOW)))
    # a method with a target waits as before
    assert pending().management is None and "TP2 108" in text(pending())
