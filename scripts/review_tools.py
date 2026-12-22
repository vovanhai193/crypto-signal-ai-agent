"""Tools of the Trade Reviewer (scripts/trade_review.py) — thin wrappers over
toolkit/reviewer.py facts, bound to one trade. Read-only: no tool here can
send, store or change anything. Each tool catches its own failure and returns
{"error": ...}, same convention as scripts/agent_tools.py.

Facts are fetched once per review (ReviewContext caches them) so the Analyst
and the Critic argue over the same numbers.
"""

from __future__ import annotations

import pandas as pd

from shared.review_rubric import CRITERIA, KEYS
from toolkit import order_blocks as OB
from toolkit import reviewer as R

_TF_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
MAX_CANDLES = 150


def _fn(name: str, description: str, properties: dict | None = None, required: list | None = None) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or [],
                       "additionalProperties": False},
    }}


_SYMBOL = {"type": "string", "description": "vd BTC/USDT:USDT"}

REVIEW_TOOL_SCHEMAS = [
    _fn("get_mtf_view",
        "Đọc 1 coin trên các khung 1d/4h/1h/15m: EMA20/50/200 (khoảng cách theo ATR, độ dốc), RSI14, ATR và "
        "phân vị ATR, swing gần nhất + chuỗi HH/HL/LH/LL, lần phá cấu trúc gần nhất, vị trí trong range 50 nến, "
        "volume tương đối. Gọi được cho coin khác (vd BTC/USDT:USDT).",
        {"symbol": _SYMBOL}, ["symbol"]),
    _fn("get_key_levels",
        "Các vùng giá quan trọng của coin đang review (gom swing 1d/4h/1h, số lần chạm, khung) gần nhất phía trên/"
        "dưới giá, đỉnh/đáy ngày và tuần trước, và các mức M15 gần giá (`ltf_15m`)."),
    _fn("get_trade_geometry",
        "Lệnh đang review đo theo thị trường: SL và từng TP tính bằng ATR mỗi khung, các vùng giá nằm giữa entry "
        "và TP cuối (theo R), vùng giá nằm giữa entry–SL hoặc ngay sau SL, giá live so với entry (theo R)."),
    _fn("get_liquidity_map",
        "Đỉnh/đáy bằng nhau (pool stop chưa bị quét) trên 1h và 4h, và tường lệnh lớn nhất trong orderbook quanh giá."),
    _fn("get_derivatives",
        "Vị thế phái sinh của coin: funding (hiện tại, trung bình/max/min 3 ngày), OI thay đổi 1h/4h/24h, tỷ lệ "
        "long/short theo tài khoản và theo vị thế top trader, taker buy/sell (giờ gần nhất và 24h trước)."),
    _fn("get_market_context",
        "Bối cảnh chung: BTC và ETH trên 1d/4h, tương quan + beta của coin với BTC (1h, 7 ngày), sức mạnh tương đối "
        "24h/7d so với BTC, độ rộng thị trường (tỷ lệ perp USDT tăng 24h, trung vị)."),
    _fn("get_entry_setup",
        "Điểm vào của lệnh đang review: kiểu lệnh (vừa phá đỉnh/đáy range, vừa quét thanh khoản, hay đang hồi), các "
        "vùng cầu/cung (OB, breaker H4/H1) quanh entry kèm vị trí entry trong vùng, số lần giá đã vào vùng, nến và "
        "volume tạo vùng, mức giá cũ nằm trong vùng; và 3 nến H1 + 3 nến M15 gần nhất đọc theo hướng lệnh (thân, "
        "râu từ chối, vị trí đóng cửa, volume, nến nuốt)."),
    _fn("get_momentum_volume",
        "Momentum và volume: sóng đẩy theo hướng lệnh và sóng điều chỉnh sau nó trên H4 và H1 (độ lớn, số nến, tốc độ, "
        "volume, % hồi; sóng điều chỉnh tính tới điểm sâu nhất, nhịp bật lại sau đó tách riêng ở `bounce`), 2 sóng đẩy gần "
        "nhất so với nhau (`waves`: sóng sau yếu hơn sóng trước?), phân kỳ RSI; volume profile H1 7 ngày (POC, vùng giá trị, mật độ volume ở entry/SL/TP, "
        "đường tới TP đầu qua vùng volume mỏng hay dày)."),
    _fn("get_candles",
        "N nến đã đóng gần nhất (OHLCV) của 1 coin/khung, để tự đọc chi tiết.",
        {"symbol": _SYMBOL, "timeframe": {"type": "string", "enum": list(_TF_MINUTES)},
         "limit": {"type": "integer", "default": 60, "maximum": MAX_CANDLES}},
        ["symbol", "timeframe"]),
]

_BIAS = {"type": "string", "enum": ["bullish", "bearish", "neutral"]}

