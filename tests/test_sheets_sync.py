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
    created_at: datetime = field(
        default_factory=lambda: datetime(2025, 12, 31, tzinfo=timezone.utc)
    )
    closed_at: datetime | None = field(
        default_factory=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc)
    )


class _FakeWorksheet:
    # Like the real tabs (created by _worksheet with a fixed grid): the Sheets
    # API rejects a write wider than the grid ("exceeds grid limits").
    def __init__(self, col_count=20):
        self.updated_rows = None
        self.formatted_ranges = []
        self.frozen_rows = None
        self.auto_resized_cols = None
        self.col_count = col_count

    def clear(self):
        self.updated_rows = None

    def add_cols(self, n):
        self.col_count += n

    def update(self, rows):
        width = max(len(r) for r in rows)
        if width > self.col_count:
            raise RuntimeError(f"exceeds grid limits: {width} > {self.col_count} columns")
        self.updated_rows = rows

    def format(self, cell_range, format_dict):
        self.formatted_ranges.append((cell_range, format_dict))

    def batch_format(self, formats):
        for entry in formats:
            self.formatted_ranges.append((entry["range"], entry["format"]))

    def freeze(self, rows=None):
        self.frozen_rows = rows

    def columns_auto_resize(self, start_column_index, end_column_index):
        self.auto_resized_cols = (start_column_index, end_column_index)


class _FakeSpreadsheet:
    def __init__(self):
        self.worksheets = {"Signals": _FakeWorksheet(), "Summary": _FakeWorksheet(), "Weekly": _FakeWorksheet()}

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
    for row in summary_rows[1:]:  # row 0 is the header ("Metric"/"Value")
        assert not isinstance(row[1], (dict, list)), f"non-scalar Summary cell: {row}"


def test_sync_styles_header_row_on_both_tabs():
    # Sheet is fully rewritten every sync (module docstring) — formatting
    # must be re-applied every run too, not just set once by hand in the UI.
    client = _FakeClient()
    stats = compute_stats([_FakeRecord()])
    sync_to_sheet("sheet-123", [_FakeRecord()], stats, risk_per_trade_usd=20.0, client=client)

    for title in ("Signals", "Summary"):
        ws = client.opened.worksheets[title]
        assert ws.frozen_rows == 1
        assert ws.formatted_ranges, f"{title}: no header format applied"
        cell_range, format_dict = ws.formatted_ranges[0]
        assert cell_range.startswith("A1:") and cell_range.endswith("1")
        assert format_dict["textFormat"]["bold"] is True
        # Regression: chỉ set backgroundColor + bold, không set màu chữ ->
        # chữ thừa hưởng foregroundColor cũ còn sót lại trên Sheet (từng bị
        # trắng, khó đọc trên nền sáng) vì .clear() không xoá formatting.
        assert format_dict["textFormat"]["foregroundColor"] == {"red": 0.1, "green": 0.1, "blue": 0.15}
        assert ws.auto_resized_cols == (0, len(ws.updated_rows[0]))


def test_sync_includes_created_at_and_closed_at_timestamps():
    # Trọng tâm review của người dùng: thiếu cột thời gian mở/đóng lệnh làm
    # Sheet không trả lời được "lúc nào" — thêm created_at/closed_at, quy
    # đổi sang giờ Việt Nam (+7, khác GET /signals vốn trả UTC) và cắt tới
    # giây (bỏ microsecond) để đọc trên Sheet không bị rối.
    client = _FakeClient()
    record = _FakeRecord()
    sync_to_sheet("sheet-123", [record], compute_stats([record]), risk_per_trade_usd=20.0, client=client)
    header = client.opened.worksheets["Signals"].updated_rows[0]
    row = client.opened.worksheets["Signals"].updated_rows[1]
    assert "created_at" in header and "closed_at" in header
    assert row[header.index("created_at")] == "2025-12-31T07:00:00+07:00"
    assert row[header.index("closed_at")] == "2026-01-01T07:00:00+07:00"


def test_sync_puts_created_at_as_second_column_right_after_id():
    client = _FakeClient()
    record = _FakeRecord()
    sync_to_sheet("sheet-123", [record], compute_stats([record]), risk_per_trade_usd=20.0, client=client)
    header = client.opened.worksheets["Signals"].updated_rows[0]
    assert header[0] == "id"
    assert header[1] == "created_at"


