"""One-way sync of signal data to Google Sheets — written only by this
module (run by its own cron), never by the agent. The
agent reads performance back through GET /stats, not through Sheets.

Every tab is rewritten whole on every run (service/sheet_layout.py: looks,
service/sheet_labels.py: words); this module decides what is in it. The Sheet
is a mirror of the DB: newest trades first, at most `max_rows` of them, the
summaries always over all.
"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta, timezone

from loguru import logger

from service import sheet_labels as words
from service.management import open_r, plan_for, status_of
from service.real_stats import choice_stats, compute_real_stats, net_usd, typed_by_review
from service.sheet_layout import BLUE, GREEN, GREY, ICT, RED, YELLOW, Block, Col, sheet_time, write_tab
from service.sizing import suggested_notional_usdt, suggested_volume
from service.stats import compute_shadow_stats, compute_stats, fib_label, review_label, weekly_stats
from shared.config import ManagementConfig


def _get_client():
    import gspread

    creds = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    return gspread.service_account_from_dict(creds)


def _display_status(r) -> str:
    """Status and stage of a trade: an open trade past its first partial exit
    reads "ACTIVE · <its label>" ("TP1", "3R", "2.5R"...); one past the lock
    level before that "ACTIVE · SL entry" (or "SL +0.15R"). Display only (sheet_labels.status puts it in words) — the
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
    """Colour of the status cell; an unknown status gets none."""
    if status.startswith("ACTIVE · "):  # a part banked, or the stop moved to entry or better
        return YELLOW
    return {"ACTIVE": BLUE, "CLOSED_WIN": GREEN, "CLOSED_LOSS": RED, "CLOSED_BE": GREY, "EXPIRED": GREY}.get(status)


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


def _price(value):
    return None if value is None else _round_sig(float(value), _PRICE_SIG)


def _round(value, digits: int = 2):
    """R, RR, USD: 2 digits. `+ 0.0` turns -0.0 into 0.0."""
    return None if value is None else round(value, digits) + 0.0


def _tp(take_profits, i: int):
    return _price(take_profits[i]) if take_profits and len(take_profits) > i else None


def _pnl_usd(total_rr, risk_per_trade_usd: float):
    return None if total_rr is None else _round(total_rr * risk_per_trade_usd)


def _tick(value: bool | None) -> str:
    """fib_zone / poc_zone; blank when unlabelled (other methods, old rows)."""
    return "" if value is None else "✓" if value else "✗"


