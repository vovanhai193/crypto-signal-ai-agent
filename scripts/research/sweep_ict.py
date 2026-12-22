"""The full ICT chain the trader proposed (2026-12-22): pool H1/H4 -> M15 sweep ->
MSS/CHoCH with displacement on M15 (or M5) -> limit at the FVG/OB lying behind the
broken structure level -> stop beyond the sweep.

Each setup is traded in several ways on the SAME event, so entries compare fairly:
  mkt      at the CHoCH close; ret  limit at the zone's near edge, 4h wait, dropped
  when TP1 of the market plan trades first; per setup an unfilled order is 0R.
Plans: `live` (1.7R + H4 pool, live management), `rr3` (one 3R target, no
management). Stops: live buffer, or `t` = tight, 0.1 ATR H1 beyond the sweep.
Exploratory: all periods were seen before. M5 exists for 2026-07..12 only.

  uv run python -m scripts.research.sweep_ict run|report
"""

from __future__ import annotations

import sys
from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import sweep_smc as X
from shared.config import ManagementConfig
from toolkit import liquidity as L

OUT = X.OUT.with_name("ict_events.pkl")
M5_FILE = X.RECENT.with_name("m5.pkl")
CFG, LQ, METHOD = X.CFG, X.LQ, X.METHOD
M5_MS = 300_000
PLAIN = ManagementConfig(partials_two_tp=[], partials_one_tp=[], lock_at_r=None, trail="none")


