import pytest

from shared.config import load_config, ConfigError

_BASE_YAML = """
universe:
  mode: top_volume
  limit: 30
  quote: USDT
  min_quote_volume_24h: 50000000
  include: []
  exclude: []
  static: []

timeframes:
  active: swing
  presets:
    swing: { htf: 4h, ltf: 1h, htf_bars: 400, ltf_bars: 500 }

method:
  active: trend-pullback
  max_candidates_per_run: 5

screener:
  require_htf_trend: true
  min_atr_pct: 0.8
  max_atr_pct: 8.0
  max_distance_to_ema_atr: 1.5
  ema_fast: 20
  ema_slow: 50

risk:
  min_rr: 1.5
  max_rr: 10.0
  max_price_drift_pct: 0.5
  max_price_drift_atr: 0.25
  require_sl_side_check: true
  atr_period: 14
  risk_per_trade_usd: 20

signals:
  dedupe_hours: 12
  max_active_per_symbol: 1
  max_active_total: 10
  expire_after_bars: 5

agent:
  model: claude-opus-5
  per_session_budget_usd: 0.40
  schedule_timezone: Asia/Ho_Chi_Minh
  schedule_offset_minutes: 2

service:
  base_url: https://signals.example.com
  binance_host: fapi.binance.com

sheets:
  enabled: false
  spreadsheet_id: ""
"""


def test_load_real_config_succeeds():
    cfg = load_config("config/config.yaml")
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    assert preset.htf == "4h"
    assert preset.ltf == "1h"
    assert (cfg.risk.min_rr, cfg.risk.min_rr_tp2) == (1.0, 2.0)


def test_unknown_active_preset_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("active: swing", "active: does-not-exist"))
    with pytest.raises(ConfigError, match="does-not-exist"):
        load_config(bad)


def test_min_rr_above_max_rr_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("min_rr: 1.5", "min_rr: 20.0"))
    with pytest.raises(ConfigError, match="min_rr"):
        load_config(bad)


def test_missing_skill_file_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("active: trend-pullback", "active: ghost-method"))
    with pytest.raises(ConfigError, match="ghost-method"):
        load_config(bad)


def test_real_method_loads_fine_from_a_non_standard_location(tmp_path):
    # Regression (final review, Important #14): test_missing_skill_file_raises
    # passed for the wrong reason — the skill-path resolution was anchored to
    # the *config file's own location* (two parents up), so a tmp_path config
    # could never find .claude/skills/ even for a method that genuinely
    # exists. This left the ghost-method test unable to distinguish a working
    # check from a broken one. The skill root must be anchored to the repo
    # itself (this module's location), not to wherever config.yaml was loaded
    # from, so this unmodified, real-method config must load without error.
    good = tmp_path / "config.yaml"
    good.write_text(_BASE_YAML)
    load_config(good)  # must not raise


def test_require_htf_trend_false_rejected(tmp_path):
    # Final review, Important #12: Phase 0's screener has no implemented
    # behavior for require_htf_trend=False (toolkit/screener.py always
    # requires a clear HTF trend) — load_config() must say so loudly
    # instead of silently accepting a flag that does nothing.
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("require_htf_trend: true", "require_htf_trend: false"))
    with pytest.raises(ConfigError, match="require_htf_trend"):
        load_config(bad)


def test_unsupported_universe_mode_rejected(tmp_path):
    # Final review, Important #12: only universe.mode: top_volume is
    # implemented (toolkit/binance_client.fetch_top_symbols); static/hybrid
    # are accepted by the schema and silently ignored.
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("mode: top_volume", "mode: static"))
    with pytest.raises(ConfigError, match="universe.mode"):
        load_config(bad)


def test_require_sl_side_check_false_rejected(tmp_path):
    # Final review, Important #12: service/validate.py always checks the
    # SL side regardless of this flag (correctly, for a guardrail) — the
    # config must not suggest the check is optional.
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("require_sl_side_check: true", "require_sl_side_check: false"))
    with pytest.raises(ConfigError, match="require_sl_side_check"):
        load_config(bad)


def test_sheets_max_rows_defaults_when_omitted(tmp_path):
    # _BASE_YAML không khai báo max_rows — YAML cũ (trước field này tồn
    # tại) không được phép crash khi load, phải có default hợp lý.
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(_BASE_YAML)
    cfg = load_config(cfg_path)
    assert cfg.sheets.max_rows == 500


def test_sheets_enabled_without_spreadsheet_id_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("sheets:\n  enabled: false", "sheets:\n  enabled: true"))
    with pytest.raises(ConfigError, match="spreadsheet_id"):
        load_config(bad)


