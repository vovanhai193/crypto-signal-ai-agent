"""Health / monitoring report — run by cron on the VPS host every few hours.

Checks the service (health endpoint, container), the host (disk, memory,
swap, load), the two cron jobs (agent + tracker freshness and errors from
their logs), agent activity over the window (from GET /agent-runs) and the
OpenRouter key/credits, then sends one Telegram report.

Read-only: it never restarts, prunes or edits anything. The evaluate_*
functions are pure (numbers in, Check out) and unit-tested; the gather_*
functions are thin I/O glue. Thresholds live in config.yaml `monitor`.

    uv run python -m scripts.monitor            # gather, print, send Telegram
    uv run python -m scripts.monitor --dry-run  # print only
"""

from __future__ import annotations

import gzip
import html
import os
import re
import shutil
import subprocess
import sys
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

_REPO_ROOT = Path(__file__).resolve().parent.parent
_LEVELS = {"ok": 0, "warn": 1, "fail": 2}
_ICON = {"ok": "✅", "warn": "⚠️", "fail": "❌"}
_RUN_START = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z bắt đầu lượt agent", re.M)
_RUN_SKIPPED = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z bỏ qua: lượt agent trước", re.M)
# Line-start markers scripts/local_run.py prints for real failures. Not bare
# "429"/"Error": prices like 4.1429 and tool payloads matched those.
_AGENT_ERROR = re.compile(
    r"^(?:\d{4}-\d\d-\d\dT[\d:]+Z )?(?:Traceback|LỖI|CẢNH BÁO: không ghi được|CẢNH BÁO: SIGNAL_API_TOKEN|CẢNH BÁO: đồng bộ Google Sheet"
    r"|Không kiểm tra được quota|Hết quota)",
    re.M,
)


@dataclass(frozen=True)
class Check:
    name: str
    level: str  # ok | warn | fail
    detail: str
    brief: str = ""  # Telegram's wording: replaces a problem's detail; for a check that is ok, added to the summary line


def _worst(levels) -> str:
    return max(levels, key=_LEVELS.__getitem__, default="ok")


# --- pure evaluators -----------------------------------------------------------

def evaluate_service(health: dict | None, error: str | None) -> Check:
    if health is not None and health.get("status") == "ok":
        return Check("Service", "ok", "/health ok")
    return Check("Service", "fail", f"/health lỗi: {error or health}")


def evaluate_container(state: str | None, restart_count: int | None, started_at: str | None) -> Check:
    if state is None:
        return Check("Container", "fail", "không tìm thấy container app")
    detail = f"{state}, restart {restart_count}, chạy từ {started_at}"
    if state != "running":
        return Check("Container", "fail", detail)
    return Check("Container", "warn" if restart_count else "ok", detail)


def evaluate_host(disk_used_pct: float, disk_free_gb: float, mem_available_mb: float | None,
                  swap_used_mb: float | None, load15: float | None, cpus: int, cfg) -> list[Check]:
    if disk_used_pct >= cfg.disk_fail_pct:
        disk_level = "fail"
    elif disk_used_pct >= cfg.disk_warn_pct:
        disk_level = "warn"
    else:
        disk_level = "ok"
    checks = [Check("Ổ đĩa", disk_level, f"{disk_used_pct:.0f}% đã dùng, còn {disk_free_gb:.1f}GB")]
    if mem_available_mb is not None:
        mem_level = "warn" if mem_available_mb < cfg.min_mem_available_mb else "ok"
        swap = f", swap dùng {swap_used_mb:.0f}MB" if swap_used_mb is not None else ""
        checks.append(Check("RAM", mem_level, f"còn {mem_available_mb:.0f}MB{swap}"))
    if load15 is not None:
        per_cpu = load15 / max(cpus, 1)
        checks.append(Check("CPU", "warn" if per_cpu > cfg.max_load_per_cpu else "ok",
                            f"load 15' {load15:.2f} / {cpus} CPU"))
    return checks


