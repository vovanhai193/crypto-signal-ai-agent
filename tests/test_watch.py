"""trend-pullback watch notes (toolkit/watch.py, scripts/watch.py)."""

from pathlib import Path

import pandas as pd
import pytest

from scripts import watch as W
from shared.config import load_config
from toolkit.watch import facts

FX = Path(__file__).parent / "fixtures"


def _cfg(**kw):
    cfg = load_config("config/config.yaml").model_copy(deep=True)
    for k, v in kw.items():
        setattr(cfg.trend_watch, k, v)
    return cfg


def _strk():
    """STRK as it stood at 2026-12-22 14:00 UTC: the 20:00 VN candle just closed."""
    return [pd.read_csv(FX / f"strk_{tf}_2026-12-22T14.csv", parse_dates=["timestamp"]) for tf in ("4h", "1h")]


def _facts(cfg, h4, h1):
    return facts("STRK/USDT:USDT", h4, h1, cfg, cfg.resolve_method("trend-pullback").preset)


def test_strk_morning_star_at_the_h4_block_under_ema50():
    f = _facts(_cfg(), *_strk())
    assert (f["direction"], f["pattern"], f["zone"]["type"], f["zone"]["timeframe"]) == (
        "LONG", "morning_star", "order_block", "4h")
    assert f["close"] == 0.04631 and f["drop_level"] == 0.04463
    assert not f["volume_ok"] and not f["htf_beyond_ema_fast"]
    assert not {"entry", "stop_loss", "take_profits"} & set(f)


def test_strict_htf_rule_drops_it():
    assert _facts(_cfg(allow_htf_pullback=False), *_strk()) is None


def test_no_pattern_or_already_beyond_ema50_is_not_a_watch():
    h4, h1 = _strk()
    assert _facts(_cfg(), h4, h1.iloc[:-1]) is None       # the small star candle alone
    up = h1.copy()
    up.loc[up.index[-1], ["high", "close"]] = [0.0500, 0.0495]  # same star, closed past EMA50: a setup's job
    assert _facts(_cfg(zones="any"), h4, up) is None


def test_mirrored_prices_give_the_short_note():
    frames = []
    for d in _strk():
        m = d.copy()
        m["open"], m["close"], m["high"], m["low"] = 0.1 - d.open, 0.1 - d.close, 0.1 - d.low, 0.1 - d.high
        frames.append(m)
    f = _facts(_cfg(), *frames)
    assert f["direction"] == "SHORT" and f["pattern"] == "evening_star"
    assert f["drop_level"] == pytest.approx(0.1 - 0.04463)
    text = W.format_watch(f)
    assert "Còn trên EMA50 H1" in text and "đỉnh hồi" in text and "đóng dưới" in text and "vừa đóng trên EMA20" in text


def test_message_is_the_approved_text():
    assert W.format_watch(_facts(_cfg(), *_strk())) == (
        "👀 <b>THEO DÕI · STRK LONG</b> · trend-pullback\n"
        "Chưa phải tín hiệu vào lệnh\n\n"
        "Giá <code>0.04631</code>\n"
        "✅ Sao mai H1 tại OB H4 <code>0.04463</code>–<code>0.04599</code>\n"
        "✅ Đã hồi 78% sóng đẩy, đáy hồi <code>0.04556</code>\n"
        "⚠️ Volume còn yếu: 0.9× (cần 1.4×)\n"
        "⚠️ Còn dưới EMA50 H1 <code>0.04864</code> (cách 5.0%)\n"
        "⚠️ H4 vừa đóng dưới EMA20\n\n"
        "Chờ: nến H1 đóng trên <code>0.04864</code>\n"
        "Bỏ theo dõi: nến H1 đóng dưới <code>0.04463</code>")


def _f(sym):
    return {**_facts(_cfg(), *_strk()), "symbol": f"{sym}/USDT:USDT"}


def test_dedupe_groups_and_only_remembers_what_was_delivered():
    out = []
    found = [_f("A"), _f("B")]
    sent, n, bad = W.run_round(found, {}, 1000.0, 12, lambda t: out.append(t) or True)
    assert (n, bad, len(out)) == (2, 0, 1)                                   # two coins, one message
    assert W.run_round(found, sent, 1000.0 + 11 * 3600, 12, lambda t: True)[1] == 0
    assert W.run_round(found, sent, 1000.0 + 12 * 3600, 12, lambda t: True)[1] == 2
    assert W.run_round(found, {}, 0.0, 12, lambda t: False) == ({}, 0, 1)    # failed: not remembered


def test_many_coins_stay_under_the_telegram_limit():
    msgs = W.messages([_f(f"COIN{i}") for i in range(14)])
    assert [len(g) for _, g in msgs] == [6, 6, 2] and all(len(t) < 4096 for t, _ in msgs)


def test_state_file_round_trip_and_garbage(tmp_path):
    p = tmp_path / ".watch_sent.json"
    assert W.load_sent(p) == {}
    W.save_sent(p, {"A|LONG": 5.0})
    assert W.load_sent(p) == {"A|LONG": 5.0}
    p.write_text("{oops")
    assert W.load_sent(p) == {}


def test_one_failing_coin_does_not_sink_the_round(monkeypatch):
    import toolkit.binance_client as B
    import toolkit.watch as T

    monkeypatch.setattr(B, "fetch_top_symbols", lambda ex, u: ["BAD", "OK"])

    def fetch(ex, symbol, tf, bars):
        if symbol == "BAD":
            raise RuntimeError("boom")
        return None

    monkeypatch.setattr(B, "fetch_ohlcv", fetch)
    monkeypatch.setattr(T, "facts", lambda s, *a: {"symbol": s})
    assert W.scan(_cfg(), None) == ([{"symbol": "OK"}], 2, 1)
