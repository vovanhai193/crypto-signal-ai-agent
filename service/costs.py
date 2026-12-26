"""What a trade costs: exchange fees and funding, in R (1R = |entry - SL|).

Public data only: fees are the configured rates (`costs` in config.yaml),
funding is Binance's public funding history. Shared by live signals (below)
and the trader's real trades (service/real_tracker.py).

  net_r = gross_r - fee_r - funding_r

A funding download that fails leaves net_r empty for a later run; it never
holds up the closing of a trade. The tracker fills recently closed signals
on every run; for the older ones run once, inside the app container:

    python -m service.costs [--dry-run]
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from loguru import logger

from service.management import plan_for
from shared.config import ManagementConfig

_PAGE = 1000


@dataclass(frozen=True)
class Leg:
    """Part of the position closed at one price."""

    price: float
    fraction: float  # of the whole position
    at: datetime


@dataclass(frozen=True)
class FundingPoint:
    at: datetime
    rate: float
    mark_price: float | None  # None: Binance gave none (old history)


@dataclass(frozen=True)
class Costs:
    fee_r: float
    funding_r: float
    net_r: float


def fee_r(entry: float, risk: float, legs: list[Leg], entry_pct: float, exit_pct: float) -> float:
    paid = entry * entry_pct + sum(leg.price * leg.fraction for leg in legs) * exit_pct
    return paid / 100 / risk


def funding_r(
    direction: str, entry: float, risk: float, opened_at: datetime, legs: list[Leg], points: list[FundingPoint],
) -> float:
    """Funding paid (negative = received) on what was still open at each
    funding time after `opened_at`."""
    paid = 0.0
    for p in points:
        if p.at <= opened_at:
            continue
        still_open = sum(leg.fraction for leg in legs if leg.at >= p.at)
        paid += p.rate * (p.mark_price or entry) * still_open
    return (paid if direction == "LONG" else -paid) / risk


def final_leg(
    direction: str, entry: float, risk: float, taken: list[Leg], gross_r: float, closed_at: datetime,
) -> Leg | None:
    """The part that closed last, priced so that all legs add up to `gross_r`.
    None when the partial exits already closed everything."""
    sign = 1 if direction == "LONG" else -1
    rest = 1.0 - sum(leg.fraction for leg in taken)
    if rest <= 1e-9:
        return None
    banked = sum(leg.fraction * sign * (leg.price - entry) / risk for leg in taken)
    return Leg(entry + sign * risk * (gross_r - banked) / rest, rest, closed_at)


def costs(
    direction: str, entry: float, stop: float, opened_at: datetime, legs: list[Leg], gross_r: float,
    points: list[FundingPoint], entry_pct: float, exit_pct: float,
) -> Costs:
    risk = abs(entry - stop)
    fee = fee_r(entry, risk, legs, entry_pct, exit_pct)
    funding = funding_r(direction, entry, risk, opened_at, legs, points)
    return Costs(fee, funding, gross_r - fee - funding)


def fetch_funding(exchange, symbol: str, start: datetime, end: datetime) -> list[FundingPoint]:
    """Public funding history with start < time <= end."""
    since, until = int(start.timestamp() * 1000) + 1, int(end.timestamp() * 1000)
    out: list[FundingPoint] = []
    while since <= until:
        rows = exchange.fetch_funding_rate_history(symbol, since=since, limit=_PAGE)
        for row in rows:
            if row["timestamp"] <= until:
                mark = (row.get("info") or {}).get("markPrice")
                out.append(FundingPoint(datetime.fromtimestamp(row["timestamp"] / 1000, tz=timezone.utc),
                                        float(row["fundingRate"]), float(mark) if mark else None))
        if len(rows) < _PAGE:
            break
        since = rows[-1]["timestamp"] + 1
    return out


def real_costs(trade, points: list[FundingPoint], fees) -> dict:
    """fee_r, funding_r, net_r of a closed real trade. `fees`: config `costs`."""
    legs = [Leg(e["price"], e["fraction"], datetime.fromisoformat(e["at"])) for e in trade.exits]
    legs.append(Leg(trade.exit_price, 1.0 - sum(leg.fraction for leg in legs), trade.closed_at))
    c = costs(trade.direction, trade.fill_price, trade.initial_stop, trade.filled_at, legs, trade.gross_r, points,
              fees.taker_pct if trade.fill_source == "market" else fees.maker_pct, fees.taker_pct)
    return dict(fee_r=c.fee_r, funding_r=c.funding_r, net_r=c.net_r)


def _signal_legs(record) -> list[Leg]:
    """Exits of a closed signal. Only the first partial exit's time is stored;
    later ones count as open until the close (slightly more funding)."""
    risk = abs(record.entry - record.stop_loss)
    plan = plan_for(record, ManagementConfig())
    k = record.partials_hit
    if k is None:
        k = 1 if record.tp1_hit_at is not None else 0
    taken = [Leg(e.price, e.fraction, record.tp1_hit_at if i == 0 and record.tp1_hit_at else record.closed_at)
             for i, e in enumerate(plan.exits[:k])]
    last = final_leg(record.direction, record.entry, risk, taken, record.outcome_rr, record.closed_at)
    return taken + ([last] if last else [])


def fill_signal_costs(store, exchange, cfg, since: datetime | None, dry_run: bool = False) -> int:
    """net_r of closed signals that have none yet (closed at or after `since`;
    None = all). Assumes market orders both ways. Returns how many it could
    price; one that fails is left for the next run."""
    done = 0
    for r in store.list_missing_costs(since):
        try:
            points = fetch_funding(exchange, r.symbol, r.created_at, r.closed_at)
            taker = cfg.costs.taker_pct
            c = costs(r.direction, r.entry, r.stop_loss, r.created_at, _signal_legs(r), r.outcome_rr, points,
                      taker, taker)
            if dry_run:
                print(f"#{r.id} {r.symbol} {r.outcome_rr:+.2f}R -> {c.net_r:+.2f}R "
                      f"(fee {c.fee_r:.3f}, funding {c.funding_r:+.3f})")
            else:
                store.set_costs(r.id, c.fee_r, c.funding_r, c.net_r)
            done += 1
        except Exception:
            logger.exception("costs of signal id={} ({}) failed; retried next run", r.id, r.symbol)
    return done


if __name__ == "__main__":
    from service.store import SignalStore
    from shared.config import load_config
    from toolkit.binance_client import make_exchange

    dry = "--dry-run" in sys.argv[1:]
    count = fill_signal_costs(SignalStore(os.environ["DATABASE_URL"]), make_exchange(), load_config(),
                              since=None, dry_run=dry)
    print(f"{'would price' if dry else 'priced'} {count} signal(s)")
