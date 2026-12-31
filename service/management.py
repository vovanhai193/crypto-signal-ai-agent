"""Trade management: what happens to a position between entry and exit.

A plan is resolved ONCE, when the signal is stored (absolute prices, stored as
JSON on the record), from the method's `management` config
(shared/config.py::ManagementConfig) and the signal's own entry/SL/TPs. Changing
the config later does not re-score open trades. Records stored before plans
existed (management = NULL) resolve with the legacy config, the rules they
were sent under.

One scoring core, `walk_r`, in R units (1R = |entry − SL|, positive = profit),
shared by service/tracker.py and the replays in scripts/research/, so a replay
and the live tracker can never score the same path differently.

Rules inside one bar (order unknown, so conservative):
- the stop is checked first, against the stop in force at the bar's open;
- a trailing level known only at a bar's close can already lie beyond that close;
  no exchange takes such a stop, so the trade leaves at that close. The lock, the
  entry and the trader's own stop rest there before the price comes back: they
  fill at their level;
- partial exits, the final target, the lock and the trailing stop are then
  checked on the favorable extreme; a stop they move takes effect from the
  NEXT bar;
- invalidation (a close back beyond a level, early in the trade) is checked
  on the bar's close, closed bars only.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

_EPS = 1e-9


@dataclass(frozen=True)
class Exit:
    price: float
    fraction: float
    label: str  # "TP1", "TP", "2.5R" ...


@dataclass(frozen=True)
class Plan:
    """Resolved management of one trade, in prices."""

    exits: tuple[Exit, ...] = ()
    final: float | None = None              # the rest closes here; None = runner without target
    stop_to_entry_after_exit: bool = True
    lock_trigger: float | None = None       # price where the stop moves to lock_stop
    lock_stop: float | None = None
    lock_label: str | None = None           # e.g. "2R"
    trail: bool = False                     # runner: stop trails confirmed LTF swings after the last exit
    trail_fractal: int = 2
    trail_distance: float | None = None     # stop trails this far (price) behind the best price, from the entry on
    invalidation_level: float | None = None  # close back beyond it within invalidation_bars closes the trade
    invalidation_bars: int | None = None

    @property
    def no_target(self) -> bool:
        """Nothing is closed at a price: the TP of the signal is only a mark."""
        return self.final is None and not self.exits

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "Plan":
        data = dict(data)
        data["exits"] = tuple(Exit(**e) for e in data.get("exits", ()))
        return cls(**data)


# --------------------------------------------------------------- resolving

def _r_price(direction: str, entry: float, risk: float, r: float) -> float:
    return entry + r * risk if direction == "LONG" else entry - r * risk


def _r_of(direction: str, entry: float, risk: float, price: float) -> float:
    return ((price - entry) if direction == "LONG" else (entry - price)) / risk


def _label_r(r: float) -> str:
    return f"{r:g}R"


def resolve(direction: str, entry: float, stop_loss: float, take_profits: list[float], cfg,
            invalidation_level: float | None = None) -> Plan:
    """The plan for one trade under `cfg` (ManagementConfig).

    Two or more TPs: `cfg.partials_two_tp`, each at "tp1" or an R multiple,
    kept only when strictly between entry and the final TP; the rest closes
    at the final TP. One TP: `cfg.partials_one_tp`, at "tp" (the TP itself)
    or an R multiple strictly before it; with `cfg.one_tp_runner` the rest
    does not close at the TP but runs on (trailing / expiry): all of the trade
    when there are no partials, the TP then being a reference only.
    `cfg.tp1_bank_r`: with two TPs, the share closed at TP1 follows from its R.
    The lock (stop to entry + lock_stop_r once lock_at_r is reached) applies
    when the first target is beyond it, if `cfg.lock_only_before_first_target`."""
    risk = abs(entry - stop_loss)
    if risk <= 0 or not take_profits:
        return Plan(final=take_profits[-1] if take_profits else None)
    final_tp = take_profits[-1]
    final_r = _r_of(direction, entry, risk, final_tp)
    exits: list[Exit] = []
    one_tp = len(take_profits) == 1
    specs = cfg.partials_one_tp if one_tp else cfg.partials_two_tp
    if not one_tp and cfg.tp1_bank_r is not None:
        # Rounded up: a trader closing the whole % shown really banks tp1_bank_r.
        first_r = _r_of(direction, entry, risk, take_profits[0])
        share = math.ceil(100 * cfg.tp1_bank_r / first_r - 1e-6) / 100 if first_r > _EPS else 1.0
        if share >= 1:
            specs, final_tp, final_r = [], take_profits[0], first_r
        else:
            specs = [(at, share if at == "tp1" else fraction) for at, fraction in specs]
    runner_past_tp = one_tp and cfg.one_tp_runner
    for at, fraction in specs:
        if at in ("tp1", "tp"):
            if at == "tp" and one_tp:
                price, label = final_tp, "TP"
            elif at == "tp1" and not one_tp:
                price, label = take_profits[0], "TP1"
            else:
                continue
        else:
            price, label = _r_price(direction, entry, risk, float(at)), _label_r(float(at))
        r = _r_of(direction, entry, risk, price)
        before_final = r < final_r - _EPS or (runner_past_tp and r <= final_r + _EPS)
        if r <= _EPS or not before_final:
            continue
        exits.append(Exit(price=float(price), fraction=float(fraction), label=label))
    exits.sort(key=lambda e: _r_of(direction, entry, risk, e.price))
    total = sum(e.fraction for e in exits)
    if total > 1 + _EPS:
        raise ValueError(f"partial fractions add up to {total:.2f} > 1")
    final = None if runner_past_tp and (exits or not specs) else float(final_tp)

    lock_trigger = lock_stop = lock_label = None
    if cfg.lock_at_r is not None:
        first = _r_of(direction, entry, risk, exits[0].price) if exits else final_r
        if not cfg.lock_only_before_first_target or first > cfg.lock_at_r + _EPS:
            lock_trigger = _r_price(direction, entry, risk, cfg.lock_at_r)
            lock_stop = _r_price(direction, entry, risk, cfg.lock_stop_r)
            lock_label = _label_r(cfg.lock_at_r)
    inval_bars = cfg.invalidation_bars if invalidation_level is not None else None
    return Plan(
        exits=tuple(exits), final=final, stop_to_entry_after_exit=cfg.stop_to_entry_after_partial,
        lock_trigger=lock_trigger, lock_stop=lock_stop, lock_label=lock_label,
        trail=cfg.trail == "ltf_swing", trail_fractal=cfg.trail_fractal,
        trail_distance=cfg.trail_r * risk if cfg.trail == "distance" else None,
        invalidation_level=float(invalidation_level) if inval_bars else None, invalidation_bars=inval_bars,
    )


def plan_for(record, legacy_cfg) -> Plan:
    """The stored plan of a record, or the legacy one for records stored before plans."""
    stored = getattr(record, "management", None)
    if stored:
        return Plan.from_json(stored)
    direction = str(getattr(record.direction, "value", record.direction))
    return resolve(direction, record.entry, record.stop_loss, list(record.take_profits), legacy_cfg)


# ---------------------------------------------------------------- R units

@dataclass(frozen=True)
class PlanR:
    exits: tuple[tuple[float, float], ...]   # (r, fraction), nearest first
    final: float | None
    stop_to_entry: bool
    lock: tuple[float, float] | None         # (trigger r, new stop r)
    trail: bool
    invalidation: tuple[float, int] | None   # (level r, bars)
    trail_width: float | None = None         # trails from the entry on, this many R behind the best


def to_r(plan: Plan, direction: str, entry: float, stop_loss: float) -> PlanR:
    risk = abs(entry - stop_loss)

    def r(p):
        return _r_of(direction, entry, risk, p)

    return PlanR(
        exits=tuple((r(e.price), e.fraction) for e in plan.exits),
        final=r(plan.final) if plan.final is not None else None,
        stop_to_entry=plan.stop_to_entry_after_exit,
        lock=(r(plan.lock_trigger), r(plan.lock_stop)) if plan.lock_trigger is not None else None,
        trail=plan.trail,
        invalidation=(r(plan.invalidation_level), plan.invalidation_bars)
        if plan.invalidation_level is not None and plan.invalidation_bars else None,
        trail_width=plan.trail_distance / risk if plan.trail_distance else None,
    )


@dataclass(frozen=True)
class Override:
    """The trader's edit of an open trade (service/real_trades.py), in R."""

    stop: float | None = None  # exactly this stop, also when wider than before
    # Replaces the exits not taken yet, and `final` with them (None = runner).
    # Fractions are of what is still open then, so they never add up to more
    # than that, whichever partial exits came before.
    exits: tuple[tuple[float, float], ...] | None = None
    final: float | None = None