_DUE_GRACE_MINUTES = 5


def agent_stale_minutes(cron: str, cfg, now: datetime) -> float:
    """How old a method's last run may be. The config value is for crons that
    run every hour; one at fixed hours (every day) is held to its last due time."""
    minutes, hours = cron.split()[:2]
    if not all(part.isdigit() for part in f"{minutes},{hours}".split(",")):
        return cfg.agent_stale_minutes
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    due = [midnight + timedelta(days=d, hours=int(h), minutes=int(m))
           for d in (-1, 0) for h in hours.split(",") for m in minutes.split(",")]
    grace = timedelta(minutes=_DUE_GRACE_MINUTES)   # a run just due may not have written its line yet
    return (now - max(t for t in due if t + grace <= now) + grace).total_seconds() / 60


def evaluate_agent_log(text: str, now: datetime, window: timedelta, cfg, name: str = "Agent cron",
                       stale_minutes: float | None = None) -> Check:
    """Freshness + errors of the agent cron, from agent_run.log. Only run
    start/skip lines carry timestamps, so errors are counted in the sections
    of runs that started inside the window."""
    starts = [(m.start(), datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc))
              for m in _RUN_START.finditer(text)]
    if not starts:
        return Check(name, "fail", "log agent chưa có lượt nào")
    last_age = now - starts[-1][1]
    since = now - window
    in_window = [(pos, ts) for pos, ts in starts if ts >= since]
    errors = len(_AGENT_ERROR.findall(text[in_window[0][0]:])) if in_window else 0
    skipped = sum(1 for m in _RUN_SKIPPED.finditer(text)
                  if datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc) >= since)
    detail = (f"{len(in_window)} lượt trong {window.total_seconds() / 3600:g}h, "
              f"lượt cuối cách {int(last_age.total_seconds() // 60)}'")
    if skipped:
        detail += f", {skipped} lượt bị bỏ vì chồng lượt"
    if errors:
        detail += f", {errors} dòng lỗi"
    if last_age > timedelta(minutes=stale_minutes or cfg.agent_stale_minutes):
        return Check(name, "fail", detail)
    return Check(name, "warn" if errors or skipped else "ok", detail)


_TRACKER_DATED_ERROR = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\S* \+00:00 \| (?:ERROR|CRITICAL)", re.M)
_TRACKER_RUN_DONE = re.compile(r"^closed \d+ signal\(s\)", re.M)
_TRACKER_INTERVAL = timedelta(minutes=5)  # the */5 cron in deploy/provision.sh


def _tracker_has_recent_error(tail: str, now: datetime, window: timedelta) -> bool:
    """An error inside the window. The log is so terse that its tail spans many
    hours, so an old error must not keep alerting. Logged errors carry a UTC
    timestamp; a Traceback does not, so its age is judged by how many runs
    have completed since."""
    since = now - window
    if any(datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc) >= since
           for m in _TRACKER_DATED_ERROR.finditer(tail)):
        return True
    last = tail.rfind("Traceback")
    return last >= 0 and len(_TRACKER_RUN_DONE.findall(tail[last:])) * _TRACKER_INTERVAL < window


def evaluate_tracker_log(mtime: datetime | None, tail: str, now: datetime, window: timedelta, cfg) -> Check:
    if mtime is None:
        return Check("Tracker cron", "fail", "chưa có tracker.log")
    age_min = int((now - mtime).total_seconds() // 60)
    detail = f"ghi log cách {age_min}'"
    if age_min > cfg.tracker_stale_minutes:
        return Check("Tracker cron", "fail", detail)
    if _tracker_has_recent_error(tail, now, window):
        return Check("Tracker cron", "warn", detail + f", có lỗi trong {window.total_seconds() / 3600:g}h qua")
    return Check("Tracker cron", "ok", detail)


_SHEET_RUN = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)Z sheet sync (ok|failed)", re.M)


