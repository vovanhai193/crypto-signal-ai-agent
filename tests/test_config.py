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
  require_sl_side_check: true
  atr_period: 14
  account_balance: 1000
  risk_per_trade_pct: 1.0

signals:
  dedupe_hours: 12
  max_active_per_symbol: 1
  max_active_total: 10
  expire_after_bars: 5

news:
  enabled: true
  only_for_candidates: true
  allowed_domains: [coindesk.com]

agent:
  model: claude-opus-5
  effort: high
  per_session_budget_usd: 0.40
  schedule_timezone: Asia/Ho_Chi_Minh
  schedule_offset_minutes: 2

service:
  base_url: https://signals.example.com
  binance_host: fapi.binance.com
"""


def test_load_real_config_succeeds():
    cfg = load_config("config/config.yaml")
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    assert preset.htf == "4h"
    assert preset.ltf == "1h"
    assert cfg.risk.min_rr == 1.5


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
