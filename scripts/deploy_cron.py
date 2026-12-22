"""Agent cron lines and log files, from config (method.methods.<name>.cron).

deploy/provision.sh calls this, so adding a method needs no shell edit:

  uv run python -m scripts.deploy_cron lines --user ubuntu --app-dir /opt/app
  uv run python -m scripts.deploy_cron logs --app-dir /opt/app

One line per method with a `cron`: deploy/run_agent.sh --method <name>
(its own lock), appending to the method's log (ResolvedMethod.log_file).
Plus the Trade Reviewer (`reviewer.cron`): deploy/run_review.sh -> review.log,
and the trend-pullback watch notes (`trend_watch.cron`): deploy/run_watch.sh -> watch.log.
"""

from __future__ import annotations

import argparse
import shlex

from shared.config import AppConfig, load_config


REVIEW_LOG = "review.log"
WATCH_LOG = "watch.log"


def cron_lines(cfg: AppConfig, user: str, app_dir: str) -> list[str]:
    lines = [
        f"{m.cron} {user} {app_dir}/deploy/run_agent.sh --method {shlex.quote(m.name)} "
        f">> {app_dir}/{m.log_file} 2>&1"
        for m in cfg.resolved_methods()
        if m.cron
    ]
    if cfg.reviewer.cron:
        lines.append(f"{cfg.reviewer.cron} {user} {app_dir}/deploy/run_review.sh >> {app_dir}/{REVIEW_LOG} 2>&1")
    if cfg.trend_watch.cron:
        lines.append(f"{cfg.trend_watch.cron} {user} {app_dir}/deploy/run_watch.sh >> {app_dir}/{WATCH_LOG} 2>&1")
    return lines


def log_files(cfg: AppConfig, app_dir: str) -> list[str]:
    logs = [f"{app_dir}/{m.log_file}" for m in cfg.resolved_methods() if m.cron]
    if cfg.reviewer.cron:
        logs.append(f"{app_dir}/{REVIEW_LOG}")
    if cfg.trend_watch.cron:
        logs.append(f"{app_dir}/{WATCH_LOG}")
    return logs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["lines", "logs"])
    parser.add_argument("--user", default="ubuntu")
    parser.add_argument("--app-dir", required=True)
    args = parser.parse_args()
    cfg = load_config()
    out = cron_lines(cfg, args.user, args.app_dir) if args.what == "lines" else log_files(cfg, args.app_dir)
    print("\n".join(out) if args.what == "lines" else " ".join(out))


if __name__ == "__main__":
    main()