def evaluate_sheet_log(text: str, now: datetime, cfg) -> Check:
    """Last result of the Sheet cron. Only a mirror of the DB: never a fail."""
    runs = _SHEET_RUN.findall(text)
    if not runs:
        return Check("Sheet cron", "warn", "sheets_sync.log chưa có lượt nào")
    age_min = int((now - datetime.fromisoformat(runs[-1][0]).replace(tzinfo=timezone.utc)).total_seconds() // 60)
    detail = f"ghi Sheet cách {age_min}'"
    if runs[-1][1] == "failed":
        return Check("Sheet cron", "warn", detail + ", lượt cuối lỗi")
    return Check("Sheet cron", "warn" if age_min > cfg.sheet_stale_minutes else "ok", detail)


_BACKUP_RUN = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)Z backup (ok|failed)", re.M)


def evaluate_backup_log(text: str, now: datetime) -> Check:
    """The daily copy of the database (service/backup.py)."""
    name, runs = "Backup database", _BACKUP_RUN.findall(text)
    if not runs:
        return Check(name, "warn", "backup.log chưa có lượt nào")
    age = now - datetime.fromisoformat(runs[-1][0]).replace(tzinfo=timezone.utc)
    detail = f"lượt cuối cách {age.total_seconds() / 3600:.0f}h"
    if runs[-1][1] == "failed":
        return Check(name, "warn", detail + ", bị lỗi")
    return Check(name, "warn" if age > timedelta(hours=26) else "ok", detail)


_WATCH_RUN = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)Z theo dõi: (\d+) coin, (\d+) lỗi, (\d+) đạt", re.M)
_WATCH_SENT = re.compile(r"^  đã gửi (\d+), tin lỗi (\d+)", re.M)


def evaluate_watch_log(text: str, now: datetime, cfg) -> Check:
    """The trend-pullback watch notes (scripts/watch.py). Most rounds send nothing,
    so a dead cron looks like a quiet market. Not signals: never a fail."""
    runs = list(_WATCH_RUN.finditer(text))
    if not runs:
        return Check("Tin theo dõi", "warn", "watch.log chưa có lượt nào")
    last = runs[-1]
    age_min = int((now - datetime.fromisoformat(last[1]).replace(tzinfo=timezone.utc)).total_seconds() // 60)
    coins, errors = int(last[2]), int(last[3])
    detail = f"lượt cuối cách {age_min}', {coins} coin"
    sent = _WATCH_SENT.search(text, last.end())
    if errors:
        detail += f", {errors} coin lỗi"
    if sent and int(sent[2]):
        detail += ", gửi Telegram lỗi"
    bad = age_min > cfg.agent_stale_minutes or errors * 2 > coins or bool(sent and int(sent[2]))
    return Check("Tin theo dõi", "warn" if bad else "ok", detail)


def evaluate_bot(state: str | None, health: str | None) -> Check:
    """The container that reads the trader's button presses (bot/main.py)."""
    if state is None:
        return Check("Bot Telegram", "fail", "không tìm thấy container bot")
    if state != "running":
        return Check("Bot Telegram", "fail", f"{state} (thiếu TELEGRAM_OWNER_ID trong .env?)")
    if health == "unhealthy":
        return Check("Bot Telegram", "fail", "không nhận được tin từ Telegram, xem log container bot")
    return Check("Bot Telegram", "ok", "đang chạy")


_REAL_RUN = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)Z real tracker: "
                       r"pending=(\d+) open=(\d+) closed=\d+ errors=(\d+)", re.M)
_REAL_STALE = timedelta(minutes=10)  # it runs every minute


def evaluate_real_tracker_log(text: str, now: datetime, cfg) -> Check:
    """Stopped, it leaves a real position without its stop and exit notes: a fail."""
    name = "Tracker lệnh real"
    runs = [(datetime.fromisoformat(m[1]).replace(tzinfo=timezone.utc), m) for m in _REAL_RUN.finditer(text)]
    if not runs:
        return Check(name, "fail", "real_tracker.log chưa có lượt nào")
    at, last = runs[-1]
    detail = f"lượt cuối cách {int((now - at).total_seconds() // 60)}', {last[2]} chờ khớp, {last[3]} đang mở"
    if now - at > _REAL_STALE:
        return Check(name, "fail", detail)
    failed = sum(int(m[4]) > 0 for ts, m in runs if ts >= now - timedelta(hours=cfg.window_hours))
    return Check(name, "warn" if failed else "ok", detail + (f", {failed} lượt có lỗi" if failed else ""))


