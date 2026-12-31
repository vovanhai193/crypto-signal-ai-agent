"""How a Google Sheet tab looks: columns, number formats, colours. What goes in
it is service/sheets_sync.py's business.

A tab is rewritten whole by ONE batch_update: the API applies it all or not at
all, so a failed run leaves the previous table instead of an empty tab.
Everything on the tab is replaced, formats, tables, banding and colour rules set
by hand included; kept: the columns the trader hid (followed by name when columns
move) and the filter they set.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from shared.clock import VIETNAM

# Giờ Việt Nam cho người đọc Sheet; GET /signals vẫn trả UTC cho máy.
ICT = VIETNAM
_SHEET_EPOCH = datetime(1899, 12, 30)


def _rgb(code: str) -> dict:
    return dict(zip(("red", "green", "blue"), (round(int(code[i:i + 2], 16) / 255, 4) for i in (0, 2, 4))))


_HEADER, _WHITE, _BAND, _STRONG, _MUTED = map(_rgb, ("356854", "FFFFFF", "F6F8F9", "DDE9E3", "777777"))
GREEN, RED, GREY, BLUE, YELLOW = map(_rgb, ("D6EFD8", "F8D9D9", "ECECEC", "DCE9FB", "FFF2CC"))

# kind -> (number format, alignment, default width). Patterns are written the
# US way; the Sheet shows them in its own locale (0,43).
_SIGNED = "[Color10]+{0};[Red]-{0};{0}"
_KINDS = {
    "text": (None, "LEFT", 120),
    "center": (None, "CENTER", 60),
    "int": (("NUMBER", "#,##0"), "RIGHT", 72),
    "price": (None, "RIGHT", 92),       # prices differ by a factor of millions: no fixed decimals
    "ratio": (("NUMBER", "0.00"), "RIGHT", 76),
    "ratio3": (("NUMBER", "0.000"), "RIGHT", 76),
    "r": (("NUMBER", _SIGNED.format("0.00")), "RIGHT", 82),
    "usd": (("NUMBER", _SIGNED.format("#,##0.00")), "RIGHT", 92),
    "pct": (("PERCENT", "0%"), "RIGHT", 76),
    "time": (("DATE_TIME", "dd/mm/yy hh:mm"), "CENTER", 112),
}


@dataclass(frozen=True)
class Col:
    key: str            # stable name: how a hidden column is found again
    label: str
    kind: str = "text"
    width: int | None = None
    note: str = ""      # shown when hovering the header


@dataclass
class Block:
    """One table: a header row and its rows. `strong`: rows drawn as totals or
    section titles. `fills`: background of single cells, {(row, column key): colour}."""
    cols: list[Col]
    rows: list[list]
    strong: set[int] = field(default_factory=set)
    fills: dict[tuple[int, str], dict] = field(default_factory=dict)


def sheet_time(dt: datetime | None):
    """A real date for Sheets (sorts and filters as one), in Vietnam time."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt.astimezone(ICT).replace(tzinfo=None) - _SHEET_EPOCH) / timedelta(days=1)


def _cell(value) -> dict:
    if value is None or value == "":
        return {}
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"a Sheet cell holds a number or a text, not {value!r}")
    # stringValue is never read as a formula, whatever the text starts with.
    return {"userEnteredValue": {"stringValue" if isinstance(value, str) else "numberValue": value}}


def _column_format(kind: str) -> dict:
    number, align, _ = _KINDS[kind]
    out = {"horizontalAlignment": align}
    if number:
        out["numberFormat"] = {"type": number[0], "pattern": number[1]}
    return out


def _worksheet(sh, title: str):
    import gspread

    try:
        return sh.worksheet(title)
    except gspread.WorksheetNotFound:
        return sh.add_worksheet(title=title, rows=1000, cols=26)


def _state(sh, ws) -> dict:
    """What is on the tab now. Read without `ranges`: with it the API leaves out
    the tables and colour rules that lie outside the range."""
    meta = sh.fetch_sheet_metadata({
        "fields": "sheets(properties,tables(tableId),bandedRanges(bandedRangeId),conditionalFormats,basicFilter,"
                  "data(columnMetadata(hiddenByUser)))"})
    return next(s for s in meta["sheets"] if s["properties"]["sheetId"] == ws.id)


def _hidden_names(state: dict, header: list[str]) -> set[str]:
    columns = (state.get("data") or [{}])[0].get("columnMetadata") or []
    return {name for name, c in zip(header, columns) if name and c.get("hiddenByUser")}


