from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest

from service.sheets_sync import sync_shadow_to_sheet, sync_to_sheet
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
    created_at: datetime = field(default_factory=lambda: datetime(2025, 12, 31, tzinfo=timezone.utc))
    closed_at: datetime | None = field(default_factory=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))


@dataclass
class _FakeShadow(_FakeRecord):
    skip_reason: str = "rr_below_min"
    errors: list | None = None
    confidence: float | None = None


class _FakeTab:
    """One tab as the Sheets API keeps it. Only what write_tab sends is understood."""

    def __init__(self, sheet_id, title, rows=1000, cols=20):
        self.id, self.title, self.row_count, self.col_count = sheet_id, title, rows, cols
        self.cells, self.formats, self.notes = {}, {}, {}
        self.hidden, self.widths, self.frozen, self.filter = set(), {}, None, None
        self.tables, self.bandings, self.rules = [], [], 0

    def area(self, r):
        assert r["sheetId"] == self.id
        assert r["endRowIndex"] <= self.row_count and r["endColumnIndex"] <= self.col_count, "exceeds grid limits"
        return [(i, j) for i in range(r["startRowIndex"], r["endRowIndex"])
                for j in range(r["startColumnIndex"], r["endColumnIndex"])]

    @property
    def rows(self) -> list[list]:
        height = 1 + max((i for i, _ in self.cells), default=-1)
        width = 1 + max((j for _, j in self.cells), default=-1)
        return [[self.cells.get((i, j)) for j in range(width)] for i in range(height)]

    @property
    def records(self) -> list[dict]:
        """Rows under the first header, by its labels."""
        header, *rows = self.rows
        return [dict(zip(header, row)) for row in rows]

    def row_values(self, row):
        return [self.cells.get((row - 1, j), "") for j in range(self.col_count)]

    def by_name(self) -> dict:
        return {row[0]: dict(zip(self.rows[0], row)) for row in self.rows[1:] if row[0]}


class _FakeSpreadsheet:
    def __init__(self):
        self.tabs, self.batches = {}, []

    def worksheet(self, title):
        import gspread

        if title not in self.tabs:
            raise gspread.WorksheetNotFound(title)
        return self.tabs[title]

    def add_worksheet(self, title, rows, cols):
        self.tabs[title] = _FakeTab(len(self.tabs) + 10, title, rows, cols)
        return self.tabs[title]

    def fetch_sheet_metadata(self, params):
        assert "ranges" not in params  # the API would leave out tables and rules outside them
        return {"sheets": [{
            "properties": {"sheetId": tab.id, "gridProperties": {"rowCount": tab.row_count, "columnCount": tab.col_count}},
            "tables": [{"tableId": t} for t in tab.tables], "bandedRanges": [{"bandedRangeId": b} for b in tab.bandings],
            "conditionalFormats": [{}] * tab.rules,
            "data": [{"columnMetadata": [{"hiddenByUser": j in tab.hidden} for j in range(tab.col_count)]}],
            **({"basicFilter": tab.filter} if tab.filter else {})} for tab in self.tabs.values()]}

    def _by_id(self, sheet_id):
        return next(t for t in self.tabs.values() if t.id == sheet_id)

    def batch_update(self, body):
        self.batches.append(body)
        for request in body["requests"]:
            (kind, r), = request.items()
            getattr(self, f"_{kind}")(r)

    def _deleteTable(self, r):
        tab = next(t for t in self.tabs.values() if r["tableId"] in t.tables)
        tab.tables.remove(r["tableId"])
        tab.bandings = [b for b in tab.bandings if str(b) != r["tableId"]]

    def _deleteBanding(self, r):
        next(t for t in self.tabs.values() if r["bandedRangeId"] in t.bandings).bandings.remove(r["bandedRangeId"])

    def _addBanding(self, r):
        tab = self._by_id(r["bandedRange"]["range"]["sheetId"])
        tab.area(r["bandedRange"]["range"])
        tab.bandings.append(max([b for t in self.tabs.values() for b in t.bandings], default=0) + 1)

    def _deleteConditionalFormatRule(self, r):
        self._by_id(r["sheetId"]).rules -= 1

    def _clearBasicFilter(self, r):
        self._by_id(r["sheetId"]).filter = None

    def _setBasicFilter(self, r):
        tab = self._by_id(r["filter"]["range"]["sheetId"])
        assert not tab.tables
        tab.area(r["filter"]["range"])
        tab.filter = r["filter"]

    def _updateSheetProperties(self, r):
        tab, grid = self._by_id(r["properties"]["sheetId"]), r["properties"]["gridProperties"]
        tab.row_count, tab.col_count = grid["rowCount"], grid["columnCount"]
        tab.frozen = (grid["frozenRowCount"], grid["frozenColumnCount"])

    def _updateCells(self, r):
        tab = self._by_id(r["range"]["sheetId"])
        for at in tab.area(r["range"]):
            tab.cells.pop(at, None), tab.formats.pop(at, None), tab.notes.pop(at, None)
        for i, row in enumerate(r["rows"]):
            for j, cell in enumerate(row.get("values", [])):
                assert (i, j) in set(tab.area({**r["range"], "endRowIndex": i + 1, "startRowIndex": i}))
                if "userEnteredValue" in cell:
                    (tab.cells[(i, j)],) = cell["userEnteredValue"].values()
                if "note" in cell:
                    tab.notes[(i, j)] = cell["note"]

    def _repeatCell(self, r):
        tab = self._by_id(r["range"]["sheetId"])
        for at in tab.area(r["range"]):
            tab.formats[at] = {**tab.formats.get(at, {}), **r["cell"]["userEnteredFormat"]}

    def _updateDimensionProperties(self, r):
        tab, where = self._by_id(r["range"]["sheetId"]), r["range"]
        if where["dimension"] == "COLUMNS":
            for j in range(where["startIndex"], where["endIndex"]):
                tab.widths[j] = r["properties"]["pixelSize"]
                (tab.hidden.add if r["properties"]["hiddenByUser"] else tab.hidden.discard)(j)


