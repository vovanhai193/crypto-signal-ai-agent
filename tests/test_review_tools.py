"""scripts/review_tools.py — reviewer tools against a fake exchange."""

from __future__ import annotations

import math

import pytest

from scripts import review_tools as T
from shared.config import load_config

_MS = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000, "5m": 300_000}
_T0 = 1_700_000_000_000


class FakeExchange:
    """Sine-wave market; every endpoint the tools touch. `fail` names methods that raise."""

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.ohlcv_calls = 0

    def _maybe_fail(self, name):
        if name in self.fail:
            raise RuntimeError(f"{name} down")

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        self._maybe_fail("fetch_ohlcv")
        self.ohlcv_calls += 1
        step = _MS[timeframe]
        rows = []
        for i in range(limit):
            c = 100 + 5 * math.sin(i / 7) + i * 0.01
            rows.append([_T0 + i * step, c, c + 0.4, c - 0.4, c, 100 + (i % 5)])
        return rows

    def fetch_ticker(self, symbol):
        self._maybe_fail("fetch_ticker")
        return {"last": 101.0}

    def fetch_order_book(self, symbol, limit=None):
        self._maybe_fail("fetch_order_book")
        return {"bids": [[100.9, 10], [100.0, 300]], "asks": [[101.1, 10], [102.0, 50]]}

    def fetch_funding_rate_history(self, symbol, limit=None):
        self._maybe_fail("funding")
        return [{"fundingRate": 0.0001}] * limit

    def fetch_open_interest_history(self, symbol, timeframe, limit=None):
        self._maybe_fail("oi")
        return [{"openInterestAmount": 1000 + i, "openInterestValue": 1e6} for i in range(limit)]

    def market(self, symbol):
        return {"id": symbol.split("/")[0] + "USDT"}

    def _ratio(self, key):
        return [{key: "1.2"}, {key: "1.5"}]

    def fapiDataGetGlobalLongShortAccountRatio(self, params):
        return self._ratio("longShortRatio")

    def fapiDataGetTopLongShortPositionRatio(self, params):
        return self._ratio("longShortRatio")

    def fapiDataGetTakerlongshortRatio(self, params):
        self._maybe_fail("taker")
        return self._ratio("buySellRatio")

    def fetch_tickers(self):
        return {"A/USDT:USDT": {"percentage": 2.0}, "B/USDT:USDT": {"percentage": -1.0},
                "C/USDT:USDT": {"percentage": 3.0}}


TRADE = {"symbol": "ETH/USDT:USDT", "direction": "LONG", "entry": 101.0, "stop_loss": 99.0,
         "take_profits": [104.0, 107.0], "method": "trend-pullback"}


@pytest.fixture
def cfg():
    return load_config()


def _fns(cfg, ex=None, trade=TRADE):
    return T.make_review_tool_fns(T.ReviewContext(cfg, ex or FakeExchange(), dict(trade)))


def test_every_schema_has_a_tool(cfg):
    fns = _fns(cfg)
    assert {s["function"]["name"] for s in T.REVIEW_TOOL_SCHEMAS} == set(fns)


@pytest.mark.parametrize("name", ["get_key_levels", "get_trade_geometry", "get_liquidity_map",
                                  "get_derivatives", "get_market_context", "get_entry_setup",
                                  "get_momentum_volume"])
def test_tools_return_facts(cfg, name):
    out = _fns(cfg)[name]()
    assert isinstance(out, dict) and "error" not in out


def test_mtf_view_has_every_configured_timeframe(cfg):
    out = _fns(cfg)["get_mtf_view"](symbol="BTC/USDT:USDT")
    assert list(out["timeframes"]) == cfg.reviewer.timeframes


def test_frames_are_fetched_once_per_review(cfg):
    ex = FakeExchange()
    fns = _fns(cfg, ex)
    fns["get_key_levels"]()
    calls = ex.ohlcv_calls
    fns["get_trade_geometry"]()
    fns["get_mtf_view"](symbol=TRADE["symbol"])
    assert ex.ohlcv_calls == calls


