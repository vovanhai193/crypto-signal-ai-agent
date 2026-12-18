"""toolkit/strategies.py: one registry decides what each method runs."""

import inspect

import pytest

from shared.config import ConfigError, load_config
from toolkit.strategies import STRATEGIES, _load, get_strategy


def test_every_configured_method_has_a_strategy():
    cfg = load_config("config/config.yaml")
    for name in cfg.method_names():
        assert get_strategy(name).name == name


def test_unknown_method_is_a_clear_config_error():
    with pytest.raises(ConfigError, match="toolkit/strategies.py"):
        get_strategy("no-such-method")


@pytest.mark.parametrize("strategy", list(STRATEGIES.values()), ids=list(STRATEGIES))
def test_strategy_functions_share_one_signature(strategy):
    # Callers pass these positionally/by keyword (Strategy.screen / build_snapshot).
    screen = inspect.signature(_load(strategy.screener))
    assert list(screen.parameters)[:2] == ["cfg", "method"]
    snap = inspect.signature(_load(strategy.snapshot))
    assert list(snap.parameters)[:5] == ["exchange", "symbol", "cfg", "method", "now"]


def test_screen_and_snapshot_receive_the_resolved_method(monkeypatch):
    cfg = load_config("config/config.yaml")
    method = cfg.resolve_method("liquidity-sweep")
    seen = []
    monkeypatch.setattr("toolkit.sweep.run_screener", lambda cfg, method: seen.append(("screen", method)) or [])
    monkeypatch.setattr("toolkit.sweep.build_snapshot",
                        lambda ex, sym, cfg, method, now=None: seen.append(("snap", method)) or {})
    s = get_strategy("liquidity-sweep")
    s.screen(cfg, method)
    s.build_snapshot(object(), "X", cfg, method)
    assert seen == [("screen", method), ("snap", method)]