_CRITERION = {"type": "object", "additionalProperties": False, "required": ["score", "note"], "properties": {
    "score": {"type": "integer", "enum": [2, 1, 0, -1],
              "description": "2 tốt, 1 trung bình, 0 xấu, -1 = thiếu dữ liệu"},
    "note": {"type": "string", "description": "1 câu ngắn có số, tiếng Việt dễ hiểu, không lặp tên tiêu chí"}}}

ANALYST_SUBMIT_SCHEMA = _fn(
    "submit_analysis",
    "Nộp bảng chấm 10 tiêu chí của bạn (gọi đúng 1 lần, khi đã phân tích xong). Tiếng Việt dễ hiểu, có số.",
    {
        "timeframes": {"type": "array", "minItems": 4, "maxItems": 4, "items": {
            "type": "object", "additionalProperties": False, "required": ["tf", "bias", "note"],
            "properties": {"tf": {"type": "string", "enum": ["1d", "4h", "1h", "15m"]}, "bias": _BIAS,
                           "note": {"type": "string", "description": "1 câu: cấu trúc, vùng giá chính"}}}},
        "trade_type": {"type": "string", "enum": ["pullback", "breakout", "reversal", "other"],
                       "description": "kiểu lệnh đọc từ get_entry_setup: hồi về vùng / phá vỡ / đảo chiều sau quét"},
        "criteria": {"type": "object", "additionalProperties": False, "required": KEYS,
                     "properties": {k: dict(_CRITERION, description=f"{label}: {what}")
                                    for k, _, label, what in CRITERIA}},
        "thesis_for": {"type": "string", "description": "luận điểm mạnh nhất ủng hộ lệnh"},
        "thesis_against": {"type": "string", "description": "luận điểm mạnh nhất chống lệnh"},
    },
    ["timeframes", "trade_type", "criteria", "thesis_for", "thesis_against"],
)

CRITIC_SUBMIT_SCHEMA = _fn(
    "submit_review",
    "Nộp phản biện (gọi đúng 1 lần). Kết luận do code tính từ điểm; `conclusion` và `wait_condition` hiện trên "
    "Telegram.",
    {
        "adjustments": {"type": "array", "maxItems": 14, "items": {
            "type": "object", "additionalProperties": False, "required": ["key", "score", "note", "evidence"],
            "properties": {"key": {"type": "string", "enum": KEYS},
                           "score": {"type": "integer", "enum": [2, 1, 0, -1]},
                           "note": {"type": "string", "description": "câu thay cho note của Analyst"},
                           "evidence": {"type": "string", "description": "số liệu từ tool chứng minh điểm mới"}}},
            "description": "chỉ các tiêu chí bạn chấm lại, có bằng chứng; [] nếu đồng ý hết"},
        "conclusion": {"type": "string", "maxLength": 220,
                       "description": "1-2 câu kết luận cho trader: điểm mạnh và điểm yếu chính"},
        "wait_condition": {"type": "string", "maxLength": 100,
                           "description": "nếu nên chờ: điều cần chờ, vd 'nến H1 đóng trên 28.50'; không thì chuỗi rỗng"},
        "counter_scenario": {"type": "string", "description": "kịch bản mạnh nhất cho chiều ngược lại, và nó mạnh tới đâu"},
        "scanner_points": {"type": "array", "maxItems": 6, "items": {
            "type": "object", "additionalProperties": False, "required": ["point", "assessment", "note"],
            "properties": {"point": {"type": "string"},
                           "assessment": {"type": "string", "enum": ["valid", "weak", "wrong"]},
                           "note": {"type": "string"}}}},
        "analyst_disagreements": {"type": "string", "description": "chỗ Analyst sai/thiếu, hoặc 'không có'"},
    },
    ["adjustments", "conclusion", "wait_condition", "counter_scenario", "scanner_points", "analyst_disagreements"],
)


class ReviewContext:
    """Lazily fetched, cached facts for one trade."""

    def __init__(self, cfg, exchange, trade: dict):
        self.cfg, self.exchange, self.trade = cfg, exchange, trade
        self.symbol = trade["symbol"]
        self._cache: dict = {}

    def _get(self, key, build):
        if key not in self._cache:
            self._cache[key] = build()
        return self._cache[key]

    def frames(self, symbol: str | None = None):
        symbol = symbol or self.symbol
        rc = self.cfg.reviewer
        return self._get(("frames", symbol),
                         lambda: R.fetch_frames(self.exchange, symbol, rc.timeframes, rc.bars))

    def levels(self) -> dict:
        return self._get("levels", lambda: R.levels_facts(self.frames(), self.cfg))

    def pullback_fib(self) -> dict | None:
        """The pullback's depth as the scanner saw it: H1 cut at the signal's
        confirmation candle (`candle_ts`, epoch seconds of its open), not at
        review time — a new extreme or a deeper dip since would change it."""
        fr, g = self.frames(), self.cfg.setup_geometry

        def build():
            if "1h" not in fr:
                return None
            h1 = fr["1h"]
            ts = self.trade.get("candle_ts")
            if ts is not None:
                h1 = h1[h1["timestamp"] <= pd.Timestamp(int(ts), unit="s", tz="UTC")].reset_index(drop=True)
            return R.pullback_fib(h1, self.trade, g.leg_lookback_bars, g.fib_impulse_bars) if len(h1) else None

        return self._get("pullback_fib", build)

    def atrs(self) -> dict:
        return {tf: float(R.atr_series(df, R.ATR_PERIOD).iloc[-1]) for tf, df in self.frames().items()}


