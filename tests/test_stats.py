from dataclasses import dataclass

import pytest

from service.stats import compute_stats


@dataclass
class _FakeRecord:
    status: str
    outcome_rr: float | None
    method: str = "trend-pullback"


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


def test_expired_signals_get_their_own_average_and_overall_blended_average():
    # Important #5 (final review): EXPIRED có outcome_rr (mark-to-market)
    # nhưng trước đó compute_stats bỏ qua hoàn toàn nhóm này — với
    # expire_after_bars nhỏ, EXPIRED là outcome phổ biến nhất, nên bỏ qua nó
    # khiến người vận hành đọc nhầm expectancy của thiểu số tín hiệu thành
    # của cả hệ thống.
    records = [
        _FakeRecord(status="CLOSED_WIN", outcome_rr=2.0),
        _FakeRecord(status="CLOSED_LOSS", outcome_rr=-1.0),
        _FakeRecord(status="EXPIRED", outcome_rr=0.5),
        _FakeRecord(status="EXPIRED", outcome_rr=-0.3),
    ]
    stats = compute_stats(records)
    assert stats["avg_expired_rr"] == pytest.approx(0.1)
    assert stats["overall_avg_rr"] == pytest.approx((2.0 - 1.0 + 0.5 - 0.3) / 4)


def test_expired_average_is_none_when_no_expired_signals():
    stats = compute_stats([_FakeRecord(status="CLOSED_WIN", outcome_rr=2.0)])
    assert stats["avg_expired_rr"] is None
    assert stats["overall_avg_rr"] == pytest.approx(2.0)
