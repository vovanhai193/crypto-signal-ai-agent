"""scripts/deploy_cron.py: the agent cron lines come from config."""

from shared.config import load_config
from scripts.deploy_cron import cron_lines, log_files


def test_one_cron_line_per_method_with_its_own_log():
    cfg = load_config("config/config.yaml")
    lines = cron_lines(cfg, "ubuntu", "/app")
    assert lines == [
        "2 * * * * ubuntu /app/deploy/run_agent.sh --method trend-pullback >> /app/agent_run.log 2>&1",
        "1,16,31,46 * * * * ubuntu /app/deploy/run_agent.sh --method liquidity-sweep "
        ">> /app/agent_liquidity-sweep.log 2>&1",
        "4 * * * * ubuntu /app/deploy/run_agent.sh --method breakout-volume >> /app/agent_breakout-volume.log 2>&1",
        "8 0 * * * ubuntu /app/deploy/run_agent.sh --method daily-breakout >> /app/agent_daily-breakout.log 2>&1",
        "3 * * * * ubuntu /app/deploy/run_agent.sh --method wave-pullback >> /app/agent_wave-pullback.log 2>&1",
        "5 * * * * ubuntu /app/deploy/run_agent.sh --method sweep-shift >> /app/agent_sweep-shift.log 2>&1",
        "*/5 * * * * ubuntu /app/deploy/run_review.sh >> /app/review.log 2>&1",
        "6 * * * * ubuntu /app/deploy/run_watch.sh >> /app/watch.log 2>&1",
    ]
    assert log_files(cfg, "/app") == ["/app/agent_run.log", "/app/agent_liquidity-sweep.log",
                                      "/app/agent_breakout-volume.log", "/app/agent_daily-breakout.log",
                                      "/app/agent_wave-pullback.log", "/app/agent_sweep-shift.log",
                                      "/app/review.log", "/app/watch.log"]


def test_a_method_without_cron_gets_no_line():
    cfg = load_config("config/config.yaml").model_copy(deep=True)
    cfg.method.methods["liquidity-sweep"].cron = None
    cfg.reviewer.cron = None
    cfg.trend_watch.cron = None
    names = [line.split("--method ")[1].split()[0] for line in cron_lines(cfg, "u", "/a")]
    assert names == ["trend-pullback", "breakout-volume", "daily-breakout", "wave-pullback", "sweep-shift"]
    assert log_files(cfg, "/a") == ["/a/agent_run.log", "/a/agent_breakout-volume.log", "/a/agent_daily-breakout.log",
                                   "/a/agent_wave-pullback.log", "/a/agent_sweep-shift.log"]
