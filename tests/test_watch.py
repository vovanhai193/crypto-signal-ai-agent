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
    return facts("PUMP/USDT:USDT" if h1["close"].iloc[-1] < 0.01 else "STRK/USDT:USDT", h4, h1, cfg, cfg.resolve_method("trend-pullback").preset)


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
    sent, n, bad = W.run_round(found, {}, 1000.0, 12, lambda t, k: out.append(t) or True)
    assert (n, bad, len(out)) == (2, 0, 1)                                   # two coins, one message
    assert W.run_round(found, sent, 1000.0 + 11 * 3600, 12, lambda t, k: True)[1] == 0
    assert W.run_round(found, sent, 1000.0 + 12 * 3600, 12, lambda t, k: True)[1] == 2
    assert W.run_round(found, {}, 0.0, 12, lambda t, k: False) == ({}, 0, 1)    # failed: not remembered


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


# --- PUMP, the H1 candle closed 2026-12-27 02:00 VN: engulfing over a pause AND a break ----

def _pump():
    return [pd.read_csv(FX / f"pump_{tf}_2026-12-26T19.csv", parse_dates=["timestamp"]) for tf in ("4h", "1h")]


def _review(h4, h1, cfg):
    from toolkit.market import _snapshot_geometry, _summarize_timeframe, review_facts
    from toolkit.scorecard import trend_pullback

    p = cfg.setup_geometry
    pre = cfg.resolve_method("trend-pullback").preset
    ltf = _summarize_timeframe(h1, cfg)
    htf = _summarize_timeframe(h4, cfg, level_reference=ltf["last_close"], level_lookback=p.htf_level_swing_lookback)
    g = _snapshot_geometry(htf, ltf, h4, h1, cfg, pre)
    r = review_facts(htf, ltf, h4, h1, g, cfg, pre, None, None)
    return g, r, trend_pullback(r, g)


def test_pump_is_a_setup_now_and_says_where_to_wait():
    from scripts.local_run import _zone_type

    g, r, card = _review(*_pump(), _cfg())
    assert all(r["checks"].values()) and r["confirmation"]["pattern"] == "engulfing_after_pause"
    assert "✅ Phản ứng: nhấn chìm cách 1 nến nghỉ, volume 2.4×, đóng trên EMA50" in card
    assert "✅ Phá đỉnh hồi H1 gần nhất 0.003107 (đóng vượt thân nến, chưa vượt râu)" in card
    assert "⏳ Giá đã chạy một đoạn, nên chờ hồi về 0.0030835–0.00309202 (38–50% nến xác nhận)" in card
    assert len(card) < 800  # service/telegram.py cuts the block there
    assert _zone_type({"setup_geometry": g, "review": r}) == "order_block+ema50+after_pause"
    assert _facts(_cfg(), *_pump()) is None                    # a setup: no note beside it


def _break_only():
    """PUMP with the pause pattern switched off: only the break is left."""
    cfg = _cfg()
    cfg.setup_geometry.engulf_max_pause = 0
    return cfg


def test_break_note_text_and_its_own_memory():
    f = _facts(_break_only(), *_pump())
    assert f["kind"] == "break" and not {"entry", "stop_loss", "take_profits"} & set(f)
    assert W.format_watch(f) == (
        "👀 <b>THEO DÕI · PUMP LONG</b> · trend-pullback\n"
        "Chưa phải tín hiệu vào lệnh\n\n"
        "Giá <code>0.003107</code>\n"
        "✅ Phá đỉnh hồi H1 gần nhất <code>0.003107</code> (đóng vượt thân nến, chưa vượt râu)\n"
        "✅ Đã hồi 40% sóng đẩy về OB H4 <code>0.002979</code>–<code>0.003096</code>, đáy hồi <code>0.003015</code>\n"
        "✅ Volume 2.4×, đã đóng trên EMA50 H1\n"
        "⚠️ Chưa có mẫu nến đảo chiều H1\n\n"
        "⏳ Giá đã chạy một đoạn, nên chờ hồi về <code>0.0030835</code>–<code>0.003092</code> (38–50% nến vừa phá)\n"
        "Bỏ theo dõi: nến H1 đóng dưới <code>0.002979</code>")
    sent = W.run_round([{**f, "kind": "reversal", "pattern": "pinbar"}], {}, 0.0, 12, lambda t, k: True)[0]
    assert W.run_round([f], sent, 3600.0, 12, lambda t, k: True)[1] == 1


def test_break_note_mirrors_and_can_be_switched_off():
    off = _break_only()
    off.trend_watch.pullback_break = False
    assert _facts(off, *_pump()) is None
    frames = []
    for d in _pump():
        m = d.copy()
        m["open"], m["close"], m["high"], m["low"] = 0.006 - d.open, 0.006 - d.close, 0.006 - d.low, 0.006 - d.high
        frames.append(m)
    text = W.format_watch(_facts(_break_only(), *frames))
    assert "PUMP SHORT" in text and "Phá đáy hồi H1" in text and "đã đóng dưới EMA50" in text


def test_one_button_per_coin():
    keys = W.keyboard([_f("A"), _f("B"), _f("A")])["inline_keyboard"]
    assert [row[0]["url"].rsplit("/", 1)[1] for row in keys] == ["AUSDT", "BUSDT"]


def test_reversal_note_names_the_pause():
    f = {**_facts(_cfg(), *_strk()), "pattern": "engulfing_after_pause", "pause_bars": 2}
    assert "✅ Nến nhấn chìm H1, cách 2 nến nghỉ, tại OB H4" in W.format_watch(f)


@pytest.mark.parametrize("poc,star", [({"level": 1.0, "at_poc": True}, True), ({"level": 1.0, "at_poc": False}, False), (None, False)])
def test_the_star_needs_the_poc_and_the_signal_does_not(monkeypatch, poc, star):
    """The trader's choice of 2026-12-29: one more condition for the ⭐, none for sending."""
    monkeypatch.setattr("toolkit.market.impulse_poc", lambda *a, **k: poc)
    cfg = _cfg()
    cfg = cfg.model_copy(update={"setup_geometry": cfg.setup_geometry.model_copy(update={"high_q_min_rr1": 0.0})})
    _, r, card = _review(*_pump(), cfg)
    assert all(r["checks"].values()) and r["high_q"]["poc"] is star and r["high_q"]["passed"] is star
    assert ("Chưa đạt ⭐" in card) is not star