def test_sync_truncates_timestamp_to_second_precision():
    client = _FakeClient()
    record = _FakeRecord(created_at=datetime(2026, 3, 4, 5, 6, 7, 891234, tzinfo=timezone.utc))
    sync_to_sheet("sheet-123", [record], compute_stats([record]), risk_per_trade_usd=20.0, client=client)
    header = client.opened.worksheets["Signals"].updated_rows[0]
    row = client.opened.worksheets["Signals"].updated_rows[1]
    assert "." not in row[header.index("created_at")]  # không còn microsecond


def test_sync_renders_closed_at_as_empty_string_for_open_signals():
    # Signal còn ACTIVE chưa có closed_at (None) — None không phải giá trị
    # scalar hợp lệ để gspread ghi vào ô, phải thành chuỗi rỗng, không phải
    # "None" (sẽ trông như dữ liệu thật) hay lỗi serialize.
    client = _FakeClient()
    record = _FakeRecord(status="ACTIVE", outcome_rr=None, closed_at=None)
    sync_to_sheet("sheet-123", [record], compute_stats([record]), risk_per_trade_usd=20.0, client=client)
    header = client.opened.worksheets["Signals"].updated_rows[0]
    row = client.opened.worksheets["Signals"].updated_rows[1]
    assert row[header.index("closed_at")] == ""


def test_sync_colors_each_row_background_by_status():
    client = _FakeClient()
    win = _FakeRecord(id=1, status="CLOSED_WIN")
    loss = _FakeRecord(id=2, status="CLOSED_LOSS")
    records = [win, loss]
    sync_to_sheet("sheet-123", records, compute_stats(records), risk_per_trade_usd=20.0, client=client)

    ws = client.opened.worksheets["Signals"]
    formats = dict(ws.formatted_ranges)  # range -> format dict
    # win là dòng 2 (dòng 1 là header), loss là dòng 3.
    assert formats["A2:AF2"]["backgroundColor"] == {"red": 0.85, "green": 0.94, "blue": 0.85}
    assert formats["A3:AF3"]["backgroundColor"] == {"red": 0.97, "green": 0.85, "blue": 0.85}


def test_sync_skips_coloring_rows_with_unknown_status():
    # Phòng khi status lạ (lỗi dữ liệu, giá trị tương lai chưa biết) — bỏ
    # qua tô màu thay vì raise hay tô bừa, không phải lỗi hệ thống.
    client = _FakeClient()
    record = _FakeRecord(id=1, status="SOME_FUTURE_STATUS")
    sync_to_sheet("sheet-123", [record], compute_stats([record]), risk_per_trade_usd=20.0, client=client)
    ws = client.opened.worksheets["Signals"]
    formats = dict(ws.formatted_ranges)
    assert "A2:O2" not in formats


def test_sync_truncates_signals_to_max_rows_keeping_most_recent():
    # DB giữ toàn bộ lịch sử signal vĩnh viễn (không prune) — Sheet chỉ là
    # mirror tiện lợi để nhìn nhanh, không phải nguồn sự thật (module
    # docstring), nên không cần/nên phình theo DB vô hạn. records giả định
    # tới theo thứ tự cũ->mới, giống store.list_all() (không có ORDER BY,
    # SQLite trả theo rowid = thứ tự chèn).
    client = _FakeClient()
    records = [_FakeRecord(id=i) for i in range(5)]
    sync_to_sheet(
        "sheet-123", records, compute_stats(records), risk_per_trade_usd=20.0,
        client=client, max_rows=3,
    )
    signals_rows = client.opened.worksheets["Signals"].updated_rows
    assert len(signals_rows) == 1 + 3  # header + 3 dòng gần nhất
    assert [row[0] for row in signals_rows[1:]] == [2, 3, 4]


def test_sync_default_max_rows_does_not_truncate_small_record_counts():
    client = _FakeClient()
    records = [_FakeRecord(id=i) for i in range(5)]
    sync_to_sheet("sheet-123", records, compute_stats(records), risk_per_trade_usd=20.0, client=client)
    signals_rows = client.opened.worksheets["Signals"].updated_rows
    assert len(signals_rows) == 1 + 5


def test_sync_adds_metric_value_header_to_summary_tab():
    client = _FakeClient()
    stats = compute_stats([_FakeRecord()])
    sync_to_sheet("sheet-123", [_FakeRecord()], stats, risk_per_trade_usd=20.0, client=client)
    summary_rows = client.opened.worksheets["Summary"].updated_rows
    assert summary_rows[0] == ["Metric", "Tất cả", _FakeRecord().method]


