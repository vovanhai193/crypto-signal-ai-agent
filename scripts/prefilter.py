"""Drops a coin that fails a mandatory condition of its method before the model
is asked (docs/superpowers/specs/2026-12-24-prefilter-desk-design.md).

The conditions are the `checks` toolkit already puts in each snapshot, and the
SKILL already says a setup missing one is dropped: asking the model only cost
money. What code cannot judge (no facts, an unknown condition) goes to the
model as before.

For a coin that passes, `comparison` sets what code alone would do beside what
the model did, one JSON line per coin in the agent log (`SO SÁNH`), to tell
later whether the model adds anything there.
"""

from __future__ import annotations

from shared.schemas import SkipReason

MARKER = "SO SÁNH "


def _checks(snapshot: dict, strategy) -> dict | None:
    block = snapshot.get(strategy.facts)
    checks = block.get("checks") if isinstance(block, dict) else None
    return checks if isinstance(checks, dict) else None


def first_failure(snapshot: dict, strategy) -> tuple[str, SkipReason] | None:
    """The first mandatory condition that fails, in the SKILL's order, or None
    when all hold or code cannot tell."""
    checks, reasons = _checks(snapshot, strategy), dict(strategy.skip_reasons)
    if not checks or not reasons:
        return None
    if any(ok is None or (not ok and name not in reasons) for name, ok in checks.items()):
        return None
    return next(((name, SkipReason(reason)) for name, reason in reasons.items() if not checks.get(name, True)), None)


def shadow_payload(snapshot: dict, strategy, cfg, method, check: str, reason: SkipReason) -> dict | None:
    """POST /shadow-setups body for the dropped setup; None when it has no
    concrete entry, stop and target. No `model`: none was asked."""
    setup = strategy.computed_setup(snapshot, cfg)
    if setup is None:
        return None
    level, bounds = setup["invalidation_level"], sorted((setup["entry"], setup["stop_loss"]))
    return {
        "symbol": snapshot["symbol"], "method": method.name, "htf": method.preset.htf, "ltf": method.preset.ltf,
        **{k: setup[k] for k in ("direction", "entry", "stop_loss", "take_profits", "candle_ts", "confidence")},
        # Beyond the entry it would end the shadow on its first bar.
        "invalidation_level": level if level is not None and bounds[0] < level < bounds[1] else None,
        "quality_tier": "standard", "skip_reason": reason.value, "reasons": [f"Bộ lọc: `{check}` không đạt"],
        # Still worth a look by the method's own rules: the service sends this note.
        "watch_note": snapshot.get("watch_note") if reason.value in strategy.watch_reasons and setup["sl_in_range"] else None,
    }


def code_decision(snapshot: dict, strategy, cfg) -> dict:
    """What the method's written rules give without a model."""
    checks = _checks(snapshot, strategy)
    setup = strategy.computed_setup(snapshot, cfg) if checks and all(checks.values()) else None
    if setup is None:
        return {"decision": "NO_SETUP"}
    return {"decision": "SEND" if setup["sl_in_range"] else SkipReason.SL_OUT_OF_RANGE.value,
            **{k: setup[k] for k in ("entry", "stop_loss", "take_profits", "confidence")}}


def comparison(symbol: str, method: str, code: dict, calls: list[tuple[str, dict]]) -> dict:
    """`calls`: the tools the model called, in order, with their arguments."""
    sent = [args for name, args in calls if name == "emit_signal"]
    dropped = [args for name, args in calls if name == "record_shadow_setup"]
    if sent:
        ai = {"decision": "SEND"} | {k: sent[-1].get(k) for k in ("entry", "stop_loss", "take_profits", "confidence")}
    else:
        ai = {"decision": dropped[-1].get("skip_reason") if dropped else "NO_SETUP"}
    return {"symbol": symbol, "method": method, "code": code, "ai": ai}