class _FakeClient:
    def __init__(self):
        self.opened = _FakeSpreadsheet()

    def open_by_key(self, spreadsheet_id):
        self.spreadsheet_id = spreadsheet_id
        return self.opened

    def tab(self, title) -> _FakeTab:
        return self.opened.tabs[title]


def _sync(records, client=None, **kwargs) -> _FakeClient:
    client = client or _FakeClient()
    # Real compute_stats, not a hand-rolled dict: a shape mismatch must show here.
    sync_to_sheet("sheet-123", records, compute_stats(records), risk_per_trade_usd=20.0, client=client, **kwargs)
    return client


def _sync_shadow(shadows, client=None, **kwargs) -> _FakeClient:
    client = client or _FakeClient()
    sync_shadow_to_sheet("sheet-123", shadows, client=client, **kwargs)
    return client


def _read_time(serial) -> str:
    return f"{datetime(1899, 12, 30) + timedelta(days=serial) + timedelta(milliseconds=1):%Y-%m-%d %H:%M:%S}"


def _background(tab, row, label):
    return tab.formats.get((row, tab.rows[0].index(label)), {}).get("backgroundColor")


def _assert_plain_cells(tab):
    assert all(v is None or isinstance(v, (int, float, str)) for row in tab.rows for v in row)


# --- how a tab is written -----------------------------------------------------------------------


def test_only_the_header_row_is_drawn_as_a_header():
    """Until 2026-12-31 the range was "A1:AF1" + "1": rows 2-11 were blue too."""
    client = _sync([_FakeRecord(id=i) for i in range(1, 15)])
    for title in ("Signals", "Weekly"):
        tab = client.tab(title)
        header = tab.formats[(0, 0)]
        assert header["textFormat"]["bold"] is True and header["backgroundColor"] != header["textFormat"]["foregroundColor"]
        for row in range(1, len(tab.rows)):
            for col in range(len(tab.rows[0])):
                fmt = tab.formats.get((row, col), {})
                assert fmt.get("backgroundColor") != header["backgroundColor"] and "wrapStrategy" not in fmt or col == 0