@dataclass
class PathResult:
    """How a trade went on the scanned bars. `r` is set when it closed."""

    r: float | None = None
    event: str | None = None   # "STOP" | "TP" | "INVALIDATED" | None (still open)
    at: int | None = None      # bar index of the closing event
    stop: float = -1.0         # stop in force (R); once stopped out, where it left
    exits_at: list[int] = field(default_factory=list)  # bar of each partial exit taken
    taken: list[tuple[float, float]] = field(default_factory=list)  # their (r, fraction)
    lock_at: int | None = None
    banked: float = 0.0        # R already banked by partial exits
    remaining: float = 1.0     # fraction still open
    mfe: float = 0.0
    mae: float = 0.0


def walk_r(plan: PlanR, fav, adv, close, closed=None, trail=None,
           seen_exit_bar: int | None = None, seen_lock_bar: int | None = None,
           overrides: dict[int, Override] | None = None, trail_step: float = 0.0) -> PathResult:
    """Bar-by-bar path in R. `fav[j]`: best R the bar reached (its high for a
    LONG); `adv[j]`: worst R (its low); `close[j]`: R at its close;
    `closed[j]`: the bar has closed (default all) — invalidation reads closes
    of closed bars only; `trail[j]`: the trailing level (R) known at the close
    of bar j, NaN when none, used for the runner after the last partial exit
    (with `plan.trail_width`: from the entry on).

    `seen_exit_bar` / `seen_lock_bar`: a stage an earlier tracker run already
    saw on that then-forming bar, with the stop untouched, came first for
    certain — a stop touched later on the same bar no longer outranks it.

    `overrides`: edits by bar, in force from that bar's open. A stop set that
    way is only trailed again by a swing beyond the ones known by then.
    `trail_step`: smallest move worth trailing the stop for."""
    res = PathResult()
    stop = fill = -1.0  # `fill`: what the stop pays, worse than the stop only when trailed past the price
    n = len(fav)
    pending = list(plan.exits)
    from_entry = plan.trail_width is not None
    final, trails, known_swing = plan.final, bool(plan.exits), -math.inf
    for j in range(n):
        edit = overrides.get(j) if overrides else None
        if edit is not None:
            if edit.stop is not None:
                stop = fill = edit.stop
                if trail is not None and j > 0 and not math.isnan(trail[j - 1]):
                    known_swing = float(trail[j - 1])
            if edit.exits is not None:
                pending, final = [(r, f * res.remaining) for r, f in edit.exits], edit.final
                trails = bool(pending or res.exits_at)
        res.mae = max(res.mae, -adv[j])
        if adv[j] <= stop + _EPS:
            if pending and seen_exit_bar == j:
                r, frac = pending.pop(0)
                res.banked += frac * r
                res.remaining -= frac
                res.exits_at.append(j)
                res.taken.append((r, frac))
                res.mfe = max(res.mfe, fav[j])
                if plan.stop_to_entry:
                    fill = max(fill, 0.0)
            if plan.lock is not None and res.lock_at is None and seen_lock_bar == j:
                res.lock_at = j
                res.mfe = max(res.mfe, fav[j])
                fill = max(fill, plan.lock[1])
            res.r = res.banked + res.remaining * fill
            res.event, res.at, res.stop = "STOP", j, fill
            return res
        res.mfe = max(res.mfe, fav[j])
        new = stop
        while pending and fav[j] >= pending[0][0] - _EPS:
            r, frac = pending.pop(0)
            res.banked += frac * r
            res.remaining -= frac
            res.exits_at.append(j)
            res.taken.append((r, frac))
            if plan.stop_to_entry:
                new = max(new, 0.0)
        if plan.lock is not None and res.lock_at is None and fav[j] >= plan.lock[0] - _EPS:
            res.lock_at = j
            new = max(new, plan.lock[1])
        if res.remaining <= _EPS:
            res.r, res.event, res.at, res.stop = res.banked, "TP", j, stop
            res.remaining = 0.0
            return res
        if final is not None and fav[j] >= final - _EPS:
            res.r = res.banked + res.remaining * final
            res.event, res.at, res.stop = "TP", j, stop
            return res
        is_closed = True if closed is None else bool(closed[j])
        if plan.invalidation is not None and is_closed and j < plan.invalidation[1] and close[j] <= plan.invalidation[0]:
            res.r = res.banked + res.remaining * close[j]
            res.event, res.at, res.stop = "INVALIDATED", j, stop
            return res
        fill = new
        if (from_entry or (plan.trail and trails and not pending)) and trail is not None and not math.isnan(trail[j]):
            level = float(trail[j])
            if level > known_swing and level >= new + trail_step:
                fill = max(new, min(level, float(close[j])))
                new = level
        stop = new
    res.stop = stop
    return res


