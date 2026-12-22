"""SMC / ICT factors on top of the live liquidity-sweep rules: do they separate
good sweeps from breakouts? Mechanical, no LLM; facts, stops, targets and scoring
come from the live code (see review_replay.py).

Gate, fixed before the first run: factor vs its complement, same sign on dev
(2024-07..2025-06) and validation (2025-07..2026-06), pooled |t| >= 2, and the
same sign on `old` (2022-07..2024-05), which no rule of this repo was tuned on.
`old` has no funding/OI, so nothing here uses them.

  uv run python -m scripts.research.sweep_smc events   # -> data/research/hist/review/smc_events.pkl
  uv run python -m scripts.research.sweep_smc report
  uv run python -m scripts.research.sweep_smc recent   # one look at 2026-07..12
  uv run python -m scripts.research.sweep_smc pools    # CHoCH by pool kind, gates, four periods
Needs data/research/older/raw (15m klines + taker_buy, 2022-06..2024-06).
"""

from __future__ import annotations

import sys
from multiprocessing import Pool as Procs
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from toolkit import liquidity as L
from toolkit import sweep as S
from toolkit.order_blocks import BlockRules, find_order_blocks

OLD_RAW = Path("data/research/older/raw")
RECENT = Path("data/research/recent/m15.pkl")
OUT = Path("data/research/hist/review/smc_events.pkl")
OLD_END = int(pd.Timestamp("2024-06-01", tz="UTC").timestamp() * 1000)
CFG = R.CFG
LQ = CFG.liquidity
METHOD = CFG.resolve_method("liquidity-sweep")
RULES = BlockRules.from_config(CFG.setup_geometry, CFG.risk.atr_period)
H = L.H1_MS
SESSIONS = {"asia": (0, 8, 4), "london": (7, 12, 3), "ny": (12, 20, 4)}  # UTC start, end, life in H4 bars