_TP_NOTE = "wave-pullback, sweep-shift, breakout-volume: chỉ là mốc tham khảo, không chốt ở đây"
_R_NOTE = "1R = số tiền rủi ro của lệnh. Chưa trừ phí và funding"
_HEAD = [
    Col("id", "#", "int", 48),
    Col("created_at", "Thời gian", "time"),
    Col("symbol", "Coin", "text", 92),
    Col("direction", "Hướng", "text", 88),
]
_RESULT = [
    Col("method", "Chiến lược", "text", 122),
    Col("status", "Trạng thái", "text", 140, "Màu: xanh dương = đang mở, vàng = đang mở và đã chốt một phần hoặc đã dời SL"),
    Col("outcome_rr", "Kết quả R", "r", note=_R_NOTE),
]
_CURRENT = Col("current_r", "R hiện tại", "r", note="Chỉ lệnh đang mở, tính cả phần đã chốt")
_LEVELS = [
    Col("entry", "Entry", "price"), Col("stop_loss", "SL", "price"),
    Col("take_profits", "TP1", "price", note=_TP_NOTE), Col("tp2", "TP2", "price"),
    Col("rr", "RR", "ratio", 60),
    Col("last_price", "Giá hiện tại", "price"), Col("price_at", "Giá lúc", "time"),
    Col("closed_at", "Đóng lúc", "time"), Col("close_reason", "Lý do đóng", "text", 100),
    Col("mfe_r", "Lãi cao nhất (R)", "ratio", note="Giá đi thuận xa nhất khi lệnh còn mở"),
    Col("mae_r", "Lỗ sâu nhất (R)", "ratio", note="Giá đi nghịch xa nhất khi lệnh còn mở"),
    Col("tp1_hit_at", "Chốt lần đầu", "time"),
]
_LABELS = [
    Col("zone_type", "Vùng vào", "text", 230), Col("pattern", "Mẫu nến", "text", 150),
    Col("setup_score", "Điểm setup", "ratio", note="Dùng để so với lệnh đang mở cùng coin; mỗi chiến lược một thang điểm"),
    Col("fib_zone", "Fibo", "center", note="✓ = vùng vào nằm trong Fibo 0,5–0,618"),
    Col("poc_zone", "PoC", "center", note="✓ = trùng mức giá nhiều volume nhất"),
    Col("context", "Bối cảnh", "text", 430), Col("model", "Model", "text", 150),
]
_STAR = Col("quality_tier", "⭐", "center", 48, "⭐ = High-Q")
_CONFIDENCE = Col("confidence", "Độ tin cậy", "pct")
_SIGNAL_COLS = [
    *_HEAD, *_RESULT, Col("net_r", "R sau phí", "r", note="Đã trừ phí và funding"), _CURRENT, *_LEVELS, _STAR,
    Col("review_verdict", "Review", "text", 100, "Kết luận của Trade Reviewer, chỉ để tham khảo"), _CONFIDENCE,
    Col("suggested_volume_usdt", "Volume (USDT)", "int", 84, "Khối lượng gợi ý theo số tiền rủi ro 1R"),
    Col("suggested_volume", "Volume (coin)", "price", 84), *_LABELS,
]
_SHADOW_COLS = [
    *_HEAD, *_RESULT, _CURRENT, Col("skip_reason", "Lý do không gửi", "text", 200),
    Col("errors", "Lỗi service báo", "text", 200), *_LEVELS, _STAR, _CONFIDENCE, *_LABELS,
]


def _record_cells(r) -> dict:
    """The cells a signal and a shadow share. Price now, its time and R now
    only for open trades: a closed one has a result, and a leftover price would
    mislead."""
    get = lambda name: getattr(r, name, None)
    price = get("last_price") if r.status == "ACTIVE" else None
    model = get("model")
    return {
        "id": r.id, "created_at": sheet_time(r.created_at), "symbol": words.coin(r.symbol),
        "direction": words.say(words.SIDE, r.direction), "method": r.method, "status": words.status(_display_status(r)),
        "outcome_rr": _round(r.outcome_rr), "net_r": _round(get("net_r")),
        "current_r": None if price is None else _round(open_r(r, price, ManagementConfig())),
        "entry": _price(r.entry), "stop_loss": _price(r.stop_loss),
        "take_profits": _tp(r.take_profits, 0), "tp2": _tp(r.take_profits, 1), "rr": _round(r.rr),
        "last_price": _price(price), "price_at": None if price is None else sheet_time(get("price_at")),
        "closed_at": sheet_time(r.closed_at), "close_reason": words.say(words.ENDED, get("close_reason")),
        "mfe_r": _round(get("mfe_r")), "mae_r": _round(get("mae_r")), "tp1_hit_at": sheet_time(get("tp1_hit_at")),
        "quality_tier": "⭐" if get("quality_tier") == "high_q" else "", "confidence": _round(r.confidence),
        "zone_type": words.zone(get("zone_type")), "pattern": words.say(words.PATTERN, get("pattern")),
        "setup_score": get("setup_score"), "fib_zone": _tick(get("fib_zone")), "poc_zone": _tick(get("poc_zone")),
        "context": words.context(get("context")), "model": model.split("/")[-1] if model else "",
    }


