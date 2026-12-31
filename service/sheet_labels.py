"""The codes stored in the DB, in the words shown on the Google Sheet. A code
with no words here is shown as it is."""

from __future__ import annotations

SIDE = {"LONG": "🟢 LONG", "SHORT": "🔴 SHORT"}
STATUS = {"ACTIVE": "Đang mở", "CLOSED_WIN": "🏆 Thắng", "CLOSED_LOSS": "❌ Thua", "CLOSED_BE": "🤝 Hoà",
          "EXPIRED": "Hết giờ"}
REAL_STATUS = {"OPEN": "Đang mở", "PENDING": "Chờ khớp", "CANCELLED": "Đã huỷ", "SKIPPED": "Bỏ qua", "CLOSED": "Đã đóng"}
ENDED = {"STOP": "Chạm SL", "TP": "Chạm TP", "INVALIDATED": "Thoát sớm", "EXPIRED": "Hết giờ giữ", "USER": "Tự đóng"}
CANCELLED = {"TIMEOUT": "Quá giờ chờ khớp", "TP_BEFORE_FILL": "Chạm TP trước khi khớp", "USER": "Tự huỷ"}
FILLED = {"market": "Vào giá thị trường", "candle": "Giá chạm entry", "user": "Tự nhập"}
VERDICT = {"CONFIRM": "Ủng hộ", "CAUTION": "Thận trọng", "REJECT": "Phản đối", "FAILED": "Lỗi", "NONE": "Chưa có review"}
ZONE_LABEL = {"in_zone": "✓", "outside": "✗"}
PATTERN = {"engulfing": "Nhấn chìm", "engulfing_after_pause": "Nhấn chìm cách nến nghỉ", "morning_star": "Sao mai",
           "evening_star": "Sao hôm", "pinbar": "Pinbar", "hammer": "Búa", "shooting_star": "Sao băng",
           "dragonfly_doji": "Doji chuồn chuồn", "gravestone_doji": "Doji bia mộ", "piercing": "Xuyên thấu",
           "dark_cloud": "Mây đen"}
ZONE = {"order_block": "OB", "breaker": "Breaker", "ema50": "EMA50", "prior_high": "Đỉnh/đáy trước", "poc": "PoC",
        "fib_high": "Đỉnh/đáy cũ ở Fibo", "old_low": "Đáy/đỉnh cũ", "pool_day": "Đỉnh/đáy ngày trước",
        "pool_week": "Đỉnh/đáy tuần trước", "pool_swing": "Đỉnh/đáy H4", "pool_d1": "Đỉnh/đáy D1", "at_d1": "tới mức D1",
        "off_d1": "chưa tới mức D1", "after_pause": "có nến nghỉ"}
READ = {"enter_same": "Vào, cùng hướng lệnh", "enter_opposite": "Vào, ngược hướng lệnh",
        "aside_same": "Đứng ngoài, nghiêng cùng hướng", "aside_opposite": "Đứng ngoài, nghiêng ngược hướng"}
REGIME = {"trend_up": "Đang tăng", "trend_down": "Đang giảm", "range": "Đi ngang", "turning": "Đang chuyển hướng"}
RISK = {"against_htf": "Ngược xu hướng lớn", "chasing": "Đuổi giá", "weak_reaction": "Phản ứng yếu",
        "weak_volume": "Volume yếu", "stop_in_noise": "SL quá gần", "stop_sweepable": "SL dễ bị quét",
        "target_blocked": "Đường tới TP bị cản", "btc": "BTC", "none": "Không nêu"}