def evaluate_agent_runs(runs: list[dict] | None, now: datetime, window: timedelta,
                        error: str | None = None) -> Check:
    if runs is None:
        return Check("Kết luận agent", "warn", f"không đọc được /agent-runs: {error}")
    since = now - window
    recent = [r for r in runs
              if datetime.fromisoformat(r["ran_at"]).replace(tzinfo=timezone.utc) >= since]
    counts = Counter(r["outcome"] for r in recent)
    models = Counter(r.get("model") or "?" for r in recent)
    parts = [f"{counts.get(k, 0)} {k}" for k in ("ACCEPTED", "REJECTED", "NO_SETUP")]
    if counts.get("SHADOW"):  # signals of a method in mode: shadow
        parts.append(f"{counts['SHADOW']} SHADOW")
    detail = ", ".join(parts)
    if any(m != "?" for m in models):
        detail += " · model: " + ", ".join(f"{m.split('/')[-1]}×{n}" for m, n in models.most_common())
    return Check("Kết luận agent", "ok", detail,
                 f"{window.total_seconds() / 3600:g}h qua: {counts.get('ACCEPTED', 0)} tín hiệu")


def evaluate_openrouter(key: dict | None, credits: dict | None, cfg, error: str | None = None) -> list[Check]:
    if key is None:
        return [Check("OpenRouter", "fail", f"không đọc được key: {error}")]
    checks = []
    limit, remaining = key.get("limit"), key.get("limit_remaining")
    usage_txt = (f"hôm nay ${key.get('usage_daily', 0):.3f}, tuần ${key.get('usage_weekly', 0):.3f}, "
                 f"tháng ${key.get('usage_monthly', 0):.3f}")
    if limit:
        used_pct = (limit - (remaining or 0)) / limit * 100
        level = "fail" if (remaining or 0) <= 0 else "warn" if used_pct >= cfg.key_limit_warn_pct else "ok"
        checks.append(Check("OpenRouter key", level,
                            f"còn ${remaining or 0:.2f}/${limit:g} ({used_pct:.0f}% đã dùng) — {usage_txt}",
                            "" if level == "ok" else f"còn ${remaining or 0:.2f}/${limit:g}"
                            + (", sang tháng mới nạp lại" if key.get("limit_reset") == "monthly" else "")))
    else:
        checks.append(Check("OpenRouter key", "ok", f"không đặt hạn mức — {usage_txt}"))
    if credits is not None:
        balance = credits.get("total_credits", 0) - credits.get("total_usage", 0)
        level = "fail" if balance <= 0 else "warn" if balance < cfg.min_credit_usd else "ok"
        checks.append(Check("Credits", level, f"số dư ${balance:.2f} (nạp ${credits.get('total_credits', 0):g})"))
    free = key.get("free_model_daily_requests")
    if free and free.get("limit"):
        level = "warn" if free.get("remaining", 0) <= 0 else "ok"
        checks.append(Check("Free requests", level, f"{free.get('used')}/{free.get('limit')} hôm nay"))
    return checks


def format_report(checks: list[Check], now: datetime, host: str) -> str:
    overall = _worst(c.level for c in checks)
    headline = {"ok": "Mọi thứ ổn", "warn": "Có cảnh báo", "fail": "CÓ LỖI"}[overall]
    lines = [f"{_ICON[overall]} <b>Monitor {html.escape(host, quote=False)}</b> — {headline}",
             f"{now:%Y-%m-%d %H:%M} UTC", ""]
    ordered = sorted(checks, key=lambda c: -_LEVELS[c.level])
    lines += [f"{_ICON[c.level]} {html.escape(c.name, quote=False)}: {html.escape(c.detail, quote=False)}" for c in ordered]
    return "\n".join(lines)