def test_a_tab_is_replaced_by_one_request_so_a_failure_cannot_leave_it_empty():
    client = _sync([_FakeRecord()])
    assert len(client.opened.batches) == len(client.opened.tabs)


def test_formats_tables_banding_and_rules_left_by_hand_are_replaced():
    client = _sync([_FakeRecord()])
    tab = client.tab("Signals")
    tab.tables, tab.rules, tab.formats[(500, 3)] = ["77"], 2, {"backgroundColor": "old"}
    tab.bandings.append(77)  # a table's banding carries the table's id
    _sync([_FakeRecord()], client)
    assert (tab.tables, tab.rules, len(tab.bandings)) == ([], 0, 1) and (500, 3) not in tab.formats


def test_a_second_sync_does_not_pile_up_and_clears_rows_that_are_gone():
    client = _sync([_FakeRecord(id=i) for i in range(1, 6)])
    _sync([_FakeRecord(id=9)], client)
    assert [r["#"] for r in client.tab("Signals").records] == [9]
    assert len(client.tab("Signals").bandings) == 1


def test_a_hidden_column_stays_hidden_by_name_when_columns_move():
    client = _FakeClient()
    tab = client.opened.add_worksheet("Signals", 1000, 32)
    # The layout before 2026-12-31: the DB names, in another order.
    tab.cells = {(0, j): name for j, name in enumerate(["id", "model", "symbol", "suggested_volume"])}
    tab.hidden = {1, 3}
    _sync([_FakeRecord()], client)
    names = lambda: {tab.rows[0][j] for j in tab.hidden}
    assert names() == {"Model", "Volume (coin)"}
    _sync([_FakeRecord()], client)
    assert names() == {"Model", "Volume (coin)"}
    tab.hidden.discard(tab.rows[0].index("Model"))  # shown again by hand
    _sync([_FakeRecord()], client)
    assert names() == {"Volume (coin)"}


def test_the_traders_filter_is_kept_and_covers_the_new_rows():
    client = _sync([_FakeRecord(id=1)])
    tab = client.tab("Signals")
    tab.filter = {"range": tab.filter["range"], "filterSpecs": [{"columnIndex": 2}]}
    _sync([_FakeRecord(id=1), _FakeRecord(id=2)], client)
    assert tab.filter["filterSpecs"] == [{"columnIndex": 2}] and tab.filter["range"]["endRowIndex"] == 3


def test_a_tab_smaller_than_the_table_grows_first():
    client = _FakeClient()
    client.opened.add_worksheet("Signals", 3, 5)
    _sync([_FakeRecord(id=i) for i in range(1, 11)], client)
    tab = client.tab("Signals")
    assert len(tab.records) == 10 and tab.col_count >= len(tab.rows[0]) > 5


def test_text_is_never_a_formula_and_a_dict_never_reaches_a_cell():
    from service.sheet_layout import _cell

    assert _cell("=1+1") == {"userEnteredValue": {"stringValue": "=1+1"}}
    assert _cell(None) == _cell("") == {} and _cell(0) == {"userEnteredValue": {"numberValue": 0}}
    with pytest.raises(TypeError):
        _cell({"a": 1})


def test_column_names_are_unique_in_the_lists():
    from service.sheets_sync import _REAL_COLS, _SHADOW_COLS, _SIGNAL_COLS

    for cols in (_SIGNAL_COLS, _SHADOW_COLS, _REAL_COLS):
        assert len({c.key for c in cols}) == len({c.label for c in cols}) == len(cols)


def test_every_code_has_words():
    from service.sheet_labels import RISK, WHY
    from shared.review import RISKS
    from shared.schemas import SkipReason

    assert {r.value for r in SkipReason} <= set(WHY) and set(RISKS) == set(RISK)


# --- Signals ------------------------------------------------------------------------------------


