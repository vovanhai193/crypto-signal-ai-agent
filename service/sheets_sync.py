"""One-way sync of signal data to Google Sheets — written only by this
module (run by its own cron), never by the agent. The
agent reads performance back through GET /stats, not through Sheets.

Overwrites both tabs completely on every run rather than diffing — the
signal count here is small (max_active_total + accumulated closed), so a
full rewrite is simpler and more robust than tracking partial updates.
"""

from __future__ import annotations

import json
import math
import os

from loguru import logger
from datetime import datetime, timedelta, timezone

from service.management import open_r, plan_for, status_of
from service.sizing import suggested_notional_usdt, suggested_volume
from shared.config import ManagementConfig
from service.real_stats import choice_stats, compute_real_stats, net_usd, typed_by_review
from service.stats import compute_shadow_stats, compute_stats, fib_label, review_label, weekly_stats

_SIGNALS_HEADER = [
    "id", "created_at", "symbol", "direction", "entry", "stop_loss", "take_profits",
    "rr", "confidence", "method", "status", "closed_at",
    "outcome_rr", "net_r", "suggested_volume", "suggested_volume_usdt", "quality_tier", "fib_zone", "poc_zone", "zone_type", "close_reason",
    "model", "mfe_r", "mae_r",
    "last_price", "current_r", "price_at", "tp1_hit_at", "review_verdict",
    "setup_score", "pattern", "context",
]

_SHADOW_HEADER = [
    "id", "created_at", "symbol", "direction", "skip_reason", "errors", "entry", "stop_loss",
    "take_profits", "rr", "confidence", "method", "status", "closed_at", "outcome_rr",
    "quality_tier", "fib_zone", "poc_zone", "zone_type", "setup_score", "pattern", "close_reason", "model",
    "mfe_r", "mae_r", "last_price", "current_r", "price_at", "tp1_hit_at", "context",
]

# Scalar fields of compute_stats() shown per group on the Shadow Summary tab.
_SHADOW_SUMMARY_METRICS = [
    "total_signals", "active", "closed", "wins", "losses", "expired", "breakeven", "win_rate",
    "avg_win_rr", "avg_loss_rr", "expectancy_rr", "overall_avg_rr", "total_rr",
]

# Giờ Việt Nam cho người đọc Sheet — khác GET /signals (service/app.py),
# vốn trả UTC cho máy tiêu thụ (Telegram, agent). Đây là nơi duy nhất người
# thật đọc trực tiếp các cột thời gian này.
_ICT = timezone(timedelta(hours=7))