def test_summary_shows_total_r_and_pnl_in_usd_per_column():
    client = _FakeClient()
    records = [_FakeRecord(id=1, method="a", status="CLOSED_WIN", outcome_rr=2.0),
               _FakeRecord(id=2, method="b", status="CLOSED_LOSS", outcome_rr=-1.0),
               _FakeRecord(id=3, method="b", status="ACTIVE", outcome_rr=None, closed_at=None)]
    sync_to_sheet("sheet-123", records, compute_stats(records), risk_per_trade_usd=20.0, client=client)
    rows = {row[0]: row[1:] for row in client.opened.worksheets["Summary"].updated_rows}
    assert rows["Metric"] == ["Tất cả", "a", "b"]
    assert rows["total_rr"] == [1.0, 2.0, -1.0]
    assert rows["total_pnl_usd"] == [20.0, 40.0, -20.0]


# --- Shadow tabs -------------------------------------------------------------

@dataclass
class _FakeShadow(_FakeRecord):
    skip_reason: str = "rr_below_min"
    errors: list | None = None
    confidence: float | None = None


def _shadow_client():
    client = _FakeClient()
    client.opened.worksheets["Shadow"] = _FakeWorksheet()
    client.opened.worksheets["Shadow Summary"] = _FakeWorksheet()
    return client


def test_shadow_sync_writes_rows_with_skip_reason_and_errors():
    from service.sheets_sync import sync_shadow_to_sheet

    client = _shadow_client()
    shadows = [
        _FakeShadow(id=1),
        _FakeShadow(id=2, skip_reason="rejected_by_service", errors=["rr_below_min", "price_drift_exceeded"],
                    status="CLOSED_LOSS", outcome_rr=-1.0),
    ]
    sync_shadow_to_sheet("sheet-123", shadows, client=client)

    rows = client.opened.worksheets["Shadow"].updated_rows
    header = rows[0]
    assert "skip_reason" in header and "errors" in header
    assert rows[2][header.index("skip_reason")] == "rejected_by_service"
    assert rows[2][header.index("errors")] == "rr_below_min, price_drift_exceeded"
    assert rows[1][header.index("errors")] == ""
    # Every cell must be a scalar for the Sheets API.
    for row in rows:
        assert not any(isinstance(cell, (dict, list)) for cell in row), row
    # Same status colors as the Signals tab.
    assert any(rng.startswith("A3:") for rng, _ in client.opened.worksheets["Shadow"].formatted_ranges)


def test_shadow_summary_has_one_row_per_group_with_win_rate_and_expectancy():
    from service.sheets_sync import sync_shadow_to_sheet

    client = _shadow_client()
    shadows = [
        _FakeShadow(id=1, status="CLOSED_WIN", outcome_rr=0.8),
        _FakeShadow(id=2, status="CLOSED_LOSS", outcome_rr=-1.0),
        _FakeShadow(id=3, skip_reason="rejected_by_service", errors=["price_drift_exceeded"],
                    status="CLOSED_WIN", outcome_rr=2.0),
    ]
    sync_shadow_to_sheet("sheet-123", shadows, client=client)

    rows = client.opened.worksheets["Shadow Summary"].updated_rows
    header = rows[0]
    by_group = {(r[0], r[1], r[2]): dict(zip(header, r)) for r in rows[1:]}
    m = shadows[0].method
    assert by_group[("(all methods)", "all", "")]["total_signals"] == 3
    assert by_group[(m, "all", "")]["total_signals"] == 3
    assert by_group[(m, "skip_reason", "rr_below_min")]["win_rate"] == 0.5
    assert by_group[(m, "skip_reason", "rr_below_min")]["expectancy_rr"] == round(0.5 * 0.8 + 0.5 * -1.0, 2)
    assert by_group[(m, "service_error", "price_drift_exceeded")]["wins"] == 1
    for row in rows:
        assert not any(isinstance(cell, (dict, list)) for cell in row), row