def test_signals_row():
    r = _FakeRecord(entry=0.04734, stop_loss=0.04805029698974325, take_profits=[0.04591000001, 0.0448], direction="SHORT",
                    rr=2.0132423769906405, confidence=0.675, outcome_rr=3.0932203389830404)
    r.net_r, r.model, r.mfe_r, r.mae_r, r.close_reason = 1.934, "deepseek/deepseek-v4-flash", 1.23456, 0.5, "TP"
    r.quality_tier, r.zone_type, r.pattern = "high_q", "order_block+ema50", "engulfing"
    client = _sync([r])
    assert client.spreadsheet_id == "sheet-123"
    row, = client.tab("Signals").records
    assert (row["Coin"], row["Hướng"], row["Trạng thái"], row["Lý do đóng"]) == ("BTC", "🔴 SHORT", "🏆 Thắng", "Chạm TP")
    assert (row["SL"], row["TP1"], row["TP2"]) == (0.0480503, 0.04591, 0.0448)
    assert (row["RR"], row["Kết quả R"], row["R sau phí"], row["Độ tin cậy"]) == (2.01, 3.09, 1.93, 0.68)
    assert (row["Volume (coin)"], row["Volume (USDT)"]) == (28160, 1332.96)
    assert (row["Lãi cao nhất (R)"], row["Lỗ sâu nhất (R)"], row["Model"]) == (1.23, 0.5, "deepseek-v4-flash")
    assert (row["⭐"], row["Vùng vào"], row["Mẫu nến"]) == ("⭐", "OB + EMA50", "Nhấn chìm")


def test_times_are_real_dates_in_vietnam_time():
    client = _sync([_FakeRecord(), _FakeRecord(id=2, status="ACTIVE", outcome_rr=None, closed_at=None)])
    tab = client.tab("Signals")
    opened, closed = tab.records
    assert _read_time(closed["Thời gian"]) == "2025-12-31 07:00:00" and _read_time(closed["Đóng lúc"]) == "2026-01-01 07:00:00"
    assert opened["Đóng lúc"] is None
    assert tab.formats[(1, 1)]["numberFormat"] == {"type": "DATE_TIME", "pattern": "dd/mm/yy hh:mm"}


def test_newest_signals_first_and_only_the_last_max_rows():
    records = [_FakeRecord(id=i) for i in range(1, 5)]
    assert [r["#"] for r in _sync(records, max_rows=3).tab("Signals").records] == [4, 3, 2]
    assert len(_sync(records).tab("Signals").records) == 4


def test_the_status_cell_carries_the_colour():
    be = _FakeRecord(id=5, status="CLOSED_BE", outcome_rr=0.1)
    records = [be, _FakeRecord(id=4, status="SOMETHING"), _FakeRecord(id=3, status="CLOSED_LOSS"), _FakeRecord(id=2)]
    tab = _sync(records).tab("Signals")
    win, loss, unknown, even = (_background(tab, i, "Trạng thái") for i in (1, 2, 3, 4))
    assert unknown is None and len({str(c) for c in (win, loss, even)}) == 3
    assert _background(tab, 1, "Coin") is None


def test_current_price_only_for_open_trades():
    live = _FakeRecord(id=2, status="ACTIVE")  # LONG entry 100 / SL 95
    closed = _FakeRecord(id=1)
    live.last_price, closed.last_price = 103.123456789, 110.0
    live.price_at = closed.price_at = datetime(2026, 12, 14, 18, 15, 3, tzinfo=timezone.utc)
    row_live, row_closed = _sync([closed, live]).tab("Signals").records
    assert (row_live["Giá hiện tại"], row_live["R hiện tại"]) == (103.1235, 0.62)
    assert _read_time(row_live["Giá lúc"]) == "2026-12-15 01:15:03"
    # Closed: a stale "current" price would mislead.
    assert [row_closed.get(k) for k in ("Giá hiện tại", "R hiện tại", "Giá lúc")] == [None] * 3


