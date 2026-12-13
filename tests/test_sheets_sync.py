from dataclasses import dataclass, field
from datetime import datetime, timezone

from service.sheets_sync import sync_to_sheet
from service.stats import compute_stats


@dataclass
class _FakeRecord:
    id: int = 1
    symbol: str = "BTC/USDT:USDT"
    direction: str = "LONG"
    entry: float = 100.0
    stop_loss: float = 95.0
    take_profits: list = field(default_factory=lambda: [110.0])
    rr: float = 2.0
    confidence: float = 0.7
    method: str = "trend-pullback"
    status: str = "CLOSED_WIN"
    outcome_rr: float | None = 2.0
    closed_at: datetime | None = field(
        default_factory=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc)
    )


class _FakeWorksheet:
    def __init__(self):
        self.updated_rows = None

    def clear(self):
        self.updated_rows = None

    def update(self, rows):
        self.updated_rows = rows


class _FakeSpreadsheet:
    def __init__(self):
        self.worksheets = {"Signals": _FakeWorksheet(), "Summary": _FakeWorksheet()}

    def worksheet(self, title):
        return self.worksheets[title]


class _FakeClient:
    def __init__(self):
        self.opened = _FakeSpreadsheet()

    def open_by_key(self, spreadsheet_id):
        self.spreadsheet_id = spreadsheet_id
        return self.opened


def test_sync_writes_signals_and_summary_tabs():
    client = _FakeClient()
    records = [_FakeRecord()]
    # Build stats via the real compute_stats, not a hand-rolled dict — per
    # service/stats.py's own docstring, this IS the shape the Summary tab
    # mirrors, so a hand-rolled stand-in can't catch a shape mismatch (that
    # is exactly how the recent_outcomes regression below went undetected).
    stats = compute_stats(records)
    sync_to_sheet("sheet-123", records, stats, risk_per_trade_usd=20.0, client=client)
    assert client.spreadsheet_id == "sheet-123"
    signals_rows = client.opened.worksheets["Signals"].updated_rows
    assert signals_rows[0][0] == "id"  # header row
    # User-requested simplification: drop the lot-size/step-size caveat from
    # the header too — plain field name now, same as every other column.
    assert "suggested_volume" in signals_rows[0]
    assert "suggested_volume_usdt" in signals_rows[0]
    assert not any("lot-size" in h for h in signals_rows[0])
    assert "BTC/USDT:USDT" in signals_rows[1]
    # _FakeRecord: entry=100.0, stop_loss=95.0, risk_per_trade_usd=20.0 ->
    # volume=4.0, notional = 4.0 * 100 = 400.0.
    assert 400.0 in signals_rows[1]
    summary_rows = client.opened.worksheets["Summary"].updated_rows
    assert any(row[0] == "win_rate" for row in summary_rows)
    # Final review (stats-feedback-filters plan), Important #1: compute_stats
    # now returns recent_outcomes (a list of dicts) — a Sheets cell can only
    # hold a scalar. Every Summary row's value must be a scalar, or gspread
    # either rejects the write (400) or writes garbage.
    for row in summary_rows:
        assert not isinstance(row[1], (dict, list)), f"non-scalar Summary cell: {row}"
