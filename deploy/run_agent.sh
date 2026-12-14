#!/usr/bin/env bash
# Một lượt agent (scripts.local_run), có khoá chống chạy chồng: cron gọi mỗi
# giờ, nếu lượt trước vẫn chưa xong (request LLM treo, nhiều candidate...)
# thì lượt này bỏ qua thay vì chạy song song — hai lượt chồng nhau sẽ phân
# tích trùng cùng coin/cùng nến, tốn tiền và ghi trùng agent_runs.
# Khoá tự nhả khi process thoát (kể cả bị kill), không cần dọn tay.
set -euo pipefail
cd "$(dirname "$0")/.."

# Trong thư mục repo (deploy user sở hữu), không để /tmp (sticky +
# fs.protected_regular). Mở CHỈ ĐỌC (`9<`), không phải ghi: nếu file khoá
# từng bị tạo bởi user khác (vd lỡ chạy bằng sudo 1 lần -> root, 0644), user
# deploy vẫn đọc được — flock(2) chạy trên fd đọc — thay vì "Permission
# denied" ở mọi lượt cron sau đó.
LOCK_FILE="${AGENT_LOCK_FILE:-$PWD/.agent.lock}"
[ -e "$LOCK_FILE" ] || : > "$LOCK_FILE"
exec 9<"$LOCK_FILE"
if ! flock -n 9; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bỏ qua: lượt agent trước vẫn đang chạy (khoá $LOCK_FILE)"
  exit 0
fi

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bắt đầu lượt agent"
status=0
uv run python -m scripts.local_run "$@" || status=$?

# Đẩy signal/shadow mới lên Google Sheet ngay, không chờ cron tracker kế
# (*/15). Chỉ đồng bộ (không chạy tracker: tracker đóng lệnh + báo Telegram,
# chạy chồng với cron của nó có thể báo đóng 2 lần). Chạy TRONG container để
# dùng đúng DATABASE_URL của service. Lỗi ở đây không đổi exit code của lượt.
# Bỏ qua khi dry-run (không có gì mới trong DB) hoặc SKIP_SHEET_SYNC=1.
if [[ " $* " != *" --dry-run "* && "${SKIP_SHEET_SYNC:-0}" != "1" ]]; then
  docker compose -f service/docker-compose.yml exec -T app uv run python -m service.sheets_sync \
    && echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) đã đồng bộ Google Sheet" \
    || echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) CẢNH BÁO: đồng bộ Google Sheet sau lượt agent thất bại"
fi
exit "$status"