def _list_block(cols: list[Col], records: list, cells, color) -> Block:
    """One row per record, newest first."""
    records = records[::-1]
    fills = {(i, "status"): c for i, r in enumerate(records) if (c := color(r))}
    return Block(cols, [[row[c.key] for c in cols] for row in map(cells, records)], fills=fills)


# Bảng tổng kết: mỗi nhóm một dòng, cùng bộ cột cho Summary và Shadow Summary.
_STAT_COLS = [
    Col("total_signals", "Tổng lệnh", "int"), Col("active", "Đang mở", "int"),
    Col("closed", "Đã đóng", "int", note="Thắng + thua + hoà"),
    Col("wins", "Thắng", "int", 64), Col("losses", "Thua", "int", 64),
    Col("breakeven", "Hoà", "int", 64, "Lãi dưới mức tính là thắng, chưa âm"),
    Col("win_rate", "Winrate", "pct", note="Thắng / (thắng + thua), không tính hoà"),
    Col("total_rr", "Tổng R", "r", note=_R_NOTE),
]
_STAT_NET_COLS = [
    Col("total_net_r", "Tổng R sau phí", "r", note="Đã trừ phí và funding, chỉ gồm lệnh đã tính được phí"),
    Col("total_pnl_usd", "Lãi/lỗ (USD)", "usd", note="Tổng R × số tiền rủi ro hiện tại, chưa trừ phí và funding"),
]
_NET_COUNT = Col("net_count", "Số lệnh đã tính phí", "int", 84)
_STAT_MORE_COLS = [
    Col("overall_avg_rr", "R TB mỗi lệnh", "r", note="Tính cả lệnh hoà"),
    Col("avg_win_rr", "R TB khi thắng", "r"), Col("avg_loss_rr", "R TB khi thua", "r"),
    Col("expectancy_rr", "Kỳ vọng R", "r", note="Như R TB mỗi lệnh nhưng không tính lệnh hoà"),
    Col("expired", "Đóng vì hết giờ", "int", note="Đã nằm trong thắng, thua hoặc hoà"),
    Col("avg_expired_rr", "R TB khi hết giờ", "r"),
]


def _stat_cells(cols: list[Col], stats: dict, risk_per_trade_usd: float = 0.0) -> list:
    """`closed` here is every trade that ended; compute_stats leaves breakevens out of its own."""
    s = {**stats, "closed": stats["total_signals"] - stats["active"],
         "total_pnl_usd": _pnl_usd(stats["total_rr"], risk_per_trade_usd)}
    return [_stat(c, s[c.key]) for c in cols]


def _stat(col: Col, value):
    return _round(value, 4 if col.kind == "pct" else 2) if isinstance(value, float) else value