def test_negative_risk_per_trade_usd_raises(tmp_path):
    # Final review (position-sizing plan), Important #2: a negative 1R-in-USD
    # makes every suggested_volume negative and meaningless, but previously
    # loaded silently — load_config must reject it loudly like min_rr/max_rr.
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("risk_per_trade_usd: 20", "risk_per_trade_usd: -20"))
    with pytest.raises(ConfigError, match="risk_per_trade_usd"):
        load_config(bad)


def test_nan_risk_per_trade_usd_raises(tmp_path):
    # Final review, Important #2: a NaN value previously loaded fine and only
    # crashed later, as an unhandled 500 from GET /signals (JSON can't encode
    # NaN) — must fail loudly at config load instead.
    bad = tmp_path / "config.yaml"
    bad.write_text(_BASE_YAML.replace("risk_per_trade_usd: 20", "risk_per_trade_usd: .nan"))
    with pytest.raises(ConfigError, match="risk_per_trade_usd"):
        load_config(bad)


def test_agent_config_has_no_effort_field():
    # agent.effort was Claude Managed Agents' extended-thinking-budget concept
    # — no equivalent exists across arbitrary OpenRouter models, so the field
    # is dropped rather than kept as dead config nothing implements.
    from shared.config import AgentConfig

    assert "effort" not in AgentConfig.model_fields


def test_non_positive_max_candidates_per_run_rejected():
    # Final review (local-run-screener plan), Minor #3: this is the first
    # code to ever read method.max_candidates_per_run (scripts/local_run.py
    # uses it to slice a candidate list) — a non-positive value either
    # silently truncates from the wrong end (candidates[:-1]) or produces a
    # misleading "no candidates found" (candidates[:0] == []). Must be
    # rejected at the pydantic model level, same bound pattern as other
    # fields in this file.
    from pydantic import ValidationError

    from shared.config import MethodConfig

    with pytest.raises(ValidationError):
        MethodConfig(active="trend-pullback", max_candidates_per_run=0)
    with pytest.raises(ValidationError):
        MethodConfig(active="trend-pullback", max_candidates_per_run=-1)


def test_tracker_timeframe_is_15m_in_real_config():
    cfg = load_config("config/config.yaml")
    assert cfg.signals.tracker_timeframe == "15m"



def test_agent_concurrency_and_timeout_fields_have_safe_defaults(tmp_path):
    # Older config.yaml files without these keys keep the old behavior:
    # sequential, and an explicit (not the SDK's 600 s) request timeout.
    from shared.config import AgentConfig

    agent = AgentConfig(model="m", per_session_budget_usd=0.4, schedule_timezone="UTC",
                        schedule_offset_minutes=2)
    assert agent.max_parallel == 1
    assert agent.request_timeout_seconds > 0 and agent.max_retries >= 0


def test_min_rr_tp2_must_sit_between_min_and_max_rr(tmp_path):
    for value in ("1.0", "10.0"):
        bad = tmp_path / "config.yaml"
        bad.write_text(_BASE_YAML.replace("min_rr: 1.5", f"min_rr: 1.5\n  min_rr_tp2: {value}"))
        with pytest.raises(ConfigError, match="min_rr_tp2"):
            load_config(bad)


def test_d1_zones_defaults():
    cfg = load_config()
    z = cfg.d1_zones
    assert (z.bars, z.swing, z.lookback_days) == (150, 3, 90)
    assert (z.below_tol_atr, z.above_tol_atr) == (0.3, 0.3)
    assert z.zone_types == ["lower_high", "broken_support", "ema50"]
    assert z.counter_trend == "any"


def test_method_d1_zone_check_is_off_in_real_config():
    # docs/research/d1-zone.md: the replay removed R in both methods -> fact + Telegram warning only
    cfg = load_config()
    assert cfg.resolve_method("breakout-volume").d1_zone_check is False
    assert cfg.resolve_method("trend-pullback").d1_zone_check is False


def test_real_trade_settings():
    cfg = load_config()
    assert cfg.real.enabled and (cfg.real.pending_hours, cfg.real.trail_notify_r) == (4, 0.25)
    assert (cfg.real.max_edit_distance_pct, cfg.real.max_tp_distance_pct) == (15, 50)
    assert {m.name: m.real_pending_hours for m in cfg.resolved_methods()} == {
        "trend-pullback": 4, "liquidity-sweep": 1, "breakout-volume": 1, "daily-breakout": 4,
        "wave-pullback": 4, "sweep-shift": 4}


def test_a_method_can_run_its_coins_one_after_the_other():
    cfg = load_config()
    assert cfg.resolve_method("wave-pullback").max_parallel == 1       # strongest zone first to the Desk
    assert cfg.resolve_method("trend-pullback").max_parallel == cfg.agent.max_parallel > 1
