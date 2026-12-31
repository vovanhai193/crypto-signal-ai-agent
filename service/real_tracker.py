"""Follows the trader's real trades (service/real_trades.py) on 1-minute
candles: notices the fill, drops an order that waited too long, scores an open
trade until it closes, and says so on Telegram. Run every minute from cron.

It sees prices, not the account. What rests on the exchange (SL, TP) is
recorded when the price touches it; what the trader must do by hand is only a
reminder (early exit, holding time) or taken as done once announced (moved
stops). Every step can be corrected from Telegram.

Only closed candles are read, and an open trade is scored again from its fill
on every run: a late run or one after an outage gives the same result as a
prompt one.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Literal

import numpy as np
from loguru import logger

from service import real_trades as rules
from service.costs import fetch_funding, real_costs
from service.management import Override, PathResult, distance_levels, to_r, trail_levels, walk_r
from service.real_messages import late, progress_message, reminder_message, trade_message
from service.real_models import ACTIVE_STATUSES
from service.real_store import RealTradeStore, thread_of
from service.sizing import r_multiple
from service.store import SignalStore
from shared.config import AppConfig

if TYPE_CHECKING:
    import pandas as pd

_MINUTE = timedelta(minutes=1)
_EPS = 1e-9
_LATE = timedelta(minutes=5)     # from then on a message says when it happened
CANDLES = Path(tempfile.gettempdir()) / "real_candles"  # lost with the container
_KEPT_FROM = 1000  # candles: fewer come in one request anyway
_REREAD = 5       # the newest are asked for again: Binance may still correct them
_GIVE_UP = timedelta(hours=24)  # a day-old note helps nobody


@dataclass(frozen=True)
class PendingEvent:
    kind: Literal["FILL", "TIMEOUT", "TP_BEFORE_FILL"]
    at: datetime


def _floor(at: datetime, step: timedelta) -> datetime:
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return at - (at - epoch) % step


def _ceil(at: datetime, step: timedelta) -> datetime:
    down = _floor(at, step)
    return down if down == at else down + step


# ----------------------------------------------------------------- waiting

def check_pending(trade, m1: "pd.DataFrame", now: datetime) -> PendingEvent | None:
    """What happened first to a waiting order, on closed 1-minute candles that
    opened after it was placed (or last moved) and before its deadline."""
    first, last = _ceil(trade.fill_scan_from, _MINUTE), _ceil(trade.expires_at, _MINUTE) - _MINUTE
    long = trade.direction == "LONG"
    target = min(trade.take_profits) if long else max(trade.take_profits)
    new_target = trade.target_scan_from or trade.fill_scan_from
    seen = None
    for ts, high, low in zip(m1["timestamp"], m1["high"], m1["low"]):
        at = ts.to_pydatetime()
        if not first <= at <= last:
            continue
        seen = at
        # The entry first: on a bar that touched both, the order may well have
        # filled, and the trader can say it did not.
        if (low <= trade.entry) if long else (high >= trade.entry):
            return PendingEvent("FILL", at)
        if at >= new_target and ((high >= target) if long else (low <= target)):
            return PendingEvent("TP_BEFORE_FILL", at)
    # Only once every candle up to the deadline has been looked at.
    if now >= trade.expires_at and (first > last or seen == last):
        return PendingEvent("TIMEOUT", trade.expires_at)
    return None


# -------------------------------------------------------------------- open

def _overrides(trade, opens: list[datetime]) -> tuple[dict[int, Override], bool]:
    """The trader's edits by the first candle opening after each, in R, and
    whether all of them have such a candle yet."""
    def r(price: float) -> float:
        return r_multiple(trade.direction, trade.fill_price, trade.initial_stop, price)

    out: dict[int, Override] = {}
    for edit in trade.edits:
        at = datetime.fromisoformat(edit["at"])
        bar = next((i for i, ts in enumerate(opens) if ts >= at), None)
        if bar is None:
            return out, False
        old = out.get(bar, Override())
        stop = r(edit["stop_loss"]) if "stop_loss" in edit else old.stop
        exits, final = old.exits, old.final
        if "exits" in edit:
            exits = tuple((r(price), fraction) for price, fraction, _ in edit["exits"])
            final = r(edit["final"]) if edit["final"] is not None else None
        out[bar] = Override(stop, exits, final)
    return out, True


def check_open(trade, m1: "pd.DataFrame", ltf: "pd.DataFrame | None", cfg: AppConfig) -> PathResult:
    """Score the trade from its fill. `m1`: closed 1-minute candles from
    `filled_at` on; `ltf`: closed candles whose swings the runner's stop trails."""
    risk = abs(trade.fill_price - trade.initial_stop)
    sign = 1 if trade.direction == "LONG" else -1
    high, low, close = ((m1[c].to_numpy(float) - trade.fill_price) * sign / risk for c in ("high", "low", "close"))
    fav, adv = (high.copy(), low) if sign > 0 else (low.copy(), high)
    opens = [ts.to_pydatetime() for ts in m1["timestamp"]]
    if opens and opens[0] == trade.filled_at:
        # The candle that filled the order: its good side may have come before.
        fav[0] = -np.inf
    plan = rules.plan_of(trade)
    in_r = to_r(plan, trade.direction, trade.fill_price, trade.initial_stop)
    # Counted in scanned bars there; M15 closes are checked in `invalidated`.
    in_r = type(in_r)(**{**vars(in_r), "invalidation": None})
    trail = None
    if plan.trail and ltf is not None and len(ltf) > 1 and opens:
        def ms(col):
            return col.dt.as_unit("ms").astype("int64").to_numpy()

        step = int(ms(ltf["timestamp"])[1] - ms(ltf["timestamp"])[0])
        trail = trail_levels(trade.direction, ltf["high"].to_numpy(float), ltf["low"].to_numpy(float),
                             ms(ltf["timestamp"]) + step, ms(m1["timestamp"]) + 60_000, plan.trail_fractal,
                             trade.fill_price, risk)
    if in_r.trail_width is not None and opens:
        from toolkit.binance_client import timeframe_to_ms

        ends = m1["timestamp"].dt.as_unit("ms").astype("int64").to_numpy() + 60_000
        trail = distance_levels(fav, ends, timeframe_to_ms(trade.ltf), in_r.trail_width)
    path = walk_r(in_r, fav, adv, close, trail=trail, overrides=_overrides(trade, opens)[0],
                  trail_step=cfg.real.trail_notify_r)
    path.mfe = max(path.mfe, 0.0)
    return path