def test_open_trades_past_tp1_show_their_stage_and_their_own_colour():
    at = datetime(2026, 12, 14, 21, 0, tzinfo=timezone.utc)
    plain = _FakeRecord(id=3, status="ACTIVE")
    tp1 = _FakeRecord(id=2, status="ACTIVE", take_profits=[105.0, 110.0])
    tp1.tp1_hit_at, tp1.last_price = at, 100.0
    closed = _FakeRecord(id=1)  # had hit TP1: final status wins
    closed.tp1_hit_at = at
    tab = _sync([closed, tp1, plain]).tab("Signals")
    assert [r["Trạng thái"] for r in tab.records] == ["Đang mở", "Đang mở · TP1", "🏆 Thắng"]
    assert len({str(_background(tab, i, "Trạng thái")) for i in (1, 2, 3)}) == 3
    # Half banked at TP1 (+1R) + half at entry (0R) = +0.5R.
    assert tab.records[1]["R hiện tại"] == 0.5 and _read_time(tab.records[1]["Chốt lần đầu"]) == "2026-12-15 04:00:00"

    shadow = _FakeShadow(status="ACTIVE", take_profits=[105.0, 110.0])
    shadow.tp1_hit_at = at
    assert _sync_shadow([shadow]).tab("Shadow").records[0]["Trạng thái"] == "Đang mở · TP1"


def test_open_single_tp_trades_show_their_stage():
    from service.sheets_sync import _display_status

    rec = _FakeRecord(status="ACTIVE", take_profits=[124.0])  # LONG entry 100 / SL 95
    rec.be_hit_at = 1
    assert _display_status(rec) == "ACTIVE · SL entry"
    rec.tp1_hit_at = 1
    assert _display_status(rec) == "ACTIVE · 3R"


def test_rounding_helpers():
    from service.sheets_sync import _price, _round, _round_sig

    assert _price(0.04805029698974325) == 0.0480503
    assert _price(47473.0100001) == 47473.01 and _price(104523.4000002) == 104523.4
    assert _price(0.58706405) == 0.587064 and _price(None) is None
    assert _round_sig(28158.123, 4) == 28160 and _round_sig(0.040312, 4) == 0.04031
    assert _round(0.69234) == 0.69 and _round(None) is None and str(_round(-0.001)) == "0.0"


# --- Summary, Weekly, Review Read ---------------------------------------------------------------


def test_summary_has_one_row_per_method():
    a, b = _FakeRecord(), _FakeRecord(method="liquidity-sweep", status="CLOSED_LOSS", outcome_rr=-1.0)
    even = _FakeRecord(method="liquidity-sweep", status="CLOSED_BE", outcome_rr=0.25)
    tab = _sync([a, b, even]).tab("Summary")
    by = tab.by_name()
    pick = lambda name: [by[name][k] for k in ("Tổng lệnh", "Đang mở", "Đã đóng", "Thắng", "Thua", "Hoà", "Winrate")]
    assert pick("Tất cả") == [3, 0, 3, 1, 1, 1, 0.5]  # closed = wins + losses + breakevens, as on Weekly
    assert pick("trend-pullback") == [1, 0, 1, 1, 0, 0, 1.0] and pick("liquidity-sweep") == [2, 0, 2, 0, 1, 1, 0.0]
    assert [by[n]["Tổng R"] for n in ("Tất cả", "trend-pullback", "liquidity-sweep")] == [1.25, 2.0, -0.75]
    assert [by[n]["Lãi/lỗ (USD)"] for n in ("Tất cả", "trend-pullback", "liquidity-sweep")] == [25.0, 40.0, -15.0]
    assert tab.formats[(1, tab.rows[0].index("Winrate"))]["numberFormat"]["pattern"] == "0%"
    assert "Cập nhật" in tab.rows[-1][0] and "1R = 20 USD" in tab.rows[-1][0]
    _assert_plain_cells(tab)


