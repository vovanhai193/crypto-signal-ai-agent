"""How numbers, coins and results are written in every Telegram message, so that
the scanner's and the real trades' messages say the same thing the same way."""

from __future__ import annotations

import html

from service.sizing import plain_number, r_multiple


def code_tag(value: object) -> str:
    """Wrap a value in Telegram HTML's <code> tag — monospace with tap-to-copy
    on mobile. Only ever used on numbers the service itself formatted, never
    on agent-written free text, so no escaping is needed here (see
    format_signal_message for where free text is escaped instead)."""
    return f"<code>{value}</code>"


def num_text(value: float) -> str:
    return code_tag(plain_number(value))


def round_price(value: float) -> float:
    """7 significant digits (as on the Sheet): drops the float tail of a
    computed stop. Display only — scoring uses the stored value."""
    return float(f"{value:.7g}")


def price_text(value: float) -> str:
    """A price as shown: 7 significant digits, never written as a power."""
    return code_tag(plain_number(round_price(value)))


def signed_r(value: float) -> str:
    return f"{'+' if value >= 0 else '−'}{abs(value):.2f}R"


def signed_usd(r: float, risk_per_trade_usd: float) -> str:
    """Profit/loss in USD at the configured risk (1R = risk_per_trade_usd),
    before fees and funding, like every R the service reports."""
    usd = round(r * risk_per_trade_usd, 2)
    if r == 0:
        return "$0.00"
    return f"{'+' if usd >= 0 else '−'}${abs(usd):,.2f}"


def pct_text(entry: float, level: float) -> str:
    """Move from entry to a level, in % of price."""
    x = (level - entry) / entry * 100 if entry else 0.0
    return f"{'+' if x >= 0 else '−'}{abs(x):.1f}%"


def move_text(direction: str, entry: float, stop_loss: float, level: float) -> str:
    """How far a level is from entry, in % of price and in R."""
    r = r_multiple(direction, entry, stop_loss, level)
    return f"({pct_text(entry, level)}" + (f" · {signed_r(r)})" if r is not None else ")")


def held_text(start, end) -> str:
    minutes = max(0, int((end - start).total_seconds() // 60))
    return f"giữ {minutes // 60}h{minutes % 60:02d}'"


def side_icon(direction: str) -> str:
    """🟢/🔴 mean LONG/SHORT and nothing else: results have 🏆 ❌ 🤝."""
    return "🟢" if direction == "LONG" else "🔴"


def coin_name(trade) -> str:
    return html.escape(trade.symbol.split("/")[0])


def trade_name(record) -> str:
    return f"{side_icon(record.direction)} <b>{html.escape(record.symbol.split('/')[0])} {record.direction}</b>"


CLOSE_HEAD = {
    "CLOSED_WIN": ("🏆", "THẮNG"), "CLOSED_LOSS": ("❌", "THUA"),
    "CLOSED_BE": ("🤝", "HOÀ"), "EXPIRED": ("⌛", "HẾT HẠN"),
}