def write_tab(sh, title: str, blocks: list[Block], *, frozen_cols: int = 1, filtered: bool = False,
              footer: str = "", now: datetime | None = None) -> None:
    """Replace the tab with `blocks`, one under the other. `filtered`: put a
    filter on the header (only for a tab with one block)."""
    ws = _worksheet(sh, title)
    state = _state(sh, ws)
    hidden = _hidden_names(state, ws.row_values(1))
    updated = f"Cập nhật {(now or datetime.now(timezone.utc)).astimezone(ICT):%H:%M %d/%m/%Y}"

    cells: list[dict] = []
    starts = []
    for block in blocks:
        if cells:
            cells.append({})
        starts.append(len(cells))
        cells.append({"values": [{**_cell(c.label), **({"note": c.note} if c.note else {})} for c in block.cols]})
        cells += [{"values": [_cell(v) for v in row]} for row in block.rows]
    first = cells[0]["values"][0]
    first["note"] = "\n".join(x for x in (updated, first.get("note")) if x)
    footer_at = None
    if footer:
        footer_at = len(cells) + 1
        cells += [{}, {"values": [_cell(f"{updated}. {footer}")]}]

    grid, width = state["properties"]["gridProperties"], max(len(b.cols) for b in blocks)
    n_rows, n_cols = max(grid["rowCount"], len(cells) + 1), max(grid["columnCount"], width)

    def area(top: int, bottom: int, left: int = 0, right: int | None = None) -> dict:
        return {"sheetId": ws.id, "startRowIndex": top, "endRowIndex": bottom, "startColumnIndex": left,
                "endColumnIndex": n_cols if right is None else right}

    def style(where: dict, fmt: dict) -> dict:
        return {"repeatCell": {"range": where, "cell": {"userEnteredFormat": fmt},
                               "fields": ",".join(f"userEnteredFormat.{k}" for k in fmt)}}

    # A table brings its own banding, with the same id: both go with the table.
    tables = [str(t["tableId"]) for t in state.get("tables") or []]
    requests: list[dict] = [{"deleteTable": {"tableId": t}} for t in tables]
    requests += [{"deleteBanding": {"bandedRangeId": b["bandedRangeId"]}} for b in state.get("bandedRanges") or []
                 if str(b["bandedRangeId"]) not in tables]
    requests += [{"deleteConditionalFormatRule": {"sheetId": ws.id, "index": 0}}
                 for _ in state.get("conditionalFormats") or []]
    old_filter = state.get("basicFilter")
    if old_filter:
        requests.append({"clearBasicFilter": {"sheetId": ws.id}})
    requests.append({"updateSheetProperties": {
        "properties": {"sheetId": ws.id, "gridProperties": {
            "rowCount": n_rows, "columnCount": n_cols, "frozenRowCount": 1, "frozenColumnCount": frozen_cols,
            "hideGridlines": not filtered}},
        "fields": "gridProperties(rowCount,columnCount,frozenRowCount,frozenColumnCount,hideGridlines)"}})
    # Cells of the range that get no value here are cleared: values, formats, notes.
    requests.append({"updateCells": {"range": area(0, n_rows), "rows": cells,
                                     "fields": "userEnteredValue,userEnteredFormat,note"}})

    for start, block in zip(starts, blocks):
        end, right = start + 1 + len(block.rows), len(block.cols)
        requests.append(style(area(start, start + 1, 0, right), {
            "backgroundColor": _HEADER, "textFormat": {"bold": True, "foregroundColor": _WHITE},
            "horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE", "wrapStrategy": "WRAP"}))
        requests.append({"updateDimensionProperties": {
            "range": {"sheetId": ws.id, "dimension": "ROWS", "startIndex": start, "endIndex": start + 1},
            "properties": {"pixelSize": 40}, "fields": "pixelSize"}})
        if not block.rows:
            continue
        requests.append({"addBanding": {"bandedRange": {
            "range": area(start + 1, end, 0, right),
            "rowProperties": {"firstBandColor": _WHITE, "secondBandColor": _BAND}}}})
        requests += [style(area(start + 1, end, i, i + 1), _column_format(c.kind)) for i, c in enumerate(block.cols)]
        requests += [style(area(start + 1 + i, start + 2 + i, 0, right),
                           {"backgroundColor": _STRONG, "textFormat": {"bold": True}}) for i in sorted(block.strong)]
        at = {c.key: i for i, c in enumerate(block.cols)}
        requests += [style(area(start + 1 + i, start + 2 + i, at[key], at[key] + 1), {"backgroundColor": colour})
                     for (i, key), colour in block.fills.items()]
    if footer_at is not None:
        requests.append(style(area(footer_at, footer_at + 1, 0, 1), {
            "textFormat": {"italic": True, "foregroundColor": _MUTED}, "wrapStrategy": "OVERFLOW_CELL"}))

    widest = max(blocks, key=lambda b: len(b.cols)).cols
    for i, c in enumerate(widest):
        size = max(b.cols[i].width or _KINDS[b.cols[i].kind][2] for b in blocks if i < len(b.cols))
        requests.append({"updateDimensionProperties": {
            "range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
            "properties": {"pixelSize": size, "hiddenByUser": bool({c.key, c.label} & hidden)},
            "fields": "pixelSize,hiddenByUser"}})
    if filtered:
        kept = {k: v for k, v in (old_filter or {}).items() if k in ("sortSpecs", "filterSpecs")}
        requests.append({"setBasicFilter": {"filter": {**kept, "range": area(0, 1 + len(blocks[0].rows), 0, width)}}})
    sh.batch_update({"requests": requests})
