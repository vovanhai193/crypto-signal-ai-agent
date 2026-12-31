"""The answer to /thongke: closed trades by day, week and strategy, with what
they made and lost. Real trades and scanner signals are never added together.

A trade belongs to the day (Vietnam time) it closed. Money is after fees and
funding (`net_r`); a trade whose costs are not known yet counts without them,
and the message says so. A signal's money is what 1R (risk.risk_per_trade_usd)
would have made."""

from __future__ import annotations

import html
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from service.deps import cfg, get_store, require_api_token
from service.format import signed_r, signed_usd
from service.management import status_of
from service.real_api import get_real_store
from service.real_models import MANUAL
from service.real_store import RealTradeStore
from service.stats import RESOLVED
from service.store import SignalStore
from shared.clock import VIETNAM

router = APIRouter(dependencies=[Depends(require_api_token)])
_DAYS = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")
_LISTED_WEEKS = 8
_PERIODS = {"": "week", "tuan nay": "week", "ngay": "day", "hom nay": "day", "tuan": "weeks", "cac tuan": "weeks",
            "tuan truoc": "last"}
_WHAT = "Gõ /thongke, /thongke ngay, /thongke tuan, /thongke tuan truoc, hoặc tên chiến lược: "


@dataclass(frozen=True)
class Closed:
    day: date
    method: str
    status: str
    r: float
    usd: float
    final: bool  # fees and funding are in it


def _day(at: datetime) -> date:
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(VIETNAM).date()


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def real_rows(trades, min_win_r: float) -> list[Closed]:
    out = []
    for t in trades:
        r = t.net_r if t.net_r is not None else t.gross_r
        if t.status != "CLOSED" or t.closed_at is None or r is None:
            continue
        out.append(Closed(_day(t.closed_at), t.method, status_of(r, min_win_r=min_win_r), r,
                          r * abs(t.fill_price - t.initial_stop) * t.qty, t.net_r is not None))
    return out


def signal_rows(signals, risk_usd: float) -> list[Closed]:
    out = []
    for s in signals:
        if s.status not in RESOLVED or s.closed_at is None or s.outcome_rr is None:
            continue
        r = s.net_r if s.net_r is not None else s.outcome_rr
        out.append(Closed(_day(s.closed_at), s.method, s.status, r, r * risk_usd, s.net_r is not None))
    return out


# ------------------------------------------------------------------ the words

def _counts(rows: list[Closed]) -> tuple[int, int, int]:
    said = [r.status for r in rows]
    return said.count("CLOSED_WIN"), said.count("CLOSED_LOSS"), said.count("CLOSED_BE")


def _money(rows: list[Closed]) -> str:
    return signed_usd(sum(r.usd for r in rows), 1)


def _totals(rows: list[Closed]) -> list[str]:
    wins, losses, even = _counts(rows)
    rate = f" · winrate {wins / (wins + losses):.0%}" if wins + losses else ""
    made, lost = ([r for r in rows if r.usd > 0], [r for r in rows if r.usd < 0])
    return [f"🏆 {wins} thắng · ❌ {losses} thua · 🤝 {even} hoà{rate}",
            f"Lời {_money(made)} · Lỗ {_money(lost)}",
            f"Còn lại: <b>{_money(rows)}</b> ({signed_r(sum(r.r for r in rows))})"]


def _line(name: str, rows: list[Closed], counts: bool = True) -> str:
    said = " ".join(f"{n} {word}" for n, word in zip(_counts(rows), ("thắng", "thua", "hoà")) if n)
    return f"{name}: {len(rows)} lệnh, " + (f"{said}, " if counts and said else "") + _money(rows)


def _grouped(rows: list[Closed], key) -> dict:
    out = defaultdict(list)
    for r in rows:
        out[key(r)].append(r)
    return out


def _by_method(rows: list[Closed]) -> str:
    groups = sorted(_grouped(rows, lambda r: r.method).items(), key=lambda x: -sum(r.usd for r in x[1]))
    return "\n".join(["<b>Theo chiến lược</b>", *(_line(html.escape(name), found) for name, found in groups)])


def _by_day(rows: list[Closed], title: str) -> str:
    return "\n".join([f"<b>{title}</b>", *(_line(f"{_DAYS[day.weekday()]} {day:%d/%m}", found, counts=False)
                                          for day, found in sorted(_grouped(rows, lambda r: r.day).items()))])


def _week_name(monday: date) -> str:
    return f"{monday:%d/%m} – {monday + timedelta(days=6):%d/%m}"


def _by_week(rows: list[Closed]) -> str:
    weeks = sorted(_grouped(rows, lambda r: _monday(r.day)).items(), reverse=True)
    more = [f"(và {len(weeks) - _LISTED_WEEKS} tuần trước đó)"] if len(weeks) > _LISTED_WEEKS else []
    return "\n".join(["<b>Theo tuần</b>", *(_line(_week_name(monday), found) for monday, found in weeks[:_LISTED_WEEKS]), *more])


