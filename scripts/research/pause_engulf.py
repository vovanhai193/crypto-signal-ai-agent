"""trend-pullback: engulfing with 1-2 small candles in between, and a break of the
pullback's newest high without a pattern (PUMP 2026-12-27 02:00 VN).

Same facts, stop, targets and scoring as trend_ema50.py, on the live functions of
toolkit/setup_zones.py. Results: docs/research/pause-engulf.md.

  uv run python -m scripts.research.pause_engulf        # needs data/research/; about a minute
"""

from __future__ import annotations

from multiprocessing import Pool as Procs

import numpy as np
import pandas as pd

from scripts.research import review_replay as R
from scripts.research import trend_ema50 as T
from toolkit.market import pullback_leg
from toolkit.setup_zones import confirmation_candle, pullback_break

DEDUPE = 12


def _candle(df, side, a, ema, p):
    """The live candle facts; a fresh break counts as a "pattern" of its own so
    that trend_ema50 follows it up. Only complete candles are kept."""
    out = confirmation_candle(df, side, a, ema, p.model_copy(update={"engulf_max_pause": 3}))
    if not (out["volume_ok"] and out["close_beyond_ema_slow"]):
        return {**out, "pattern": None}
    if out["pause_bars"]:
        out["pattern"] = f"pause{out['pause_bars']}"
    elif out["pattern"] is None:
        leg = pullback_leg(df, side, p.leg_lookback_bars)
        brk = pullback_break(df, side, leg["bars_since_trend_extreme"]) if leg else None
        out["pattern"] = "break" if brk and brk["first"] else None
    else:
        out["pattern"] = "live"
    return out


T.confirmation_candle = _candle


def run(item):
    return T.coin_events(item)


def main() -> None:
    parts, items = [], T.items()
    with Procs(8) as procs:
        for rows in procs.imap_unordered(run, items, chunksize=1):
            parts += rows
    ev = pd.DataFrame(parts)
    ev = ev[ev.kind == "candle"].copy()
    ev["per"] = np.where(ev.era == "old", "old", np.where(ev.era == "recent", "rec", np.where(ev.ts < R.SPLIT, "dev", "val")))
    ev["x_ts"] = ev.ts
    coins = {e: sum(i[0] == e for i in items) for e in ("hist", "old", "recent")}
    days = {e: (g.ts.max() - g.ts.min()) / 864e5 for e, g in ev.groupby("era")}
    kind, long = ev.pattern, ev.side == "LONG"
    pause = kind.isin(["pause1", "pause2"])
    print(" " * 22, T.PERIODS)
    for name, mask in {
        "live before": kind == "live", "live + pause 1-2": (kind == "live") | pause,
        "pause 1": kind == "pause1", "pause 2": kind == "pause2", "pause 3 (not used)": kind == "pause3",
        "pause 1-2 LONG": pause & long, "pause 1-2 SHORT": pause & ~long,
        "break": kind == "break", "break LONG": (kind == "break") & long, "break SHORT": (kind == "break") & ~long,
    }.items():
        d = pd.concat([R.dedupe(g, "x", hours=DEDUPE) for _, g in ev[mask].groupby("per")])
        rate = " ".join(f"{e} {(d.era == e).sum() / days[e] / coins[e] * 32:.2f}" for e in days)
        print(f"{name:22s}", " | ".join(T.stat(d if p == "all" else d[d.per == p]) for p in T.PERIODS),
              f"win {(d.x_gross > 0).mean():.0%}  per day, 32 coins: {rate}")


if __name__ == "__main__":
    main()
