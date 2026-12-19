"""Tools of the Trade Reviewer (scripts/trade_review.py) — thin wrappers over
toolkit/reviewer.py facts, bound to one trade. Read-only: no tool here can
send, store or change anything. Each tool catches its own failure and returns
{"error": ...}, same convention as scripts/agent_tools.py.

Facts are fetched once per review (ReviewContext caches them) so the Analyst
and the Critic argue over the same numbers.
"""

from __future__ import annotations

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
        "dưới giá, cùng đỉnh/đáy ngày và tuần trước."),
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
    _fn("get_setup_odds",
        "Xác suất chạm TP1 trước SL trong thời hạn của lệnh, bằng bootstrap nến 15m của chính coin (giả định tương "
        "lai giống quá khứ gần — không phải dự báo), kèm winrate hoà vốn theo RR."),
    _fn("get_candles",
        "N nến đã đóng gần nhất (OHLCV) của 1 coin/khung, để tự đọc chi tiết.",
        {"symbol": _SYMBOL, "timeframe": {"type": "string", "enum": list(_TF_MINUTES)},
         "limit": {"type": "integer", "default": 60, "maximum": MAX_CANDLES}},
        ["symbol", "timeframe"]),
]

_BIAS = {"type": "string", "enum": ["bullish", "bearish", "neutral"]}

ANALYST_SUBMIT_SCHEMA = _fn(
    "submit_analysis",
    "Nộp bản phân tích độc lập của bạn (gọi đúng 1 lần, khi đã phân tích xong). Viết tiếng Việt, ngắn gọn, có số.",
    {
        "timeframes": {"type": "array", "minItems": 4, "maxItems": 4, "items": {
            "type": "object", "additionalProperties": False, "required": ["tf", "bias", "note"],
            "properties": {"tf": {"type": "string", "enum": ["1d", "4h", "1h", "15m"]}, "bias": _BIAS,
                           "note": {"type": "string", "description": "1-2 câu: cấu trúc, vùng giá chính"}}}},
        "structure": {"type": "string", "description": "góc nhìn 1: các khung đồng thuận hay mâu thuẫn"},
        "liquidity": {"type": "string", "description": "góc nhìn 2: SL có nằm chỗ dễ bị quét, cản trên đường tới TP"},
        "derivatives": {"type": "string", "description": "góc nhìn 3: phe nào đông, có rủi ro squeeze"},
        "market_context": {"type": "string", "description": "góc nhìn 4: BTC/thị trường thuận hay ngược"},
        "geometry": {"type": "string", "description": "góc nhìn 5: SL so với nhiễu, TP so với biên độ, odds so với RR"},
        "thesis_for": {"type": "string", "description": "luận điểm mạnh nhất ủng hộ lệnh"},
        "thesis_against": {"type": "string", "description": "luận điểm mạnh nhất chống lệnh"},
        "stance": {"type": "string", "enum": ["SUPPORT", "NEUTRAL", "OPPOSE"]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "invalidation_price": {"type": "number", "description": "giá mà nếu nến đóng qua thì nhận định ủng hộ hết giá trị"},
        "needs_to_see": {"type": "string", "description": "điều cần thấy thêm để tự tin hơn"},
    },
    ["timeframes", "structure", "liquidity", "derivatives", "market_context", "geometry", "thesis_for",
     "thesis_against", "stance", "confidence", "invalidation_price", "needs_to_see"],
)

CRITIC_SUBMIT_SCHEMA = _fn(
    "submit_review",
    "Nộp phán quyết cuối (gọi đúng 1 lần). Tiếng Việt dễ hiểu, ngắn, có số; `action`, `action_condition` và "
    "`why` sẽ hiện trên Telegram.",
    {
        "verdict": {"type": "string", "enum": ["CONFIRM", "CAUTION", "REJECT"]},
        "action": {"type": "string", "enum": ["ENTER", "WAIT", "SKIP"],
                   "description": "gợi ý cho trader: ENTER = có thể vào như tín hiệu, WAIT = chờ điều kiện, SKIP = bỏ qua"},
        "action_condition": {"type": "string", "maxLength": 100,
                             "description": "WAIT: điều cần chờ, vd 'nến H1 đóng trên 28.50'; ENTER/SKIP: chuỗi rỗng"},
        "why": {"type": "array", "minItems": 1, "maxItems": 3, "items": {"type": "string", "maxLength": 120},
                "description": "1-3 ý ngắn vì sao, chỉ điều tin tín hiệu chưa nói"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "summary": {"type": "string", "maxLength": 400, "description": "2-3 câu tóm tắt (lưu lại, không hiện trên Telegram)"},
        "main_risk": {"type": "string", "maxLength": 200},
        "counter_scenario": {"type": "string", "description": "kịch bản mạnh nhất cho chiều ngược lại, và nó mạnh tới đâu"},
        "scanner_points": {"type": "array", "maxItems": 6, "items": {
            "type": "object", "additionalProperties": False, "required": ["point", "assessment", "note"],
            "properties": {"point": {"type": "string"},
                           "assessment": {"type": "string", "enum": ["valid", "weak", "wrong"]},
                           "note": {"type": "string"}}}},
        "analyst_disagreements": {"type": "string", "description": "chỗ Analyst sai/thiếu, hoặc 'không có'"},
        "invalidation_price": {"type": "number"},
        "watch_for": {"type": "string", "maxLength": 200, "description": "điều trader nên theo dõi sau khi vào lệnh"},
    },
    ["verdict", "action", "action_condition", "why", "confidence", "summary", "main_risk", "counter_scenario", "scanner_points",
     "analyst_disagreements", "invalidation_price", "watch_for"],
)


def horizon_bars_15m(cfg, method_name: str | None) -> int:
    """The trade's lifetime (method expire_after_bars × its LTF) in 15m bars;
    24h when the method is unknown."""
    try:
        m = cfg.resolve_method(method_name)
        return max(1, m.expire_after_bars * _TF_MINUTES[m.preset.ltf] // 15)
    except Exception:
        return 96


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

    def get_setup_odds():
        from toolkit.binance_client import fetch_ohlcv

        def build():
            m15 = fetch_ohlcv(ex, ctx.symbol, "15m", rc.odds_history_bars)
            return R.setup_odds(m15, ctx.trade, horizon_bars_15m(cfg, ctx.trade.get("method")),
                                rc.odds_paths, rc.odds_block_bars, seed=0)
        return ctx._get("odds", build)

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
        "get_setup_odds": get_setup_odds, "get_candles": get_candles,
    }
    return {name: _safe(fn) for name, fn in fns.items()}