def test_shadow_tabs_group_by_zone_strength_and_pattern():
    from service.sheets_sync import sync_shadow_to_sheet

    client = _shadow_client()
    strong, weak, other = _FakeShadow(id=1, status="CLOSED_WIN", outcome_rr=3.0), _FakeShadow(id=2), _FakeShadow(id=3)
    strong.pattern, strong.setup_score = "engulfing", 8.0
    strong.context = {"d1": {"label": "with"}, "btc": None, "funding": {"label": "pay"}}
    weak.pattern, weak.setup_score = "hammer", 3.0
    other.setup_score = 0.6          # another method's score: not grouped
    sync_shadow_to_sheet("sheet-123", [strong, weak, other], client=client)
    rows = client.opened.worksheets["Shadow"].updated_rows
    header = rows[0]
    assert [(r[header.index("setup_score")], r[header.index("pattern")]) for r in rows[1:]] == [
        (8.0, "engulfing"), (3.0, "hammer"), (0.6, "")]
    assert [r[header.index("context")] for r in rows[1:]] == ["d1 with, funding pay", "", ""]
    summary = client.opened.worksheets["Shadow Summary"].updated_rows
    groups = {(r[1], r[2]) for r in summary[1:] if r[1] in ("setup_score", "pattern")}
    assert groups == {("setup_score", 8.0), ("setup_score", 3.0), ("pattern", "engulfing"), ("pattern", "hammer")}


def test_shadow_sync_truncates_rows_but_summary_counts_everything():
    from service.sheets_sync import sync_shadow_to_sheet

    client = _shadow_client()
    shadows = [_FakeShadow(id=i) for i in range(1, 6)]
    sync_shadow_to_sheet("sheet-123", shadows, client=client, max_rows=2)
    rows = client.opened.worksheets["Shadow"].updated_rows
    assert [r[0] for r in rows[1:]] == [4, 5]
    summary = client.opened.worksheets["Shadow Summary"].updated_rows
    assert summary[1][3] == 5  # "all methods" row, total_signals