def test_summary_sections_for_labels_and_verdicts():
    a, b, c = _FakeRecord(id=1), _FakeRecord(id=2, status="CLOSED_LOSS", outcome_rr=-1.0), _FakeRecord(id=3)
    a.fib_zone, b.fib_zone, a.poc_zone, b.poc_zone = True, False, True, False
    a.review_verdict, b.review_verdict = "CONFIRM", "REJECT"
    a.review = b.review = {"version": 4}
    client = _sync([c, b, a])
    signals = client.tab("Signals").records
    assert [(r["Fibo"], r["PoC"], r["Review"]) for r in signals] == [
        ("✓", "✓", "Ủng hộ"), ("✗", "✗", "Phản đối"), (None, None, None)]
    by = client.tab("Summary").by_name()
    for good, bad in (("Fibo ✓", "Fibo ✗"), ("PoC ✓", "PoC ✗"), ("Ủng hộ", "Phản đối")):
        assert (by[good]["Thắng"], by[good]["Thua"], by[bad]["Thắng"], by[bad]["Thua"]) == (1, 0, 0, 1)
    assert "Thận trọng" not in by and "⭐ High-Q" not in by  # nothing to show, no section


def test_weekly_tab_one_row_per_week_with_r_and_usd_per_method():
    at = lambda day: datetime(2026, 12, day, tzinfo=timezone.utc)
    tab = _sync([
        _FakeRecord(id=1, method="a", outcome_rr=2.0, created_at=at(14), closed_at=at(15)),
        _FakeRecord(id=2, method="b", status="CLOSED_LOSS", outcome_rr=-1.0, created_at=at(15), closed_at=at(22)),
    ]).tab("Weekly")
    assert tab.rows[0] == ["Tuần (T2–CN)", "Lệnh mới", "Đã đóng", "Thắng", "Thua", "Hoà", "Winrate", "Tổng R",
                           "Lãi/lỗ (USD)", "R TB mỗi lệnh", "Đóng vì hết giờ", "R a", "R b"]
    assert tab.rows[1] == ["21/12 – 27/12/2026", 0, 1, 0, 1, 0, 0.0, -1.0, -20.0, -1.0, 0, None, -1.0]
    assert tab.rows[2] == ["14/12 – 20/12/2026", 2, 1, 1, 0, 0, 1.0, 2.0, 40.0, 2.0, 0, 2.0, None]


def test_the_reviewers_odds_run_from_low_to_high():
    record, client = _FakeRecord(), _FakeClient()
    odds = {k: {"total": 1, "predicted_pct": 32.8, "reached_pct": 50.0} for k in ("30-39%", "70%+", "<30%")}
    stats = {**compute_stats([record]), "by_review_verdict": {"CONFIRM": compute_stats([record]) | {"total": 1}}, "review_odds": odds}
    sync_to_sheet("s", [record], stats, risk_per_trade_usd=20.0, client=client)
    assert [r[0] for r in client.tab("Review Read").rows[5:8]] == ["<30%", "30-39%", "70%+"]


# --- Shadow, Shadow Summary ---------------------------------------------------------------------


def test_shadow_rows_say_why_in_words():
    tab = _sync_shadow([
        _FakeShadow(id=1),
        _FakeShadow(id=2, skip_reason="rejected_by_service", errors=["rr_below_min", "new_code"], status="CLOSED_LOSS",
                    outcome_rr=-1.0),
    ]).tab("Shadow")
    rejected, low = tab.records
    assert (rejected["Lý do không gửi"], rejected["Lỗi service báo"]) == ("Service từ chối", "RR quá thấp, new_code")
    assert (low["Lý do không gửi"], low["Lỗi service báo"]) == ("RR quá thấp", None)
    assert _background(tab, 1, "Trạng thái") not in (None, _background(tab, 2, "Trạng thái"))


def _groups(client) -> dict:
    """Shadow Summary by (method, group, code or value)."""
    return {(r["Chiến lược"], r["Nhóm"], r["Mã"] or r["Giá trị"]): r for r in client.tab("Shadow Summary").records}