def _safe(fn):
    def wrapped(**kwargs):
        try:
            return fn(**kwargs)
        except Exception as exc:  # noqa: BLE001 — a tool never raises into the loop
            return {"error": f"{type(exc).__name__}: {exc}"}
    return wrapped


def make_review_tool_fns(ctx: ReviewContext) -> dict:
    """Callables keyed by tool name; parameter names are exactly the schema's."""
    cfg, ex, rc = ctx.cfg, ctx.exchange, ctx.cfg.reviewer

    def get_mtf_view(symbol: str):
        return {"symbol": symbol, "timeframes": R.mtf_facts(ctx.frames(symbol), rc.swing)}

    def get_key_levels():
        return ctx.levels()

    def get_trade_geometry():
        return R.trade_geometry(ctx.trade, ctx.atrs(), ctx.levels(), R.live_price(ex, ctx.symbol))

    def get_liquidity_map():
        fr = ctx.frames()
        out = {f"equal_levels_{tf}": R.equal_levels(fr[tf], rc.swing, rc.equal_tol_atr)
               for tf in ("4h", "1h") if tf in fr}
        try:
            out["orderbook"] = R.orderbook_walls(ex.fetch_order_book(ctx.symbol, limit=500), rc.orderbook_band_pct)
        except Exception as exc:
            out["orderbook"] = {"error": str(exc)}
        return out

    def get_derivatives():
        return ctx._get("derivatives", lambda: R.derivatives_facts(ex, ctx.symbol))

    def get_market_context():
        return ctx._get("context", lambda: R.market_context_facts(ex, ctx.symbol, cfg))

    def get_entry_setup():
        def build():
            fr = ctx.frames()
            zone_frames = {tf: fr[tf] for tf in rc.zone_timeframes if tf in fr}
            # Same validity as the scanner's blocks (the reviewer has no pullback, so no leave rule).
            rules = OB.BlockRules.from_config(cfg.setup_geometry, R.ATR_PERIOD)
            out = {"zones": R.entry_zones(zone_frames, ctx.trade, rc.zone_break_bars, rc.zone_max_dist_atr,
                                          ctx.levels(), rules=rules)}
            if "1h" in fr:
                out["trade_type"] = R.trade_type_facts(fr["1h"], ctx.trade["direction"], breakout=cfg.breakout)
                out["pullback_fib"] = ctx.pullback_fib()
            out["reaction"] = {tf: R.reaction_facts(fr[tf], ctx.trade["direction"]) for tf in ("1h", "15m") if tf in fr}
            return out
        return ctx._get("entry_setup", build)

    def get_momentum_volume():
        def build():
            fr = ctx.frames()
            out = {"momentum": {tf: R.momentum_facts(fr[tf], ctx.trade["direction"], rc.momentum_lookback,
                                                  rc.swing, rc.momentum_min_wave_atr)
                                for tf in ("4h", "1h") if tf in fr}}
            if "1h" in fr:
                out["volume_profile_1h"] = R.volume_profile(fr["1h"].iloc[-rc.volume_profile_bars:], ctx.trade,
                                                            rc.volume_profile_bins)
            return out
        return ctx._get("momentum_volume", build)

    def get_candles(symbol: str, timeframe: str, limit: int = 60):
        from toolkit.binance_client import fetch_ohlcv

        if timeframe not in _TF_MINUTES:
            return {"error": f"timeframe phải là một trong {list(_TF_MINUTES)}"}
        df = fetch_ohlcv(ex, symbol, timeframe, max(1, min(int(limit), MAX_CANDLES)))
        df = df.assign(timestamp=df["timestamp"].apply(lambda t: t.isoformat()))
        return {"symbol": symbol, "timeframe": timeframe, "candles": df.to_dict(orient="records")}

    fns = {
        "get_mtf_view": get_mtf_view, "get_key_levels": get_key_levels,
        "get_trade_geometry": get_trade_geometry, "get_liquidity_map": get_liquidity_map,
        "get_derivatives": get_derivatives, "get_market_context": get_market_context,
        "get_entry_setup": get_entry_setup, "get_momentum_volume": get_momentum_volume,
        "get_candles": get_candles,
    }
    return {name: _safe(fn) for name, fn in fns.items()}
