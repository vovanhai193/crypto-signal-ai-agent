from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from service.stats import compute_stats


@dataclass
class _FakeRecord:
    status: str
    outcome_rr: float | None
    method: str = "trend-pullback"
    symbol: str = "BTC/USDT:USDT"
    closed_at: datetime | None = None


def test_empty_records_does_not_crash():
    stats = compute_stats([])
    assert stats["closed"] == 0
    assert stats["win_rate"] is None


def test_all_active_no_closed_yet():
    records = [_FakeRecord(status="ACTIVE", outcome_rr=None) for _ in range(3)]
    stats = compute_stats(records)
    assert stats["active"] == 3
    assert stats["closed"] == 0
    assert stats["win_rate"] is None


def test_win_rate_and_rr_averages():
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0),
        _FakeRecord(status="CLOSED_WIN", outcome_rr=1.5),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0),
    ]
    stats = compute_stats(records)
    assert stats["wins"] == 2
    assert stats["losses"] == 1
    assert stats["win_rate"] == pytest.approx(2 / 3)
    assert stats["avg_win_rr"] == pytest.approx(1.75)
    assert stats["avg_loss_rr"] == pytest.approx(-1.0)


def test_breakdown_by_method():
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0, method="trend-pullback"),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, method="trend-pullback"),
        _FakeRecord(status="CLOSED_WIN", outcome_rr=1.5, method="breakout-retest"),
    ]
    stats = compute_stats(records)
    assert stats["by_method"]["trend-pullback"]["win_rate"] == pytest.approx(0.5)
    assert stats["by_method"]["breakout-retest"]["win_rate"] == pytest.approx(1.0)


def test_by_method_carries_the_same_fields_as_the_top_level():
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0, method="m"),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, method="m"),
        _FakeRecord(status="EXPIRED", outcome_rr=0.4, method="m"),
        _FakeRecord(status="CLOSED_BE", outcome_rr=0.0, method="m"),
        _FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None, method="m"),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, method="other"),
    ]
    stats = compute_stats(records)
    m = stats["by_method"]["m"]
    assert m == {"total": 5, "active": 1, "wins": 1, "losses": 1, "expired": 1, "breakeven": 1,
                 "win_rate": 0.5, "overall_avg_rr": pytest.approx(1.4 / 4), "total_rr": pytest.approx(1.4)}
    mine = compute_stats([r for r in records if r.method == "m"])
    for key in ("active", "wins", "losses", "expired", "breakeven", "win_rate", "overall_avg_rr", "total_rr"):
        assert m[key] == pytest.approx(mine[key])
    assert stats["by_method"]["other"]["total_rr"] == pytest.approx(-1.0)


def test_total_rr_sums_every_closed_trade_and_is_none_without_any():
    stats = compute_stats([
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0),
        _FakeRecord(status="EXPIRED", outcome_rr=-0.3),
        _FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None),
    ])
    assert stats["total_rr"] == pytest.approx(0.7)
    assert compute_stats([_FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None)])["total_rr"] is None


def test_trades_closed_by_time_count_as_wins_losses_and_breakevens():
    def late(status, r):
        record = _FakeRecord(status=status, outcome_rr=r, method="m")
        record.close_reason = "EXPIRED"
        return record

    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0, method="m"),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, method="m"),
        late("CLOSED_WIN", 0.9), late("CLOSED_BE", 0.2), late("CLOSED_LOSS", -0.3),
    ]
    stats = compute_stats(records)
    assert (stats["wins"], stats["losses"], stats["breakeven"], stats["closed"]) == (2, 2, 1, 4)
    assert stats["win_rate"] == 0.5 and stats["expectancy_rr"] == pytest.approx((2.9 - 1.3) / 4)
    assert stats["expired"] == 3 and stats["avg_expired_rr"] == pytest.approx(0.8 / 3)
    # each trade's R is counted once although it is in two groups
    assert stats["total_rr"] == pytest.approx(1.8) and stats["overall_avg_rr"] == pytest.approx(1.8 / 5)
    m = stats["by_method"]["m"]
    assert (m["wins"], m["losses"], m["breakeven"], m["expired"], m["win_rate"]) == (2, 2, 1, 3, 0.5)
    assert m["total_rr"] == pytest.approx(1.8)