def invalidated(trade, closed: "pd.DataFrame", bars: int) -> bool:
    """Whether one of the first `bars` candles since the fill (the one it
    happened in included) closed back beyond the invalidation level. `closed`:
    closed candles of signals.tracker_timeframe from that one on."""
    level = rules.plan_of(trade).invalidation_level
    if level is None or not bars:
        return False
    window = closed["close"].iloc[:bars]
    return bool((window <= level).any() if trade.direction == "LONG" else (window >= level).any())


def _price_at(trade, r: float) -> float:
    """The price of an R level; the exact one when it is a level we know."""
    sign = 1 if trade.direction == "LONG" else -1
    price = trade.fill_price + sign * r * abs(trade.fill_price - trade.initial_stop)
    plan = rules.plan_of(trade)
    known = [trade.fill_price, trade.initial_stop, trade.stop_loss, *trade.take_profits, *(e.price for e in plan.exits),
             plan.final, plan.lock_stop]
    for edit in trade.edits:
        known += [edit.get("stop_loss"), edit.get("final"), *(e[0] for e in edit.get("exits", []))]
    near = min((k for k in known if k is not None), key=lambda k: abs(k - price))
    return near if abs(near - price) <= 1e-7 * price else price


def _exits(trade, path: PathResult, m1: "pd.DataFrame") -> list[dict]:
    labels = [(e.price, e.label) for e in rules.plan_of(trade).exits]
    labels += [(price, label) for edit in trade.edits for price, _, label in edit.get("exits", [])]
    out = []
    for (r, fraction), bar in zip(path.taken, path.exits_at):
        price = _price_at(trade, r)
        label = next((text for p, text in reversed(labels) if abs(p - price) <= 1e-7 * price), f"{r:.2g}R")
        out.append({"price": price, "fraction": fraction, "at": m1["timestamp"].iloc[bar].isoformat(), "label": label})
    return out


# ----------------------------------------------------------------- the run

