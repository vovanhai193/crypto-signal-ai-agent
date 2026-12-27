"""daily-breakout: the rule on known D1 candles, its trade, screener, snapshot
contract, and how the service and tracker treat it."""

import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from service.management import resolve
from service.tracker import _expire_after_bars, scan_trade
from service.validate import validate_signal
from shared.config import load_config
from shared.schemas import SignalPayload
from toolkit import daily_breakout as D
from toolkit import scorecard
from toolkit.strategies import get_strategy

CFG = load_config()
METHOD = CFG.resolve_method("daily-breakout")
DAY = timedelta(days=1)
START = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _d1(close, volume=2000.0, n=30):
    """n quiet days (close 100, range 10, volume 1000), then one closing at `close`."""
    rows = [(START + i * DAY, 100.0, 105.0, 95.0, 100.0, 1000.0) for i in range(n)]
    rows.append((START + n * DAY, 100.0, max(105.0, close), min(95.0, close), close, volume))
    return pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])


def _after(d1, minutes=8):
    return d1["timestamp"].iloc[-1].to_pydatetime() + DAY + timedelta(minutes=minutes)


def _facts(d1, minutes=8):
    return D.daily_facts(d1, CFG, _after(d1, minutes))


@pytest.mark.parametrize("close, direction", [(104.5, "LONG"), (95.5, "SHORT")])
def test_a_break_in_either_direction(close, direction):
    f = _facts(_d1(close))
    assert f["direction"] == direction and f["break_ratio"] == pytest.approx(0.45)
    assert f["rel_volume"] == pytest.approx(2000 / 1050)   # the mean includes the breakout day
    assert f["checks"] == {"range_break": True, "volume": True, "fresh": True}


def test_exactly_at_a_threshold_is_not_a_break():
    assert _facts(_d1(104.0))["checks"]["range_break"] is False
    v = 1.2 * 19 * 1000 / (20 - 1.2)    # v / mean(19 x 1000, v) == 1.2
    assert _facts(_d1(104.5, volume=v * 0.9999))["checks"]["volume"] is False
    assert _facts(_d1(104.5, volume=v * 1.001))["checks"]["volume"] is True


def test_too_few_days_a_missing_day_or_a_flat_day_give_no_facts():
    assert _facts(_d1(104.5, n=19)) is None
    assert _facts(_d1(104.5, n=20)) is not None
    assert _facts(_d1(104.5).drop(index=29)) is None
    flat = _d1(104.5)
    flat.loc[29, ["high", "low"]] = 100.0
    assert _facts(flat) is None


def test_a_late_run_has_no_trade():
    late = _facts(_d1(104.5), minutes=61)
    assert late["checks"]["fresh"] is False
    assert D.daily_geometry(late, 104.5, CFG, "orderbook_mid") is None
    assert _facts(_d1(104.5), minutes=60)["checks"]["fresh"] is True


@pytest.mark.parametrize("close, sl, tp", [(104.5, 98.5, 114.25), (95.5, 101.5, 85.75)])
def test_stop_and_target_follow_the_live_price(close, sl, tp):
    d1 = _d1(close)
    g = D.daily_geometry(_facts(d1), 100.0, CFG, "orderbook_mid")
    assert (g["stop_loss"], g["take_profits"][0], g["rr"]) == (pytest.approx(sl), pytest.approx(tp), 9.5)
    assert g["candle_ts"] == int(d1["timestamp"].iloc[-1].timestamp())


class _Exchange:
    def __init__(self, frames, price=104.6):
        self.frames, self.price = frames, price

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        assert timeframe == "1d"
        frame = self.frames[symbol]
        if isinstance(frame, Exception):
            raise frame
        return [[int(r.timestamp.timestamp() * 1000), r.open, r.high, r.low, r.close, r.volume] for r in frame.itertuples()]

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[self.price - 0.1, 1]], "asks": [[self.price + 0.1, 1]]}

    def fetch_funding_rate(self, symbol):
        return {"fundingRate": 0.0001}


BTC, ETH = "BTC/USDT:USDT", "ETH/USDT:USDT"


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(D, "RETRY_PAUSE_SECONDS", 0)


def test_screener_reads_only_the_configured_coins(monkeypatch):
    broke, quiet = _d1(104.5), _d1(101.0)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: _Exchange({BTC: broke, ETH: quiet}))
    assert [c.symbol for c in D.run_screener(CFG, METHOD, now=_after(broke))] == [BTC]
    assert D.run_screener(CFG, METHOD, now=_after(broke, 61)) == []


def test_a_request_that_fails_once_is_asked_again(monkeypatch):
    broke = _d1(104.5)

    class Flaky(_Exchange):
        calls = 0

        def fetch_ohlcv(self, *args, **kw):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise RuntimeError("timeout")
            return super().fetch_ohlcv(*args, **kw)

    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: Flaky({BTC: broke, ETH: _d1(101.0)}))
    assert [c.symbol for c in D.run_screener(CFG, METHOD, now=_after(broke))] == [BTC]


def test_one_failing_coin_does_not_stop_the_other_and_is_reported(monkeypatch, capsys):
    broke = _d1(95.5)
    monkeypatch.setattr("toolkit.binance_client.make_exchange", lambda: _Exchange({BTC: RuntimeError("down"), ETH: broke}))
    assert [c.symbol for c in D.run_screener(CFG, METHOD, now=_after(broke))] == [ETH]
    from scripts.monitor import _AGENT_ERROR

    assert len(_AGENT_ERROR.findall(capsys.readouterr().out)) == 1    # the monitor counts the line


