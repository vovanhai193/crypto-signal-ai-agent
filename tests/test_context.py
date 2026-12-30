"""toolkit/context.py: the "Bối cảnh" lines. Each part is labelled from the
trade's side, and one Binance does not answer for never costs the signal."""

import json

import pandas as pd
import pytest

from shared.config import load_config
from toolkit import context as C
from toolkit import scorecard

CFG = load_config()
COIN = "STRK/USDT:USDT"


def _bars(closes, freq="1D"):
    c = pd.Series(closes, dtype=float)
    return pd.DataFrame({"timestamp": pd.date_range("2026-01-01", periods=len(c), freq=freq, tz="UTC"),
                         "open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1.0})


RISING, FALLING = _bars(range(100, 250)), _bars(range(250, 100, -1))


@pytest.mark.parametrize("direction, up_label, down_label", [("LONG", "with", "against"), ("SHORT", "against", "with")])
def test_every_part_is_seen_from_the_trades_side(direction, up_label, down_label):
    assert C.d1_context(RISING, direction, 249, CFG)["label"] == up_label
    assert C.d1_context(FALLING, direction, 101, CFG)["label"] == down_label
    assert C.btc_context(RISING, direction, CFG) == {"label": up_label, "up": True}
    moves = {f"C{i}": 1.0 if i < 7 else -1.0 for i in range(10)}
    assert C.market_context(moves, direction, CFG) == {"label": up_label, "up_share": 0.7}
    assert C.market_context({"A": 1.0, "B": -1.0}, direction, CFG)["label"] == "mixed"


def test_too_little_data_is_none_not_a_guess():
    assert C.d1_context(None, "LONG", 1, CFG) is None and C.d1_context(RISING.head(49), "LONG", 1, CFG) is None
    assert C.btc_context(None, "LONG", CFG) is None and C.btc_context(RISING.head(88), "LONG", CFG) is None
    assert C.market_context({}, "LONG", CFG) is None
    assert C.funding_context(None, 8, "LONG", CFG) is None and C.oi_context(None, 1.0, CFG) is None


def test_funding_is_compared_as_a_yearly_rate():
    # 0.01% every 8h = 11%/year; the same rate every hour = 88%/year
    assert C.funding_context(0.0001, 8, "LONG", CFG) == {"label": "normal", "rate": 0.0001, "hours": 8, "apr": 11.0}
    assert C.funding_context(0.0001, 1, "LONG", CFG)["label"] == "pay"
    assert C.funding_context(0.0001, 1, "SHORT", CFG)["label"] == "receive"
    assert C.funding_context(-0.0004, 8, "SHORT", CFG)["label"] == "pay"
    assert C.funding_context(-0.0004, 8, "LONG", CFG)["label"] == "receive"


def test_24h_volume_is_compared_with_the_closed_days_before():
    days = RISING.assign(volume=1e6 / RISING["close"])
    seen = lambda volume, d1=days: C.activity_context({"percentage": -0.614, "quoteVolume": volume}, d1, CFG)
    assert seen(1e6) == {"label": "normal", "change_24h": -0.61, "volume_24h": 1e6, "vs_usual": 1.0, "days": 20}
    assert [seen(v)["label"] for v in (0.7e6, 1.5e6)] == ["low", "high"]
    assert seen(1e6, days.head(19))["vs_usual"] is None and seen(1e6, None)["label"] == "unknown"
    assert C.activity_context(None, days, CFG) is None and C.activity_context({"percentage": 1.0}, days, CFG) is None
    assert [scorecard._usd(x) for x in (45.3e6, 999.9e6, 12.34e9)] == ["$45 triệu", "$1.0 tỷ", "$12.3 tỷ"]


def test_open_interest_says_new_or_closed_contracts():
    assert [C.oi_context(x, 1.0, CFG)["label"] for x in (3.1, -2.5, 0.4)] == ["opened", "closed", "flat"]


def test_the_market_is_the_coins_traded_most_of_the_universes_kind():
    cfg = CFG.model_copy(deep=True)
    cfg.context.market_coins = 2
    tick = lambda pct, vol: {"percentage": pct, "quoteVolume": vol}
    tickers = {"A/USDT:USDT": tick(1, 9), "B/USDT:USDT": tick(-1, 5), "C/USDT:USDT": tick(1, 1), "GOLD/USDT:USDT": tick(1, 99),
               "A/USDC:USDC": tick(1, 50)}
    markets = {s: {"info": {"underlyingType": "COMMODITY" if s.startswith("GOLD") else "COIN"}} for s in tickers}
    assert C.market_moves(tickers, markets, cfg) == {"A/USDT:USDT": 1.0, "B/USDT:USDT": -1.0}


class _Exchange:
    markets = {s: {"info": {"underlyingType": "COIN"}} for s in (C.BTC, COIN)}

    def __init__(self, broken=False):
        self.broken, self.calls = broken, 0

    def _answer(self, value):
        self.calls += 1
        if self.broken:
            raise ConnectionError("down")
        return value

    def fetch_tickers(self):
        return self._answer({C.BTC: {"percentage": 1.2, "quoteVolume": 9}, COIN: {"percentage": 5.7, "quoteVolume": 269e6}})

    def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
        return self._answer([[int(r.timestamp.timestamp() * 1000), r.open, r.high, r.low, r.close, 150e6 / r.close] for r in RISING.itertuples()])

    def fetch_funding_rate(self, symbol):
        return self._answer({"fundingRate": 0.0004})

    def market(self, symbol):
        return {"id": "STRKUSDT"}

    def fapiPublicGetFundingInfo(self):
        return self._answer([{"symbol": "STRKUSDT", "fundingIntervalHours": 4}])

    def fetch_open_interest_history(self, symbol, timeframe, limit):
        return self._answer([{"openInterestAmount": x} for x in (100, 100, 101, 102, 103.1)])


@pytest.fixture(autouse=True)
def _forget_the_market():
    C._market.clear()
    yield
    C._market.clear()


H1 = _bars([100, 100, 100, 100, 101], "1h")


def test_read_context_and_its_lines():
    facts = C.read_context(_Exchange(), COIN, "LONG", 102.0, H1, CFG)
    json.dumps(facts)
    assert {k: v["label"] for k, v in facts.items()} == {
        "activity": "high", "d1": "with", "btc": "with", "market": "with", "strength": "with", "funding": "pay", "oi": "opened"}
    assert scorecard.context(facts, "LONG").split("\n") == [
        "➖ Coin 24h +5.7%, volume $269 triệu (1.8× trung bình 20 ngày)",
        "✅ D1 tăng, cùng chiều lệnh",
        "✅ BTC tăng trên H4, 24h +1.2%",
        "✅ Thị trường: 100% coin tăng trong 24h",
        "✅ Mạnh hơn BTC 4.5% (24h)",
        "⚠️ Funding +0.040%/4h (APR +88%), lệch mạnh, lệnh này phải trả",
        "➖ OI 4h +3.1%, giá tăng: có lệnh mới đẩy giá lên",
    ]
    short = scorecard.context(C.read_context(_Exchange(), COIN, "SHORT", 102.0, H1, CFG), "SHORT")
    assert "⚠️ D1 tăng, ngược chiều lệnh" in short and "➖ BTC tăng" in short and "được nhận" in short


def test_oi_lines_say_who_closed():
    facts = dict(activity=None, d1=None, btc=None, market=None, strength=None, funding=None)
    line = lambda oi, price: scorecard.context({**facts, "oi": C.oi_context(oi, price, CFG)}, "LONG").split("\n")[-1]
    assert line(-2.5, 1.0) == "➖ OI 4h −2.5%, giá tăng: chủ yếu do short đóng lệnh"
    assert line(-2.5, -1.0) == "➖ OI 4h −2.5%, giá giảm: chủ yếu do long đóng lệnh"
    assert line(0.4, 1.0) == "➖ OI 4h +0.4%, gần như không đổi"


def test_a_change_that_rounds_to_zero_has_no_sign():
    assert [scorecard._signed(x) for x in (-0.004, 0.04, -0.06)] == ["0.0", "0.0", "−0.1"]


def test_binance_down_leaves_the_parts_empty_and_is_not_remembered():
    facts = C.read_context(_Exchange(broken=True), COIN, "LONG", 102.0, H1, CFG)
    assert set(facts.values()) == {None}
    assert scorecard.context(facts, "LONG").count("không") == 5   # volume, D1, BTC, funding, OI say so
    assert C.read_context(_Exchange(), COIN, "LONG", 102.0, H1, CFG)["btc"] is not None


def test_the_market_is_read_once_for_a_run():
    ex = _Exchange()
    C.read_context(ex, COIN, "LONG", 102.0, H1, CFG)
    first = ex.calls
    C.read_context(ex, COIN, "LONG", 102.0, H1, CFG)
    assert ex.calls - first == first - 2      # neither the tickers nor BTC again


def test_unusable_data_gives_no_context_at_all():
    ex = _Exchange()
    ex.fetch_tickers = lambda: {C.BTC: {"percentage": "x"}, COIN: {"percentage": 1.0}}
    assert C.read_context(ex, COIN, "LONG", 102.0, H1, CFG) is None