def test_expired_average_is_none_when_no_expired_signals():
    stats = compute_stats([_FakeRecord(status="CLOSED_WIN", outcome_rr=2.0)])
    assert stats["avg_expired_rr"] is None
    assert stats["overall_avg_rr"] == pytest.approx(2.0)


def test_recent_outcomes_returns_resolved_sorted_newest_first():
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0, closed_at=base),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0, closed_at=base + timedelta(hours=1)),
        _FakeRecord(status="EXPIRED", outcome_rr=0.3, closed_at=base + timedelta(hours=2)),
        _FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None),  # phải bị loại
    ]
    stats = compute_stats(records)
    outcomes = stats["recent_outcomes"]
    assert len(outcomes) == 3  # ACTIVE bị loại
    assert outcomes[0]["status"] == "EXPIRED"  # mới nhất trước
    assert outcomes[0]["outcome_rr"] == pytest.approx(0.3)
    assert outcomes[-1]["status"] == "CLOSED_WIN"  # cũ nhất cuối


def test_recent_outcomes_respects_recent_limit():
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=1.0, closed_at=base + timedelta(hours=i))
        for i in range(7)
    ]
    stats = compute_stats(records, recent_limit=3)
    assert len(stats["recent_outcomes"]) == 3


def test_recent_outcomes_empty_when_nothing_resolved():
    stats = compute_stats([_FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None)])
    assert stats["recent_outcomes"] == []


def test_breakeven_is_neither_win_nor_loss_but_counts_in_the_overall_average():
    stats = compute_stats([
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0),
        _FakeRecord(status="CLOSED_BE", outcome_rr=0.0),
    ])
    assert stats["breakeven"] == 1 and stats["closed"] == 2 and stats["win_rate"] == 0.5
    assert stats["overall_avg_rr"] == 1 / 3
    assert stats["by_model"]["unknown"]["breakeven"] == 1


def test_stats_break_down_by_quality_tier_and_close_reason():
    from types import SimpleNamespace
    from datetime import datetime, timezone

    from service.stats import compute_stats

    def rec(status, rr, tier, reason):
        return SimpleNamespace(status=status, outcome_rr=rr, quality_tier=tier, close_reason=reason, method="m",
                               symbol="X", closed_at=datetime(2026, 12, 19, tzinfo=timezone.utc), model=None)

    s = compute_stats([rec("CLOSED_WIN", 1.5, "high_q", "TP"), rec("CLOSED_LOSS", -1.0, "standard", "STOP"),
                       rec("CLOSED_LOSS", -0.4, "high_q", "INVALIDATED"), rec("ACTIVE", None, None, None)])
    assert s["by_quality_tier"]["high_q"] == {"total": 2, "wins": 1, "losses": 1, "win_rate": 0.5,
                                              "overall_avg_rr": pytest.approx(0.55)}
    assert s["by_quality_tier"]["unlabelled"]["total"] == 1
    assert set(s["by_close_reason"]) == {"TP", "STOP", "INVALIDATED"}


def test_stats_split_by_fib_label():
    from dataclasses import replace

    win, loss = _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0), _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0)
    records = [win, loss, _FakeRecord(status="ACTIVE", outcome_rr=None)]
    for r, label in zip(records, (True, False, None)):
        r.fib_zone = label
    by = compute_stats(records)["by_fib_zone"]
    assert by["in_zone"]["wins"] == 1 and by["outside"]["losses"] == 1 and by["unlabelled"]["total"] == 1
    # records from before the column existed count as unlabelled
    assert compute_stats([replace(win)])["by_fib_zone"]["unlabelled"]["wins"] == 1