class _Run:
    def __init__(self, cfg: AppConfig, store: SignalStore, real: RealTradeStore, exchange, send, now: datetime):
        self.cfg, self.store, self.real, self.exchange, self.send, self.now = cfg, store, real, exchange, send, now
        self.counts = {"pending": 0, "open": 0, "closed": 0, "errors": 0}

    def candles(self, symbol: str, timeframe: str, start: datetime, end: datetime | None = None) -> "pd.DataFrame":
        from toolkit.binance_client import fetch_ohlcv_range

        until = min(self.now, end) if end else self.now
        return fetch_ohlcv_range(self.exchange, symbol, timeframe, int(start.timestamp() * 1000),
                                 int(until.timestamp() * 1000), now=self.now)

    def minutes(self, trade) -> "pd.DataFrame":
        """The trade's 1-minute candles since its fill. A trade may stay open for
        weeks and is scored from the fill every minute: what was read before is
        kept in a file, all but the newest few, and only the rest is asked for.
        A file that cannot be used costs a full download, nothing else."""
        import pandas as pd

        file = CANDLES / f"{trade.id}-{int(trade.filled_at.timestamp())}.pkl"
        try:
            kept = pd.read_pickle(file)
            newest = kept["timestamp"].iloc[-1].to_pydatetime()
            whole = len(kept) == (newest - kept["timestamp"].iloc[0]) / _MINUTE + 1
            kept = kept if whole else None
        except Exception:  # noqa: BLE001 — none yet, or damaged
            kept = None
        if kept is None:
            m1 = self.candles(trade.symbol, "1m", trade.filled_at)
        else:
            m1 = pd.concat([kept, self.candles(trade.symbol, "1m", newest + _MINUTE)], ignore_index=True)
        if len(m1) >= _KEPT_FROM:
            try:
                CANDLES.mkdir(exist_ok=True)
                part = file.with_suffix(".part")
                m1.iloc[:-_REREAD].to_pickle(part)
                part.replace(file)
            except OSError as exc:
                logger.warning("candles of real trade id={} not kept: {!r}", trade.id, exc)
        return m1

    def write(self, trade, values: dict, messages: list[dict]):
        """The updated trade, its messages queued with it; None when someone
        changed it meanwhile (nothing was written, the next run looks again)."""
        return self.real.update(trade.id, trade.version, messages=messages, at=self.now, **values)

    def deliver(self) -> None:
        """Send what is queued, in order for each trade. What fails stays for
        the next run; two failures mean Telegram is down, not a bad message."""
        failed: set[int] = set()
        for row in self.real.outbox():
            if len(failed) >= 2:
                break
            if row.real_trade_id in failed:
                continue
            try:
                self.deliver_one(row)
            except Exception:
                failed.add(row.real_trade_id)
                self.counts["errors"] += 1
                logger.exception("message about real trade id={} not delivered; tried again next run", row.real_trade_id)

    def deliver_one(self, row) -> None:
        age = self.now - row.created_at
        if age > _GIVE_UP:
            logger.error("message about real trade id={} given up after {}: {}", row.real_trade_id, age, row.text)
            self.real.drop_from_outbox(row.id)
            return
        trade = self.real.get(row.real_trade_id)
        message = {"text": row.text, "reply_markup": row.reply_markup}
        if age >= _LATE:
            message = late(message, row.created_at)
        message_id = self.send(message, thread_of(trade, self.store))
        if message_id is None:
            raise RuntimeError("not delivered")
        self.real.drop_from_outbox(row.id)
        if message_id:
            self.real.link_message(os.environ.get("TELEGRAM_CHAT_ID", ""), message_id, real_trade_id=trade.id)

    def follow(self, trade) -> None:
        if trade.status == "PENDING":
            trade = self.waiting(trade)
        if trade is not None and trade.status == "OPEN":
            trade = self.opened(trade)
        if trade is not None:
            name = {"PENDING": "pending", "OPEN": "open", "CLOSED": "closed"}.get(trade.status)
            if name:
                self.counts[name] += 1

    def message(self, trade) -> dict:
        return trade_message(trade, min_win_r=self.cfg.signals.min_win_r)

    def waiting(self, trade):
        """The trade as it is now, None as in `write`."""
        m1 = self.candles(trade.symbol, "1m", trade.fill_scan_from, trade.expires_at)
        event = check_pending(trade, m1, self.now)
        if event is None:
            return trade
        if event.kind == "FILL":
            values = rules.confirm_fill(trade, trade.entry, event.at, "candle", self.cfg,
                                        None if trade.signal_id is None else self.store.get(trade.signal_id))
        else:
            values = rules.cancel(trade, event.kind, event.at)
        return self.write(trade, values, [self.message(rules.with_values(trade, values))])

    def opened(self, trade):
        from toolkit.binance_client import timeframe_to_ms

        plan = rules.plan_of(trade)
        m1 = self.minutes(trade)
        ltf_step = timedelta(milliseconds=timeframe_to_ms(trade.ltf))
        ltf = self.candles(trade.symbol, trade.ltf, _floor(trade.filled_at, ltf_step)) if plan.trail else None
        path = check_open(trade, m1, ltf, self.cfg)
        exits = _exits(trade, path, m1)
        values = dict(mfe_r=path.mfe, mae_r=path.mae, exits=exits, partials_hit=len(exits))
        messages = []
        if path.event is not None:
            price = _price_at(trade, path.stop) if path.event == "STOP" else self.last_target(trade, path, exits)
            at = m1["timestamp"].iloc[path.at].to_pydatetime()
            values.update(rules.close(rules.with_values(trade, values), price, path.event, at))
            values.update(self.costs(rules.with_values(trade, values)) or {})
        else:
            stop = self.moved_stop(trade, path, m1)
            if stop is not None:
                values["stop_loss"] = stop
            new = exits[len(trade.exits):]
            if new or stop is not None:
                messages.append(lambda t: progress_message(t, stop, new))
            for kind in self.reminders(trade, plan):
                values["notified"] = {**values.get("notified", trade.notified), kind: self.now.isoformat()}
                messages.append(lambda t, kind=kind: reminder_message(t, kind))
        if all(getattr(trade, k) == v for k, v in values.items()):
            return trade
        after = rules.with_values(trade, values)
        if after.status == "CLOSED":
            messages = [self.message]
        return self.write(trade, values, [build(after) for build in messages])

    def last_target(self, trade, path: PathResult, exits: list[dict]) -> float:
        if path.remaining <= _EPS:
            return exits[-1]["price"]  # partial exits closed everything
        return _price_at(trade, (path.r - path.banked) / path.remaining)

    def moved_stop(self, trade, path: PathResult, m1) -> float | None:
        """Where the plan has moved the stop to; None while it has not, or
        while an edit is too recent to be part of the scored path."""
        if not _overrides(trade, [ts.to_pydatetime() for ts in m1["timestamp"]])[1]:
            return None
        stop = _price_at(trade, path.stop)
        return stop if abs(stop - trade.stop_loss) > 1e-7 * stop else None

    def reminders(self, trade, plan) -> list[str]:
        """No holding limit here: a real trade is followed until its stop or
        target is touched or the trader closes it, however long that takes."""
        from toolkit.binance_client import timeframe_to_ms

        out = []
        if plan.invalidation_level is not None and "invalidation" not in trade.notified:
            timeframe = self.cfg.signals.tracker_timeframe
            step = timedelta(milliseconds=timeframe_to_ms(timeframe))
            start = _floor(trade.filled_at, step)
            end = start + plan.invalidation_bars * step
            # An hour late the advice is stale: say nothing.
            if start + step <= self.now < end + timedelta(hours=1):
                if invalidated(trade, self.candles(trade.symbol, timeframe, start, end), plan.invalidation_bars):
                    out.append("invalidation")
        return out

    def costs(self, trade) -> dict | None:
        """fee_r, funding_r, net_r of a closed trade; None when funding could
        not be read (a later run tries again)."""
        try:
            points = fetch_funding(self.exchange, trade.symbol, trade.filled_at, trade.closed_at)
        except Exception as exc:
            logger.warning("funding for real trade id={} failed, net_r comes later: {!r}", trade.id, exc)
            return None
        return real_costs(trade, points, self.cfg.costs)

    def price_closed(self, trade) -> None:
        """Net result of a trade closed without one (closed or corrected by
        the trader, or funding was unavailable)."""
        values = self.costs(trade)
        if values is not None:
            self.write(trade, values, [self.message(rules.with_values(trade, values))])


