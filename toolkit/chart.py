"""The picture that goes with a scanner signal: the closed candles it was
decided on, its Entry / SL / TP and the structure the method read.

Two halves, in two processes. The `*_notes` functions pick what to point
at from a snapshot (scripts/local_run.py, sent with the signal as plain JSON);
`signal_chart` draws it on fresh candles (service/app.py). Only facts the
snapshot already has: nothing here decides or measures anything."""

from __future__ import annotations

import io
from datetime import datetime

import pandas as pd

from shared.clock import VIETNAM
from shared.numbers import plain_number

BG, INK, MUTED, GRID = "#1a1a19", "#ffffff", "#a9a89f", "#2c2c2a"
UP, DOWN, NOTE, LINE = "#199e70", "#e66767", "#c98500", "#3987e5"
POC = "#b98cff"  # its own colour: the EMA line is blue
_TF = {"15m": "M15", "1h": "H1", "4h": "H4"}
_BARS = {"15m": 112}  # what a phone shows clearly: about a day of M15, four days of H1
_DEFAULT_BARS = 96


# --- what to point at (agent side) ---------------------------------------------
# {"levels": [{price, text, blue?, poc?, until_ts?, from_ts?}], "zones": [{low, high, text}],
#  "marks": [{ts, seconds, text, high}], "ema": period | None}; times in epoch seconds.

def _in_the_way(levels: list[float], entry: float, first_tp: float) -> float | None:
    """The first of `levels` between entry and the first target."""
    ahead = [p for p in levels if min(entry, first_tp) < p < max(entry, first_tp)]
    return min(ahead, key=lambda p: abs(p - entry)) if ahead else None


def _obstacle(price: float | None, long: bool) -> list[dict]:
    return [] if price is None else [{"price": price, "text": f"{'Cản' if long else 'Hỗ trợ'} H4 {plain_number(price)}"}]


