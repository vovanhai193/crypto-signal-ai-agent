from datetime import datetime, timedelta, timezone

import pytest

from scripts.monitor import (
    Check, evaluate_agent_log, evaluate_agent_runs, evaluate_container, evaluate_host,
    evaluate_openrouter, evaluate_service, evaluate_tracker_log, format_report, should_notify,
)
from shared.config import MonitorConfig

CFG = MonitorConfig()
NOW = datetime(2026, 12, 14, 16, 40, tzinfo=timezone.utc)
W = timedelta(hours=4)


def test_service_and_container():
    assert evaluate_service({"status": "ok"}, None).level == "ok"
    assert evaluate_service(None, "Connection refused").level == "fail"
    assert evaluate_container("running", 0, "2026-12-14 15:04").level == "ok"
    assert evaluate_container("running", 2, "x").level == "warn"   # it has crashed and come back
    assert evaluate_container("exited", 0, "x").level == "fail"
    assert evaluate_container(None, None, None).level == "fail"


def test_host_thresholds():
    by = {c.name: c.level for c in evaluate_host(84, 1.1, 1300, 20, 0.1, 2, CFG)}
    assert by == {"Ổ đĩa": "warn", "RAM": "ok", "CPU": "ok"}
    by = {c.name: c.level for c in evaluate_host(95, 0.3, 100, 900, 5.0, 2, CFG)}
    assert by == {"Ổ đĩa": "fail", "RAM": "warn", "CPU": "warn"}
    # Not Linux: no /proc/meminfo -> RAM check omitted rather than wrong.
    assert [c.name for c in evaluate_host(10, 50, None, None, None, 2, CFG)] == ["Ổ đĩa"]


LOG = """\
2026-12-14T12:02:01Z bắt đầu lượt agent
LỖI ở lượt cũ, ngoài cửa sổ
2026-12-14T15:02:01Z bắt đầu lượt agent
(ZEC/USDT:USDT: 35s)
2026-12-14T15:30:00Z bỏ qua: lượt agent trước vẫn đang chạy (khoá x)
2026-12-14T16:02:01Z bắt đầu lượt agent
Traceback (most recent call last):
"""


def test_agent_log_counts_runs_skips_and_errors_inside_the_window_only():
    c = evaluate_agent_log(LOG, NOW, W, CFG)
    assert c.level == "warn"
    assert "2 lượt" in c.detail and "1 lượt bị bỏ" in c.detail and "1 dòng lỗi" in c.detail
    assert "lượt cuối cách 37'" in c.detail  # 16:40 − 16:02:01, rounded down


def test_agent_log_stale_or_empty_is_a_failure():
    assert evaluate_agent_log(LOG, NOW + timedelta(hours=3), W, CFG).level == "fail"
    assert evaluate_agent_log("", NOW, W, CFG).level == "fail"
    clean = "2026-12-14T16:02:01Z bắt đầu lượt agent\n(ok)\n"
    assert evaluate_agent_log(clean, NOW, W, CFG).level == "ok"


def test_tracker_log():
    fresh = NOW - timedelta(minutes=10)
    assert evaluate_tracker_log(fresh, "closed 0", NOW, W, CFG).level == "ok"
    assert evaluate_tracker_log(fresh, "Traceback", NOW, W, CFG).level == "warn"
    assert evaluate_tracker_log(NOW - timedelta(hours=2), "", NOW, W, CFG).level == "fail"
    assert evaluate_tracker_log(None, "", NOW, W, CFG).level == "fail"


def test_tracker_errors_older_than_the_window_stop_alerting():
    # Seen live: one Telegram failure was re-reported on every check for hours.
    fresh = NOW - timedelta(minutes=10)  # NOW = 16:40
    run = "closed 0 signal(s): []\nclosed 0 shadow setup(s): []\n"

    def level(tail):
        return evaluate_tracker_log(fresh, tail, NOW, W, CFG).level

    err = "2026-12-14 {}.595 +00:00 | ERROR    | service.telegram:send_telegram:68 - Telegram send failed\n"
    assert level(run + err.format("09:00:13") + run) == "ok"
    assert level(run + err.format("13:00:13") + run) == "warn"
    assert level(err.format("09:00:13") + err.format("16:30:13")) == "warn"
    # Undated traceback: 48 completed 5-minute runs since = 4 h ago.
    crash = "Traceback (most recent call last):\n  boom\n"
    assert level(crash + run * 48) == "ok"
    assert level(crash + run * 47) == "warn"
    assert level(run * 20 + crash * 3) == "warn"   # crashing on every run