def sync_to_sheet(
    spreadsheet_id: str, records: list, stats: dict, risk_per_trade_usd: float,
    client=None, max_rows: int = 500,
) -> None:
    client = client or _get_client()
    sh = client.open_by_key(spreadsheet_id)

    # DB giữ signal mãi mãi, Sheet chỉ chiếu N lệnh gần nhất để không phình vô
    # hạn; `stats` vẫn tính trên toàn bộ. records tới theo thứ tự cũ->mới
    # (list_all() trả theo rowid = thứ tự chèn) nên lấy N phần tử cuối.
    def cells(r) -> dict:
        return {
            **_record_cells(r), "review_verdict": words.say(words.VERDICT, getattr(r, "review_verdict", None)),
            "suggested_volume": _round_sig(suggested_volume(r.entry, r.stop_loss, risk_per_trade_usd), _VOLUME_SIG),
            "suggested_volume_usdt": _round(suggested_notional_usdt(r.entry, r.stop_loss, risk_per_trade_usd)),
        }

    signals = _list_block(_SIGNAL_COLS, records[-max_rows:], cells, lambda r: _status_color(_display_status(r)))
    write_tab(sh, "Signals", [signals], frozen_cols=4, filtered=True)

    # Each strategy is judged on its own numbers; "Tất cả" = the `stats` passed in.
    methods = sorted({r.method for r in records})
    high_q = [r for r in records if getattr(r, "quality_tier", None) == "high_q"]
    sections: list[tuple[str, list[tuple[str, list]]]] = [
        ("Theo chiến lược", [(m, [r for r in records if r.method == m]) for m in methods]),
        ("⭐ High-Q", [("Mọi chiến lược", high_q)] + [(m, [r for r in high_q if r.method == m]) for m in methods]),
        # trend-pullback's fib and PoC labels (review.ob_fib, review.poc): forward test of a fact.
        ("Nhãn của trend-pullback", [
            (name, [r for r in records if fib_label(getattr(r, field, None)) == label])
            for field, label, name in (("fib_zone", "in_zone", "Fibo ✓"), ("fib_zone", "outside", "Fibo ✗"),
                                       ("poc_zone", "in_zone", "PoC ✓"), ("poc_zone", "outside", "PoC ✗"))]),
        # Trade Reviewer verdicts (advisory), forward-tested like the labels above.
        ("Kết luận của Reviewer", [(words.VERDICT[v], [r for r in records if review_label(r) == v])
                                   for v in ("CONFIRM", "CAUTION", "REJECT")]),
    ]
    stat_cols = [*_STAT_COLS, *_STAT_NET_COLS, *_STAT_MORE_COLS, _NET_COUNT]
    summary = Block([Col("group", "Nhóm", "text", 190), *stat_cols],
                    [["Tất cả", *_stat_cells(stat_cols, stats, risk_per_trade_usd)]], strong={0})
    for title, groups in sections:
        groups = [(name, group) for name, group in groups if group]
        if groups:
            summary.strong.add(len(summary.rows))
            summary.rows.append([title])
            summary.rows += [[name, *_stat_cells(stat_cols, compute_stats(group), risk_per_trade_usd)] for name, group in groups]
    # Money at today's risk_per_trade_usd: old trades sized at another 1R are re-priced too.
    write_tab(sh, "Summary", [summary], footer=f"1R = {risk_per_trade_usd:g} USD. Rê chuột vào tên cột để xem cách tính.")

    # One row per week (Monday–Sunday, UTC+7) of the trades that closed in it.
    weekly = weekly_stats(records, ICT)
    if weekly:
        cols = [
            Col("week", "Tuần (T2–CN)", "text", 160), Col("opened", "Lệnh mới", "int"),
            Col("closed", "Đã đóng", "int", note="Tính vào tuần lệnh đóng"),
            Col("wins", "Thắng", "int", 64), Col("losses", "Thua", "int", 64), Col("breakeven", "Hoà", "int", 64),
            Col("win_rate", "Winrate", "pct", note="Thắng / (thắng + thua), không tính hoà"),
            Col("total_rr", "Tổng R", "r", note=_R_NOTE),
            Col("usd", "Lãi/lỗ (USD)", "usd", note="Chưa trừ phí và funding"),
            Col("avg_rr", "R TB mỗi lệnh", "r"),
            Col("expired", "Đóng vì hết giờ", "int", note="Đã nằm trong thắng, thua hoặc hoà"),
        ]
        rows = [[f"{w['week_start']:%d/%m} – {w['week_start'] + timedelta(days=6):%d/%m/%Y}",
                 *(_stat(c, {**w, "usd": _pnl_usd(w["total_rr"], risk_per_trade_usd)}[c.key]) for c in cols[1:]),
                 *(_round(w["by_method"].get(m)) for m in methods)] for w in weekly]
        cols += [Col(f"r_{m}", f"R {m}", "r", 110) for m in methods]
        write_tab(sh, "Weekly", [Block(cols, rows)], footer=f"1R = {risk_per_trade_usd:g} USD.")

    # Trade Reviewer: results by its verdict, its own blind read and the risk it named.
    review = Block([Col("value", "Nhóm", "text", 250), Col("total", "Tổng lệnh", "int"), Col("wins", "Thắng", "int"),
                    Col("losses", "Thua", "int"), Col("win_rate", "Winrate", "pct"),
                    Col("overall_avg_rr", "R TB mỗi lệnh", "r")], [])
    for title, key, names in (("Kết luận", "by_review_verdict", words.VERDICT), ("Tự đọc chart", "by_review_read", words.READ),
                              ("Rủi ro chính", "by_review_risk", words.RISK), ("Kiểu thị trường", "by_review_regime", words.REGIME)):
        groups = {k: g for k, g in (stats.get(key) or {}).items() if k not in ("unreviewed", "old")}
        if groups:
            review.strong.add(len(review.rows))
            review.rows.append([title])
            review.rows += [[words.say(names, k), *(_stat(c, g[c.key]) for c in review.cols[1:])]
                            for k, g in sorted(groups.items(), key=lambda x: -x[1]["total"])]
    if review.rows:
        blocks = [review]
        if odds := stats.get("review_odds"):
            blocks.append(Block(
                [Col("odds", "Reviewer đoán % chạm TP1", "text"), Col("total", "Lệnh đã đóng", "int"),
                 Col("predicted", "Đoán trung bình", "pct"), Col("reached", "Thực tế chạm", "pct")],
                [[name, g["total"], round(g["predicted_pct"] / 100, 4), round(g["reached_pct"] / 100, 4)]
                 for name, g in sorted(odds.items(), key=lambda x: (x[0][0] != "<", x[0]))]))
        write_tab(sh, "Review Read", blocks, footer="Chỉ gồm review của bản Reviewer hiện tại.")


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

    def cells(r) -> dict:
        return {**_record_cells(r), "skip_reason": words.say(words.WHY, r.skip_reason),
                "errors": ", ".join(words.say(words.WHY, e) for e in r.errors or [])}

    block = _list_block(_SHADOW_COLS, shadows[-max_rows:], cells, lambda r: _status_color(_display_status(r)))
    write_tab(sh, "Shadow", [block], frozen_cols=4, filtered=True)

    # Per method: the same skip_reason (rr_below_min, rejected_by_service...)
    # judges a different SKILL rule in each method, so never blend them.
    cols = [Col("method", "Chiến lược", "text", 130), Col("group", "Nhóm", "text", 130),
            Col("value", "Giá trị", "text", 250), *_STAT_COLS, *_STAT_MORE_COLS,
            Col("code", "Mã", "text", 220, "Tên trong code, SKILL.md và GET /stats")]
    stat_cols = [*_STAT_COLS, *_STAT_MORE_COLS]
    out = Block(cols, [["Tất cả", "", "", *_stat_cells(stat_cols, compute_shadow_stats(shadows)), ""]], strong={0})
    for method in sorted({r.method for r in shadows}):
        mine = [r for r in shadows if r.method == method]
        stats = compute_shadow_stats(mine)
        out.strong.add(len(out.rows))
        out.rows.append([method, "Tất cả", "", *_stat_cells(stat_cols, stats), ""])

        def add(group: str, found: list[tuple[str, str, dict]], method: str = method) -> None:
            """(words, code, stats) of each value, the most setups first."""
            out.rows.extend([method, group, name, *_stat_cells(stat_cols, s), code]
                            for name, code, s in sorted(found, key=lambda x: -x[2]["total_signals"]))

        def split(records: list, field: str, name) -> list[tuple[str, str, dict]]:
            values = sorted({v for r in records if (v := getattr(r, field, None)) is not None and v != ""})
            return [(name(v), f"{v:g}" if isinstance(v, float) else str(v),
                     compute_stats([r for r in records if getattr(r, field, None) == v])) for v in values]

        add("Lý do không gửi", [(words.say(words.WHY, k), k, v) for k, v in stats["by_skip_reason"].items()])
        add("Lỗi service báo", [(words.say(words.WHY, k), k, v) for k, v in stats["by_service_error"].items()])
        for field, name in (("fib_zone", "Fibo"), ("poc_zone", "PoC")):
            add(name, [(words.ZONE_LABEL[fib_label(v)], fib_label(v), s) for v in (True, False)
                       if (s := compute_stats([r for r in mine if getattr(r, field, None) is v]))["total_signals"]])
        add("Vùng vào", split(mine, "zone_type", words.zone))
        # wave-pullback only: does one candle do better? (setup_score: its zone score until 2026-12-31)
        labelled = [r for r in mine if getattr(r, "pattern", None)]
        add("Điểm setup", split(labelled, "setup_score", lambda v: f"{v:g} điểm"))
        add("Mẫu nến", split(labelled, "pattern", lambda v: words.say(words.PATTERN, v)))
    write_tab(sh, "Shadow Summary", [out], frozen_cols=3, filtered=True)