def sweep_notes(snapshot: dict) -> dict | None:
    review, geometry = snapshot.get("review"), snapshot.get("sweep_geometry")
    if not review or not geometry or not review.get("sweep"):
        return None
    short, sweep, choch = review["direction"] == "SHORT", review["sweep"], snapshot["trigger_15m"]["choch"]
    kind = {"day": "ngày trước", "week": "tuần trước", "swing": "H4"}.get(sweep["kind"], sweep["kind"])
    levels = [{"price": sweep["pool"], "text": f"{'Đỉnh' if short else 'Đáy'} {kind} {plain_number(sweep['pool'])}"}]
    if review.get("choch_level") is not None and choch and choch.get("confirm_bar_ts"):
        levels.append({"price": review["choch_level"], "text": f"CHoCH {plain_number(review['choch_level'])}", "blue": True,
                       "until_ts": choch["confirm_bar_ts"] // 1000})
    near, tps = review.get("nearest_obstacle") or {}, geometry.get("take_profits")
    if tps and near.get("level") is not None:
        levels += _obstacle(_in_the_way([near["level"]], geometry["entry_reference"], tps[0]), not short)
    found = next((s for s in snapshot["setup_1h"]["sweeps"] if s["pool_level"] == sweep["pool"]
                  and s["sweep_index"] == sweep["number"] and s["direction"] == review["direction"]), None)
    marks = [{"ts": found["bar_ts"] // 1000, "seconds": 3600, "text": f"Quét lần {sweep['number']}", "high": short}] \
        if found else []
    return {"levels": levels, "zones": [], "marks": marks, "ema": None}


def trend_notes(snapshot: dict) -> dict | None:
    g = snapshot.get("setup_geometry")
    if not g or not g.get("direction"):
        return None
    long, zones = g["direction"] == "LONG", []
    for z in (g.get("setup_zone") or {}).get("zones") or []:
        if not z.get("at_reaction") or z["type"] == "ema50":
            continue  # the EMA is drawn as a line
        if z["type"] == "order_block":
            name = f"{'Breaker' if z.get('kind') == 'breaker' else 'OB'} {_TF.get(z['timeframe'], z['timeframe'])}"
        else:
            name = "Đỉnh sóng trước" if long else "Đáy sóng trước"
        zones.append({"low": z["low"], "high": z["high"], "text": name})
    tps = (g.get("tp_plan") or {}).get("take_profits")
    near = _in_the_way([t["level"] for t in g.get("targets") or []], g["entry_reference"], tps[0]) if tps else None
    levels, poc = _obstacle(near, long), (snapshot.get("review") or {}).get("poc")
    if poc:  # over the impulse it was measured on, up to now
        level = float(f"{poc['level']:.6g}")  # as the scorecard writes it
        levels.append({"price": level, "text": f"PoC {plain_number(level)}", "poc": True,
                       "from_ts": poc["impulse_ts"]})
    return {"levels": levels, "zones": zones, "ema": 50,
            "marks": [{"ts": None, "seconds": 1, "text": "Nến xác nhận", "high": not long}]}


def wave_notes(snapshot: dict) -> dict | None:
    f = snapshot.get("wave_pullback")
    if not f or not f.get("zone"):
        return None
    long, found = f["direction"] == "LONG", f["zones"]
    zones = [{"low": found[kind]["low"], "high": found[kind]["high"], "text": name}
             for kind, name in (("order_block", "OB H4"), ("breaker", "BB H4")) if kind in found]
    side = "Đáy" if long else "Đỉnh"
    levels = [{"price": f["wave"]["old_low"], "text": f"{side} cũ H4 {plain_number(f['wave']['old_low'])}", "blue": True}]
    if "fib_high" in found:
        z = found["fib_high"]
        levels.append({"price": z["level"], "text": f"{'Đỉnh' if long else 'Đáy'} cũ, Fibo {z['fib']:.2f}"})
    if "poc" in found:
        level = float(f"{found['poc']['level']:.6g}")
        levels.append({"price": level, "text": f"PoC {plain_number(level)}", "poc": True, "from_ts": f["wave"]["start_ts"]})
    return {"levels": levels, "zones": zones, "ema": None,
            "marks": [{"ts": None, "seconds": 1, "text": "Nến vào lệnh", "high": not long}]}


def shift_notes(snapshot: dict) -> dict | None:
    f = snapshot.get("sweep_shift")
    if not f or not snapshot.get("geometry"):
        return None
    short = f["direction"] == "SHORT"
    pool = {"pool_day": "ngày trước", "pool_week": "tuần trước", "pool_swing": "H4", "pool_d1": "D1"}[f["pools"][0]]
    return {"levels": [{"price": f["pool_level"], "text": f"{'Đỉnh' if short else 'Đáy'} {pool} {plain_number(f['pool_level'])}"},
                       {"price": f["choch_level"], "text": f"CHoCH {plain_number(f['choch_level'])}", "blue": True, "until_ts": f["choch_ts"]}],
            "zones": [], "ema": None,
            "marks": [{"ts": f["sweep_ts"], "seconds": 3600, "text": "Nến quét", "high": short}]}


# --- drawing (service side) ----------------------------------------------------

def signal_chart(exchange, signal, signal_id: int | None, now: datetime | None = None, stop_moves_at: float | None = None) -> bytes:
    """PNG for a signal (shared/schemas.py::SignalPayload) with `signal.chart`
    notes. `stop_moves_at`: for a trade without a target, shown in its place."""
    from toolkit.binance_client import fetch_ohlcv
    from toolkit.indicators import ema

    keep, period = _BARS.get(signal.ltf, _DEFAULT_BARS), signal.chart.get("ema")
    candles = fetch_ohlcv(exchange, signal.symbol, signal.ltf, limit=keep + (period or 0) * 5 + 1, now=now)
    line = ema(candles["close"], period).tail(keep).tolist() if period else None
    return render(signal, signal_id, candles.tail(keep).reset_index(drop=True), line, stop_moves_at)


def _window(bars: pd.DataFrame, ts: int, seconds: int) -> list[int]:
    """Indexes of the candles that opened in [ts, ts + seconds)."""
    start = pd.Timestamp(ts, unit="s", tz="UTC")
    inside = (bars["timestamp"] >= start) & (bars["timestamp"] < start + pd.Timedelta(seconds=seconds))
    return inside.to_numpy().nonzero()[0].tolist()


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


def render(c, signal_id: int | None, b: pd.DataFrame, line: list[float] | None, stop_moves_at: float | None = None) -> bytes:
    """PNG, sized for a phone. The object API only: pyplot is not thread-safe."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle

    n, notes = len(b), c.chart
    targets = list(c.take_profits) if stop_moves_at is None else [stop_moves_at]
    sign = 1 if c.direction == "LONG" else -1
    zones = notes.get("zones") or []
    marks = []  # (candle, text, above it)
    for m in notes.get("marks") or []:
        inside = _window(b, m["ts"] if m["ts"] is not None else c.candle_ts, m["seconds"])
        if inside:
            at = max(inside, key=lambda i: b["high"][i]) if m["high"] else min(inside, key=lambda i: b["low"][i])
            marks.append((at, m["text"], m["high"]))
    risk = abs(c.entry - c.stop_loss)
    top, bottom = b["high"].max(), b["low"].min()
    span = top - bottom
    # A target further than this would squash the candles: an arrow at the edge.
    limit = (top + 0.45 * span) if sign > 0 else (bottom - 0.45 * span)
    shown = [tp for tp in targets if (limit - tp) * sign >= 0]
    prices = [top, bottom, c.entry, c.stop_loss, *shown, *(z[side] for z in zones for side in ("low", "high"))]
    lo, hi = min(prices), max(prices)
    pad = 0.09 * (hi - lo)
    lo, hi = lo - pad, hi + pad
    if len(shown) < len(targets):  # room for the name of a target beyond the edge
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
    ticks = [i for i, ts in enumerate(b["timestamp"]) if ts.tz_convert(VIETNAM).hour == 7 and ts.minute == 0]
    if len(ticks) < 3:
        ticks = [i for i, ts in enumerate(b["timestamp"]) if ts.tz_convert(VIETNAM).hour % 6 == 1 and ts.minute == 0]
    vol.set_xticks(ticks, [f"{b['timestamp'][i].tz_convert(VIETNAM):%Hh %d/%m}" for i in ticks])
    ax.grid(axis="x", color=GRID, linewidth=1)
    vol.grid(axis="x", color=GRID, linewidth=1)
    ax.set_axisbelow(True)

    names = []  # (candle, height, text) of what is named on the left, drawn together so that none covers another
    for z in zones:
        low, high, name = z["low"], z["high"], z["text"]
        ax.add_patch(Rectangle((-1, low), n + 0.5, high - low, color=NOTE, alpha=0.2, linewidth=0, zorder=1))
        names.append((0, low, name))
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
    marked = {bar for bar, _, _ in marks}
    vol.bar(x, b["volume"], width=0.68, color=[NOTE if i in marked else MUTED for i in x],
            alpha=0.85)
    vol.text(0, 1.0, " Volume", transform=vol.transAxes, color=MUTED, fontsize=14, va="top")

    if line:
        ax.plot(x, line, color=LINE, linewidth=2.2, zorder=5)
        names.append((0, line[0] + (hi - lo) * 0.012, f"EMA{notes['ema']}"))
    box = dict(facecolor=BG, edgecolor="none", pad=1.5, alpha=0.75)
    for level in notes.get("levels") or []:
        price, start = level["price"], 0
        if not lo <= price <= hi:
            continue
        if level.get("until_ts"):  # a short line up to the candle that broke it
            broke = _window(b, level["until_ts"], 1)
            start = max(0, broke[0] - 22) if broke else 0
        elif level.get("from_ts"):
            start = int((b["timestamp"] < pd.Timestamp(level["from_ts"], unit="s", tz="UTC")).sum())
        ax.hlines(price, start, n, color=POC if level.get("poc") else LINE if level.get("blue") else NOTE, linewidth=2, linestyle=(0, (5, 3)), zorder=5)
        # A short line is named before it, where it covers no recent candle.
        if start > 0.35 * n:
            ax.annotate(level["text"], (start, price), xytext=(-8, 0), ha="right", va="center", textcoords="offset points",
                        color=INK, fontsize=16, bbox=box, zorder=7)
        else:
            names.append((start, price + (hi - lo) * 0.012, level["text"]))
    for (start, _, text), y in zip(names, _spread([y for _, y, _ in names], 0.036 * (hi - lo))):
        ax.text(start + 0.6, y, text, color=INK, fontsize=16, va="bottom", bbox=box, zorder=7)
    for bar, text, high in marks:
        side = "right" if bar > 0.8 * n else "left" if bar < 0.2 * n else "center"
        ax.annotate(text, (bar, b["high" if high else "low"][bar]), (0, 40 if high else -40), textcoords="offset points",
                    color=INK, fontsize=16, ha=side, va="bottom" if high else "top", bbox=box, zorder=8,
                    arrowprops=dict(arrowstyle="-|>", color=INK, linewidth=1.8, shrinkB=3))

    many = len(targets) > 1
    rows = [("SL", c.stop_loss, DOWN), ("Entry", c.entry, INK)]
    rows += [(f"TP{i}" if many else "TP" if stop_moves_at is None else "Dời SL", tp, UP) for i, tp in enumerate(targets, 1)]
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
    fig.text(0.025, 0.955, f"{coin} {c.direction.value}", color=INK, fontsize=26, fontweight="bold", va="center")
    fig.text(0.975, 0.955, f"{c.method} · {_TF.get(c.ltf, c.ltf)}"
             + (f" · #{signal_id}" if signal_id is not None else ""), color=MUTED, fontsize=17, va="center", ha="right")
    out = io.BytesIO()
    fig.savefig(out, format="png", facecolor=BG)
    return out.getvalue()


if __name__ == "__main__":
    # Run while the image is built (service/Dockerfile): matplotlib lists the
    # fonts on first use, half a minute the first signal must not wait for.
    from matplotlib import font_manager

    print(font_manager.findfont("DejaVu Sans"))