def test_agent_runs_summary_counts_only_the_window():
    runs = [
        {"outcome": "ACCEPTED", "ran_at": "2026-12-14T16:03:00", "model": "deepseek/deepseek-v4-flash"},
        {"outcome": "NO_SETUP", "ran_at": "2026-12-14T15:03:00", "model": "deepseek/deepseek-v4-flash"},
        {"outcome": "NO_SETUP", "ran_at": "2026-12-14T10:00:00", "model": None},   # outside 4h
    ]
    c = evaluate_agent_runs(runs, NOW, W)
    assert c.detail.startswith("1 ACCEPTED, 0 REJECTED, 1 NO_SETUP")
    assert "deepseek-v4-flash×2" in c.detail
    assert evaluate_agent_runs(None, NOW, W, "401").level == "warn"


def test_openrouter_levels():
    key = {"limit": 10, "limit_remaining": 9.47, "usage_daily": 0.38, "usage_weekly": 0.38,
           "usage_monthly": 0.53, "free_model_daily_requests": {"used": 0, "limit": 1000, "remaining": 1000}}
    by = {c.name: c.level for c in evaluate_openrouter(key, {"total_credits": 10, "total_usage": 0.53}, CFG)}
    assert by == {"OpenRouter key": "ok", "Credits": "ok", "Free requests": "ok"}
    low = {**key, "limit_remaining": 1.0}
    by = {c.name: c.level for c in evaluate_openrouter(low, {"total_credits": 10, "total_usage": 9}, CFG)}
    assert by["OpenRouter key"] == "warn" and by["Credits"] == "warn"
    out = {**key, "limit_remaining": 0}
    assert evaluate_openrouter(out, {"total_credits": 10, "total_usage": 10}, CFG)[0].level == "fail"
    assert evaluate_openrouter(None, None, CFG, "boom")[0].level == "fail"


def test_report_puts_problems_first_and_escapes_html():
    checks = [Check("A", "ok", "fine"), Check("B<x>", "fail", "broke & died")]
    text = format_report(checks, NOW, "vps")
    lines = text.splitlines()
    assert "CÓ LỖI" in lines[0]
    assert lines[3] == "❌ B&lt;x&gt;: broke &amp; died" and lines[4] == "✅ A: fine"


def test_the_telegram_report_is_the_problems_and_one_line():
    from scripts.monitor import format_brief

    fine = [Check("A", "ok", "fine"), Check("Kết luận agent", "ok", "7 ACCEPTED", "24h qua: 7 tín hiệu")]
    assert format_brief(fine) == "✅ <b>Hệ thống</b>: mọi thứ ổn\n✅ 2 mục bình thường · 24h qua: 7 tín hiệu"
    bad = [Check("OpenRouter key", "warn", "long", "còn $1.37/$10, sang tháng mới nạp lại"), Check("B<x>", "fail", "broke & died")]
    assert format_brief(fine + bad).splitlines() == [
        "❌ <b>Hệ thống</b>: 1 lỗi, 1 cảnh báo", "❌ B&lt;x&gt;: broke &amp; died",
        "⚠️ OpenRouter key: còn $1.37/$10, sang tháng mới nạp lại", "✅ 2 mục khác bình thường · 24h qua: 7 tín hiệu"]


def test_the_key_warning_promises_a_refill_only_when_there_is_one():
    key = {"limit": 10, "limit_remaining": 0.5, "limit_reset": "monthly"}
    assert evaluate_openrouter(key, None, CFG)[0].brief == "còn $0.50/$10, sang tháng mới nạp lại"
    assert evaluate_openrouter({**key, "limit_reset": None}, None, CFG)[0].brief == "còn $0.50/$10"
    assert evaluate_openrouter({**key, "limit_remaining": None}, None, CFG)[0].level == "fail"


def test_notify_policy():
    ok = [Check("A", "ok", "")]
    assert should_notify(ok, "always") and not should_notify(ok, "problems")
    assert should_notify([Check("A", "warn", "")], "problems")