_WITH = {"with": "thuận", "against": "ngược", "mixed": "lẫn lộn"}
CONTEXT = {
    "mode": ("Chế độ", {"trend": "TREND", "sideway": "SIDEWAY"}),
    "activity": ("Volume", {"high": "cao", "low": "thấp", "normal": "thường", "unknown": "không rõ"}),
    "d1": ("D1", _WITH), "btc": ("BTC", _WITH), "market": ("Thị trường", _WITH), "strength": ("So với BTC", _WITH),
    "funding": ("Funding", {"normal": "thường", "pay": "phải trả", "receive": "được nhận"}),
    "oi": ("OI", {"flat": "đứng yên", "opened": "tăng", "closed": "giảm"}),
}
# Why a setup was not sent: shared/schemas.py::SkipReason and the error codes of service/validate.py.
WHY = {
    "rr_below_min": "RR quá thấp", "tp2_rr_below_min": "RR của TP2 quá thấp", "rr_above_max": "RR quá cao",
    "rr_mismatch": "RR tính sai", "sl_out_of_range": "SL quá gần/quá xa", "low_confidence": "Độ tin cậy thấp",
    "pullback_not_reached": "Chưa hồi tới vùng", "pullback_too_young": "Mới hồi vài nến",
    "no_order_block_touch": "Chưa chạm OB (luật cũ)", "no_ltf_reaction": "Chưa có phản ứng H1 (luật cũ)",
    "no_setup_zone": "Chưa về vùng vào", "shallow_pullback": "Hồi còn nông", "no_confirmation": "Chưa có nến xác nhận",
    "far_from_zone": "Giá đã rời vùng", "d1_zone": "Ở vùng cản D1", "weak_trend": "Xu hướng H4 yếu",
    "low_ob_score": "Điểm OB thấp (luật cũ)", "weak_reaction": "Phản ứng yếu (luật cũ)", "low_volume": "Volume thấp",
    "below_fast_ema": "Chưa qua EMA34 H4", "d1_adx_high": "ADX D1 quá cao",
    "volatility_out_of_band": "Biến động ngoài mức", "crowded_futures": "Quá đông một phía",
    "weak_sweep": "Volume nến quét thấp", "no_internal_fvg": "CHoCH không để lại FVG", "weekend": "Quét cuối tuần",
    "choch_too_fast": "CHoCH quá nhanh (luật cũ)", "closed_back_beyond_pool": "Đóng lại vượt pool",
    "weak_breakout_candle": "Nến phá yếu", "against_htf_trend": "Ngược xu hướng H4", "small_breakout": "Phá chưa đủ xa",
    "weak_breakout_volume": "Volume phá thấp", "low_pool_score": "Điểm pool thấp (luật cũ)",
    "entry_far_from_pool": "Entry xa pool (luật cũ)", "no_room_to_pool": "Pool đối diện quá gần (luật cũ)",
    "rejected_by_service": "Service từ chối", "method_shadow_mode": "Chiến lược chạy thử",
    "desk_same_time": "Nhiều lệnh cùng hướng một lúc", "desk_week_full": "Đủ số tín hiệu tuần",
    "repeat_not_better": "Không hơn lệnh đang mở", "repeat_too_soon": "Lặp lại quá sớm", "other": "Khác",
    "price_drift_exceeded": "Giá chạy khỏi entry", "duplicate_recent_signal": "Trùng tín hiệu gần đây",
    "max_active_per_symbol_exceeded": "Đủ lệnh mở của coin", "max_active_total_exceeded": "Đủ tổng lệnh mở",
    "max_active_method_exceeded": "Đủ lệnh mở của chiến lược", "invalid_sl_side": "SL sai phía",
    "invalid_take_profit_side": "TP sai phía", "take_profits_not_in_order": "TP sai thứ tự", "stale_candle": "Nến quá cũ hoặc chưa đóng", "invalid_invalidation_level": "Mức thoát sớm sai",
}


def say(words: dict, code) -> str:
    return "" if code is None else words.get(code, str(code))


def coin(symbol: str) -> str:
    """BTC/USDT:USDT -> BTC."""
    return symbol.split("/")[0]


def status(raw: str) -> str:
    """ "ACTIVE · TP1" -> "Đang mở · TP1"."""
    head, dot, stage = raw.partition(" · ")
    return say(STATUS, head) + dot + stage


def zone(zone_type: str | None) -> str:
    return " + ".join(say(ZONE, part) for part in zone_type.split("+")) if zone_type else ""


def context(facts: dict | None) -> str:
    """The labels of toolkit/context.py in one cell: "D1 thuận, BTC ngược"."""
    out = []
    for part, fact in (facts or {}).items():
        if fact:
            name, words = CONTEXT.get(part, (part, {}))
            out.append(f"{name} {say(words, fact['label'])}")
    return ", ".join(out)
