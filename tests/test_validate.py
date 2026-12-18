from datetime import datetime, timedelta, timezone

from shared.config import RiskConfig, SignalsConfig
from shared.schemas import Direction, SignalPayload
from service.store import OpenSignalInfo
from service.validate import validate_signal

RISK = RiskConfig(min_rr=1.5, max_rr=10.0, max_price_drift_pct=0.5, max_price_drift_atr=0.25,
                   require_sl_side_check=True, atr_period=14,
                   risk_per_trade_usd=20.0)
SIGNALS = SignalsConfig(dedupe_hours=12, max_active_per_symbol=1,
                         max_active_total=10, expire_after_bars=5)
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _long(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.LONG, entry=50000.0, stop_loss=49000.0,
        take_profits=[51500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return SignalPayload(**base)


def test_valid_long_accepted():
    result = validate_signal(_long(), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is True
    assert result.errors == []


def test_rr_below_min_rejected():
    payload = _long(stop_loss=49900.0, take_profits=[50150.0], rr=1.5)
    tight_risk = RISK.model_copy(update={"min_rr": 5.0})
    result = validate_signal(payload, tight_risk, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "rr_below_min" in result.errors


def test_rr_mismatch_rejected_even_if_claimed_rr_looks_fine():
    payload = _long(rr=3.0)
    result = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "rr_mismatch" in result.errors


def test_stop_loss_wrong_side_rejected_without_crashing():
    payload = _long(stop_loss=51000.0)
    result = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "invalid_sl_side" in result.errors


def test_take_profit_wrong_side_rejected_without_crashing():
    payload = _long(take_profits=[49500.0])
    result = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "invalid_take_profit_side" in result.errors


def test_price_drift_exceeded_rejected():
    result = validate_signal(_long(entry=50000.0), RISK, SIGNALS, ltf_atr=1000.0, live_price=51000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "price_drift_exceeded" in result.errors


def test_duplicate_recent_signal_rejected():
    recent_open = [OpenSignalInfo(symbol="BTC/USDT:USDT", direction=Direction.LONG,
                                   opened_at=NOW - timedelta(hours=1), method="trend-pullback")]
    result = validate_signal(_long(), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=recent_open, now=NOW)
    assert result.accepted is False
    assert "duplicate_recent_signal" in result.errors


def test_max_active_total_exceeded_rejected():
    open_signals = [
        OpenSignalInfo(symbol=f"SYM{i}/USDT:USDT", direction=Direction.LONG, opened_at=NOW - timedelta(days=1),
                       method="trend-pullback")
        for i in range(SIGNALS.max_active_total)
    ]
    result = validate_signal(_long(), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=open_signals, now=NOW)
    assert result.accepted is False
    assert "max_active_total_exceeded" in result.errors


def _short(**overrides):
    base = dict(
        symbol="BTC/USDT:USDT", direction=Direction.SHORT, entry=50000.0, stop_loss=51000.0,
        take_profits=[48500.0], rr=1.5, confidence=0.7, reasons=["test"],
        method="trend-pullback", htf="4h", ltf="1h", candle_ts=1_700_000_000,
    )
    base.update(overrides)
    return SignalPayload(**base)


def test_valid_short_accepted():
    # Final review, Important #13: test_validate.py — the plan's own "most
    # important test file" — had zero SHORT-direction coverage; every one of
    # the module's eight original tests used LONG, leaving the `else`
    # branches at validate.py's SL-side and TP-side checks untested.
    result = validate_signal(_short(), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is True
    assert result.errors == []


def test_short_stop_loss_wrong_side_rejected():
    payload = _short(stop_loss=49000.0)  # SL below entry on a SHORT
    result = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "invalid_sl_side" in result.errors


def test_short_take_profit_wrong_side_rejected():
    payload = _short(take_profits=[50500.0])  # TP above entry on a SHORT
    result = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "invalid_take_profit_side" in result.errors


def test_rr_above_max_rejected():
    # Final review, Important #13: rr_above_max was a defined error string
    # with no test anywhere.
    payload = _long(stop_loss=49990.0, take_profits=[60000.0], rr=100.0)
    result = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)
    assert result.accepted is False
    assert "rr_above_max" in result.errors


def test_max_active_per_symbol_exceeded_rejected():
    # Final review, Important #13: max_active_per_symbol_exceeded was a
    # defined error string with no test anywhere. A different direction on
    # the same symbol, far outside the dedupe window, isolates this check
    # from duplicate_recent_signal.
    open_signals = [
        OpenSignalInfo(symbol="BTC/USDT:USDT", direction=Direction.SHORT,
                        opened_at=NOW - timedelta(days=30), method="trend-pullback")
    ]
    result = validate_signal(_long(), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=open_signals, now=NOW)
    assert result.accepted is False
    assert "max_active_per_symbol_exceeded" in result.errors
    assert "duplicate_recent_signal" not in result.errors


def test_drift_within_pct_cap_but_beyond_atr_limit_rejected():
    # 0.2% drift passes the 0.5% hard cap, but on a quiet coin (ATR 200 =
    # 0.4%) it is 0.5 ATR — more than max_price_drift_atr (0.25).
    result = validate_signal(
        _long(entry=50000.0), RISK, SIGNALS, ltf_atr=200.0, live_price=50100.0, open_signals=[], now=NOW,
    )
    assert "price_drift_exceeded" in result.errors


def test_drift_beyond_old_fixed_pct_but_within_atr_limit_accepted():
    # Volatile coin: ATR = 5% of price. 0.8% drift is only 0.16 ATR — the
    # old fixed 0.5% rule rejected this as noise; the ATR rule accepts it
    # (pct cap raised to 1.5 as a hard safety net).
    wide_cap = RISK.model_copy(update={"max_price_drift_pct": 1.5})
    result = validate_signal(
        _long(entry=50000.0), wide_cap, SIGNALS, ltf_atr=2500.0, live_price=50400.0, open_signals=[], now=NOW,
    )
    assert result.accepted is True, result.errors


def test_pct_cap_still_rejects_when_atr_is_huge():
    # A blown-out ATR (after a violent candle) must not turn the ATR rule
    # into no rule at all: max_price_drift_pct stays a hard ceiling.
    result = validate_signal(
        _long(entry=50000.0), RISK, SIGNALS, ltf_atr=50000.0, live_price=50500.0, open_signals=[], now=NOW,
    )
    assert "price_drift_exceeded" in result.errors


def _tps(*tps, risk=RISK.model_copy(update={"min_rr": 1.0, "min_rr_tp2": 2.0})):
    # entry 50000, SL 49000: 1R = 1000
    payload = _long(take_profits=list(tps), rr=(tps[-1] - 50000.0) / 1000.0)
    return validate_signal(payload, risk, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW)


def test_single_tp_needs_min_rr():
    assert _tps(51000.0).accepted is True                      # exactly 1R
    assert _tps(50900.0).errors == ["rr_below_min"]


def test_two_tps_need_1r_then_2r():
    assert _tps(51000.0, 52000.0).accepted is True
    assert _tps(50600.0, 52500.0).errors == ["rr_below_min"]   # TP1 too close
    assert _tps(51200.0, 51900.0).errors == ["tp2_rr_below_min"]


def test_every_tp_after_the_first_needs_the_tp2_minimum():
    assert _tps(51000.0, 51500.0, 53000.0).errors == ["tp2_rr_below_min"]


def _open(symbol="BTC/USDT:USDT", direction=Direction.LONG, method="trend-pullback", hours=1):
    return OpenSignalInfo(symbol=symbol, direction=direction, opened_at=NOW - timedelta(hours=hours), method=method)


def test_dedupe_is_per_method():
    # Another strategy already long BTC: a separate idea, not a repeat.
    roomy = SIGNALS.model_copy(update={"max_active_per_symbol": 2})
    other = [_open(method="liquidity-sweep")]
    result = validate_signal(_long(), RISK, roomy, ltf_atr=1000.0, live_price=50000.0, open_signals=other, now=NOW)
    assert result.accepted is True, result.errors
    same = [_open()]
    result = validate_signal(_long(), RISK, roomy, ltf_atr=1000.0, live_price=50000.0, open_signals=same, now=NOW)
    assert result.errors == ["duplicate_recent_signal"]


def test_per_symbol_cap_counts_every_method():
    other = [_open(method="liquidity-sweep")]
    result = validate_signal(_long(), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=other, now=NOW)
    assert result.errors == ["max_active_per_symbol_exceeded"]


def test_method_cap_counts_only_that_method():
    opened = [_open(symbol=f"S{i}/USDT:USDT", method="liquidity-sweep", hours=30) for i in range(3)]
    sweep = _long(method="liquidity-sweep", htf="4h", ltf="15m")
    kw = dict(ltf_atr=1000.0, live_price=50000.0, open_signals=opened, now=NOW)
    assert validate_signal(sweep, RISK, SIGNALS, method_max_active=3, **kw).errors == ["max_active_method_exceeded"]
    assert validate_signal(sweep, RISK, SIGNALS, method_max_active=4, **kw).accepted is True
    assert validate_signal(_long(), RISK, SIGNALS, method_max_active=3, **kw).accepted is True
    assert validate_signal(sweep, RISK, SIGNALS, **kw).accepted is True  # no cap configured


def test_invalidation_level_must_lie_between_entry_and_stop():
    ok = validate_signal(_long(invalidation_level=49500.0), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0,
                         open_signals=[], now=NOW)
    assert ok.accepted
    for level in (48000.0, 50500.0, 49000.0):
        bad = validate_signal(_long(invalidation_level=level), RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0,
                              open_signals=[], now=NOW)
        assert "invalid_invalidation_level" in bad.errors


def test_method_min_rr_only_tightens_the_global_floor():
    payload = _long(take_profits=[51600.0], rr=1.6)  # RR 1.6
    loose = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW,
                            min_rr=1.0)
    assert loose.accepted  # max(1.0, global 1.5)
    tight = validate_signal(payload, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0, open_signals=[], now=NOW,
                            min_rr=1.8)
    assert "rr_below_min" in tight.errors
    two = _long(take_profits=[51600.0, 52500.0], rr=2.5)
    assert "tp2_rr_below_min" in validate_signal(two, RISK, SIGNALS, ltf_atr=1000.0, live_price=50000.0,
                                                 open_signals=[], now=NOW, min_rr_tp2=2.8).errors