def agg(m, ms, base):
    g = m.assign(b=m.ts // ms * ms).groupby("b")
    d = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), volume=("volume", "sum"))
    return d[g.size() == ms // base].rename_axis("ts").reset_index()


def choch(h, l, c, ts, bar, end, sweep_tf, pool, extreme, window_ms, fractal=2):
    """toolkit.liquidity.find_choch on any trigger timeframe: cancelled when a
    sweep-timeframe candle closes back beyond the pool."""
    s = int(np.searchsorted(ts, end))
    level = next((float(l[i]) for i in range(s - 1 - fractal, max(fractal, s - 48 * (L.M15_MS // bar)) - 1, -1)
                  if l[i] == l[i - fractal:i + fractal + 1].min()), None)
    if level is None:
        return None
    for j in range(s, min(s + window_ms // bar, len(h))):
        extreme = max(extreme, h[j])
        if (ts[j] + bar) % sweep_tf == 0 and c[j] > pool:
            return None
        if c[j] < level:
            return j, level, float(extreme)
    return None


def one(item):
    era, coin, bar = item
    if bar == M5_MS:
        m = pd.read_pickle(M5_FILE).get(f"{coin}/USDT:USDT")
        if m is None:
            return []
        m = m.reset_index(drop=True)
    else:
        d = X.load(era, coin)
        if d is None:
            return []
        m = d["m15"]
    h1, h4, m15 = agg(m, L.H1_MS, bar), agg(m, L.H4_MS, bar), (m if bar == L.M15_MS else agg(m, L.M15_MS, bar))
    arr = R._m15_arrays(m)
    ts, ts1, ts4, tq = arr["ts"], h1.ts.to_numpy(np.int64), h4.ts.to_numpy(np.int64), m15.ts.to_numpy(np.int64)
    k = L.M15_MS // bar
    hold = METHOD.expire_after_bars * k
    live = METHOD.management.model_copy(update={"invalidation_bars": METHOD.management.invalidation_bars * k})
    rel = (m15.volume / m15.volume.shift(1).rolling(80).median()).to_numpy()  # 80 M15 = the 20 H1 of the live rule
    rows = []
    for side in ("SHORT", "LONG"):
        o, h, l, c = L.oriented(m, side)
        a = L._atr(h, l, c)
        _, h1h, h1l, h1c = L.oriented(h1, side)
        a1 = L._atr(h1h, h1l, h1c)
        _, H, Lo, C = L.oriented(h4, side)
        a4 = L._atr(H, Lo, C)
        qo, qh, _, qc = L.oriented(m15, side)
        p1 = L.find_pools(h1, side, swing=5)
        # find_pools stamps confirmation in H4 bars: restate for H1 bars, alive 3 days
        p1 = [L.Pool(p.bar, p.level, p.formed_ts, int(ts1[p.bar + 5] + L.H1_MS), p.touches, "h1", 18) for p in p1]
        for src, pools in (("H1", p1), ("H4", L.find_pools(h4, side, swing=LQ.pool_swing))):
            for sw in L.find_sweeps(m15, pools, side, max_age_h4=LQ.pool_max_age_htf):
                j = sw.h1
                end = int(tq[j] + L.M15_MS)
                k1 = int(np.searchsorted(ts1, end - L.H1_MS, side="right")) - 1
                k4 = L._h4_last_closed(ts4, end)
                if k1 < 500 or (era == "old" and end >= X.OLD_END) or (qh[j] - sw.pool.level) / a1[k1] > LQ.max_depth_atr \
                        or not CFG.screener.min_atr_pct <= a4[k4] / abs(C[k4]) * 100 <= CFG.screener.max_atr_pct:
                    continue
                got = choch(h, l, c, ts, bar, end, L.M15_MS, sw.pool.level, sw.extreme, 4 * L.H1_MS)
                if got is None or got[0] + 5 >= len(ts):
                    continue
                e, level, extreme = got
                s = e + 1
                top = max(2, int(np.searchsorted(ts, int(tq[j]))))
                top += int(np.argmax(h[top:s]))
                gaps = [(h[i], l[i - 2]) for i in range(max(2, top + 1), s) if l[i - 2] > h[i]]
                fvg = max((b - x for x, b in gaps), default=0.0) / a[e]
                # behind the broken level: above it in SHORT space
                zones = [("fvg", x) for x, b in gaps if x >= level]
                ob = next((i for i in range(e, max(top - 4, 1), -1) if c[i] > o[i] and l[i] >= level), None)  # last opposite candle
                if ob is not None:
                    zones.append(("ob", float(l[ob])))
                wick = float(qh[j] - max(qo[j], qc[j]))
                entry, now = float(c[e]), int(ts[s])
                stops = {"": L.review_stop(extreme, {"atr_h1": a1[k1], "wick": wick, "wick_atr": wick / a1[k1]}, LQ),
                         "t": extreme + 0.1 * a1[k1]}
                lv = L.opposite_levels(h4, side, now, swing=LQ.pool_swing, count=4)
                row = dict(bar=bar // 60_000, era=era, src=src, sym=coin, side=side, ts=now, pool_key=f"{src}{sw.pool.bar}",
                           vol=float(rel[j]), weekend=L.is_weekend(int(tq[j])), body=float((o[e] - c[e]) / a[e]), fvg=float(fvg))

                def trade(name, px, stop, at):
                    if not px < stop or (stop - px) / a1[k1] < 0.15:
                        return False
                    t = L.review_targets(px, stop, lv, LQ, CFG.risk.min_rr, CFG.risk.max_rr)
                    q = lambda x: L.real_price(x, side)  # noqa: E731
                    for plan, tps, mg, inv in (("live", t["take_profits"], live, q(sw.pool.level)), ("rr3", [px - 3 * (stop - px)], PLAIN, None)):
                        r = R.score(side, q(px), q(stop), [q(x) for x in tps], mg, arr, at, hold, inv)
                        if r is None:
                            return False
                        row.update({f"{name}_{plan}_{x}": r[x] for x in ("r", "gross", "out")})
                    return True

                for tag, stop in stops.items():
                    if not trade(f"mkt{tag}", entry, stop, s):
                        break
                    if not zones:
                        continue
                    kind, px = min(zones, key=lambda z: z[1])  # nearest to price
                    row["zone"] = kind
                    limit = entry - 1.7 * (stop - entry)
                    at = None
                    for i in range(s, min(s + 4 * L.H1_MS // bar, len(h))):
                        if l[i] <= limit:
                            break
                        if h[i] >= px:
                            at = i
                            break
                    row[f"ret{tag}_fill"] = at is not None and trade(f"ret{tag}", max(px, entry), stop, at)
                else:
                    rows.append(row)
    return rows


def run() -> None:
    q = L.M15_MS
    recent = [k.split("/")[0] for k in pd.read_pickle(X.RECENT)]
    items = [("hist", c, q) for c in R._coins()] + [("old", f.stem, q) for f in sorted(X.OLD_RAW.glob("*.pkl"))]
    items += [("recent", c, b) for c in recent for b in (q, M5_MS)]
    with Procs(maxtasksperchild=8) as procs:
        rows = [x for r in procs.imap_unordered(one, items) for x in r]
    pd.DataFrame(rows).to_pickle(OUT)
    print(len(rows), "->", OUT)


def report() -> None:
    ev = pd.read_pickle(OUT)
    ev["mkt_out"] = ev.mkt_live_out
    ev["mkt_r"] = ev.mkt_live_r
    cell = lambda x, t: f"{x.mean():+.3f}±{R.se_by_day(x, t):.3f}" if len(x) > 20 else "   n/a     "  # noqa: E731

    def table(title, d):
        d = pd.concat([R.dedupe(g, "mkt", per_pool=True) for _, g in d.groupby("era")])
        z = d[d.ret_fill.notna()]
        f, ft = z.ret_fill.astype(bool), z.rett_fill.fillna(False).astype(bool)
        print(f"\n{title}: n={len(d)}, zone behind the level {len(z) / len(d):.0%}, filled {f.mean():.0%}")
        for plan in ("live", "rr3"):
            m = f"mkt_{plan}_r"
            print(f"  {plan:4s} market all {cell(d[m], d.ts)} | same setups: filled {cell(z[m][f], z.ts[f])} missed {cell(z[m][~f], z.ts[~f])}"
                  f" | RETRACE per fill {cell(z[f'ret_{plan}_r'][f], z.ts[f])} gross {z[f'ret_{plan}_gross'][f].mean():+.3f}"
                  f" | tight SL: market {cell(d[f'mktt_{plan}_r'], d.ts)} retrace {cell(z[f'rett_{plan}_r'][ft], z.ts[ft])} gross {z[f'rett_{plan}_gross'][ft].mean():+.3f}")
        by = [(p, g) for p, g in [*X.periods(z[f]), ("rec", z[f & (z.era == 'recent')])] if len(g) > 20]
        print("  retrace live by period: " + " | ".join(f"{p} n={len(g)} {g.ret_live_r.mean():+.3f}" for p, g in by))

    q = ev[ev.bar == 15]
    disp = (q.body >= 1) & (q.fvg >= 0.5)
    for src in ("H1", "H4"):
        s = q.src == src
        table(f"M15 trigger, pool {src}, every CHoCH", q[s])
        table(f"M15 trigger, pool {src}, + displacement (body >= 1 ATR, FVG >= 0.5)", q[s & disp])
        table(f"M15 trigger, pool {src}, + displacement + volume >= 1.7 + weekday", q[s & disp & (q.vol >= 1.7) & ~q.weekend])
    for b in (15, 5):
        r = ev[(ev.era == "recent") & (ev.bar == b)]
        table(f"2026-07..12 only, M{b} trigger, both pools, + displacement", r[(r.body >= 1) & (r.fvg >= 0.5)])


if __name__ == "__main__":
    {"run": run, "report": report}[sys.argv[1]]()