def mark(res: PathResult, price_r: float) -> float:
    """Value of an open path marked at `price_r` (expiry, or display)."""
    return res.banked + res.remaining * price_r


def status_of(r: float, min_win_r: float = 0.0) -> str:
    """`min_win_r` (config signals.min_win_r): a profit up to it, that very level
    included (a stop locked at +0.5R), is a breakeven.
    Its R still counts in every total. A trade closed by time is judged the
    same way; only its close_reason says EXPIRED."""
    if r > _EPS and r > min_win_r + _EPS:
        return "CLOSED_WIN"
    if r < -_EPS:
        return "CLOSED_LOSS"
    return "CLOSED_BE"


# ------------------------------------------------------------ trailing stop

def trail_levels(direction: str, ltf_high, ltf_low, ltf_close_ts, bar_close_ts, fractal: int,
                 entry: float, risk: float) -> np.ndarray:
    """Trailing level (R) for each scanned bar, from the LTF bars: the latest
    confirmed swing low (LONG; swing high for SHORT) whose confirming bar
    (`fractal` bars to its right) has closed by the scanned bar's close.
    `ltf_close_ts` / `bar_close_ts`: close times, same unit. NaN before any."""
    low = np.asarray(ltf_low if direction == "LONG" else ltf_high, dtype=float)
    lts = np.asarray(ltf_close_ts, dtype=np.int64)
    known = []  # (confirmed at, level r)
    for i in range(fractal, len(low) - fractal):
        window = low[i - fractal:i + fractal + 1]
        is_swing = low[i] == (window.min() if direction == "LONG" else window.max())
        if is_swing:
            known.append((int(lts[i + fractal]), _r_of(direction, entry, risk, float(low[i]))))
    out = np.full(len(bar_close_ts), np.nan)
    k, last = 0, np.nan
    for j, t in enumerate(np.asarray(bar_close_ts, dtype=np.int64)):
        while k < len(known) and known[k][0] <= t:
            last = known[k][1]
            k += 1
        out[j] = last
    return out