def format_brief(checks: list[Check]) -> str:
    """The Telegram message: problems, then one line for all the rest. The
    whole list (format_report) goes to monitor.log."""
    def esc(text: str) -> str:
        return html.escape(text, quote=False)

    bad = sorted((c for c in checks if c.level != "ok"), key=lambda c: -_LEVELS[c.level])
    fine = [c for c in checks if c.level == "ok"]
    fails, warns = (sum(c.level == level for c in bad) for level in ("fail", "warn"))
    count = ", ".join(f"{n} {word}" for n, word in ((fails, "lỗi"), (warns, "cảnh báo")) if n)
    lines = [f"{_ICON[_worst(c.level for c in checks)]} <b>Hệ thống</b>: {count or 'mọi thứ ổn'}"]
    lines += [f"{_ICON[c.level]} {esc(c.name)}: {esc(c.brief or c.detail)}" for c in bad]
    if fine:
        lines.append(" · ".join([f"✅ {len(fine)} mục {'khác ' if bad else ''}bình thường", *(esc(c.brief) for c in fine if c.brief)]))
    return "\n".join(lines)


def should_notify(checks: list[Check], notify: str) -> bool:
    return notify == "always" or _worst(c.level for c in checks) != "ok"


# --- gatherers (I/O) -----------------------------------------------------------

def _http_json(client: httpx.Client, url: str, **kw):
    try:
        r = client.get(url, timeout=15, **kw)
        r.raise_for_status()
        return r.json(), None
    except Exception as exc:  # noqa: BLE001 — a failed probe is a finding, not a crash
        return None, str(exc)


def _docker_inspect(compose_file: Path, service: str, fields: str) -> list[str] | None:
    """The `|`-separated fields of a compose service's container, stopped or
    restarting ones too; None when there is none."""
    try:
        cid = subprocess.run(["docker", "compose", "-f", str(compose_file), "ps", "-a", "-q", service],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        if not cid:
            return None
        out = subprocess.run(["docker", "inspect", "-f", fields, cid], capture_output=True, text=True, timeout=30)
        return out.stdout.strip().split("|") if out.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def _container_state(compose_file: Path):
    found = _docker_inspect(compose_file, "app", "{{.State.Status}}|{{.RestartCount}}|{{.State.StartedAt}}")
    if found is None:
        return None, None, None
    state, restarts, started = found
    return state, int(restarts), started[:16].replace("T", " ")


def _meminfo() -> tuple[float | None, float | None]:
    try:
        info = {k: int(v.split()[0]) for k, v in
                (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())}
        return info["MemAvailable"] / 1024, (info["SwapTotal"] - info["SwapFree"]) / 1024
    except Exception:  # noqa: BLE001 — not Linux (dev machine)
        return None, None


# Bytes read from the end of each log: more than monitor.window_hours (a day) of lines.
TRACKER_TAIL = 200_000
REAL_TRACKER_TAIL = 300_000


def _tail(path: Path, max_bytes: int) -> str:
    if not path.exists():
        return ""
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - max_bytes))
        return f.read().decode("utf-8", errors="replace")


def _agent_log(path: Path, run: re.Pattern | None = None) -> str:
    """The method's log; right after the weekly rotation emptied it
    (deploy/provision.sh), the rotated copy, which holds the last run."""
    text = _tail(path, 8_000_000)
    if (run or _RUN_START).search(text):
        return text
    zipped = path.with_name(path.name + ".1.gz")
    try:
        old = gzip.decompress(zipped.read_bytes()).decode("utf-8", errors="replace") if zipped.exists() \
            else _tail(path.with_name(path.name + ".1"), 8_000_000)
    except (OSError, EOFError, zlib.error):
        old = ""
    return old + text