def test_every_coin_failing_is_an_error_not_a_quiet_day(monkeypatch):
    monkeypatch.setattr("toolkit.binance_client.make_exchange",
                        lambda: _Exchange({BTC: RuntimeError("down"), ETH: RuntimeError("down")}))
    with pytest.raises(RuntimeError):
        D.run_screener(CFG, METHOD)


def test_snapshot_contract_is_plain_json():
    d1 = _d1(104.5)
    s = get_strategy("daily-breakout")
    snap = s.build_snapshot(_Exchange({BTC: d1}), BTC, CFG, METHOD, now=_after(d1))
    assert snap["geometry"]["entry_source"] == "daily_close" and snap["geometry"]["entry_reference"] == 104.5
    setup = s.computed_setup(snap, CFG)
    assert setup["direction"] == "LONG" and setup["confidence"] == 0.5 and setup["sl_in_range"] is True
    assert '"range_break": true' in json.dumps(snap)
    quiet = s.build_snapshot(_Exchange({BTC: _d1(101.0)}), BTC, CFG, METHOD, now=_after(d1))
    assert (quiet["geometry"], quiet["watch_note"], s.computed_setup(quiet, CFG)) == (None, None, None)


def test_live_snapshot_enters_at_the_book_price():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    d1 = _d1(104.5)
    d1["timestamp"] = [today - (len(d1) - i) * DAY for i in range(len(d1))]
    cfg = CFG.model_copy(deep=True)
    cfg.daily_breakout.max_delay_minutes = 1441     # whatever hour the test runs at
    snap = D.build_snapshot(_Exchange({BTC: d1}), BTC, cfg, METHOD)
    assert snap["geometry"]["entry_source"] == "orderbook_mid"
    assert snap["geometry"]["entry_reference"] == pytest.approx(104.6)


def test_the_note_has_no_levels():
    note = scorecard.daily_watch(_facts(_d1(95.5)), 5)
    assert note == ("✅ Nến ngày đóng giảm 0.45 lần biên độ hôm trước\n✅ Volume ngày 1.9× trung bình 20 ngày\n"
                    "➖ Theo dõi tối đa 5 ngày")
    assert scorecard.daily_watch(_facts(_d1(101.0)), 5) is None
    assert scorecard.daily_watch(None, 5) is None


def _payload(g):
    return SignalPayload(symbol=BTC, direction=g["direction"], entry=g["entry_reference"], stop_loss=g["stop_loss"],
                         take_profits=g["take_profits"], rr=g["rr"], confidence=0.5, reasons=["t"], method=METHOD.name,
                         htf="1d", ltf="1d", candle_ts=g["candle_ts"], quality_tier="standard")


def test_the_trade_passes_the_service_checks():
    p = _payload(D.daily_geometry(_facts(_d1(104.5)), 61234.5, CFG, "orderbook_mid"))
    r = validate_signal(p, CFG.risk, CFG.signals, live_price=61234.5, open_signals=[], ltf_atr=1800.0,
                        min_rr=METHOD.min_rr, min_rr_tp2=METHOD.min_rr_tp2)
    assert r.accepted, r.errors


def test_an_open_trade_ends_five_days_after_the_entry_day_opened():
    p = _payload(D.daily_geometry(_facts(_d1(104.5)), 100.0, CFG, "orderbook_mid"))
    plan = resolve(p.direction.value, p.entry, p.stop_loss, p.take_profits, METHOD.management)
    record = type("R", (), dict(direction=p.direction.value, entry=p.entry, stop_loss=p.stop_loss,
                                take_profits=p.take_profits, management=None, invalidation_level=None))()
    bars = _expire_after_bars(CFG, METHOD.name)
    entry_day = pd.Timestamp(p.candle_ts, unit="s", tz="UTC") + DAY
    # +6R and back to +3R: no partial, no moved stop
    closes = [105.0, 109.0, 106.0, 104.0, 104.5]
    days = pd.DataFrame([(entry_day + i * DAY, c, c + 0.2, 99.5, c) for i, c in enumerate(closes)],
                        columns=["timestamp", "open", "high", "low", "close"])
    assert scan_trade(record, days.iloc[:4], bars, plan=plan)[0] is None
    out = scan_trade(record, days, bars, plan=plan)[0]
    assert (out.status, out.close_reason) == ("CLOSED_WIN", "EXPIRED") and out.outcome_rr == pytest.approx(3.0)


@pytest.mark.parametrize("close, entry", [(104.5, 1570.1), (95.5, 1570.1), (104.5, 49324.45), (95.5, 1234.56)])
def test_prices_rounded_to_whole_dollars_still_pass_max_rr(close, entry):
    # The model copies the prices and may round them; the service recomputes the RR.
    g = D.daily_geometry(_facts(_d1(close)), entry, CFG, "orderbook_mid")
    risk = abs(entry - g["stop_loss"])
    assert g["rr"] == pytest.approx(abs(g["take_profits"][0] - entry) / risk, abs=0.01)
    assert all(v == float(f"{v:.6g}") for v in (g["entry_reference"], g["stop_loss"], *g["take_profits"]))
    sl, tp = round(g["stop_loss"]), round(g["take_profits"][0])
    assert abs(tp - g["entry_reference"]) / abs(g["entry_reference"] - sl) < CFG.risk.max_rr


def test_method_settings():
    assert (METHOD.mode, METHOD.shadow_watch, METHOD.preset.htf, METHOD.preset.ltf) == ("shadow", True, "1d", "1d")
    assert (METHOD.cron, METHOD.expire_after_bars, METHOD.log_file) == ("8 0 * * *", 5, "agent_daily-breakout.log")
    assert CFG.daily_breakout.symbols == [BTC, ETH]