def test_signals_and_shadow_tabs_end_with_model_excursion_and_price_columns():
    from service.sheets_sync import sync_shadow_to_sheet

    client = _shadow_client()
    rec = _FakeRecord()
    rec.model = "deepseek/deepseek-v4-flash"
    sync_to_sheet("sheet-123", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    rows = client.opened.worksheets["Signals"].updated_rows
    assert rows[0][-11:] == ["model", "mfe_r", "mae_r", "last_price", "current_r", "price_at", "tp1_hit_at",
                            "review_verdict", "setup_score", "pattern", "context"]
    assert rows[1][rows[0].index("model")] == "deepseek/deepseek-v4-flash"

    sync_shadow_to_sheet("sheet-123", [_FakeShadow()], client=client)  # no model attr set -> ""
    shadow_rows = client.opened.worksheets["Shadow"].updated_rows
    assert shadow_rows[0][-8:] == ["model", "mfe_r", "mae_r", "last_price", "current_r", "price_at", "tp1_hit_at",
                                   "context"]
    assert shadow_rows[1][-8:] == [""] * 8



def test_excursions_are_rounded_into_the_sheet():
    rec = _FakeRecord()
    rec.mfe_r, rec.mae_r = 1.23456, 0.5
    client = _FakeClient()
    sync_to_sheet("sheet-123", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    assert client.opened.worksheets["Signals"].updated_rows[1][-10:-8] == [1.23, 0.5]


def test_rounding_helpers():
    from service.sheets_sync import _round_price, _round_sig, _round_stat, _tp_text

    assert _round_price(0.04805029698974325) == 0.0480503
    assert _round_price(47473.0100001) == 47473.01 and _round_price(104523.4000002) == 104523.4
    assert _round_price(0.58706405) == 0.587064
    assert _round_price(None) == ""
    assert _tp_text([0.5611, 0.495300001]) == "0.5611, 0.4953"
    assert _round_sig(28158.123, 4) == 28160 and _round_sig(0.040312, 4) == 0.04031
    assert _round_stat("win_rate", 1 / 3) == 0.333
    assert _round_stat("expectancy_rr", 0.69234) == 0.69
    assert _round_stat("total_signals", 7) == 7 and _round_stat("win_rate", None) is None


def test_signal_row_numbers_are_rounded():
    rec = _FakeRecord()
    rec.entry, rec.stop_loss, rec.take_profits = 0.04734, 0.04805029698974325, [0.04591000001]
    rec.rr, rec.confidence, rec.outcome_rr = 2.0132423769906405, 0.675, 3.0932203389830404
    client = _FakeClient()
    sync_to_sheet("s", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    header, row = client.opened.worksheets["Signals"].updated_rows[:2]
    get = lambda k: row[header.index(k)]
    assert get("stop_loss") == 0.0480503 and get("take_profits") == "0.04591"
    assert get("rr") == 2.01 and get("outcome_rr") == 3.09 and get("confidence") == 0.68
    assert get("suggested_volume") == 28160 and get("suggested_volume_usdt") == 1332.96
    for key, *values in client.opened.worksheets["Summary"].updated_rows[1:]:
        for value in values:
            if isinstance(value, float):
                assert value == round(value, 3), (key, value)


def test_sync_all_writes_live_and_shadow_tabs_and_isolates_failures(monkeypatch):
    from types import SimpleNamespace

    import service.sheets_sync as ss

    cfg = SimpleNamespace(
        sheets=SimpleNamespace(enabled=True, spreadsheet_id="sid", max_rows=500),
        risk=SimpleNamespace(risk_per_trade_usd=20.0),
    )
    store = SimpleNamespace(list_all=lambda: [_FakeRecord()], list_all_shadows=lambda: [])
    calls = []

    def live(*a, **k):
        calls.append("live")
        raise RuntimeError("quota")

    monkeypatch.setattr(ss, "sync_to_sheet", live)
    monkeypatch.setattr(ss, "sync_shadow_to_sheet", lambda *a, **k: calls.append("shadow"))
    assert ss.sync_all(cfg, store) is False  # live tab failed...
    assert calls == ["live", "shadow"]        # ...but the shadow tab still synced

    cfg.sheets.enabled = False
    calls.clear()
    assert ss.sync_all(cfg, store) is True and calls == []



def test_current_price_columns_only_for_active_rows():
    from datetime import datetime, timezone

    live = _FakeRecord()  # LONG entry 100 / SL 95
    live.status, live.last_price = "ACTIVE", 103.123456789
    live.price_at = datetime(2026, 12, 14, 18, 15, 3, tzinfo=timezone.utc)
    closed = _FakeRecord()
    closed.status, closed.last_price = "CLOSED_WIN", 110.0
    closed.price_at = live.price_at
    client = _FakeClient()
    sync_to_sheet("s", [live, closed], compute_stats([live, closed]), risk_per_trade_usd=20.0, client=client)
    header, row_live, row_closed = client.opened.worksheets["Signals"].updated_rows[:3]
    get = lambda row, k: row[header.index(k)]
    assert get(row_live, "last_price") == 103.1235
    assert get(row_live, "current_r") == 0.62
    assert get(row_live, "price_at") == "2026-12-15T01:15:03+07:00"
    # Closed: final result lives in outcome_rr; a stale "current" price would mislead.
    assert [get(row_closed, k) for k in ("last_price", "current_r", "price_at")] == ["", "", ""]


def test_current_r_counts_the_half_banked_at_tp1():
    from datetime import datetime, timezone

    rec = _FakeRecord()  # LONG entry 100 / SL 95
    rec.status, rec.take_profits, rec.last_price = "ACTIVE", [105.0, 110.0], 100.0
    rec.tp1_hit_at = datetime(2026, 12, 14, 21, 0, tzinfo=timezone.utc)
    client = _FakeClient()
    sync_to_sheet("s", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    header, row = client.opened.worksheets["Signals"].updated_rows[:2]
    # Half banked at TP1 (+1R) + half at entry (0R) = +0.5R.
    assert row[header.index("current_r")] == 0.5
    assert row[header.index("tp1_hit_at")] == "2026-12-15T04:00:00+07:00"



def test_tabs_narrower_than_the_header_are_widened_before_writing():
    client = _FakeClient()
    rec = _FakeRecord()
    sync_to_sheet("s", [rec], compute_stats([rec]), risk_per_trade_usd=20.0, client=client)
    ws = client.opened.worksheets["Signals"]
    assert ws.updated_rows is not None and ws.col_count >= len(ws.updated_rows[0]) > 20


def test_open_trades_past_tp1_show_their_own_status_and_color():
    from datetime import datetime, timezone

    from service.sheets_sync import sync_shadow_to_sheet

    plain = _FakeRecord()
    plain.status = "ACTIVE"
    tp1 = _FakeRecord()
    tp1.status, tp1.take_profits = "ACTIVE", [105.0, 110.0]
    tp1.tp1_hit_at = datetime(2026, 12, 14, 21, 0, tzinfo=timezone.utc)
    closed = _FakeRecord()  # CLOSED_WIN that had hit TP1: final status wins
    closed.tp1_hit_at = tp1.tp1_hit_at
    client = _FakeClient()
    sync_to_sheet("s", [plain, tp1, closed], compute_stats([plain, tp1, closed]),
                  risk_per_trade_usd=20.0, client=client)
    ws = client.opened.worksheets["Signals"]
    header = ws.updated_rows[0]
    assert [row[header.index("status")] for row in ws.updated_rows[1:]] == [
        "ACTIVE", "ACTIVE · TP1", "CLOSED_WIN"]
    colors = dict(ws.formatted_ranges)
    assert colors["A2:AF2"]["backgroundColor"] != colors["A3:AF3"]["backgroundColor"]
    assert colors["A3:AF3"]["backgroundColor"] not in (
        colors["A2:AF2"]["backgroundColor"], colors["A4:AF4"]["backgroundColor"])

    client = _shadow_client()
    shadow = _FakeShadow()
    shadow.status, shadow.take_profits, shadow.tp1_hit_at = "ACTIVE", [105.0, 110.0], tp1.tp1_hit_at
    sync_shadow_to_sheet("s", [shadow], client=client)
    rows = client.opened.worksheets["Shadow"].updated_rows
    assert rows[1][rows[0].index("status")] == "ACTIVE · TP1"


def test_open_single_tp_trades_show_their_stage():
    from service.sheets_sync import _STATUS_COLORS, _display_status

    rec = _FakeRecord()  # LONG entry 100 / SL 95
    rec.status, rec.take_profits, rec.be_hit_at = "ACTIVE", [124.0], 1
    assert _display_status(rec) == "ACTIVE · SL entry"
    rec.tp1_hit_at = 1
    assert _display_status(rec) == "ACTIVE · 3R"
    assert {"ACTIVE · SL entry", "ACTIVE · 3R", "CLOSED_BE"} <= set(_STATUS_COLORS)


def test_shadow_summary_never_blends_two_methods():
    from service.sheets_sync import sync_shadow_to_sheet

    client = _shadow_client()
    a = _FakeShadow(id=1, status="CLOSED_WIN", outcome_rr=2.0)
    b = _FakeShadow(id=2, status="CLOSED_LOSS", outcome_rr=-1.0)
    b.method = "liquidity-sweep"
    sync_shadow_to_sheet("sheet-123", [a, b], client=client)
    rows = client.opened.worksheets["Shadow Summary"].updated_rows
    header = rows[0]
    by = {(r[0], r[1], r[2]): dict(zip(header, r)) for r in rows[1:]}
    assert by[(a.method, "skip_reason", "rr_below_min")]["wins"] == 1
    assert by[("liquidity-sweep", "skip_reason", "rr_below_min")]["losses"] == 1


def test_summary_has_one_column_per_method():
    a, b = _FakeRecord(), _FakeRecord()
    b.method = "liquidity-sweep"
    a.status, a.outcome_rr = "CLOSED_WIN", 2.0
    b.status, b.outcome_rr = "CLOSED_LOSS", -1.0
    client = _FakeClient()
    sync_to_sheet("s", [a, b], compute_stats([a, b]), risk_per_trade_usd=20.0, client=client)
    header, *rows = client.opened.worksheets["Summary"].updated_rows
    assert header == ["Metric", "Tất cả", "liquidity-sweep", a.method]
    by = {row[0]: row for row in rows}
    assert by["wins"][1:] == [1, 0, 1] and by["losses"][1:] == [1, 1, 0]


def test_fib_label_gets_a_column_and_its_own_summary_groups():
    from service.sheets_sync import sync_shadow_to_sheet

    a, b, c = _FakeRecord(id=1), _FakeRecord(id=2), _FakeRecord(id=3)
    a.fib_zone, b.fib_zone = True, False
    b.status, b.outcome_rr = "CLOSED_LOSS", -1.0
    client = _FakeClient()
    sync_to_sheet("s", [a, b, c], compute_stats([a, b, c]), risk_per_trade_usd=20.0, client=client)
    header, *rows = client.opened.worksheets["Signals"].updated_rows
    assert [row[header.index("fib_zone")] for row in rows] == ["✓", "✗", ""]
    summary_header, *summary = client.opened.worksheets["Summary"].updated_rows
    assert summary_header[-2:] == ["Fibo ✓", "Fibo ✗"]
    by = {row[0]: row for row in summary}
    assert by["wins"][-2:] == [1, 0] and by["losses"][-2:] == [0, 1]

    client = _shadow_client()
    s1, s2 = _FakeShadow(id=1), _FakeShadow(id=2, status="CLOSED_LOSS", outcome_rr=-1.0)
    s1.fib_zone, s2.fib_zone = True, False
    sync_shadow_to_sheet("s", [s1, s2], client=client)
    shadow_header, *shadow_rows = client.opened.worksheets["Shadow"].updated_rows
    assert [row[shadow_header.index("fib_zone")] for row in shadow_rows] == ["✓", "✗"]
    header, *rows = client.opened.worksheets["Shadow Summary"].updated_rows
    groups = {(r[0], r[1], r[2]): dict(zip(header, r)) for r in rows}
    assert groups[(s1.method, "fib_zone", "in_zone")]["wins"] == 1
    assert groups[(s1.method, "fib_zone", "outside")]["losses"] == 1


def test_poc_label_gets_a_column_and_its_own_summary_groups():
    from service.sheets_sync import sync_shadow_to_sheet

    a, b, c = _FakeRecord(id=1), _FakeRecord(id=2), _FakeRecord(id=3)
    a.poc_zone, b.poc_zone = True, False
    b.status, b.outcome_rr = "CLOSED_LOSS", -1.0
    client = _FakeClient()
    sync_to_sheet("s", [a, b, c], compute_stats([a, b, c]), risk_per_trade_usd=20.0, client=client)
    header, *rows = client.opened.worksheets["Signals"].updated_rows
    assert [row[header.index("poc_zone")] for row in rows] == ["✓", "✗", ""]
    summary_header, *summary = client.opened.worksheets["Summary"].updated_rows
    assert summary_header[-2:] == ["PoC ✓", "PoC ✗"]
    by = {row[0]: row for row in summary}
    assert by["wins"][-2:] == [1, 0] and by["losses"][-2:] == [0, 1]

    client = _shadow_client()
    s1, s2 = _FakeShadow(id=1), _FakeShadow(id=2, status="CLOSED_LOSS", outcome_rr=-1.0)
    s1.poc_zone, s2.poc_zone = True, False
    sync_shadow_to_sheet("s", [s1, s2], client=client)
    shadow_header, *shadow_rows = client.opened.worksheets["Shadow"].updated_rows
    assert [row[shadow_header.index("poc_zone")] for row in shadow_rows] == ["✓", "✗"]
    header, *rows = client.opened.worksheets["Shadow Summary"].updated_rows
    groups = {(r[0], r[1], r[2]): dict(zip(header, r)) for r in rows}
    assert groups[(s1.method, "poc_zone", "in_zone")]["wins"] == 1
    assert groups[(s1.method, "poc_zone", "outside")]["losses"] == 1


def test_review_verdict_gets_a_column_and_summary_groups():
    a, b, c = _FakeRecord(id=1), _FakeRecord(id=2), _FakeRecord(id=3)
    a.review_verdict, b.review_verdict = "CONFIRM", "REJECT"
    a.review = b.review = {"version": 4}
    b.status, b.outcome_rr = "CLOSED_LOSS", -1.0
    client = _FakeClient()
    client.opened.worksheets["Review Read"] = _FakeWorksheet()
    sync_to_sheet("s", [a, b, c], compute_stats([a, b, c]), risk_per_trade_usd=20.0, client=client)
    header, *rows = client.opened.worksheets["Signals"].updated_rows
    assert [row[header.index("review_verdict")] for row in rows] == ["CONFIRM", "REJECT", ""]
    summary_header, *summary = client.opened.worksheets["Summary"].updated_rows
    assert summary_header[-2:] == ["Review CONFIRM", "Review REJECT"]
    by = {row[0]: row for row in summary}
    assert by["wins"][-2:] == [1, 0] and by["losses"][-2:] == [0, 1]


def test_weekly_tab_one_row_per_week_with_r_and_usd_per_method():
    client = _FakeClient()
    records = [
        _FakeRecord(id=1, method="a", status="CLOSED_WIN", outcome_rr=2.0,
                    created_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
                    closed_at=datetime(2026, 12, 15, tzinfo=timezone.utc)),
        _FakeRecord(id=2, method="b", status="CLOSED_LOSS", outcome_rr=-1.0,
                    created_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
                    closed_at=datetime(2026, 12, 22, tzinfo=timezone.utc)),
    ]
    sync_to_sheet("sheet-123", records, compute_stats(records), risk_per_trade_usd=20.0, client=client)
    rows = client.opened.worksheets["Weekly"].updated_rows
    assert rows[0] == ["Tuần (T2–CN)", "Lệnh mới", "Đã đóng", "Thắng", "Thua", "Hoà", "Trong đó hết giờ", "Winrate",
                       "Tổng R", "Lãi/lỗ USD", "R TB/lệnh", "R a", "R b"]
    assert rows[1] == ["21/12 – 27/12/2026", 0, 1, 0, 1, 0, 0, 0.0, -1.0, -20.0, -1.0, "", -1.0]
    assert rows[2] == ["14/12 – 20/12/2026", 2, 1, 1, 0, 0, 0, 1.0, 2.0, 40.0, 2.0, 2.0, ""]


def test_net_r_sits_next_to_the_outcome():
    client = _FakeClient()
    r = _FakeRecord()
    r.net_r = 1.934
    sync_to_sheet("sheet-id", [r], compute_stats([r]), risk_per_trade_usd=20.0, client=client)
    header, row = client.opened.worksheets["Signals"].updated_rows[:2]
    assert header[header.index("outcome_rr") + 1] == "net_r"
    assert row[header.index("net_r")] == 1.93


def _real_env(tmp_path):
    from service.real_store import RealTradeStore
    from service.real_trades import Edit, close, new_trade
    from service.store import SignalStore
    from shared.config import load_config
    from shared.schemas import Direction, SignalPayload

    cfg, now = load_config(), datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
    store = SignalStore(f"sqlite:///{tmp_path}/t.db")
    s = store.save(SignalPayload(
        symbol="SOL/USDT:USDT", direction=Direction.LONG, entry=100, stop_loss=98, take_profits=[104, 108], rr=4,
        confidence=0.6, reasons=["x"], method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000))
    real = RealTradeStore(store.engine)
    t = real.create(**new_trade(s, Edit(stop_loss=97, fill_price=100), 101, cfg, now))
    t = real.update(t.id, t.version, **close(t, 106, "USER", now))
    real.update(t.id, t.version, fee_r=0.03, funding_r=0.0, net_r=1.97)
    return cfg, store, real


def test_real_tab_shows_the_signals_numbers_beside_the_traders(tmp_path):
    from service.sheets_sync import sync_real_to_sheet

    _, store, real = _real_env(tmp_path)
    client = _FakeClient()
    client.opened.worksheets |= {"Real": _FakeWorksheet(), "Real Summary": _FakeWorksheet()}
    sync_real_to_sheet("s", store.list_all(), real.list(), client=client)
    header, row = client.opened.worksheets["Real"].updated_rows
    get = dict(zip(header, row, strict=True)).__getitem__
    assert (get("signal_id"), get("signal_stop_loss"), get("initial_stop"), get("exit_price")) == (1, 98, 97, 106)
    assert (get("gross_r"), get("net_r"), get("net_usd")) == (2, 1.97, 39.4)
    summary = client.opened.worksheets["Real Summary"].updated_rows
    assert ["total_net_usd", 39.4, 39.4] in [r[:3] for r in summary]
    assert len({len(r) for r in summary}) == 1  # Sheets wants a rectangle
    assert any(r[0] == "Đã vào" and r[1] == 1 for r in summary)


def test_a_failing_real_tab_does_not_hide_the_others(tmp_path, monkeypatch):
    import service.sheets_sync as ss

    cfg, store, _ = _real_env(tmp_path)
    cfg.sheets.enabled = True
    calls = []
    monkeypatch.setattr(ss, "sync_to_sheet", lambda *a, **k: calls.append("live"))
    monkeypatch.setattr(ss, "sync_shadow_to_sheet", lambda *a, **k: calls.append("shadow"))

    def boom(*a, **k):
        calls.append("real")
        raise RuntimeError("quota")

    monkeypatch.setattr(ss, "sync_real_to_sheet", boom)
    assert ss.sync_all(cfg, store) is False and calls == ["live", "shadow", "real"]
