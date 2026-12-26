"""One trend-pullback watch round: "open the chart" notes, not signals.

  uv run python -m scripts.watch              # cron (deploy/run_watch.sh)
  uv run python -m scripts.watch --dry-run    # print, send nothing, remember nothing

Code only, no LLM. Nothing here reaches POST /signals: a watch has no entry, stop or
target, takes no slot and is not scored (toolkit/watch.py). Sent notes are remembered
in .watch_sent.json so a (symbol, direction) is sent once per `trend_watch.dedupe_hours`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from html import escape
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
STATE = _REPO_ROOT / ".watch_sent.json"
METHOD = "trend-pullback"
PER_MESSAGE = 6  # Telegram's limit is 4096 characters

_PATTERNS = {"engulfing": "Nến nhấn chìm", "morning_star": "Sao mai", "evening_star": "Sao hôm",
             "pinbar": "Pinbar râu dài", "engulfing_after_pause": "Nến nhấn chìm"}
_TF = {"1d": "D1", "4h": "H4", "1h": "H1", "15m": "M15"}


def _tf(name: str) -> str:
    return _TF.get(name, name)


def _price(x: float) -> str:
    return f"<code>{x:.5g}</code>" if x < 1 else f"<code>{x:.6g}</code>"


def _zone(f: dict) -> str:
    z = f["zone"]
    if z["type"] == "order_block":
        kind = "breaker" if z["kind"] == "breaker" else "OB"
        return f"{kind} {_tf(z['timeframe'])} {_price(z['low'])}–{_price(z['high'])}"
    if z["type"] == "prior_high":
        return f"{'đỉnh' if f['direction'] == 'LONG' else 'đáy'} sóng trước {_price(z['low'])}"
    return f"EMA50 {_tf(f['ltf'])}"


def format_watch(f: dict) -> str:
    long = f["direction"] == "LONG"
    wrong, right, end = ("dưới", "trên", "đáy") if long else ("trên", "dưới", "đỉnh")
    ltf, htf, ema = _tf(f["ltf"]), _tf(f["htf"]), _price(f["ema_slow"])
    vol = f"{f['volume_ratio']:.1f}×" if f["volume_ratio"] is not None else "không rõ"
    head = [
        f"👀 <b>THEO DÕI · {escape(f['symbol'].split('/')[0])} {f['direction']}</b> · {METHOD}",
        "Chưa phải tín hiệu vào lệnh",
        "",
        f"Giá {_price(f['close'])}",
    ]
    drop = f"Bỏ theo dõi: nến {ltf} đóng {wrong} {_price(f['drop_level'])}"
    if f["kind"] == "break":
        b = f["break"]
        lines = head + [
            f"✅ Phá {'đỉnh' if long else 'đáy'} hồi {ltf} gần nhất {_price(b['level'])}"
            + ("" if b["beyond_wick"] else " (đóng vượt thân nến, chưa vượt râu)"),
            f"✅ Đã hồi {f['pullback_depth']:.0%} sóng đẩy về {_zone(f)}, {end} hồi {_price(f['pullback_extreme'])}",
            f"✅ Volume {vol}, đã đóng {right} EMA50 {ltf}",
            f"⚠️ Chưa có mẫu nến đảo chiều {ltf}",
            "",
        ]
        if f["wait_zone"]:
            lo, hi = f["wait_zone"]
            lines.append(f"⏳ Giá đã chạy một đoạn, nên chờ hồi về {_price(lo)}–{_price(hi)} (38–50% nến vừa phá)")
        return "\n".join(lines + [drop])
    pause = f", cách {f['pause_bars']} nến nghỉ," if f["pause_bars"] else ""
    lines = head + [
        f"✅ {_PATTERNS[f['pattern']]} {ltf}{pause} tại {_zone(f)}",
        f"✅ Đã hồi {f['pullback_depth']:.0%} sóng đẩy, {end} hồi {_price(f['pullback_extreme'])}",
        f"✅ Volume {vol}" if f["volume_ok"] else f"⚠️ Volume còn yếu: {vol} (cần {f['min_volume']:g}×)",
        f"⚠️ Còn {wrong} EMA50 {ltf} {ema} (cách {f['ema_distance_pct']:.1f}%)",
    ]
    if not f["htf_beyond_ema_fast"]:
        lines.append(f"⚠️ {htf} vừa đóng {wrong} EMA20")
    lines += ["", f"Chờ: nến {ltf} đóng {right} {ema}", drop]
    return "\n".join(lines)


def messages(found: list[dict]) -> list[tuple[str, list[dict]]]:
    """(text, its watches): several coins share one message, PER_MESSAGE at most."""
    chunks = [found[i:i + PER_MESSAGE] for i in range(0, len(found), PER_MESSAGE)]
    return [("\n\n———\n\n".join(format_watch(f) for f in c), c) for c in chunks]


def keyboard(group: list[dict]) -> dict:
    """One button per coin of the message: its futures page on Binance."""
    from service.real_messages import binance_button

    return {"inline_keyboard": [[binance_button(s)] for s in dict.fromkeys(f["symbol"] for f in group)]}


def load_sent(path: Path) -> dict[str, float]:
    """key -> unix time sent. An unreadable file means "nothing sent": worst case one repeat."""
    try:
        data = json.loads(path.read_text())
        return {str(k): float(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def save_sent(path: Path, sent: dict[str, float]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sent))
    tmp.replace(path)


def _key(f: dict) -> str:
    # The two kinds are remembered apart: a break may follow its reversal by an hour or two.
    return f"{f['symbol']}|{f['direction']}" + ("|break" if f["kind"] == "break" else "")


def run_round(found: list[dict], sent: dict[str, float], now: float, dedupe_hours: float, send) -> tuple[dict, int, int]:
    """Send what was not sent within `dedupe_hours`; only delivered notes are
    remembered, so a failed send is retried only if the next candle still qualifies.
    Returns (remembered, watches sent, messages failed)."""
    keep = {k: t for k, t in sent.items() if now - t < dedupe_hours * 3600}
    fresh = [f for f in found if _key(f) not in keep]
    count = failed = 0
    for text, group in messages(fresh):
        if send(text, keyboard(group)):
            keep.update({_key(f): now for f in group})
            count += len(group)
        else:
            failed += 1
    return keep, count, failed


def scan(cfg, exchange) -> tuple[list[dict], int, int]:
    """(watches, coins read, coins failed) over the shared universe."""
    from toolkit.binance_client import fetch_ohlcv, fetch_top_symbols
    from toolkit.watch import facts

    preset = cfg.resolve_method(METHOD).preset
    symbols = fetch_top_symbols(exchange, cfg.universe)
    found, failed = [], 0
    for symbol in symbols:
        try:
            htf = fetch_ohlcv(exchange, symbol, preset.htf, preset.htf_bars)
            ltf = fetch_ohlcv(exchange, symbol, preset.ltf, preset.ltf_bars)
            f = facts(symbol, htf, ltf, cfg, preset)
        except Exception as e:  # noqa: BLE001 — one coin must not sink the round
            print(f"{symbol}: lỗi {type(e).__name__}: {e}", file=sys.stderr)
            failed += 1
            continue
        if f:
            found.append(f)
    return found, len(symbols), failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    from service.telegram import send_telegram
    from shared.config import load_config
    from toolkit.binance_client import make_exchange

    load_dotenv(_REPO_ROOT / ".env")
    cfg = load_config(_REPO_ROOT / "config" / "config.yaml")
    if not cfg.trend_watch.enabled:
        print("trend_watch.enabled = false, bỏ qua")
        return 0
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not args.dry_run and not (token and chat):
        print("thiếu TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID, không gửi", file=sys.stderr)
        return 1
    found, coins, bad = scan(cfg, make_exchange())
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(f"{stamp} theo dõi: {coins} coin, {bad} lỗi, {len(found)} đạt: {', '.join(map(_key, found)) or 'không có'}")
    if args.dry_run:
        for text, _ in messages(found):
            print("\n" + text)
        return 0
    sent, count, failed = run_round(found, load_sent(STATE), time.time(), cfg.trend_watch.dedupe_hours,
                                    lambda text, keys: send_telegram(text, token, chat, reply_markup=keys) is not None)
    save_sent(STATE, sent)
    print(f"  đã gửi {count}, tin lỗi {failed}")
    return 1 if failed or (coins and bad == coins) else 0


if __name__ == "__main__":
    sys.exit(main())