def _section(source: str, rows: list[Closed], risk_usd: float) -> str:
    head = "💼 <b>LỆNH REAL</b>" if source == "real" else "📡 <b>SCANNER</b>"
    if not rows:
        return f"{head}\nChưa có lệnh nào đóng."
    return "\n".join([f"{head} · {len(rows)} lệnh đã đóng" + ("" if source == "real" else f" (giả định 1R = ${risk_usd:g})"),
                      *_totals(rows)])


def _costs(rows: list[Closed]) -> str:
    left = sum(not r.final for r in rows)
    return "Đã trừ phí và funding" + (f", riêng {left} lệnh đang tính." if left else ".")


def _keys(period: str, source: str) -> dict:
    other = ("📡 Chi tiết scanner", "signal") if source == "real" else ("💼 Chi tiết lệnh real", "real")
    return {"inline_keyboard": [
        [{"text": name, "callback_data": f"t:{p}:{source}"} for name, p in (
            ("Hôm nay", "day"), ("Tuần này", "week"), ("Tuần trước", "last"), ("Các tuần", "weeks"))],
        [{"text": other[0], "callback_data": f"t:{period}:{other[1]}"}]]}


def period_message(period: str, source: str, real: list[Closed], signals: list[Closed], today: date, risk_usd: float) -> dict:
    """`source`: the one told in detail ("real" or "signal")."""
    monday = _monday(today) - timedelta(days=7 if period == "last" else 0)
    title = {"day": f"hôm nay {today:%d/%m}", "weeks": "từng tuần"}.get(period, f"tuần {_week_name(monday)}")

    def within(rows: list[Closed]) -> list[Closed]:
        if period == "weeks":
            return rows
        first, last = (today, today) if period == "day" else (monday, monday + timedelta(days=6))
        return [r for r in rows if first <= r.day <= last]

    everything = real if source == "real" else signals
    rows = within(everything)
    blocks = [f"📊 <b>THỐNG KÊ</b> · {title}", _section(source, rows, risk_usd)]
    if rows:
        blocks.append(_by_method(rows))
    if period == "weeks":
        blocks += [_by_week(rows)] if rows else []
    elif period == "day":
        recent = [r for r in everything if today - timedelta(days=6) <= r.day <= today]
        blocks += [_by_day(recent, "7 ngày gần nhất")] if recent else []
    elif rows:
        blocks.append(_by_day(rows, "Theo ngày"))
    counted = rows
    if source == "real":  # the scanner in short; its details are one tap away
        beside = within(signals)
        blocks.append(_section("signal", beside, risk_usd))
        counted = rows + beside
    if counted:
        blocks.append(_costs(counted))
    return {"text": "\n\n".join(blocks), "reply_markup": _keys(period, source)}


def method_message(method: str, real: list[Closed], signals: list[Closed], risk_usd: float) -> dict:
    """One strategy since the beginning, real trades and signals each week by week."""
    blocks, counted = [f"📊 <b>THỐNG KÊ</b> · {html.escape(method)} · từ trước tới nay"], []
    for source, rows in (("real", real), ("signal", signals)):
        rows = [r for r in rows if r.method == method]
        if source == "signal" and method == MANUAL:
            continue
        counted += rows
        blocks.append(_section(source, rows, risk_usd) + (f"\n\n{_by_week(rows)}" if rows else ""))
    if counted:
        blocks.append(_costs(counted))
    return {"text": "\n\n".join(blocks), "reply_markup": _keys("week", "real")}


# ------------------------------------------------------------------ what was asked

def _plain(text: str) -> str:
    """"Tuần  Trước" -> "tuan truoc": typed with or without its marks."""
    letters = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def find_method(text: str, methods: list[str]) -> str | None:
    """"sweep" -> "liquidity-sweep", "shift" -> "sweep-shift". A whole word of a
    name wins over a piece of one; with several, the first in config
    ("breakout" is breakout-volume, "sweep" is liquidity-sweep)."""
    asked = _plain(text).replace(" ", "-")
    if asked in ("vao", "/vao", "tu-nhap"):
        return MANUAL
    if len(asked) < 3:
        return None
    if asked in methods:
        return asked
    return next((m for m in methods if asked in m.split("-")), None) or next(
        (m for m in methods if m.startswith(asked)), None) or next((m for m in methods if asked in m), None)


@router.get("/report/message")
def report(about: str = "", source: str = "real", store: SignalStore = Depends(get_store),
           trades: RealTradeStore = Depends(get_real_store)):
    """`about`: what was typed after /thongke, or a button's period."""
    methods = [*cfg.method.methods, MANUAL]
    asked = _plain(about)
    period = asked if asked in _PERIODS.values() else _PERIODS.get(asked)
    method = None if period else find_method(about, methods)
    if period is None and method is None:
        return JSONResponse(status_code=404, content={"errors": ["unknown_report"], "message": _WHAT + ", ".join(methods)})
    risk = cfg.risk.risk_per_trade_usd
    real, signals = real_rows(trades.list(), cfg.signals.min_win_r), signal_rows(store.list_all(), risk)
    if method:
        return {"message": method_message(method, real, signals, risk)}
    today = datetime.now(VIETNAM).date()
    return {"message": period_message(period, "signal" if source == "signal" else "real", real, signals, today, risk)}