def gather(cfg, now: datetime) -> list[Check]:
    mcfg = cfg.monitor
    window = timedelta(hours=mcfg.window_hours)
    base_url = cfg.service.base_url.rstrip("/")
    token = os.environ.get("SIGNAL_API_TOKEN", "")
    checks: list[Check] = []

    with httpx.Client() as client:
        health, err = _http_json(client, f"{base_url}/health")
        checks.append(evaluate_service(health, err))
        runs, err = _http_json(client, f"{base_url}/agent-runs", params={"limit": 500},
                               headers={"Authorization": f"Bearer {token}"})
        checks.append(evaluate_agent_runs(runs, now, window, err))

        key_hdr = {"Authorization": f"Bearer {os.environ.get('OPENROUTER_API_KEY', '')}"}
        key, err = _http_json(client, "https://openrouter.ai/api/v1/key", headers=key_hdr)
        credits, _ = _http_json(client, "https://openrouter.ai/api/v1/credits", headers=key_hdr)
        checks += evaluate_openrouter((key or {}).get("data") if key else None,
                                      (credits or {}).get("data") if credits else None, mcfg, err)

    checks.append(evaluate_container(*_container_state(_REPO_ROOT / "service" / "docker-compose.yml")))

    disk = shutil.disk_usage("/")
    mem, swap = _meminfo()
    load15 = os.getloadavg()[2] if hasattr(os, "getloadavg") else None
    checks += evaluate_host(disk.used / disk.total * 100, disk.free / 1e9, mem, swap, load15,
                            os.cpu_count() or 1, mcfg)

    # Each method with a cron has its own log (ResolvedMethod.log_file).
    # Window plus margin: errors are only counted inside runs that started in it.
    for m in cfg.resolved_methods():
        if m.cron:
            log = _agent_log(_REPO_ROOT / m.log_file)
            checks.append(evaluate_agent_log(log, now, window, mcfg, name=f"Agent cron ({m.name})",
                                             stale_minutes=agent_stale_minutes(m.cron, mcfg, now)))
    tracker_log = _REPO_ROOT / "tracker.log"
    mtime = (datetime.fromtimestamp(tracker_log.stat().st_mtime, tz=timezone.utc)
             if tracker_log.exists() else None)
    checks.append(evaluate_tracker_log(mtime, _tail(tracker_log, TRACKER_TAIL), now, window, mcfg))
    checks.append(evaluate_backup_log(_agent_log(_REPO_ROOT / "backup.log", _BACKUP_RUN), now))
    if cfg.sheets.enabled:
        sheet_log = _REPO_ROOT / "sheets_sync.log"
        checks.append(evaluate_sheet_log(_tail(sheet_log, 16_000), now, mcfg))
    if cfg.real.enabled:
        bot = _docker_inspect(_REPO_ROOT / "service" / "docker-compose.yml", "bot",
                              "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}")
        checks.append(evaluate_bot(*(bot or (None, None))))
        checks.append(evaluate_real_tracker_log(_tail(_REPO_ROOT / "real_tracker.log", REAL_TRACKER_TAIL), now, mcfg))
    if cfg.trend_watch.enabled and cfg.trend_watch.cron:
        checks.append(evaluate_watch_log(_tail(_REPO_ROOT / "watch.log", 16_000), now, mcfg))
    return checks


def main(argv: list[str]) -> int:
    from dotenv import load_dotenv

    from service.telegram import send_telegram_message
    from shared.config import load_config

    load_dotenv(_REPO_ROOT / ".env")
    cfg = load_config(_REPO_ROOT / "config" / "config.yaml")
    now = datetime.now(timezone.utc)
    checks = gather(cfg, now)
    report = format_report(checks, now, os.uname().nodename)
    print(report)
    if "--dry-run" in argv or not should_notify(checks, cfg.monitor.notify):
        return 0
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("thiếu TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID — không gửi", file=sys.stderr)
        return 1
    return 0 if send_telegram_message(format_brief(checks), token, chat) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
