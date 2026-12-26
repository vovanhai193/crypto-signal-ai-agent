"""Rules of a real trade: the one the trader places by hand on the exchange
after a signal, followed here from the entry to the net result.

Pure functions: each takes a trade (service/real_models.py) and returns the
values to write, or raises RealTradeError with a message for the trader. They
never touch the signal, which keeps its own numbers and its own result.

  signal --skip--> SKIPPED
         --enter-> PENDING --fill--> OPEN --SL/TP/by hand--> CLOSED
                      |  ^--unfill-----'
                      '--timeout/TP first/by hand--> CANCELLED --was filled--> OPEN

Nothing here can reach an exchange: the bot learns of a fill from the price
(service/real_tracker.py) or from the trader.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace

from service.management import Plan, resolve
from service.sizing import plain_number, r_multiple, suggested_volume
from service.validate import geometry_errors
from shared.config import ConfigError, ManagementConfig
from shared.schemas import Direction

_EPS = 1e-9


class RealTradeError(Exception):
    """`message` is shown to the trader as is."""

    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Edit:
    """What the trader typed; None = not mentioned."""

    entry: float | None = None
    stop_loss: float | None = None
    take_profits: list[float] | None = None
    risk_usd: float | None = None
    fill_price: float | None = None  # what the exchange really filled at

    def is_empty(self) -> bool:
        return all(value is None for value in vars(self).values())


_SIDE_TEXT = {
    "invalid_sl_side": {"LONG": "SL phải thấp hơn {ref}.", "SHORT": "SL phải cao hơn {ref}."},
    "invalid_take_profit_side": {"LONG": "TP phải cao hơn {ref}.", "SHORT": "TP phải thấp hơn {ref}."},
}


def _check_sides(direction: str, price: float, stop: float | None, tps: list[float], what: str) -> None:
    """SL on the losing side of `price`, TPs on the winning side. `stop` None = only the TPs."""
    if stop is None:
        stop = price * (0.5 if direction == "LONG" else 2.0)  # on the right side
    errors = geometry_errors(Direction(direction), price, stop, tps)
    if errors:
        raise RealTradeError(errors[0], _SIDE_TEXT[errors[0]][direction].format(ref=f"{what} ({plain_number(price)})"))


def _check_typo(name: str, value: float, base: float, what: str, limit_pct: float) -> None:
    if abs(value - base) / base * 100 > limit_pct:
        raise RealTradeError("too_far_from_price",
                             f"{name} {plain_number(value)} cách {what} ({plain_number(base)}) hơn {limit_pct:g}%. "
                             "Bạn kiểm tra lại số nhé.")


def _check_distance(edit: Edit, price: float, cfg) -> None:
    typed = [("Entry", edit.entry, cfg.real.max_edit_distance_pct),
             ("SL", edit.stop_loss, cfg.real.max_edit_distance_pct)]
    typed += [("TP", tp, cfg.real.max_tp_distance_pct) for tp in edit.take_profits or []]
    for name, value, limit in typed:
        if value is not None:
            _check_typo(name, value, price, "giá hiện tại", limit)


def _wrong_state(message: str) -> RealTradeError:
    return RealTradeError("wrong_state", message)


def _nearest_first(direction: str, tps: list[float]) -> list[float]:
    return sorted(tps, reverse=direction == "SHORT")


def _method(cfg, name: str):
    try:
        return cfg.resolve_method(name)
    except ConfigError:
        return None  # removed from config since the signal


def _rules(cfg, name: str) -> ManagementConfig:
    method = _method(cfg, name)
    return method.management if method else ManagementConfig()


def _marketable(direction: str, entry: float, price: float) -> bool:
    """A limit order at `entry` would fill at once."""
    return price <= entry if direction == "LONG" else price >= entry


def _copy_of(signal, now: datetime) -> dict:
    return dict(signal_id=signal.id, symbol=signal.symbol, direction=signal.direction, method=signal.method,
                ltf=signal.ltf, entry=signal.entry, stop_loss=signal.stop_loss,
                take_profits=list(signal.take_profits), created_at=now)


def with_values(trade, values: dict) -> SimpleNamespace:
    """`trade` as it will be once `values` are written."""
    now = trade if isinstance(trade, dict) else {k: v for k, v in vars(trade).items() if not k.startswith("_")}
    return SimpleNamespace(**{**now, **values})


# ---------------------------------------------------------------- entering

def new_trade(signal, edit: Edit, price: float, cfg, now: datetime) -> dict:
    if signal.status != "ACTIVE":
        raise RealTradeError("signal_closed", "Tín hiệu này đã đóng, không vào lệnh được nữa.")
    _check_distance(edit, price, cfg)
    v = _copy_of(signal, now)
    v["risk_usd"] = cfg.risk.risk_per_trade_usd
    method = _method(cfg, signal.method)
    hours = method.real_pending_hours if method else cfg.real.pending_hours
    v.update(status="PENDING", expires_at=now + timedelta(hours=hours), fill_scan_from=now)
    return _set_order(v, edit, price, cfg, signal, now, entry_changed=True)


def _set_order(order: dict, edit: Edit, price: float, cfg, signal, now: datetime, entry_changed: bool) -> dict:
    """`order` (a waiting trade) with the edit applied; filled when the
    trader says so, or when the entry is already at or through the market."""
    v = dict(order)
    for key in ("entry", "stop_loss", "risk_usd"):
        if getattr(edit, key) is not None:
            v[key] = getattr(edit, key)
    if edit.take_profits is not None:
        v["take_profits"] = _nearest_first(v["direction"], edit.take_profits)
    _check_sides(v["direction"], v["entry"], v["stop_loss"], v["take_profits"], "entry")
    v["qty"] = suggested_volume(v["entry"], v["stop_loss"], v["risk_usd"])
    if edit.fill_price is not None:
        fill = (edit.fill_price, "user")
    elif entry_changed and _marketable(v["direction"], v["entry"], price):
        fill = (price, "market")
    else:
        return v
    return {**v, **confirm_fill(with_values(v, {}), fill[0], now, fill[1], cfg, signal)}


def skipped(signal, now: datetime) -> dict:
    return {**_copy_of(signal, now), "status": "SKIPPED", "risk_usd": 0.0, "qty": 0.0}


def cancel(trade, reason: str, now: datetime) -> dict:
    if trade.status != "PENDING":
        raise _wrong_state("Lệnh này không còn ở trạng thái chờ khớp.")
    return dict(status="CANCELLED", cancel_reason=reason, closed_at=now)


# ----------------------------------------------------------------- filling

def confirm_fill(trade, price: float, at: datetime, source: str, cfg, signal) -> dict:
    """The one way a trade becomes OPEN, whoever noticed the fill (`source`).
    On an OPEN trade: corrects the price, keeping its time and first stop."""
    if trade.status not in ("PENDING", "CANCELLED", "OPEN"):
        raise _wrong_state("Lệnh này không ở trạng thái chờ khớp hoặc đang mở.")
    correcting = trade.status == "OPEN"
    stop = trade.initial_stop if correcting else trade.stop_loss
    if source == "user":  # against the entry: the market may have moved far since
        _check_typo("Giá khớp", price, trade.entry, "entry", cfg.real.max_edit_distance_pct)
    _check_sides(trade.direction, price, stop, list(trade.take_profits), "giá khớp")
    level = signal.invalidation_level
    if level is not None and not min(price, stop) < level < max(price, stop):
        level = None
    plan = resolve(trade.direction, price, stop, list(trade.take_profits), _rules(cfg, trade.method), level)
    values = dict(fill_price=price, fill_source=source, management=plan.to_json())
    if correcting:
        if trade.fill_source == "market":
            values["fill_source"] = "market"  # still what it was, and paid for
        if trade.exits or any("exits" in e for e in trade.edits):
            # What was already taken stays as it was: a new plan could take
            # another share at TP1 (tp1_bank_r), or all of it. And after an
            # edit, take_profits are no longer the ones in force at the fill.
            del values["management"]
        return values
    return dict(values, status="OPEN", filled_at=at, initial_stop=stop, edits=[], exits=[], partials_hit=0,
                notified={}, cancel_reason=None, closed_at=None)


def unfill(trade, now: datetime) -> dict:
    """The price touched the entry but the exchange did not fill: wait again,
    until the same deadline, for a touch from now on. Also after a close: a
    price that only touched the entry may have run to the TP without us."""
    if trade.status not in ("OPEN", "CLOSED"):
        raise _wrong_state("Lệnh này không ở trạng thái đang mở.")
    return dict(status="PENDING", fill_scan_from=now, filled_at=None, fill_price=None, fill_source=None,
                stop_loss=trade.initial_stop, initial_stop=None, management=None, edits=[], exits=[], partials_hit=0,
                mfe_r=None, mae_r=None, notified={}, closed_at=None, exit_price=None, close_reason=None, gross_r=None,
                fee_r=None, funding_r=None, net_r=None)


# ----------------------------------------------------------------- editing

def _is_one_of(price: float, levels) -> bool:
    return any(abs(price - level) <= 1e-7 * level for level in levels)


def open_targets(trade) -> list[float]:
    """The TPs not taken yet."""
    taken = [e["price"] for e in trade.exits]
    return [tp for tp in trade.take_profits if not _is_one_of(tp, taken)]


def final_target(trade) -> float | None:
    """Where the plan in force closes what is left; None: a runner without one."""
    for edit in reversed(trade.edits):
        if "exits" in edit:
            return edit["final"]
    return plan_of(trade).final if trade.management else trade.take_profits[-1]


def _retargeted(trade, typed: list[float], price: float) -> list[float] | None:
    """The full TP list after an edit: the ones already taken, then the new
    ones. None when nothing new was typed: the numbers offered for copying come
    back with an edit of the SL, and must not schedule a taken TP again."""
    taken = [e["price"] for e in trade.exits]
    new = _nearest_first(trade.direction, [tp for tp in typed if not _is_one_of(tp, taken)])
    if not new or new == _nearest_first(trade.direction, open_targets(trade)):
        return None
    _check_sides(trade.direction, price, None, new, "giá hiện tại")
    done = [tp for tp in trade.take_profits if _is_one_of(tp, taken)]
    tps = [*done, *new]
    # A target nearer than one already taken starts a plan of its own.
    return tps if tps == _nearest_first(trade.direction, tps) else new


def _exits_from_now(trade, tps: list[float], price: float, cfg) -> dict:
    """The method's plan for these targets, less what was already taken, in
    fractions of what is still open. An exit the price has passed leaves its
    part to run on to the next one."""
    plan = resolve(trade.direction, trade.fill_price, trade.initial_stop, tps, _rules(cfg, trade.method))
    taken = [e["price"] for e in trade.exits]
    left = [e for e in plan.exits if not _is_one_of(e.price, taken)]
    still_open = 1.0 - sum(e.fraction for e in plan.exits if e not in left)
    # A plan that ends at a target already taken (TP1 worth under tp1_bank_r):
    # what is still open goes to the last one.
    final = tps[-1] if plan.final is not None and _is_one_of(plan.final, taken) else plan.final
    return {"exits": [[e.price, e.fraction / still_open, e.label] for e in left
                      if not _marketable(trade.direction, price, e.price)], "final": final}


def edit_trade(trade, edit: Edit, price: float, cfg, signal, now: datetime) -> dict:
    if edit.is_empty():
        raise RealTradeError("nothing_to_change", "Chưa thấy số nào để sửa.")
    _check_distance(edit, price, cfg)
    if trade.status == "PENDING":
        order = dict(entry=trade.entry, stop_loss=trade.stop_loss, take_profits=list(trade.take_profits),
                     risk_usd=trade.risk_usd, direction=trade.direction, method=trade.method, status="PENDING")
        moved = edit.entry is not None and edit.entry != trade.entry
        values = _set_order(order, edit, price, cfg, signal, now, entry_changed=moved)
        if values["status"] == "PENDING":
            if moved:
                values["fill_scan_from"] = now
            # A new TP1 is not reached by prices from before it was set.
            nearest = _nearest_first(trade.direction, list(trade.take_profits))[0]
            if _nearest_first(trade.direction, values["take_profits"])[0] != nearest:
                values["target_scan_from"] = now
        return {k: v for k, v in values.items() if k not in ("direction", "method")}
    if trade.status != "OPEN":
        raise _wrong_state("Lệnh này đã kết thúc, không sửa được nữa.")
    if edit.entry is not None:
        raise _wrong_state("Lệnh đã khớp nên không sửa được entry. Sửa giá khớp thì gõ: khớp 181.6")
    values: dict = {}
    if edit.fill_price is not None:
        values = confirm_fill(trade, edit.fill_price, now, "user", cfg, signal)
        trade = with_values(trade, values)
    if edit.risk_usd is not None:  # the size only: R does not depend on it
        values.update(risk_usd=edit.risk_usd, qty=suggested_volume(trade.entry, trade.initial_stop, edit.risk_usd))
    change: dict = {}
    if edit.stop_loss is not None:
        _check_sides(trade.direction, price, edit.stop_loss, [], "giá hiện tại")
        values["stop_loss"] = change["stop_loss"] = edit.stop_loss
    if edit.take_profits is not None:
        tps = _retargeted(trade, edit.take_profits, price)
        if tps is not None:
            values["take_profits"] = tps
            change.update(_exits_from_now(trade, tps, price, cfg))
    if change:
        values["edits"] = [*trade.edits, {"at": now.isoformat(), **change}]
    return values


# ------------------------------------------------------------------ ending

def close(trade, exit_price: float, reason: str, at: datetime, cfg=None) -> dict:
    """What is still open closed at `exit_price`. On a CLOSED trade: corrects
    that price. The costs are worked out again afterwards. `cfg`: given when
    the trader typed the price, to catch a typo."""
    if trade.status not in ("OPEN", "CLOSED"):
        raise _wrong_state("Lệnh này chưa khớp nên không có gì để đóng.")
    if cfg is not None:
        _check_typo("Giá đóng", exit_price, trade.fill_price, "giá khớp", cfg.real.max_tp_distance_pct)
    exits = list(trade.exits)
    if exits and 1.0 - sum(e["fraction"] for e in exits) <= _EPS:
        exits.pop()  # all out by partial exits: the last one is what gets corrected
    rest = 1.0 - sum(e["fraction"] for e in exits)

    def r(level: float) -> float:
        return r_multiple(trade.direction, trade.fill_price, trade.initial_stop, level)

    gross = sum(e["fraction"] * r(e["price"]) for e in exits) + rest * r(exit_price)
    return dict(status="CLOSED", exit_price=exit_price, close_reason=reason, gross_r=gross, exits=exits,
                partials_hit=len(exits), closed_at=trade.closed_at if trade.status == "CLOSED" else at,
                fee_r=None, funding_r=None, net_r=None)


def warnings(trade, cfg) -> list[str]:
    """Worth telling the trader, never a reason to refuse."""
    method = _method(cfg, trade.method)
    first, later = (method.min_rr, method.min_rr_tp2) if method else (cfg.risk.min_rr, cfg.risk.min_rr_tp2)
    base = trade.fill_price if trade.fill_price is not None else trade.entry
    stop = trade.initial_stop if trade.initial_stop is not None else trade.stop_loss
    out = []
    for i, tp in enumerate(trade.take_profits):
        r, floor = r_multiple(trade.direction, base, stop, tp), first if i == 0 else later
        if r is not None and r < floor - _EPS:
            name = f"TP{i + 1}" if len(trade.take_profits) > 1 else "TP"
            out.append(f"{name} chỉ được {r:.2f}R, thường cần ít nhất {floor:g}R")
    return out


def plan_of(trade) -> Plan:
    return Plan.from_json(trade.management)
