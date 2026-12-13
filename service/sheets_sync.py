"""One-way sync of signal data to Google Sheets — written only by this
module (invoked from service/tracker.py's CLI), never by the agent. The
agent reads performance back through GET /stats, not through Sheets.

Overwrites both tabs completely on every run rather than diffing — the
signal count here is small (max_active_total + accumulated closed), so a
full rewrite is simpler and more robust than tracking partial updates.
"""

from __future__ import annotations

import json
import os

from service.sizing import suggested_notional_usdt, suggested_volume

_SIGNALS_HEADER = [
    "id", "symbol", "direction", "entry", "stop_loss", "take_profits",
    "rr", "confidence", "method", "status", "outcome_rr",
    "suggested_volume", "suggested_volume_usdt",
]


def _get_client():
    import gspread

    creds = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    return gspread.service_account_from_dict(creds)


def _worksheet(sh, title: str):
    import gspread

    try:
        return sh.worksheet(title)
    except gspread.WorksheetNotFound:
        return sh.add_worksheet(title=title, rows=1000, cols=20)


def sync_to_sheet(
    spreadsheet_id: str, records: list, stats: dict, risk_per_trade_usd: float, client=None
) -> None:
    client = client or _get_client()
    sh = client.open_by_key(spreadsheet_id)

    signals_ws = _worksheet(sh, "Signals")
    signals_ws.clear()
    rows = [
        [
            r.id, r.symbol, r.direction, r.entry, r.stop_loss, str(r.take_profits),
            r.rr, r.confidence, r.method, r.status, r.outcome_rr,
            suggested_volume(r.entry, r.stop_loss, risk_per_trade_usd),
            suggested_notional_usdt(r.entry, r.stop_loss, risk_per_trade_usd),
        ]
        for r in records
    ]
    signals_ws.update([_SIGNALS_HEADER] + rows)

    summary_ws = _worksheet(sh, "Summary")
    summary_ws.clear()
    # Excludes by_method (dict) and recent_outcomes (list of dicts) — a
    # Sheets cell can only hold a scalar; gspread performs no client-side
    # validation, so an object value either gets rejected by the API (400,
    # which tracker.py's catch-all then silently freezes this tab forever
    # on) or writes garbage.
    summary_rows = [
        [key, value] for key, value in stats.items() if not isinstance(value, (dict, list))
    ]
    summary_ws.update(summary_rows)