_REAL_COLS = [
    *_HEAD, Col("method", "Chiến lược", "text", 122), Col("status", "Trạng thái", "text", 110),
    Col("net_r", "R sau phí", "r", note="Đã trừ phí và funding"), Col("net_usd", "Lãi/lỗ (USD)", "usd", note="Đã trừ phí và funding"),
    Col("signal_net_r", "R của tín hiệu gốc", "r", note="Tín hiệu scanner nếu cứ để chạy theo kế hoạch, sau phí"),
    Col("entry", "Entry", "price"), Col("fill_price", "Giá khớp", "price"),
    Col("initial_stop", "SL lúc khớp", "price"), Col("stop_loss", "SL hiện tại", "price"),
    Col("take_profits", "TP1", "price", note=_TP_NOTE), Col("tp2", "TP2", "price"),
    Col("exit_price", "Giá đóng", "price"), Col("filled_at", "Khớp lúc", "time"), Col("closed_at", "Đóng lúc", "time"),
    Col("reason", "Lý do đóng/huỷ", "text", 160), Col("partials_hit", "Số lần chốt", "int"),
    Col("mfe_r", "Lãi cao nhất (R)", "ratio"), Col("mae_r", "Lỗ sâu nhất (R)", "ratio"),
    Col("gross_r", "R trước phí", "r"), Col("fee_r", "Phí (R)", "ratio3"),
    Col("funding_r", "Funding (R)", "ratio3", note="Dương = phải trả, âm = được nhận"),
    Col("risk_usd", "Rủi ro 1R (USD)", "int", 84), Col("qty", "Số coin", "price"),
    Col("fill_source", "Cách khớp", "text", 140), Col("signal_id", "Tín hiệu #", "int"),
    Col("signal_entry", "Entry gốc", "price"), Col("signal_stop_loss", "SL gốc", "price"),
    Col("signal_take_profits", "TP1 gốc", "price"), Col("signal_tp2", "TP2 gốc", "price"),
    Col("review", "Review", "text", 100, "Lệnh tự nhập: kết luận của Reviewer trước khi vào"),
    Col("ly_do", "Lý do vào lệnh", "text", 360),
]
_CHOICE_LABELS = {"entered": "Đã vào", "skipped": "Bỏ qua", "no_answer": "Không trả lời"}