def test_stats_split_by_poc_label():
    from dataclasses import replace

    win, loss = _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0), _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0)
    records = [win, loss, _FakeRecord(status="ACTIVE", outcome_rr=None)]
    for r, label in zip(records, (True, False, None)):
        r.poc_zone = label
    by = compute_stats(records)["by_poc_zone"]
    assert by["in_zone"]["wins"] == 1 and by["outside"]["losses"] == 1 and by["unlabelled"]["total"] == 1
    # records from before the column existed count as unlabelled
    assert compute_stats([replace(win)])["by_poc_zone"]["unlabelled"]["wins"] == 1


def test_stats_split_by_zone_type():
    win, loss = _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0), _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0)
    other = _FakeRecord(status="CLOSED_WIN", outcome_rr=1.0)
    win.zone_type, loss.zone_type = "order_block+ema50", "prior_high"
    by = compute_stats([win, loss, other])["by_zone_type"]
    assert by["order_block+ema50"]["wins"] == 1 and by["prior_high"]["losses"] == 1
    assert by["unlabelled"]["total"] == 1   # other methods / rows from before the column
    win.pattern = "engulfing"
    by = compute_stats([win, loss])["by_pattern"]
    assert by["engulfing"]["wins"] == 1 and by["unlabelled"]["losses"] == 1


def test_weekly_stats_groups_closed_trades_by_week_in_utc7():
    from dataclasses import dataclass
    from datetime import datetime, timedelta, timezone

    from service.stats import weekly_stats

    @dataclass
    class R:
        status: str
        outcome_rr: float | None
        created_at: datetime
        closed_at: datetime | None
        method: str = "trend-pullback"

    utc = timezone.utc
    ict = timezone(timedelta(hours=7))
    recs = [
        # Sunday 2026-12-13 18:00 UTC = Monday 01:00 UTC+7: the week of 14/12, not 7/12.
        R("CLOSED_WIN", 2.0, datetime(2026, 12, 13, 10, tzinfo=utc), datetime(2026, 12, 13, 18, tzinfo=utc)),
        R("CLOSED_LOSS", -1.0, datetime(2026, 12, 15, tzinfo=utc), datetime(2026, 12, 16), method="breakout-volume"),
        R("EXPIRED", 0.5, datetime(2026, 12, 16, tzinfo=utc), datetime(2026, 12, 18, tzinfo=utc)),
        R("CLOSED_BE", 0.0, datetime(2026, 12, 20, tzinfo=utc), datetime(2026, 12, 22, tzinfo=utc)),
        R("ACTIVE", None, datetime(2026, 12, 22, tzinfo=utc), None),
    ]
    weeks = weekly_stats(recs, ict)
    assert [str(w["week_start"]) for w in weeks] == ["2026-12-21", "2026-12-14", "2026-12-07"]
    w = weeks[1]
    assert (w["closed"], w["wins"], w["losses"], w["expired"]) == (3, 1, 1, 1)
    assert w["win_rate"] == 0.5 and w["total_rr"] == 1.5 and w["avg_rr"] == 0.5
    assert w["by_method"] == {"trend-pullback": 2.5, "breakout-volume": -1.0}
    assert w["opened"] == 3  # created 15/12, 16/12, 20/12 (UTC+7 week of 14/12)
    assert weeks[0]["breakeven"] == 1 and weeks[0]["win_rate"] is None and weeks[0]["opened"] == 1
    # the week of 7/12 only opened a trade (created Sunday 17:00 UTC+7), closed nothing
    assert weeks[2]["opened"] == 1 and weeks[2]["closed"] == 0 and weeks[2]["total_rr"] is None


def test_net_r_is_summed_over_the_trades_that_have_it():
    a = _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0)
    a.net_r = 1.9
    b = _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0)
    b.net_r = -1.05
    c = _FakeRecord(status="CLOSED_WIN", outcome_rr=1.0)  # not priced yet
    stats = compute_stats([a, b, c])
    assert stats["total_net_r"] == pytest.approx(0.85) and stats["net_count"] == 2
    assert compute_stats([c])["total_net_r"] is None