def load(era: str, coin: str) -> dict | None:
    if era == "hist":
        return R.load_coin(coin)
    if era == "recent":
        m = pd.read_pickle(RECENT).get(f"{coin}/USDT:USDT")
        if m is None:
            return None
        m = m.reset_index(drop=True)
        return {"coin": coin, "m15": m, "h1": R._agg(m, H), "h4": R._agg(m, L.H4_MS)}
    m = pd.read_pickle(OLD_RAW / f"{coin}.pkl")
    if len(m) < 9000:
        return None
    d = {"coin": coin, "m15": m[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)}
    d["h1"], d["h4"] = R._agg(d["m15"], H), R._agg(d["m15"], L.H4_MS)
    g = m.assign(h=m.ts // H * H).groupby("h")[["volume", "taker_buy"]].sum()
    d["taker_h1"] = (g.taker_buy / g.volume).where(g.volume > 0).dropna().to_dict()
    return d


def session_pools(h1: pd.DataFrame, side: str) -> list[L.Pool]:
    _, h, _, _ = L.oriented(h1, side)
    ts = h1.ts.to_numpy(np.int64)
    out = []
    for kind, (a, b, life) in SESSIONS.items():
        for day in range(int(ts[0] // R.DAY) + 1, int(ts[-1] // R.DAY)):
            i, j = np.searchsorted(ts, [day * R.DAY + a * H, day * R.DAY + b * H])
            if j - i != b - a:
                continue
            k = i + int(np.argmax(h[i:j]))
            out.append(L.Pool(k, float(h[k]), int(ts[k]), day * R.DAY + b * H, 0, kind, life))
    return out


def reclaims(h1: pd.DataFrame, pools: list[L.Pool], side: str, max_bars: int = 3) -> list[L.Sweep]:
    """Raid over several candles: the pool's first H1 close beyond it, then a
    close back inside within `max_bars` bars. The live code calls it broken."""
    _, h, l, c = L.oriented(h1, side)
    a = L._atr(h, l, c)
    ts = h1.ts.to_numpy(np.int64)
    best: dict[int, L.Sweep] = {}
    for p in pools:
        s = int(np.searchsorted(ts, p.confirmed_ts))
        e = int(np.searchsorted(ts, p.confirmed_ts + (p.max_age_h4 or LQ.pool_max_age_htf) * L.H4_MS))
        over = np.nonzero(c[s:e] > p.level)[0]
        if not len(over):
            continue
        b = s + int(over[0])
        for j in range(b + 1, min(b + 1 + max_bars, len(c))):
            if c[j] <= p.level:
                x = float(h[b:j + 1].max())
                if j not in best or best[j].pool.level < p.level:
                    best[j] = L.Sweep(j, p, float((x - p.level) / a[j]), 1, x, 1, float((ts[j] - p.formed_ts) / L.H4_MS))
                break
    return [best[j] for j in sorted(best)]


def bias(h, l, swing: int) -> int:
    """SHORT space, bars known now: +1 last swing high and low both fell (trade
    goes with the structure), -1 both rose (against), 0 mixed."""
    hs, ls = [], []
    for i in range(len(h) - 1 - swing, swing - 1, -1):
        if len(hs) < 2 and h[i] == h[i - swing:i + swing + 1].max():
            hs.append(h[i])
        if len(ls) < 2 and l[i] == l[i - swing:i + swing + 1].min():
            ls.append(l[i])
        if len(hs) == 2 and len(ls) == 2:
            return 1 if hs[0] < hs[1] and ls[0] < ls[1] else -1 if hs[0] > hs[1] and ls[0] > ls[1] else 0
    return 0


def in_fvg(h, l, c, lo: float, hi: float) -> bool:
    """SHORT space: [lo, hi] overlaps a bearish gap (l[i-2] > h[i]) that no bar
    has closed above since."""
    for i in range(2, len(h)):
        if l[i - 2] > h[i] and h[i] <= hi and l[i - 2] >= lo and not (c[i + 1:] > l[i - 2]).any():
            return True
    return False


def partner_took_level(ref: tuple | None, side: str, formed: int, end: int) -> bool | None:
    """SMT: did the partner coin (BTC; ETH for BTC) also exceed the high it made
    when the pool formed, in the sweep hour or the hour before?"""
    if ref is None:
        return None
    ts, hh, ll = ref
    x = hh if side == "SHORT" else -ll
    a, b = np.searchsorted(ts, [formed - 2 * H, formed + 5 * H])
    p, q = np.searchsorted(ts, [end - 2 * H, end])
    return None if b - a < 5 or q - p < 2 else bool(x[p:q].max() > x[a:b].max())


def coin_events(item) -> list[dict]:
    era, coin = item
    d = load(era, coin)
    if d is None:
        return []
    m15, h1, h4 = d["m15"], d["h1"], d["h4"]
    d1 = h1.assign(b=h1.ts // R.DAY).groupby("b").agg(high=("high", "max"), low=("low", "min"), open=("open", "first"),
                                                      close=("close", "last"))
    dts = d1.index.to_numpy(np.int64) * R.DAY
    arr = R._m15_arrays(m15)
    ts15, ts1, ts4 = arr["ts"], h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64)
    pname = "ETH" if coin == "BTC" else "BTC"
    pd_ = load(era, pname)
    ref = None if pd_ is None else tuple(pd_["h1"][x].to_numpy() for x in ("ts", "high", "low"))
    btc_c = None if pd_ is None else pd_["h1"].close.to_numpy(float)
    rows = []
    for side in ("SHORT", "LONG"):
        o, h, l, c = L.oriented(m15, side)
        a15 = L._atr(h, l, c)
        _, H4h, H4l, H4c = L.oriented(h4, side)
        a4 = L._atr(H4h, H4l, H4c)
        _, Dh, Dl, Dc = L.oriented(d1.reset_index(), side)
        other = "LONG" if side == "SHORT" else "SHORT"
        # opposite pools still untouched ("draw on liquidity"): (level in this side's space, known, first touch)
        _, oh, _, _ = L.oriented(h1, other)
        draw = []
        for p in S.all_pools(h4, h1, other, CFG):
            s0 = int(np.searchsorted(ts1, p.confirmed_ts))
            end = p.confirmed_ts + (p.max_age_h4 or LQ.pool_max_age_htf) * L.H4_MS
            e0 = int(np.searchsorted(ts1, end))
            hit = np.nonzero(oh[s0:e0] > p.level)[0]
            draw.append((-p.level, p.confirmed_ts, int(ts1[s0 + hit[0]]) if len(hit) else end))
        draw = np.array(draw) if draw else np.zeros((0, 3))
        base = S.all_pools(h4, h1, side, CFG)
        sets = [("base", base, L.find_sweeps(h1, base, side, max_age_h4=LQ.pool_max_age_htf))]
        taken = {x.h1 for x in sets[0][2]}
        ses = session_pools(h1, side)
        sets.append(("session", ses, [x for x in L.find_sweeps(h1, ses, side) if x.h1 not in taken]))
        sets.append(("reclaim", base, [x for x in reclaims(h1, base, side) if x.h1 not in taken]))
        for src, pools, sweeps in sets:
            for sw in sweeps:
                j = sw.h1
                if j < 720 or sw.depth_atr > LQ.max_depth_atr or (era == "old" and ts1[j] >= OLD_END):
                    continue
                end = int(ts1[j] + H)
                k4 = L._h4_last_closed(ts4, end)
                if not CFG.screener.min_atr_pct <= a4[k4] / abs(H4c[k4]) * 100 <= CFG.screener.max_atr_pct:
                    continue
                ch = L.find_choch(m15, end, sw.pool.level, sw.extreme, side, fractal=LQ.choch_fractal,
                                  window=LQ.choch_window_bars)
                if ch is None or ch.m15 + 5 >= len(ts15):
                    continue
                s = ch.m15 + 1
                now = int(ts15[s])
                setup = {"direction": side, "sweep": sw, "choch": ch, "sweep_end_ts": end, "pools": pools}
                h1c = h1.iloc[max(0, j - 200):j + 1].reset_index(drop=True)
                sw_c = L.Sweep(len(h1c) - 1, *[getattr(sw, f) for f in
                               ("pool", "depth_atr", "number", "extreme", "pools_swept", "pool_age_h4")])
                q = L.sweep_quality(h1c, sw_c, side, d.get("taker_h1", {}).get(int(ts1[j])), LQ)
                g = S.sweep_geometry(setup, h4, h1c, m15.iloc[max(0, s - 300):s], CFG, q)
                if not g["valid_geometry"] or not 0.5 <= g["sl_distance_atr"] <= 3.5:
                    continue
                inval = L.real_price(sw.pool.level, side)
                res = R.score(side, g["entry_reference"], g["stop_loss"], g["take_profits"], METHOD.management, arr, s,
                              METHOD.expire_after_bars, inval)
                if not res:
                    continue
                k4 = L._h4_last_closed(ts4, now)
                kd = int(np.searchsorted(dts, now - R.DAY, side="right"))  # closed days
                entry_o, stop_o = float(c[s - 1]), L.real_price(g["stop_loss"], side)
                w4 = slice(max(0, k4 - 119), k4 + 1)
                pos = lambda hh, ll: float((entry_o - ll.min()) / (hh.max() - ll.min()))  # noqa: E731
                fvg = L.leg_fvg(m15.iloc[max(0, s - 300):s].reset_index(drop=True), int(ts1[j]), min(s, 300) - 1, side)
                # leg: extreme bar (from the sweep hour on) .. CHoCH bar; gaps known at the CHoCH close
                x0 = max(2, int(np.searchsorted(ts15, int(ts1[j]))))
                top = x0 + int(np.argmax(h[x0:s]))
                gaps = [(h[i], l[i - 2]) for i in range(top + 1, s) if l[i - 2] > h[i]]
                gap = max(gaps, key=lambda z: z[1] - z[0]) if gaps else None
                at = a15[s - 1]
                live = draw[(draw[:, 1] <= now) & (draw[:, 2] > now) & (draw[:, 0] < entry_o)] if len(draw) else draw
                room = float((entry_o - live[:, 0].max()) / (stop_o - entry_o)) if len(live) else np.nan
                ob = find_order_blocks(h4.iloc[max(0, k4 - 59):k4 + 1], side, CFG.setup_geometry.order_block_break_bars, RULES)
                lo_r, hi_r = sorted((inval, L.real_price(ch.extreme, side)))
                b0, b1 = (np.searchsorted(ref[0], [end - H, now - H], side="right") - 1) if ref is not None else (0, 0)
                hour = int(ts1[j] % R.DAY // H)
                row = dict(era=era, src=src, sym=coin, side=side, ts=now, pool=sw.pool.kind,
                           pool_key=f"{src}{sw.pool.kind}{sw.pool.bar}", number=sw.number, stack=sw.pools_swept,
                           touches=sw.pool.touches, choch_bars=ch.bars, rel_volume=q["rel_volume"],
                           absorbed=q["absorbed"], close_pos=q["close_position"], sl_atr=g["sl_distance_atr"],
                           hour=hour, dow=int((ts1[j] // R.DAY + 3) % 7),
                           body=float((o[s - 1] - c[s - 1]) / at), fvg=0.0 if gap is None else float((gap[1] - gap[0]) / at),
                           fresh_break=bool(c[s - 2] >= ch.level),  # the CHoCH bar itself broke the level
                           live_fvg=0.0 if fvg is None else fvg["size_atr"], live_weekend=L.is_weekend(int(ts1[j])),
                           leg_atr=float((ch.extreme - ch.level) / q["atr_h1"]),
                           pos_h4=pos(H4h[k4 - 59:k4 + 1], H4l[k4 - 59:k4 + 1]) if k4 >= 60 else np.nan,
                           pos_d1=pos(Dh[kd - 20:kd], Dl[kd - 20:kd]) if kd >= 20 else np.nan,
                           bias_h4=bias(H4h[w4], H4l[w4], 5), bias_d1=bias(Dh[max(0, kd - 60):kd], Dl[max(0, kd - 60):kd], 2),
                           fvg_h4=in_fvg(H4h[w4][-60:], H4l[w4][-60:], H4c[w4][-60:], sw.pool.level, ch.extreme),
                           fvg_d1=in_fvg(Dh[max(0, kd - 60):kd], Dl[max(0, kd - 60):kd], Dc[max(0, kd - 60):kd],
                                         sw.pool.level, ch.extreme),
                           ob_h4=any(z["low"] <= hi_r and z["high"] >= lo_r for z in ob), room=room,
                           partner_took=partner_took_level(ref, side, sw.pool.formed_ts, end),
                           btc_after=np.nan if btc_c is None or b1 <= b0 else
                           float((btc_c[b0] - btc_c[b1]) / btc_c[b0] * (1 if side == "SHORT" else -1) * 100),
                           **{f"mkt_{k}": v for k, v in res.items()})
                if gap is not None:
                    row.update(_fvg_entries(side, g, gap, o, h, l, c, arr, s, inval))
                rows.append(row)
    return rows


def _fvg_entries(side, g, gap, o, h, l, c, arr, s, inval, wait: int = 8) -> dict:
    """Same stop and target prices, entered on the return into the gap within
    `wait` bars, unless TP1 trades first. Unfilled = 0R (R per setup)."""
    stop, tp1 = L.real_price(g["stop_loss"], side), L.real_price(g["take_profits"][0], side)
    out = {}

    def take(name, px, at):
        r = None
        if tp1 < px < stop:
            r = R.score(side, L.real_price(px, side), g["stop_loss"], g["take_profits"], METHOD.management, arr, at,
                        METHOD.expire_after_bars, inval)
        out[f"{name}_r"] = r["r"] if r else 0.0
        out[f"{name}_fill"] = r is not None

    e = min(s + wait, len(h))
    for name, px in (("near", gap[0]), ("mid", (gap[0] + gap[1]) / 2)):
        px, at = max(px, c[s - 1]), None  # already inside the gap: market
        for i in range(s, e):
            if l[i] <= tp1:  # order inside the bar unknown: counts as missed
                break
            if h[i] >= px:
                at = i
                break
        # The fill bar is scored whole: a stop in the same bar counts as a loss.
        take(name, px if at is not None else stop, at if at is not None else s)
    at = None  # touch the gap, then the first close in the trade's direction, not beyond the gap
    touched = False
    for i in range(s, e):
        touched |= h[i] >= gap[0]
        if c[i] > gap[1] or l[i] <= tp1:
            break
        if touched and c[i] < o[i]:
            at = i
            break
    take("confirm", c[at] if at is not None else stop, (at if at is not None else s) + 1)
    return out


def events() -> None:
    items = [("hist", c) for c in R._coins()] + [("old", f.stem) for f in sorted(OLD_RAW.glob("*.pkl"))]
    rows = []
    with Procs(maxtasksperchild=4) as procs:
        for i, r in enumerate(procs.imap_unordered(coin_events, items), 1):
            rows += r
            print(f"  {i}/{len(items)}", flush=True)
    pd.DataFrame(rows).to_pickle(OUT)
    print(len(rows), "events ->", OUT)


# ---------------------------------------------------------------- report

def periods(d):
    yield "dev", d[(d.era == "hist") & (d.ts < R.SPLIT)]
    yield "val", d[(d.era == "hist") & (d.ts >= R.SPLIT)]
    yield "old", d[d.era == "old"]


def diff(a: pd.DataFrame, b: pd.DataFrame, col: str = "mkt_r") -> tuple[float, float]:
    """mean(a) - mean(b) and its standard error, clustered by day."""
    if len(a) < 20 or len(b) < 20:
        return np.nan, np.nan
    x = pd.concat([(a[col] - a[col].mean()) / len(a), -(b[col] - b[col].mean()) / len(b)])
    t = pd.concat([a.ts, b.ts]) // R.DAY
    return float(a[col].mean() - b[col].mean()), float(np.sqrt((x.groupby(t).sum() ** 2).sum()))


def show(name: str, d: pd.DataFrame, mask) -> None:
    mask = pd.Series(mask, index=d.index).fillna(False).astype(bool)
    cells, hist = [], None
    for p, g in periods(d):
        a, b = g[mask[g.index]], g[~mask[g.index]]
        dl, se = diff(a, b)
        cells.append(f"{p} n={len(a):5d} {a.mkt_r.mean():+.3f} Δ{dl:+.3f}±{se:.3f}")
    g = d[d.era == "hist"]
    dl, se = diff(g[mask[g.index]], g[~mask[g.index]])
    print(f"{name:34s} {' | '.join(cells)} | t={dl / se if se else np.nan:+.1f}", flush=True)


def factors(d: pd.DataFrame) -> dict:
    return {
        "live gate (CHoCH>=5, vol>=1.7)": (d.choch_bars >= 5) & (d.rel_volume >= 1.7),
        "CHoCH >= 5": d.choch_bars >= 5, "volume >= 1.7": d.rel_volume >= 1.7,
        "CHoCH 3-4": d.choch_bars.between(3, 4), "CHoCH 1-2": d.choch_bars <= 2, "CHoCH >= 9": d.choch_bars >= 9,
        "level broken by the CHoCH bar": d.fresh_break,
        "sweep closed in far 25%": d.close_pos <= 0.25, "absorbed (taker)": d.absorbed == True,  # noqa: E712
        "SL < 1.25 ATR": d.sl_atr < 1.25,
        "displacement: CHoCH body>=1 ATR": d.body >= 1.0, "displacement: body>=1.5 ATR": d.body >= 1.5,
        "FVG in the leg": d.fvg > 0, "FVG >= 0.3 ATR": d.fvg >= 0.3, "FVG >= 0.5 ATR": d.fvg >= 0.5,
        "broken leg >= 1.5 ATR H1": d.leg_atr >= 1.5, "broken leg >= 2.5 ATR H1": d.leg_atr >= 2.5,
        "premium/discount H4 10d >0.5": d.pos_h4 > 0.5, "premium/discount D1 20d >0.5": d.pos_d1 > 0.5,
        "deep premium/discount D1 >0.75": d.pos_d1 > 0.75,
        "H4 structure with trade": d.bias_h4 == 1, "H4 structure against": d.bias_h4 == -1,
        "D1 structure with trade": d.bias_d1 == 1, "D1 structure against": d.bias_d1 == -1,
        "pool in H4 FVG": d.fvg_h4, "pool in D1 FVG": d.fvg_d1, "pool in H4 OB": d.ob_h4,
        "any PD array (FVG/OB)": d.fvg_h4 | d.fvg_d1 | d.ob_h4,
        "SMT: partner did not take it": d.partner_took == False,  # noqa: E712
        "BTC moved with trade after": d.btc_after > 0,
        "untouched draw >= 2R": d.room >= 2, "untouched draw < 1R": d.room < 1,
        "killzone London 7-10": d.hour.between(7, 9), "killzone NY 12-15": d.hour.between(12, 14),
        "Asia 0-7": d.hour < 7, "weekend": d.dow >= 5,
        "equal highs/lows": d.touches >= 1, "stacked pools >= 2": d["stack"] >= 2, "first sweep": d.number == 1,
        "pool day": d.pool == "day", "pool week": d.pool == "week", "pool swing": d.pool == "swing",
    }


def report() -> None:
    ev = pd.read_pickle(OUT).sort_values("ts").reset_index(drop=True)
    for era in ("hist", "old"):
        print(era, ev[ev.era == era].groupby("src").size().to_dict())
    # one open trade per (coin, side), once per pool, before splitting: groups stay comparable
    base = pd.concat([R.dedupe(g, "mkt", per_pool=True) for _, g in ev[ev.src == "base"].groupby("era")])
    live = ev[(ev.choch_bars >= 5) & (ev.rel_volume >= 1.7) & (ev.src == "base")]
    live = pd.concat([R.dedupe(g, "mkt", per_pool=True) for _, g in live.groupby("era")])
    for title, d in (("ALL sweeps with a CHoCH", base), ("inside the LIVE gate", live)):
        print(f"\n== {title}: " + ", ".join(f"{p} n={len(g)} {g.mkt_r.mean():+.3f}±{R.se_by_day(g.mkt_r, g.ts):.3f}"
                                            for p, g in periods(d)))
        for name, m in factors(d).items():
            show(name, d, m)
    print("\n== other events (own dedupe)")
    for src in ("session", "reclaim"):
        for gate in (False, True):
            g = ev[(ev.src == src) & ((ev.choch_bars >= 5) & (ev.rel_volume >= 1.7) | (not gate))]
            g = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in g.groupby("era")])
            print(f"{src:8s} gate={gate!s:5s} " + " | ".join(
                f"{p} n={len(x):5d} {x.mkt_r.mean():+.3f}±{R.se_by_day(x.mkt_r, x.ts):.3f}" for p, x in periods(g)))
    print("\n== FVG entries, R per setup on the same setups (unfilled = 0R)")
    for title, d in (("all", base), ("live gate", live)):
        g = d[d.near_r.notna()]
        for name in ("mkt", "near", "mid", "confirm"):
            cells = []
            for p, x in periods(g):
                delta = x[f"{name}_r"] - x.mkt_r
                fill = 1.0 if name == "mkt" else x[f"{name}_fill"].astype(bool).mean()
                cells.append(f"{p} n={len(x)} fill {fill:.0%} {x[f'{name}_r'].mean():+.3f} "
                             f"Δ{delta.mean():+.3f}±{R.se_by_day(delta, x.ts):.3f}")
            print(f"{title:9s} {name:8s} " + " | ".join(cells))
        # A losing base looks better by trading less: compare per FILLED trade, and
        # what the market entry made on the filled and on the missed setups.
        for name in ("near", "mid", "confirm"):
            cells = []
            for p, x in periods(g):
                f = x[f"{name}_fill"].astype(bool)
                cells.append(f"{p} per fill {x[f'{name}_r'][f].mean():+.3f}±{R.se_by_day(x[f'{name}_r'][f], x.ts[f]):.3f} "
                             f"(market: filled {x.mkt_r[f].mean():+.3f}, missed {x.mkt_r[~f].mean():+.3f})")
            print(f"{title:9s} {name:8s} " + " | ".join(cells))
    print("\n== gates (own dedupe): R per trade, trades a week over all coins")
    b = ev[ev.src == "base"]
    vol, wk, gap = b.rel_volume >= 1.7, b.dow < 5, b.fvg >= 0.5
    for name, m in {
        "no gate": vol | True, "LIVE: CHoCH>=5 + vol": (b.choch_bars >= 5) & vol, "CHoCH>=3 + vol": (b.choch_bars >= 3) & vol,
        "vol only": vol, "vol + fresh break": vol & b.fresh_break, "vol + weekday": vol & wk,
        "LIVE + weekday": (b.choch_bars >= 5) & vol & wk, "vol + FVG>=0.5": vol & gap,
        "vol + FVG>=0.5 + weekday": vol & gap & wk, "FVG>=0.5 + weekday": gap & wk,
        "vol + weekday + H4 against": vol & wk & (b.bias_h4 == -1),
        "ICT model: PD array + premium + FVG + killzone": (b.fvg_h4 | b.fvg_d1 | b.ob_h4) & (b.pos_d1 > 0.5) & (b.fvg > 0)
        & (b.hour.between(7, 9) | b.hour.between(12, 14)),
    }.items():
        g = pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in b[m].groupby("era")])
        print(f"{name:48s} " + " | ".join(
            f"{p} {len(x) / w:5.1f}/wk win {(x.mkt_gross > 0).mean():.0%} {x.mkt_r.mean():+.3f}±{R.se_by_day(x.mkt_r, x.ts):.3f}"
            for (p, x), w in zip(periods(g), (52, 52, 100))))


def recent() -> None:
    """2026-07..12, looked at once for the four questions left after `report`
    (this window was used before, but only for the CHoCH timing)."""
    coins = [k.split("/")[0] for k in pd.read_pickle(RECENT)]
    with Procs(maxtasksperchild=4) as procs:
        d = pd.DataFrame([x for r in procs.imap_unordered(coin_events, [("recent", c) for c in coins]) for x in r])
    d = d[d.src == "base"].reset_index(drop=True)
    d.to_pickle(OUT.with_name("smc_events_recent.pkl"))
    vol = d.rel_volume >= 1.7
    for title, m in (("all sweeps", vol | True), ("volume >= 1.7", vol), ("LIVE gate", vol & (d.choch_bars >= 5))):
        g = R.dedupe(d[m], "mkt", per_pool=True)
        print(f"{title}: n={len(g)} {g.mkt_r.mean():+.3f}±{R.se_by_day(g.mkt_r, g.ts):.3f}")
        for name, f in (("weekend", g.dow >= 5), ("FVG >= 0.5 ATR", g.fvg >= 0.5), ("H4 structure against", g.bias_h4 == -1),
                        ("CHoCH >= 5", g.choch_bars >= 5)):
            a, b = g[f], g[~f]
            dl, se = diff(a, b)
            print(f"  {name:22s} n={len(a):4d} {a.mkt_r.mean():+.3f} vs {b.mkt_r.mean():+.3f}  Δ{dl:+.3f}±{se:.3f}")


def pools() -> None:
    """CHoCH timing by pool kind, weekend by day, and the candidate gates, on all
    four periods (run `events` and `recent` first)."""
    ev = pd.read_pickle(OUT)
    ev = pd.concat([ev[ev.src == "base"], pd.read_pickle(OUT.with_name("smc_events_recent.pkl"))], ignore_index=True)

    def four(d):
        yield from periods(d)
        yield "rec", d[d.era == "recent"]

    def dd(m):
        return pd.concat([R.dedupe(x, "mkt", per_pool=True) for _, x in ev[m].groupby("era")])

    vol, sw, late, wk = ev.rel_volume >= 1.7, ev.pool == "swing", ev.choch_bars >= 5, ev.dow < 5
    for title, m, f in (("CHoCH>=5, swing pools", sw, "late"), ("CHoCH>=5, swing + vol", sw & vol, "late"),
                        ("CHoCH>=5, day/week pools", ~sw, "late"), ("CHoCH>=5, day/week + vol", ~sw & vol, "late"),
                        ("Saturday vs weekdays", wk | (ev.dow == 5), "sat"), ("Sunday vs weekdays", wk | (ev.dow == 6), "sun"),
                        ("weekend vs weekdays", vol | True, "we"), ("volume >= 1.7", vol | True, "vol"),
                        ("FVG >= 0.5", vol | True, "fvg"), ("H4 structure against", vol | True, "h4")):
        d = dd(m)
        x = {"late": d.choch_bars >= 5, "sat": d.dow == 5, "sun": d.dow == 6, "we": d.dow >= 5, "vol": d.rel_volume >= 1.7,
             "fvg": d.fvg >= 0.5, "h4": d.bias_h4 == -1}[f]
        r = [(p, *diff(g[x[g.index]], g[~x[g.index]])) for p, g in four(d)]
        w = np.array([1 / z[2] ** 2 for z in r])
        mean, se = float((w * [z[1] for z in r]).sum() / w.sum()), float(w.sum() ** -0.5)
        print(f"{title:26s} " + " | ".join(f"{p} Δ{a:+.3f}±{b:.3f}" for p, a, b in r) + f" | all Δ{mean:+.3f}±{se:.3f} t={mean / se:+.1f}")
    print()
    for name, m in {"LIVE: CHoCH>=5 + vol": late & vol, "vol": vol, "vol + (CHoCH>=5 if swing)": vol & (late | ~sw),
                    "LIVE + weekday": late & vol & wk, "vol + weekday": vol & wk,
                    "vol + weekday + (CHoCH>=5 if swing)": vol & wk & (late | ~sw)}.items():
        d = dd(m)
        se = R.se_by_day(d.mkt_r, d.ts)
        print(f"{name:36s} " + " | ".join(f"{p} {len(g) / n:4.1f}/wk {g.mkt_r.mean():+.3f}±{R.se_by_day(g.mkt_r, g.ts):.3f}"
                                          for (p, g), n in zip(four(d), (52, 52, 100, 19.5))) + f" | all {d.mkt_r.mean():+.3f}±{se:.3f}")


if __name__ == "__main__":
    {"events": events, "report": report, "recent": recent, "pools": pools}[sys.argv[1]]()
