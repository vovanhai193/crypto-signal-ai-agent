from datetime import datetime, timedelta, timezone

import pytest

from service.costs import (
    FundingPoint, Leg, costs, fee_r, fetch_funding, fill_signal_costs, final_leg, funding_r,
)
from service.store import SignalStore
from shared.config import load_config
from shared.schemas import Direction, SignalPayload

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def h(n):
    return T0 + timedelta(hours=n)


def test_fee_maker_in_taker_out():
    assert fee_r(100, 2, [Leg(104, 1.0, h(1))], 0.02, 0.05) == pytest.approx(0.036)


def test_fee_two_exits():
    legs = [Leg(104, 0.4, h(1)), Leg(108, 0.6, h(10))]
    assert fee_r(100, 2, legs, 0.05, 0.05) == pytest.approx(0.0516)


def test_funding_only_on_what_is_still_open_and_signed_by_side():
    legs = [Leg(104, 0.4, h(1)), Leg(108, 0.6, h(10))]
    pts = [FundingPoint(h(8), 0.0001, 105.0)]
    assert funding_r("LONG", 100, 2, T0, legs, pts) == pytest.approx(0.00315)
    assert funding_r("SHORT", 100, 2, T0, legs, pts) == pytest.approx(-0.00315)


def test_funding_outside_the_trade_is_not_counted():
    legs = [Leg(104, 1.0, h(10))]
    pts = [FundingPoint(T0, 0.0001, 100), FundingPoint(h(11), 0.0001, 100)]
    assert funding_r("LONG", 100, 2, T0, legs, pts) == 0


def test_funding_without_a_mark_price_uses_the_entry():
    legs = [Leg(104, 1.0, h(10))]
    assert funding_r("LONG", 100, 2, T0, legs, [FundingPoint(h(8), 0.0001, None)]) == pytest.approx(0.005)


def test_final_leg_comes_from_gross_r():
    leg = final_leg("LONG", 100, 2, [Leg(104, 0.4, h(1))], gross_r=0.8, closed_at=h(5))
    assert (leg.price, leg.fraction, leg.at) == (pytest.approx(100), pytest.approx(0.6), h(5))
    short = final_leg("SHORT", 100, 2, [], gross_r=-1.0, closed_at=h(5))
    assert (short.price, short.fraction) == (pytest.approx(102), 1.0)
    assert final_leg("LONG", 100, 2, [Leg(104, 1.0, h(1))], 2.0, h(1)) is None


def test_net_is_gross_minus_costs():
    c = costs("LONG", 100, 98, T0, [Leg(104, 1.0, h(10))], 2.0, [FundingPoint(h(8), 0.0001, 100)], 0.02, 0.05)
    assert c.net_r == pytest.approx(2.0 - 0.036 - 0.005)


class Funding:
    """Public funding history: `rows` of (datetime, rate, mark price text), at most `cap` per call."""

    def __init__(self, rows=(), cap=1000, fail=False):
        self.rows, self.cap, self.fail, self.calls = rows, cap, fail, 0

    def fetch_funding_rate_history(self, symbol, since=None, limit=None, params=None):
        self.calls += 1
        if self.fail:
            raise RuntimeError("exchange down")
        out = [{"timestamp": int(t.timestamp() * 1000), "fundingRate": r, "info": {"markPrice": m}}
               for t, r, m in self.rows if t.timestamp() * 1000 >= since]
        return out[:min(limit, self.cap)]


def test_fetch_funding_pages_and_keeps_only_the_window():
    rows = [(h(i), 0.0001, "" if i == 1 else "101.5") for i in range(1, 2501)]
    pts = fetch_funding(Funding(rows), "X/USDT:USDT", T0, h(2400))
    assert len(pts) == 2400
    assert pts[0].mark_price is None and pts[1].mark_price == 101.5


@pytest.fixture
def store(tmp_path):
    return SignalStore(f"sqlite:///{tmp_path}/t.db")


@pytest.fixture
def closed(store):
    r = store.save(SignalPayload(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=100.0, stop_loss=98.0, take_profits=[104.0],
        rr=2.0, confidence=0.7, reasons=["t"], method="breakout-volume", htf="4h", ltf="1h", candle_ts=1_700_000_000))
    store.close_signal(r.id, "CLOSED_WIN", 2.0, r.created_at.replace(tzinfo=timezone.utc) + timedelta(hours=5), "TP")
    return r.id


def test_failed_funding_leaves_net_empty_then_a_later_run_fills_it(store, closed):
    cfg = load_config()
    assert fill_signal_costs(store, Funding(fail=True), cfg, since=None) == 0
    r = store.get(closed)
    assert r.net_r is None and (r.status, r.outcome_rr) == ("CLOSED_WIN", 2.0)
    assert fill_signal_costs(store, Funding(), cfg, since=None) == 1
    r = store.get(closed)
    assert r.fee_r == pytest.approx(0.051) and r.funding_r == 0   # taker both ways
    assert r.net_r == pytest.approx(1.949) and r.outcome_rr == 2.0
    assert fill_signal_costs(store, Funding(), cfg, since=None) == 0  # done once


def test_dry_run_writes_nothing(store, closed):
    assert fill_signal_costs(store, Funding(), load_config(), since=None, dry_run=True) == 1
    assert store.get(closed).net_r is None


def test_since_skips_older_trades(store, closed):
    later = datetime.now(timezone.utc) + timedelta(days=1)
    assert fill_signal_costs(store, Funding(), load_config(), since=later) == 0


def test_partials_taken_are_priced_at_their_levels(store):
    r = store.save(SignalPayload(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=100.0, stop_loss=98.0, take_profits=[104.0, 108.0],
        rr=4.0, confidence=0.7, reasons=["t"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000),
        management={"exits": [{"price": 104.0, "fraction": 0.4, "label": "TP1"}], "final": 108.0})
    t = r.created_at.replace(tzinfo=timezone.utc)
    store.set_excursions(r.id, 2, 0, tp1_hit_at=t + timedelta(hours=1), partials_hit=1)
    store.close_signal(r.id, "CLOSED_WIN", 0.4 * 2 + 0.6 * 4, t + timedelta(hours=10), "TP")
    assert fill_signal_costs(store, Funding(), load_config(), since=None) == 1
    assert store.get(r.id).fee_r == pytest.approx(0.0516)