def _unpriced(real: RealTradeStore) -> list:
    return [t for t in real.list(("CLOSED",)) if t.net_r is None]


def run_real_tracker(cfg: AppConfig, store: SignalStore, real: RealTradeStore, exchange,
                     send: Callable[[dict, int | None], int | None], now: datetime | None = None) -> dict[str, int]:
    """One pass over every running trade. `send(message, reply_to)` returns
    the Telegram message id, None when it failed."""
    run = _Run(cfg, store, real, exchange, send, now or datetime.now(timezone.utc))
    for work, trades in ((run.price_closed, _unpriced(real)), (run.follow, real.list(ACTIVE_STATUSES))):
        for trade in trades:
            try:
                work(trade)
            except Exception:
                # One bad symbol must not keep the other trades waiting.
                run.counts["errors"] += 1
                logger.exception("real trade id={} ({}) failed; tried again next run", trade.id, trade.symbol)
    run.deliver()
    return run.counts


def main() -> None:
    from shared.config import load_config

    cfg = load_config()
    counts = {"pending": 0, "open": 0, "closed": 0, "errors": 0}
    store = SignalStore(os.environ["DATABASE_URL"])
    real = RealTradeStore(store.engine)
    # Most minutes there is nothing to do: leave before importing ccxt.
    if cfg.real.enabled and (real.list(ACTIVE_STATUSES) or _unpriced(real) or real.outbox()):
        from service.telegram import send_telegram
        from toolkit.binance_client import make_exchange

        def send(message: dict, reply_to: int | None) -> int | None:
            return send_telegram(message["text"], os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"],
                                 reply_to=reply_to, reply_markup=message["reply_markup"])

        counts = run_real_tracker(cfg, store, real, make_exchange(), send)
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%S}Z real tracker: "
          + " ".join(f"{k}={v}" for k, v in counts.items()), flush=True)


if __name__ == "__main__":
    main()