def test_exchange_failure_becomes_error(cfg):
    out = _fns(cfg, FakeExchange(fail={"fetch_ohlcv"}))["get_key_levels"]()
    assert "error" in out


def test_partial_derivatives_failure_keeps_the_rest(cfg):
    out = _fns(cfg, FakeExchange(fail={"funding", "taker"}))["get_derivatives"]()
    assert out["funding"] is None and out["taker_buy_sell"] is None
    assert out["open_interest"]["change_pct"]["24h"] == pytest.approx(2.4)


def test_geometry_without_live_price(cfg):
    out = _fns(cfg, FakeExchange(fail={"fetch_ticker"}))["get_trade_geometry"]()
    assert out["live"] is None and out["risk"] == 2.0


def test_candles_limit_is_capped(cfg):
    out = _fns(cfg)["get_candles"](symbol="ETH/USDT:USDT", timeframe="1h", limit=10_000)
    assert len(out["candles"]) <= T.MAX_CANDLES


def test_candles_rejects_unknown_timeframe(cfg):
    assert "error" in _fns(cfg)["get_candles"](symbol="ETH/USDT:USDT", timeframe="3h")


def test_entry_setup_and_momentum_read_the_trade(cfg):
    fns = _fns(cfg)
    entry = fns["get_entry_setup"]()
    assert set(entry) == {"zones", "trade_type", "reaction", "pullback_fib"} and set(entry["reaction"]) == {"1h", "15m"}
    assert len(entry["reaction"]["1h"]["candles"]) == 3
    mv = fns["get_momentum_volume"]()
    assert set(mv["momentum"]) == {"4h", "1h"}
    assert mv["volume_profile_1h"]["bars"] == cfg.reviewer.volume_profile_bars
    short = _fns(cfg, trade=dict(TRADE, direction="SHORT", stop_loss=103.0, take_profits=[98.0]))
    assert "error" not in short["get_entry_setup"]() and "error" not in short["get_momentum_volume"]()


def test_key_levels_include_the_finest_frame(cfg):
    out = _fns(cfg)["get_key_levels"]()
    assert "ltf_15m" in out and set(out["ltf_15m"]) == {"above", "below"}


def test_submit_schemas_ask_for_every_criterion_and_no_verdict():
    from shared.review_rubric import KEYS

    analyst = T.ANALYST_SUBMIT_SCHEMA["function"]["parameters"]
    assert analyst["properties"]["criteria"]["required"] == KEYS
    critic = T.CRITIC_SUBMIT_SCHEMA["function"]["parameters"]
    assert "verdict" not in critic["properties"]  # code computes it
    assert critic["properties"]["adjustments"]["items"]["properties"]["key"]["enum"] == KEYS


def test_pullback_depth_is_cut_at_the_signal_candle_not_review_time(cfg):
    """Candles after the signal's confirmation candle (a new high, then a dip)
    must not change the depth the code-scored entry_zone rule reads."""
    ctx = T.ReviewContext(cfg, FakeExchange(), dict(TRADE))
    h1 = ctx.frames()["1h"]
    cut_ts = int(h1["timestamp"].iloc[-6].timestamp())
    at_signal = T.ReviewContext(cfg, FakeExchange(), dict(TRADE, candle_ts=cut_ts))
    from toolkit import reviewer as R
    expected = R.pullback_fib(h1[h1["timestamp"] <= h1["timestamp"].iloc[-6]].reset_index(drop=True), TRADE,
                              cfg.setup_geometry.leg_lookback_bars, cfg.setup_geometry.fib_impulse_bars)
    assert at_signal.pullback_fib() == expected
    assert expected is not None and ctx.pullback_fib()["pullback_depth"] != expected["pullback_depth"]