def test_prices_containing_429_are_not_errors():
    # Seen live: "ema_fast (4.1429)" and "rr": ...0429 were counted as 429s.
    log = ("2026-12-14T16:02:01Z bắt đầu lượt agent\n"
           "- last_close (4.1572) > ema_fast (4.1429) > ema_slow (4.1207)\n"
           'tool_result: {"atr": 0.04291}\n'
           "CẢNH BÁO: ZEC/USDT:USDT kết luận NO_SETUP có nhắc RR/SL nhưng không gọi record_shadow_setup.\n")
    assert evaluate_agent_log(log, NOW, W, CFG).level == "ok"


def test_real_agent_error_lines_are_counted():
    log = ("2026-12-14T16:02:01Z bắt đầu lượt agent\n"
           "LỖI 429 tạm thời khi phân tích X: boom — bỏ qua candidate này.\n"
           "LỖI khi phân tích Y: APITimeoutError: t — bỏ qua candidate này.\n"
           "CẢNH BÁO: không ghi được NO_SETUP cho Z: down\n"
           "Không kiểm tra được quota OpenRouter: x\n"
           "Traceback (most recent call last):\n"
           "2026-12-14T16:05:01Z CẢNH BÁO: đồng bộ Google Sheet sau lượt agent thất bại\n")
    assert "6 dòng lỗi" in evaluate_agent_log(log, NOW, W, CFG).detail


def test_sheet_cron_check_reads_the_last_dated_result():
    from scripts.monitor import evaluate_sheet_log

    def line(minutes_ago, status):
        return f"{(NOW - timedelta(minutes=minutes_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')} sheet sync {status}\n"

    assert evaluate_sheet_log(line(40, "failed") + line(10, "ok"), NOW, CFG).level == "ok"
    assert evaluate_sheet_log(line(40, "ok") + line(10, "failed"), NOW, CFG).level == "warn"
    assert evaluate_sheet_log(line(100, "ok"), NOW, CFG).level == "warn"  # cron stopped
    assert evaluate_sheet_log("", NOW, CFG).level == "warn"


def test_tracker_is_stale_after_four_missed_five_minute_runs():
    assert evaluate_tracker_log(NOW - timedelta(minutes=19), "", NOW, W, CFG).level == "ok"
    assert evaluate_tracker_log(NOW - timedelta(minutes=21), "", NOW, W, CFG).level == "fail"


def test_agent_runs_summary_shows_shadow_mode_signals_only_when_present():
    runs = [{"outcome": "SHADOW", "ran_at": "2026-12-15T10:00:00", "model": None}]
    assert evaluate_agent_runs(runs, NOW, W).detail.endswith("1 SHADOW")


def test_agent_log_check_is_named_per_method():
    assert evaluate_agent_log("", NOW, W, CFG, name="Agent cron (liquidity-sweep)").name == "Agent cron (liquidity-sweep)"


def test_watch_log_tells_a_quiet_round_from_a_dead_cron():
    from scripts.monitor import evaluate_watch_log

    def run(minutes_ago, errors=0, failed=0):
        stamp = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return f"{stamp} theo dõi: 32 coin, {errors} lỗi, 0 đạt: không có\n  đã gửi 0, tin lỗi {failed}\n"

    assert evaluate_watch_log(run(120, failed=1) + run(30), NOW, CFG).level == "ok"  # nothing found is fine
    assert evaluate_watch_log(run(120), NOW, CFG).level == "warn"
    assert evaluate_watch_log(run(30, errors=2), NOW, CFG).level == "ok"
    assert evaluate_watch_log(run(30, errors=20), NOW, CFG).level == "warn"
    assert evaluate_watch_log(run(30, failed=1), NOW, CFG).level == "warn"
    assert evaluate_watch_log("", NOW, CFG).level == "warn"


def test_bot_container():
    from scripts.monitor import evaluate_bot

    assert evaluate_bot("running", "healthy").level == "ok"
    assert evaluate_bot("running", "starting").level == "ok"
    assert evaluate_bot("running", "unhealthy").level == "fail"
    assert evaluate_bot("restarting", "").level == "fail"
    assert "TELEGRAM_OWNER_ID" in evaluate_bot("restarting", "").detail
    assert evaluate_bot(None, None).level == "fail"