def _format_ts(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.astimezone(_ICT).isoformat(timespec="seconds")


# Màu nhạt, chỉ để quét mắt nhanh trạng thái — không phải trạng thái nào
# cũng cần tô (status lạ/chưa biết thì bỏ qua, không raise, không tô bừa).
_STATUS_COLORS = {
    "ACTIVE": {"red": 0.91, "green": 0.95, "blue": 1.0},
    # Open, TP1 taken and stop at entry: the rest can no longer lose.
    "ACTIVE · TP1": {"red": 1.0, "green": 0.96, "blue": 0.8},
    "ACTIVE · 3R": {"red": 1.0, "green": 0.96, "blue": 0.8},
    # Past 2R before the first target: stop at entry, nothing taken yet.
    "ACTIVE · SL entry": {"red": 1.0, "green": 0.98, "blue": 0.9},
    "CLOSED_BE": {"red": 0.96, "green": 0.96, "blue": 0.96},
    "CLOSED_WIN": {"red": 0.85, "green": 0.94, "blue": 0.85},
    "CLOSED_LOSS": {"red": 0.97, "green": 0.85, "blue": 0.85},
    "EXPIRED": {"red": 0.92, "green": 0.92, "blue": 0.92},
}


def _get_client():
    import gspread

    creds = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    return gspread.service_account_from_dict(creds)


def _worksheet(sh, title: str):
    import gspread

    try:
        return sh.worksheet(title)
    except gspread.WorksheetNotFound:
        return sh.add_worksheet(title=title, rows=1000, cols=26)


def _write(ws, rows: list) -> None:
    """Write rows from A1, widening the tab first if needed: the Sheets API
    rejects a write wider than the tab's grid ("exceeds grid limits"), and
    tabs created before a column was added keep their old width."""
    width = max(len(r) for r in rows)
    if ws.col_count < width:
        ws.add_cols(width - ws.col_count)
    ws.update(rows)


def _style_header(ws, num_cols: int) -> None:
    """Bold + frozen header row, columns auto-sized to content. Re-applied
    on every sync (not a one-time UI tweak) because sync_to_sheet rewrites
    both tabs from scratch each run — formatting set by hand would survive
    a .clear() (Sheets only clears values), but the header row itself
    would stop being row 1 the moment the row count changes."""
    from gspread.utils import rowcol_to_a1

    last_col = rowcol_to_a1(1, num_cols)
    ws.format(
        f"A1:{last_col}1",
        {
            # foregroundColor set rõ ràng, không chỉ dựa vào mặc định của
            # Sheets — một header từng bị đổi màu chữ thủ công (hoặc kế
            # thừa format cũ, .clear() không xoá formatting) sẽ mãi trắng
            # trên nền sáng nếu không ép lại mỗi lần sync.
            "textFormat": {"bold": True, "foregroundColor": {"red": 0.1, "green": 0.1, "blue": 0.15}},
            "backgroundColor": {"red": 0.85, "green": 0.88, "blue": 0.95},
        },
    )
    ws.freeze(rows=1)
    ws.columns_auto_resize(0, num_cols)


def _display_status(r) -> str:
    """Status as shown on the Sheet: an open trade past its first partial exit
    reads "ACTIVE · <its label>" ("TP1", "3R", "2.5R"...); one past the lock
    level before that "ACTIVE · SL entry" (or "SL +0.15R"). Display only — the
    DB status stays ACTIVE, which is what the tracker, caps and dedupe key on."""
    if r.status != "ACTIVE":
        return r.status
    plan = plan_for(r, ManagementConfig())
    if getattr(r, "tp1_hit_at", None) is not None and plan.exits:
        taken = getattr(r, "partials_hit", None) or 1
        return f"ACTIVE · {plan.exits[min(taken, len(plan.exits)) - 1].label}"
    if getattr(r, "be_hit_at", None) is not None and plan.lock_stop is not None:
        risk = abs(r.entry - r.stop_loss)
        lock_r = abs(plan.lock_stop - r.entry) / risk if risk else 0.0
        return "ACTIVE · SL entry" if lock_r < 1e-9 else f"ACTIVE · SL +{lock_r:g}R"
    return r.status


def _status_color(status: str):
    if status in _STATUS_COLORS:
        return _STATUS_COLORS[status]
    if status.startswith("ACTIVE · SL"):
        return _STATUS_COLORS["ACTIVE · SL entry"]
    if status.startswith("ACTIVE · "):
        return _STATUS_COLORS["ACTIVE · TP1"]
    return None


def _color_rows_by_status(ws, records: list, num_cols: int, status_of=_display_status) -> None:
    """Tô nền từng dòng theo status, một batch_format duy nhất (không phải
    N lệnh format() riêng lẻ) — cron gọi sync_to_sheet mỗi 30 phút, số lệnh
    gọi Sheets API càng ít càng tránh được rate limit khi signal tích lũy
    nhiều."""
    from gspread.utils import rowcol_to_a1

    last_col = rowcol_to_a1(1, num_cols).rstrip("0123456789")
    formats = []
    for i, r in enumerate(records):
        color = _status_color(status_of(r))
        if color is None:
            continue
        row_num = i + 2  # dòng 1 là header
        formats.append({"range": f"A{row_num}:{last_col}{row_num}", "format": {"backgroundColor": color}})
    if formats:
        ws.batch_format(formats)


# Làm tròn chỉ để người đọc Sheet — DB giữ nguyên giá trị đầy đủ (tracker
# chấm SL/TP trên số gốc). Giá dùng chữ số có nghĩa, không dùng số chữ số
# thập phân cố định: giá coin chênh nhau tới hàng triệu lần (BTC ~1e5,
# 1000PEPE ~1e-2), 7 chữ số có nghĩa giữ nguyên mọi giá sàn trả về (kể cả BTC
# > 100k, bước giá 0.1) mà vẫn cắt phần đuôi float của SL (pullback ± 0.5×ATR).
_PRICE_SIG = 7
_VOLUME_SIG = 4  # khối lượng gợi ý chỉ để tham khảo


def _round_sig(value: float, sig: int) -> float:
    if not value:
        return value
    decimals = sig - 1 - math.floor(math.log10(abs(value)))
    rounded = round(value, decimals)
    return int(rounded) if decimals <= 0 else rounded


def _round_price(value):
    return "" if value is None else _round_sig(float(value), _PRICE_SIG)


def _tp_text(take_profits) -> str:
    return ", ".join(str(_round_price(tp)) for tp in (take_profits or []))


def _round_r(value):
    """R multiples, RR, confidence: 2 chữ số thập phân."""
    return "" if value is None else round(value, 2)


def _current_cells(r) -> list:
    """last_price / current_r / price_at / tp1_hit_at. The first three only
    for ACTIVE rows (a closed trade's result is outcome_rr; a leftover
    "current" price would mislead); current_r is the whole position, counting
    the half banked at TP1. tp1_hit_at shows on closed rows too."""
    tp1_at = getattr(r, "tp1_hit_at", None)
    price = getattr(r, "last_price", None)
    if r.status != "ACTIVE" or price is None:
        return ["", "", "", _format_ts(tp1_at)]
    return [
        _round_price(price),
        _round_r(open_r(r, price, ManagementConfig())),
        _format_ts(getattr(r, "price_at", None)),
        _format_ts(tp1_at),
    ]


def _round_stat(key: str, value):
    """Chỉ số Summary: tỉ lệ 3 chữ số thập phân, còn lại (R) 2; số nguyên giữ nguyên."""
    if not isinstance(value, float):
        return value
    return round(value, 3 if "rate" in key else 2)


def _pnl_usd(total_rr, risk_per_trade_usd: float):
    return None if total_rr is None else round(total_rr * risk_per_trade_usd, 2)


def _context_cell(r) -> str:
    """The labels of toolkit/context.py in one cell: "d1 with, btc against..."."""
    context = getattr(r, "context", None) or {}
    return ", ".join(f"{part} {facts['label']}" for part, facts in context.items() if facts)


def _label_cell(r, field: str) -> str:
    """fib_zone / poc_zone shown as ✓ / ✗, blank when unlabelled (other methods, old rows)."""
    value = getattr(r, field, None)
    return "" if value is None else "✓" if value else "✗"


def sync_to_sheet(
    spreadsheet_id: str, records: list, stats: dict, risk_per_trade_usd: float,
    client=None, max_rows: int = 500,
) -> None:
    client = client or _get_client()
    sh = client.open_by_key(spreadsheet_id)

    # DB giữ signal mãi mãi (không prune) — Sheet chỉ là mirror để nhìn
    # nhanh, không phải nguồn sự thật (module docstring), nên không để nó
    # phình vô hạn theo DB: ghi lại + tô màu N dòng ngày càng lớn mỗi 5
    # phút sẽ ngày càng chậm và tốn quota Sheets API. `stats` (tính win_rate)
    # không bị ảnh hưởng — caller tính trên toàn bộ records trước khi gọi
    # hàm này. records giả định tới theo thứ tự cũ->mới (list_all() không
    # ORDER BY, SQLite trả theo rowid = thứ tự chèn) nên lấy N phần tử cuối.
    display_records = records[-max_rows:] if len(records) > max_rows else records

    signals_ws = _worksheet(sh, "Signals")
    signals_ws.clear()
    rows = [
        [
            r.id, _format_ts(r.created_at), r.symbol, r.direction,
            _round_price(r.entry), _round_price(r.stop_loss), _tp_text(r.take_profits),
            _round_r(r.rr), _round_r(r.confidence), r.method, _display_status(r),
            _format_ts(r.closed_at),
            _round_r(r.outcome_rr), _round_r(getattr(r, "net_r", None)),
            _round_sig(suggested_volume(r.entry, r.stop_loss, risk_per_trade_usd), _VOLUME_SIG),
            round(suggested_notional_usdt(r.entry, r.stop_loss, risk_per_trade_usd), 2),
            getattr(r, "quality_tier", None) or "", _label_cell(r, "fib_zone"), _label_cell(r, "poc_zone"), getattr(r, "zone_type", None) or "",
            getattr(r, "close_reason", None) or "",
            getattr(r, "model", None) or "",
            _round_r(getattr(r, "mfe_r", None)),
            _round_r(getattr(r, "mae_r", None)),
            *_current_cells(r),
            getattr(r, "review_verdict", None) or "",
            "" if getattr(r, "setup_score", None) is None else r.setup_score, getattr(r, "pattern", None) or "",
            _context_cell(r),
        ]
        for r in display_records
    ]
    _write(signals_ws, [_SIGNALS_HEADER] + rows)
    _style_header(signals_ws, len(_SIGNALS_HEADER))
    _color_rows_by_status(signals_ws, display_records, len(_SIGNALS_HEADER))

    summary_ws = _worksheet(sh, "Summary")
    summary_ws.clear()
    # "Tất cả" = every method (the `stats` passed in), then one column per
    # method: each strategy is judged on its own numbers.
    # Excludes by_method (dict) and recent_outcomes (list of dicts) — a
    # Sheets cell can only hold a scalar; gspread performs no client-side
    # validation, so an object value either gets rejected by the API (400,
    # which tracker.py's catch-all then silently freezes this tab forever
    # on) or writes garbage.
    methods = sorted({r.method for r in records})
    columns = [(m, [r for r in records if r.method == m]) for m in methods]
    # High-Q only (docs/strategies-review.md): the label the snapshot gave.
    high_q = [r for r in records if getattr(r, "quality_tier", None) == "high_q"]
    if high_q:
        columns.append(("High-Q", high_q))
        columns += [(f"{m} · High-Q", [r for r in high_q if r.method == m]) for m in methods
                    if any(r.method == m for r in high_q)]
    # trend-pullback's fib and PoC labels (review.ob_fib, review.poc): forward test of a fact.
    for field, label, name in (("fib_zone", "in_zone", "Fibo ✓"), ("fib_zone", "outside", "Fibo ✗"),
                               ("poc_zone", "in_zone", "PoC ✓"), ("poc_zone", "outside", "PoC ✗")):
        group = [r for r in records if fib_label(getattr(r, field, None)) == label]
        if group:
            columns.append((name, group))
    # Trade Reviewer verdicts (advisory), forward-tested like the labels above.
    for verdict in ("CONFIRM", "CAUTION", "REJECT"):
        group = [r for r in records if review_label(r) == verdict]
        if group:
            columns.append((f"Review {verdict}", group))
    per_column = [compute_stats(group) for _, group in columns]
    summary_rows = [["Metric", "Tất cả"] + [name for name, _ in columns]] + [
        [key, _round_stat(key, value)] + [_round_stat(key, s[key]) for s in per_column]
        for key, value in stats.items() if not isinstance(value, (dict, list))
    ]
    # Money at today's risk_per_trade_usd, before fees/funding (like the close
    # message on Telegram). Old trades sized at another 1R are re-priced too.
    summary_rows.append(
        ["total_pnl_usd"] + [_pnl_usd(s["total_rr"], risk_per_trade_usd) for s in [stats, *per_column]]
    )
    _write(summary_ws, summary_rows)
    _style_header(summary_ws, len(summary_rows[0]))

    # One row per week (Monday–Sunday, UTC+7) of the trades that closed in it.
    weekly = weekly_stats(records, _ICT)
    if weekly:
        header = ["Tuần (T2–CN)", "Lệnh mới", "Đã đóng", "Thắng", "Thua", "Hoà", "Trong đó hết giờ", "Winrate",
                  "Tổng R", "Lãi/lỗ USD", "R TB/lệnh"] + [f"R {m}" for m in methods]
        rows = [[f"{w['week_start']:%d/%m} – {w['week_start'] + timedelta(days=6):%d/%m/%Y}", w["opened"],
                 w["closed"], w["wins"], w["losses"], w["breakeven"], w["expired"],
                 _round_stat("win_rate", w["win_rate"]), _round_r(w["total_rr"]),
                 _pnl_usd(w["total_rr"], risk_per_trade_usd), _round_r(w["avg_rr"])]
                + [_round_r(w["by_method"].get(m)) if m in w["by_method"] else "" for m in methods]
                for w in weekly]
        weekly_ws = _worksheet(sh, "Weekly")
        weekly_ws.clear()
        _write(weekly_ws, [header] + rows)
        _style_header(weekly_ws, len(header))

    # Trade Reviewer: results by its verdict, its own blind read and the risk it named.
    rows = [[title, _REVIEW_READ_LABELS.get(value, value), g["total"], g["wins"], g["losses"],
             _round_stat("win_rate", g["win_rate"]), _round_stat("overall_avg_rr", g["overall_avg_rr"])]
            for title, key in (("Kết luận", "by_review_verdict"), ("Tự đọc chart", "by_review_read"),
                               ("Rủi ro chính", "by_review_risk"), ("Kiểu thị trường", "by_review_regime"))
            for value, g in (stats.get(key) or {}).items() if value not in ("unreviewed", "old")]
    if rows:
        header = ["Nhóm", "Giá trị", "total", "wins", "losses", "win_rate", "overall_avg_rr"]
        review_ws = _worksheet(sh, "Review Read")
        review_ws.clear()
        odds = [[name, g["total"], g["predicted_pct"], g["reached_pct"]] for name, g in (stats.get("review_odds") or {}).items()]
        if odds:
            odds = [[], ["Reviewer đoán chạm TP1", "Lệnh đã đóng", "Đoán trung bình %", "Thực tế chạm %"]] + odds
        _write(review_ws, [header] + rows + odds)
        _style_header(review_ws, len(header))


_REVIEW_READ_LABELS = {"enter_same": "vào, cùng hướng lệnh", "enter_opposite": "vào, ngược hướng lệnh",
                       "aside_same": "đứng ngoài, nghiêng cùng hướng", "aside_opposite": "đứng ngoài, nghiêng ngược hướng",
                       "trend_up": "đang tăng", "trend_down": "đang giảm", "range": "đi ngang", "turning": "đang chuyển hướng"}


def sync_shadow_to_sheet(spreadsheet_id: str, shadows: list, client=None, max_rows: int = 500) -> None:
    """Mirror shadow setups (service/models.py::ShadowSignalRecord) to two
    tabs of the same spreadsheet: "Shadow" (one row each) and "Shadow
    Summary" (per method: all / each skip_reason / each guardrail error,
    plus one all-methods row) — the table to read when deciding whether a SKILL.md rule or a
    guardrail is too strict. Kept apart from the Signals/Summary tabs so a
    shadow is never mistaken for a sent signal. Summary is computed over
    ALL shadows; only the row list is capped at max_rows."""
    client = client or _get_client()
    sh = client.open_by_key(spreadsheet_id)

    display = shadows[-max_rows:] if len(shadows) > max_rows else shadows
    shadow_ws = _worksheet(sh, "Shadow")
    shadow_ws.clear()
    rows = [
        [
            r.id, _format_ts(r.created_at), r.symbol, r.direction, r.skip_reason,
            ", ".join(r.errors or []), _round_price(r.entry), _round_price(r.stop_loss),
            _tp_text(r.take_profits), _round_r(r.rr), _round_r(r.confidence), r.method,
            _display_status(r), _format_ts(r.closed_at), _round_r(r.outcome_rr),
            getattr(r, "quality_tier", None) or "", _label_cell(r, "fib_zone"), _label_cell(r, "poc_zone"), getattr(r, "zone_type", None) or "",
            "" if getattr(r, "setup_score", None) is None else r.setup_score, getattr(r, "pattern", None) or "",
            getattr(r, "close_reason", None) or "",
            getattr(r, "model", None) or "",
            _round_r(getattr(r, "mfe_r", None)),
            _round_r(getattr(r, "mae_r", None)),
            *_current_cells(r), _context_cell(r),
        ]
        for r in display
    ]
    _write(shadow_ws, [_SHADOW_HEADER] + rows)
    _style_header(shadow_ws, len(_SHADOW_HEADER))
    _color_rows_by_status(shadow_ws, display, len(_SHADOW_HEADER))

    # Per method: the same skip_reason (rr_below_min, rejected_by_service...)
    # judges a different SKILL rule in each method, so never blend them.
    groups = [("(all methods)", "all", "", compute_shadow_stats(shadows))]
    for method in sorted({r.method for r in shadows}):
        stats = compute_shadow_stats([r for r in shadows if r.method == method])
        groups.append((method, "all", "", stats))
        groups += [(method, "skip_reason", k, v) for k, v in stats["by_skip_reason"].items()]
        groups += [(method, "service_error", k, v) for k, v in stats["by_service_error"].items()]
        for field in ("fib_zone", "poc_zone"):
            for k in ("in_zone", "outside"):
                group = [r for r in shadows if r.method == method and fib_label(getattr(r, field, None)) == k]
                if group:
                    groups.append((method, field, k, compute_shadow_stats(group)))
        zone_types = sorted({r.zone_type for r in shadows if r.method == method and getattr(r, "zone_type", None)})
        groups += [(method, "zone_type", k, compute_shadow_stats([r for r in shadows if r.method == method
                                                                 and getattr(r, "zone_type", None) == k]))
                   for k in zone_types]
        # wave-pullback only: does one candle do better? (setup_score: its zone score until 2026-12-31)
        labelled = [r for r in shadows if r.method == method and getattr(r, "pattern", None)]
        for field in ("setup_score", "pattern"):
            for k in sorted({getattr(r, field) for r in labelled if getattr(r, field, None) is not None}):
                groups.append((method, field, k, compute_shadow_stats([r for r in labelled if getattr(r, field) == k])))
    summary_header = ["method", "group", "value"] + _SHADOW_SUMMARY_METRICS
    summary_rows = [summary_header] + [
        [method, group, value] + [_round_stat(m, g[m]) for m in _SHADOW_SUMMARY_METRICS]
        for method, group, value, g in groups
    ]
    summary_ws = _worksheet(sh, "Shadow Summary")
    summary_ws.clear()
    _write(summary_ws, summary_rows)
    _style_header(summary_ws, len(summary_header))


_REAL_HEADER = [
    "id", "signal_id", "created_at", "symbol", "direction", "method", "status",
    "signal_entry", "entry", "fill_price", "signal_stop_loss", "initial_stop", "stop_loss",
    "signal_take_profits", "take_profits", "risk_usd", "qty", "filled_at", "fill_source", "closed_at", "exit_price",
    "reason", "partials_hit", "mfe_r", "mae_r", "gross_r", "fee_r", "funding_r", "net_r", "net_usd", "signal_net_r",
    "review", "ly_do",  # of the trades the trader typed
]
_CHOICE_LABELS = {"entered": "Đã vào", "skipped": "Bỏ qua", "no_answer": "Không trả lời"}


def _real_color(trade, min_win_r: float = 0.0) -> str:
    """The signal status whose colour fits a real trade."""
    result = trade.net_r if trade.net_r is not None else trade.gross_r
    if trade.status == "CLOSED" and result is not None:
        return status_of(result, min_win_r=min_win_r)
    return {"OPEN": "ACTIVE", "CANCELLED": "EXPIRED"}.get(trade.status, "")


def sync_real_to_sheet(spreadsheet_id: str, signals: list, trades: list, client=None, max_rows: int = 500,
                       min_win_r: float = 0.0, verdicts: dict[int, str] | None = None) -> None:
    """The trader's real trades: "Real" (one row each, the signal's own
    numbers beside the traded ones) and "Real Summary" (totals per method,
    then the signals entered / skipped / left alone by the signals' own net_r,
    then the trades the trader typed by the Reviewer's verdict, `verdicts`)."""
    trades, verdicts = [t for t in trades if t.status != "DRAFT"], verdicts or {}
    client = client or _get_client()
    sh = client.open_by_key(spreadsheet_id)
    by_id = {s.id: s for s in signals}

    def row(t) -> list:
        s = by_id.get(t.signal_id)
        usd = net_usd(t)
        return [
            t.id, t.signal_id, _format_ts(t.created_at), t.symbol, t.direction, t.method, t.status,
            _round_price(s.entry if s else None), _round_price(t.entry), _round_price(t.fill_price),
            _round_price(s.stop_loss if s else None), _round_price(t.initial_stop), _round_price(t.stop_loss),
            _tp_text(s.take_profits if s else None), _tp_text(t.take_profits), t.risk_usd,
            _round_sig(t.qty, _VOLUME_SIG), _format_ts(t.filled_at), t.fill_source or "", _format_ts(t.closed_at),
            _round_price(t.exit_price), t.close_reason or t.cancel_reason or "", t.partials_hit,
            _round_r(t.mfe_r), _round_r(t.mae_r), _round_r(t.gross_r),
            "" if t.fee_r is None else round(t.fee_r, 3), "" if t.funding_r is None else round(t.funding_r, 3),
            _round_r(t.net_r), "" if usd is None else round(usd, 2), _round_r(s.net_r if s else None),
            verdicts.get(t.review_id, ""), t.reason or "",
        ]

    display = trades[-max_rows:]
    ws = _worksheet(sh, "Real")
    ws.clear()
    _write(ws, [_REAL_HEADER] + [row(t) for t in display])
    _style_header(ws, len(_REAL_HEADER))
    _color_rows_by_status(ws, display, len(_REAL_HEADER), status_of=lambda t: _real_color(t, min_win_r))

    stats = compute_real_stats(trades, min_win_r)
    methods = stats.pop("by_method")
    rows = [["Metric", "Tất cả", *methods]]
    rows += [[k, _round_stat(k, v), *(_round_stat(k, g[k]) for g in methods.values())] for k, v in stats.items()]
    fields = ["count", "closed", "breakeven", "win_rate", "total_net_r", "avg_net_r"]
    rows += [[], ["Tín hiệu gốc", *fields]]
    rows += [[_CHOICE_LABELS[name], *(_round_stat(f, g[f]) for f in fields)]
             for name, g in choice_stats(signals, trades, min_win_r).items()]
    if typed := typed_by_review(trades, verdicts, min_win_r):
        fields = ["entered", "skipped", "closed", "breakeven", "win_rate", "total_net_r", "avg_net_r"]
        rows += [[], ["Lệnh tự nhập, theo review", *fields]]
        rows += [[{"NONE": "Chưa có review"}.get(name, name), *(_round_stat(f, g[f]) for f in fields)] for name, g in typed.items()]
    width = max(len(r) for r in rows)
    rows = [["" if v is None else v for v in r] + [""] * (width - len(r)) for r in rows]
    ws = _worksheet(sh, "Real Summary")
    ws.clear()
    _write(ws, rows)
    _style_header(ws, width)


def sync_all(cfg, store) -> bool:
    """Rewrite every tab from the DB (no-op when sheets are disabled). Run by
    its own cron every 30 minutes (deploy/provision.sh). Only reads the DB, never closes or notifies — safe to run
    alongside the tracker. Returns False if a tab failed (logged, not raised:
    Sheets is a mirror, not the system of record)."""
    if not cfg.sheets.enabled:
        return True
    ok = True
    try:
        records = store.list_all()
        sync_to_sheet(
            cfg.sheets.spreadsheet_id, records, compute_stats(records),
            risk_per_trade_usd=cfg.risk.risk_per_trade_usd, max_rows=cfg.sheets.max_rows,
        )
    except Exception as exc:
        logger.error("Google Sheets sync failed: {}", exc)
        ok = False
    # Own try: a shadow-tab failure must not hide the live tabs' sync result
    # (or vice versa).
    try:
        sync_shadow_to_sheet(cfg.sheets.spreadsheet_id, store.list_all_shadows(), max_rows=cfg.sheets.max_rows)
    except Exception as exc:
        logger.error("Google Sheets shadow sync failed: {}", exc)
        ok = False
    try:
        from service.real_store import RealTradeStore

        real = RealTradeStore(store.engine)
        trades = real.list()
        if trades:
            sync_real_to_sheet(cfg.sheets.spreadsheet_id, store.list_all(), trades, max_rows=cfg.sheets.max_rows,
                               min_win_r=cfg.signals.min_win_r, verdicts=real.entry_verdicts())
    except Exception as exc:
        logger.error("Google Sheets real-trade sync failed: {}", exc)
        ok = False
    return ok


if __name__ == "__main__":
    # Run inside the app container (needs its DATABASE_URL), like the tracker:
    #   docker compose -f service/docker-compose.yml exec -T app uv run python -m service.sheets_sync
    import sys

    from service.store import SignalStore
    from shared.config import load_config

    ok = sync_all(load_config(), SignalStore(os.environ["DATABASE_URL"]))
    # One dated line per run: scripts/monitor.py reads it.
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} sheet sync {'ok' if ok else 'failed'}")
    sys.exit(0 if ok else 1)