def distance_levels(fav, bar_close_ts, ltf_ms: int, width: float) -> np.ndarray:
    """Trailing level (R) for each scanned bar: `width` R behind the best R
    (`fav`) reached by the last LTF close the bar has seen; an LTF candle still
    running moves nothing. NaN before the first LTF close."""
    ends = np.asarray(bar_close_ts, dtype=np.int64)
    out = np.full(len(ends), np.nan)
    if not len(ends):
        return out
    best = np.maximum.accumulate(np.asarray(fav, dtype=float))
    last = np.searchsorted(ends, ends // ltf_ms * ltf_ms, side="right") - 1  # last bar inside a closed LTF candle
    known = last >= 0
    out[known] = best[last[known]] - width
    return out


def open_r(record, price: float | None, legacy_cfg) -> float | None:
    """Open P&L of the whole position in R at `price` (display: GET /signals,
    Sheet): partial exits already taken (record.partials_hit, or the first one
    when only tp1_hit_at is known) at their level, the rest marked to price."""
    risk = abs(record.entry - record.stop_loss)
    if price is None or risk <= 0:
        return None
    direction = str(getattr(record.direction, "value", record.direction))
    plan = plan_for(record, legacy_cfg)
    taken = getattr(record, "partials_hit", None)
    if taken is None:
        taken = 1 if getattr(record, "tp1_hit_at", None) is not None else 0
    exits = plan.exits[:taken]
    banked = sum(e.fraction * _r_of(direction, record.entry, risk, e.price) for e in exits)
    remaining = 1.0 - sum(e.fraction for e in exits)
    return banked + remaining * _r_of(direction, record.entry, risk, price)