def _real_status(trade, min_win_r: float = 0.0) -> str:
    """The signal status a real trade is shown as; its own when it has no result."""
    result = trade.net_r if trade.net_r is not None else trade.gross_r
    if trade.status == "CLOSED" and result is not None:
        return status_of(result, min_win_r=min_win_r)
    return {"OPEN": "ACTIVE"}.get(trade.status, trade.status)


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

    def cells(t) -> dict:
        s, status = by_id.get(t.signal_id), _real_status(t, min_win_r)
        return {
            "id": t.id, "created_at": sheet_time(t.created_at), "symbol": words.coin(t.symbol),
            "direction": words.say(words.SIDE, t.direction), "method": t.method,
            "status": words.STATUS.get(status) or words.say(words.REAL_STATUS, status),
            "net_r": _round(t.net_r), "net_usd": _round(net_usd(t)), "signal_net_r": _round(s.net_r if s else None),
            "entry": _price(t.entry), "fill_price": _price(t.fill_price), "initial_stop": _price(t.initial_stop),
            "stop_loss": _price(t.stop_loss), "take_profits": _tp(t.take_profits, 0), "tp2": _tp(t.take_profits, 1),
            "exit_price": _price(t.exit_price), "filled_at": sheet_time(t.filled_at), "closed_at": sheet_time(t.closed_at),
            "reason": words.say(words.ENDED, t.close_reason) or words.say(words.CANCELLED, t.cancel_reason),
            "partials_hit": t.partials_hit, "mfe_r": _round(t.mfe_r), "mae_r": _round(t.mae_r),
            "gross_r": _round(t.gross_r), "fee_r": _round(t.fee_r, 3), "funding_r": _round(t.funding_r, 3),
            "risk_usd": t.risk_usd, "qty": _round_sig(t.qty, _VOLUME_SIG),
            "fill_source": words.say(words.FILLED, t.fill_source), "signal_id": t.signal_id,
            "signal_entry": _price(s.entry if s else None), "signal_stop_loss": _price(s.stop_loss if s else None),
            "signal_take_profits": _tp(s.take_profits if s else None, 0), "signal_tp2": _tp(s.take_profits if s else None, 1),
            "review": words.say(words.VERDICT, verdicts.get(t.review_id)), "ly_do": t.reason or "",
        }

    def color(t):
        return GREY if t.status in ("CANCELLED", "SKIPPED") else _status_color(_real_status(t, min_win_r))

    write_tab(sh, "Real", [_list_block(_REAL_COLS, trades[-max_rows:], cells, color)], frozen_cols=4, filtered=True)

    count = lambda key, label, note="": Col(key, label, "int", 84, note)
    net = [count("breakeven", "Hoà"), Col("win_rate", "Winrate", "pct", note="Thắng / (thắng + thua), không tính hoà"),
           Col("total_net_r", "Tổng R sau phí", "r"), Col("avg_net_r", "R TB mỗi lệnh", "r")]

    def table(title: str, cols: list[Col], groups: dict, strong=()) -> Block:
        return Block([Col("name", title, "text", 210), *cols],
                     [[name, *(_stat(c, g[c.key]) for c in cols)] for name, g in groups.items()], strong=set(strong))

    stats = compute_real_stats(trades, min_win_r)
    methods = stats.pop("by_method")
    blocks = [
        table("Lệnh real", [
            count("total", "Tổng lệnh", "Không gồm lệnh bỏ qua"), count("filled", "Đã khớp"), count("closed", "Đã đóng"), *net,
            Col("total_net_usd", "Lãi/lỗ (USD)", "usd", note="Đã trừ phí và funding"),
            count("pending", "Chờ khớp"), count("cancelled", "Đã huỷ"),
            Col("fill_rate", "Tỷ lệ khớp", "pct"), count("skipped", "Bỏ qua"),
        ], {"Tất cả": stats, **methods}, strong=[0]),
        table("Tín hiệu scanner, theo kết quả của tín hiệu gốc", [count("count", "Tổng lệnh"), count("closed", "Đã đóng"), *net],
              {_CHOICE_LABELS[k]: g for k, g in choice_stats(signals, trades, min_win_r).items()}),
    ]
    if typed := typed_by_review(trades, verdicts, min_win_r):
        blocks.append(table("Lệnh tự nhập, theo review", [count("entered", "Đã vào"), count("skipped", "Bỏ qua"),
                                                          count("closed", "Đã đóng"), *net],
                            {words.VERDICT[k]: g for k, g in typed.items()}))
    write_tab(sh, "Real Summary", blocks, footer="Mọi R và tiền ở tab này đã trừ phí và funding.")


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