def test_shadow_summary_has_one_row_per_group():
    client = _sync_shadow([
        _FakeShadow(id=1, outcome_rr=0.8),
        _FakeShadow(id=2, status="CLOSED_LOSS", outcome_rr=-1.0),
        _FakeShadow(id=3, skip_reason="rejected_by_service", errors=["price_drift_exceeded"], outcome_rr=2.0),
        _FakeShadow(id=4, method="liquidity-sweep", status="CLOSED_LOSS", outcome_rr=-1.0),
    ])
    by, m = _groups(client), "trend-pullback"
    assert by[("Tất cả", None, None)]["Tổng lệnh"] == 4 and by[(m, "Tất cả", None)]["Tổng lệnh"] == 3
    low = by[(m, "Lý do không gửi", "rr_below_min")]
    assert (low["Giá trị"], low["Winrate"], low["Kỳ vọng R"]) == ("RR quá thấp", 0.5, -0.1)
    assert by[(m, "Lỗi service báo", "price_drift_exceeded")]["Thắng"] == 1
    # The same reason in another method is another rule: never blended.
    assert (low["Thua"], by[("liquidity-sweep", "Lý do không gửi", "rr_below_min")]["Thua"]) == (1, 1)
    _assert_plain_cells(client.tab("Shadow Summary"))


def test_shadow_labels_get_columns_and_groups():
    a, b, other = _FakeShadow(id=3), _FakeShadow(id=2, status="CLOSED_LOSS", outcome_rr=-1.0), _FakeShadow(id=1)
    a.pattern, a.setup_score, a.fib_zone, a.poc_zone, a.zone_type = "engulfing", 8.0, True, True, "breaker+old_low"
    a.context = {"d1": {"label": "with"}, "btc": None, "funding": {"label": "pay"}}
    b.pattern, b.setup_score, b.fib_zone, b.poc_zone = "hammer", 3.0, False, False
    other.setup_score = 0.6          # another method's score: not grouped
    client = _sync_shadow([other, b, a])
    rows = client.tab("Shadow").records
    assert [(r["Điểm setup"], r["Mẫu nến"], r["Fibo"], r["PoC"], r["Bối cảnh"]) for r in rows] == [
        (8.0, "Nhấn chìm", "✓", "✓", "D1 thuận, Funding phải trả"), (3.0, "Búa", "✗", "✗", None), (0.6, None, None, None, None)]
    by, m = _groups(client), "trend-pullback"
    assert {k[1:] for k in by if k[1] in ("Điểm setup", "Mẫu nến", "Vùng vào")} == {
        ("Điểm setup", "8"), ("Điểm setup", "3"), ("Mẫu nến", "engulfing"), ("Mẫu nến", "hammer"), ("Vùng vào", "breaker+old_low")}
    for group in ("Fibo", "PoC"):
        assert by[(m, group, "in_zone")]["Thắng"] == 1 and by[(m, group, "outside")]["Thua"] == 1


def test_shadow_list_is_cut_but_its_summary_counts_everything():
    client = _sync_shadow([_FakeShadow(id=i) for i in range(1, 6)], max_rows=2)
    assert [r["#"] for r in client.tab("Shadow").records] == [5, 4]
    assert client.tab("Shadow Summary").records[0]["Tổng lệnh"] == 5


# --- sync_all, real trades ----------------------------------------------------------------------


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
    sync_real_to_sheet("s", store.list_all(), real.list(), client=client)
    row, = client.tab("Real").records
    assert (row["Tín hiệu #"], row["SL gốc"], row["SL lúc khớp"], row["Giá đóng"]) == (1, 98, 97, 106)
    assert (row["R trước phí"], row["R sau phí"], row["Lãi/lỗ (USD)"]) == (2, 1.97, 39.4)
    assert (row["Trạng thái"], row["Lý do đóng/huỷ"], row["TP2"]) == ("🏆 Thắng", "Tự đóng", 108)
    summary = client.tab("Real Summary")
    assert [r["Lãi/lỗ (USD)"] for r in summary.records[:2]] == [39.4, 39.4]
    assert any(r[0] == "Đã vào" and r[1] == 1 for r in summary.rows)
    # Every table of the tab has its own header, drawn as one.
    second = next(i for i, r in enumerate(summary.rows) if r[0] and r[0].startswith("Tín hiệu scanner"))
    assert summary.formats[(second, 0)]["backgroundColor"] == summary.formats[(0, 0)]["backgroundColor"]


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