def test_real_tracker_log():
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    from scripts.monitor import evaluate_real_tracker_log

    now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    cfg = SimpleNamespace(window_hours=4)

    def line(minutes, errors=0):
        return (f"{now - timedelta(minutes=minutes):%Y-%m-%dT%H:%M:%S}Z real tracker: "
                f"pending=1 open=2 closed=0 errors={errors}\n")

    ok = evaluate_real_tracker_log(line(3) + line(2), now, cfg)
    assert ok.level == "ok" and "1 chờ khớp, 2 đang mở" in ok.detail
    assert evaluate_real_tracker_log(line(11), now, cfg).level == "fail"
    assert evaluate_real_tracker_log("", now, cfg).level == "fail"
    assert evaluate_real_tracker_log(line(30, errors=1) + line(1), now, cfg).level == "warn"
    assert evaluate_real_tracker_log(line(300, errors=1) + line(1), now, cfg).level == "ok"


def test_real_trade_checks_follow_the_switch(monkeypatch):
    import scripts.monitor as mon
    from shared.config import load_config

    monkeypatch.setattr(mon, "_http_json", lambda *a, **k: (None, "x"))
    monkeypatch.setattr(mon, "_docker_inspect", lambda *a, **k: None)
    cfg = load_config()
    from datetime import datetime, timezone

    names = lambda: {c.name for c in mon.gather(cfg, datetime.now(timezone.utc))}  # noqa: E731
    assert {"Bot Telegram", "Tracker lệnh real"} <= names()
    monkeypatch.setattr(cfg.real, "enabled", False)
    assert not {"Bot Telegram", "Tracker lệnh real"} & names()


def test_the_daily_report_covers_a_whole_day():
    """One report a day at 8:20 in Vietnam (01:20 UTC): the window and the
    parts of the logs it reads must reach back 24 h."""
    from pathlib import Path

    import scripts.monitor as monitor
    from shared.config import load_config

    assert "\n20 1 * * * $DEPLOY_USER cd $APP_DIR && uv run python -m scripts.monitor" in Path("deploy/provision.sh").read_text()
    assert load_config().monitor.window_hours == 24
    assert monitor.REAL_TRACKER_TAIL >= 24 * 60 * len("2026-12-23T18:03:03Z real tracker: pending=10 open=10 closed=10 errors=0\n")
    assert monitor.TRACKER_TAIL >= 24 * 12 * 200  # a run every 5 minutes, two lines naming what it closed


def test_a_missed_daily_run_is_reported_the_same_morning():
    from scripts.monitor import agent_stale_minutes

    now = datetime(2026, 12, 14, 1, 20, tzinfo=timezone.utc)   # the monitor's own cron
    day = timedelta(hours=24)

    def level(last_run, at):
        log = f"{last_run}Z bắt đầu lượt agent\n(ok)\n"
        return evaluate_agent_log(log, at, day, CFG, stale_minutes=agent_stale_minutes("8 0 * * *", CFG, at)).level

    assert agent_stale_minutes("2 * * * *", CFG, now) == agent_stale_minutes("1,16 * * * *", CFG, now) == 90
    assert level("2026-12-14T00:08:01", now) == "ok"
    assert level("2026-12-13T00:08:01", now) == "fail"                        # today's run never started
    assert level("2026-12-14T00:08:01", now + timedelta(hours=20)) == "ok"
    assert level("2026-12-13T00:08:01", now - timedelta(hours=1, minutes=15)) == "ok"   # 00:05: today's is not due yet
    assert level("2026-12-13T12:08:01", now) == "fail"                        # a run by hand does not hide the missed one


@pytest.mark.parametrize("zipped", [True, False])
def test_an_agent_log_emptied_by_rotation_is_read_from_the_rotated_file(tmp_path, zipped):
    import gzip

    from scripts.monitor import _agent_log

    log = tmp_path / "agent_x.log"
    assert _agent_log(log) == ""
    old = "2026-12-14T00:08:01Z bắt đầu lượt agent\n(ok)\n"
    if zipped:
        (tmp_path / "agent_x.log.1.gz").write_bytes(gzip.compress(old.encode()))
    else:
        (tmp_path / "agent_x.log.1").write_text(old)
    log.write_text("")
    assert _agent_log(log) == old
    log.write_text("2026-12-15T00:08:01Z bắt đầu lượt agent\n")
    assert _agent_log(log).startswith("2026-12-15")


def test_a_broken_rotated_file_does_not_stop_the_report(tmp_path):
    from scripts.monitor import _agent_log

    (tmp_path / "a.log.1.gz").write_bytes(b"not gzip")
    assert _agent_log(tmp_path / "a.log") == ""
