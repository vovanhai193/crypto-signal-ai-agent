"""The picture that goes with a scanner signal: the closed candles it was
decided on, its Entry / SL / TP and the structure the method read. Drawn from
the snapshot's facts only; nothing here decides or measures anything.

`trend_chart` / `sweep_chart` turn a snapshot into a `Chart`; `render` draws it."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import timedelta, timezone

import pandas as pd

from shared.numbers import plain_number

_VIETNAM = timezone(timedelta(hours=7))
BG, INK, MUTED, GRID = "#1a1a19", "#ffffff", "#a9a89f", "#2c2c2a"
UP, DOWN, NOTE, LINE = "#199e70", "#e66767", "#c98500", "#3987e5"
_TF = {"15m": "M15", "1h": "H1", "4h": "H4"}


@dataclass(frozen=True)
class Level:
    """A horizontal line of the structure, named at its left end."""
    price: float
    text: str
    color: str = NOTE
    start: int = 0          # first bar it covers
    below: bool = False     # name under the line


@dataclass(frozen=True)
class Mark:
    """An arrow at one candle; `high`: above it, else below."""
    bar: int
    text: str
    high: bool


@dataclass(frozen=True)
class Chart:
    symbol: str
    direction: str
    method: str
    timeframe: str
    signal_id: int | None
    bars: pd.DataFrame      # timestamp, open, high, low, close, volume: closed candles only
    entry: float
    stop_loss: float
    take_profits: list[float]
    levels: list[Level] = field(default_factory=list)
    zones: list[tuple[float, float, str]] = field(default_factory=list)  # low, high, name
    marks: list[Mark] = field(default_factory=list)
    line: tuple[str, list[float]] | None = None  # name, one value per bar


def _bar_at(bars: pd.DataFrame, ts: int) -> int | None:
    """Index of the candle that opened at `ts` (epoch seconds)."""
    hit = (bars["timestamp"] == pd.Timestamp(ts, unit="s", tz="UTC")).to_numpy().nonzero()[0]
    return int(hit[0]) if len(hit) else None


def sweep_chart(signal: dict, snapshot: dict, bars: pd.DataFrame) -> Chart:
    review, short = snapshot["review"], signal["direction"] == "SHORT"
    sweep, choch = review["sweep"], snapshot["trigger_15m"]["choch"]
    kind = {"day": "ngày trước", "week": "tuần trước", "swing": "H4"}.get(sweep["kind"], sweep["kind"])
    levels = [Level(sweep["pool"], f"{'Đỉnh' if short else 'Đáy'} {kind} {plain_number(sweep['pool'])}")]
    marks = []
    found = next((s for s in snapshot["setup_1h"]["sweeps"] if s["pool_level"] == sweep["pool"]
                  and s["sweep_index"] == sweep["number"]), None)
    if found:  # the H1 sweep candle, down to its M15 candle with the extreme
        start = pd.Timestamp(found["bar_ts"], unit="ms", tz="UTC")
        hour = bars[(bars["timestamp"] >= start) & (bars["timestamp"] < start + pd.Timedelta(hours=1))]
        if len(hour):
            at = hour["high"].idxmax() if short else hour["low"].idxmin()
            marks.append(Mark(int(bars.index.get_loc(at)), f"Quét lần {sweep['number']}", short))
    broke = _bar_at(bars, choch["confirm_bar_ts"] // 1000)
    if broke is not None and review.get("choch_level") is not None:
        levels.append(Level(review["choch_level"], f"CHoCH {plain_number(review['choch_level'])}", LINE,
                            max(0, broke - 22), below=short))
    return _chart(signal, bars, levels=levels, marks=marks)


def trend_chart(signal: dict, snapshot: dict, bars: pd.DataFrame, ema50: list[float]) -> Chart:
    g, long = snapshot["setup_geometry"], signal["direction"] == "LONG"
    zones, levels = [], []
    for z in g["setup_zone"]["zones"]:
        if not z.get("at_reaction") or z["type"] == "ema50":
            continue  # the EMA is drawn as a line
        if z["type"] == "order_block":
            name = f"{'Breaker' if z.get('kind') == 'breaker' else 'OB'} {_TF.get(z['timeframe'], z['timeframe'])}"
        else:
            name = "Đỉnh sóng trước" if long else "Đáy sóng trước"
        zones.append((z["low"], z["high"], name))
    first = signal["take_profits"][0]
    # What stands between entry and the first target, when something does.
    ahead = [t["level"] for t in g["targets"] if min(signal["entry"], first) < t["level"] < max(signal["entry"], first)]
    if ahead:
        near = min(ahead, key=lambda p: abs(p - signal["entry"]))
        levels.append(Level(near, f"{'Cản' if long else 'Hỗ trợ'} H4 {plain_number(near)}", NOTE, below=not long))
    confirm = _bar_at(bars, signal["candle_ts"])
    marks = [Mark(confirm, "Nến xác nhận", not long)] if confirm is not None else []
    return _chart(signal, bars, levels=levels, zones=zones, marks=marks, line=("EMA50", ema50))


def _chart(signal: dict, bars: pd.DataFrame, **parts) -> Chart:
    return Chart(signal["symbol"], signal["direction"], signal["method"], signal["ltf"], signal.get("id"), bars,
                 signal["entry"], signal["stop_loss"], list(signal["take_profits"]), **parts)


def _spread(wanted: list[float], gap: float) -> list[float]:
    """Label heights at least `gap` apart, each as near its own level as that allows."""
    order = sorted(range(len(wanted)), key=wanted.__getitem__)
    groups: list[list] = []  # [members, centre]
    for i in order:
        groups.append([[i], wanted[i]])
        while len(groups) > 1 and groups[-1][1] - groups[-2][1] < gap * (len(groups[-1][0]) + len(groups[-2][0])) / 2:
            top, low = groups.pop(), groups.pop()
            members = low[0] + top[0]
            groups.append([members, sum(wanted[k] for k in members) / len(members)])
    out = list(wanted)
    for members, centre in groups:
        for n, i in enumerate(members):
            out[i] = centre + (n - (len(members) - 1) / 2) * gap
    return out


def render(c: Chart) -> bytes:
    """PNG, sized for a phone. The object API only: pyplot is not thread-safe."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle

    b, n = c.bars.reset_index(drop=True), len(c.bars)
    sign = 1 if c.direction == "LONG" else -1
    risk = abs(c.entry - c.stop_loss)
    top, bottom = b["high"].max(), b["low"].min()
    span = top - bottom
    # A target further than this would squash the candles: an arrow at the edge.
    limit = (top + 0.45 * span) if sign > 0 else (bottom - 0.45 * span)
    shown = [tp for tp in c.take_profits if (limit - tp) * sign >= 0]
    prices = [top, bottom, c.entry, c.stop_loss, *shown, *(p for z in c.zones for p in z[:2])]
    lo, hi = min(prices), max(prices)
    pad = 0.09 * (hi - lo)
    lo, hi = lo - pad, hi + pad
    if len(shown) < len(c.take_profits):  # room for the name of a target beyond the edge
        lo, hi = (lo, hi + pad) if sign > 0 else (lo - pad, hi)

    fig = Figure(figsize=(10.8, 10.2), dpi=100, facecolor=BG)
    FigureCanvasAgg(fig)
    ax = fig.add_axes((0.02, 0.2, 0.745, 0.715), facecolor=BG)
    vol = fig.add_axes((0.02, 0.065, 0.745, 0.115), facecolor=BG, sharex=ax)
    ahead = max(10, n // 7)  # room on the right for the trade's box
    ax.set_xlim(-1, n + ahead)
    ax.set_ylim(lo, hi)

    for a in (ax, vol):
        a.tick_params(length=0, labelsize=15, labelcolor=MUTED, labelleft=False, labelbottom=a is vol)
        for s in a.spines.values():
            s.set_visible(False)
    ticks = [i for i, ts in enumerate(b["timestamp"]) if ts.tz_convert(_VIETNAM).hour == 7 and ts.minute == 0]
    if len(ticks) < 3:
        ticks = [i for i, ts in enumerate(b["timestamp"]) if ts.tz_convert(_VIETNAM).hour % 6 == 1 and ts.minute == 0]
    vol.set_xticks(ticks, [f"{b['timestamp'][i].tz_convert(_VIETNAM):%Hh %d/%m}" for i in ticks])
    ax.grid(axis="x", color=GRID, linewidth=1)
    vol.grid(axis="x", color=GRID, linewidth=1)
    ax.set_axisbelow(True)

    for low, high, name in c.zones:
        ax.add_patch(Rectangle((-1, low), n + 0.5, high - low, color=NOTE, alpha=0.2, linewidth=0, zorder=1))
        ax.text(0, low, f" {name}", color=INK, fontsize=16, va="bottom", zorder=6)
    end = n + ahead
    target = shown[-1] if shown else (hi if sign > 0 else lo)
    for level, color in ((c.stop_loss, DOWN), (target, UP)):
        ax.add_patch(Rectangle((n - 0.4, min(c.entry, level)), ahead, abs(level - c.entry), color=color, alpha=0.22,
                               linewidth=0, zorder=1))

    colors = [UP if cl >= op else DOWN for op, cl in zip(b["open"], b["close"])]
    x = range(n)
    ax.vlines(x, b["low"], b["high"], color=colors, linewidth=1.4, zorder=3)
    body = (b["close"] - b["open"]).abs().clip(lower=(hi - lo) * 0.0012)
    ax.bar(x, body, bottom=b[["open", "close"]].min(axis=1), width=0.68, color=colors, zorder=4)
    marked = {m.bar for m in c.marks}
    vol.bar(x, b["volume"], width=0.68, color=[NOTE if i in marked else MUTED for i in x],
            alpha=0.85)
    vol.text(0, 1.0, " Volume", transform=vol.transAxes, color=MUTED, fontsize=14, va="top")

    if c.line:
        ax.plot(x, c.line[1], color=LINE, linewidth=2.2, zorder=5)
        ax.text(0, c.line[1][0] + (hi - lo) * 0.012, f" {c.line[0]}", color=INK, fontsize=16, va="bottom", zorder=6)
    box = dict(facecolor=BG, edgecolor="none", pad=1.5, alpha=0.75)
    for level in c.levels:
        ax.hlines(level.price, level.start, n, color=level.color, linewidth=2, linestyle=(0, (5, 3)), zorder=5)
        if level.start > 0.35 * n:  # a short line: named before it, where it covers no recent candle
            where = dict(xytext=(-8, 0), ha="right", va="center")
        else:
            where = dict(xytext=(4, -7 if level.below else 7), va="top" if level.below else "bottom")
        ax.annotate(level.text, (level.start, level.price), textcoords="offset points", color=INK, fontsize=16, bbox=box,
                    zorder=7, **where)
    for m in c.marks:
        at = b["high"][m.bar] if m.high else b["low"][m.bar]
        side = "right" if m.bar > 0.8 * n else "left" if m.bar < 0.2 * n else "center"
        ax.annotate(m.text, (m.bar, at), (0, 40 if m.high else -40), textcoords="offset points", color=INK, fontsize=16,
                    ha=side, va="bottom" if m.high else "top", bbox=box, zorder=8,
                    arrowprops=dict(arrowstyle="-|>", color=INK, linewidth=1.8, shrinkB=3))

    many = len(c.take_profits) > 1
    rows = [("SL", c.stop_loss, DOWN), ("Entry", c.entry, INK)]
    rows += [(f"TP{i}" if many else "TP", tp, UP) for i, tp in enumerate(c.take_profits, 1)]
    at = [price if lo <= price <= hi else (hi if price > hi else lo) for _, price, _ in rows]
    heights = _spread([min(max(p, lo + 0.03 * (hi - lo)), hi - 0.03 * (hi - lo)) for p in at], 0.078 * (hi - lo))
    for (name, price, color), y in zip(rows, heights):
        inside = lo <= price <= hi
        if inside:
            ax.hlines(price, n - 0.4, end, color=color, linewidth=2.6, zorder=6)
            ax.annotate("", (1.0, price), (1.022, y), xycoords=ax.get_yaxis_transform(),
                        textcoords=ax.get_yaxis_transform(), arrowprops=dict(arrowstyle="-", color=color, linewidth=1.6))
        r = (price - c.entry) * sign / risk
        detail = plain_number(price) + ("" if inside else " ↑" if price > hi else " ↓")
        ax.text(1.03, y, name + ("" if name == "Entry" else f"  {'+' if r >= 0 else '−'}{abs(r):.2f}R"), color=INK,
                fontsize=18, fontweight="bold", va="bottom", transform=ax.get_yaxis_transform())
        ax.text(1.03, y, detail, color=MUTED, fontsize=16, va="top", transform=ax.get_yaxis_transform())

    coin = c.symbol.split("/")[0]
    fig.text(0.025, 0.955, f"{coin} {c.direction}", color=INK, fontsize=26, fontweight="bold", va="center")
    fig.text(0.975, 0.955, f"{c.method} · {_TF.get(c.timeframe, c.timeframe)}"
             + (f" · #{c.signal_id}" if c.signal_id is not None else ""), color=MUTED, fontsize=17, va="center", ha="right")
    out = io.BytesIO()
    fig.savefig(out, format="png", facecolor=BG)
    return out.getvalue()
