#!/usr/bin/env bash
# Một lượt agent (scripts.local_run), có khoá chống chạy chồng: cron gọi mỗi
# giờ, nếu lượt trước vẫn chưa xong (request LLM treo, nhiều candidate...)
# thì lượt này bỏ qua thay vì chạy song song — hai lượt chồng nhau sẽ phân
# tích trùng cùng coin/cùng nến, tốn tiền và ghi trùng agent_runs.
# Khoá tự nhả khi process thoát (kể cả bị kill), không cần dọn tay.
set -euo pipefail
cd "$(dirname "$0")/.."

# Trong thư mục repo (deploy user sở hữu), KHÔNG để /tmp: /tmp sticky +
# fs.protected_regular trên Ubuntu khiến 1 file khoá do user khác tạo ra
# (vd lỡ chạy bằng sudo 1 lần) không mở ghi được nữa -> cron chết mọi giờ.
LOCK_FILE="${AGENT_LOCK_FILE:-$PWD/.agent.lock}"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bỏ qua: lượt agent trước vẫn đang chạy (khoá $LOCK_FILE)"
  exit 0
fi

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bắt đầu lượt agent"
exec uv run python -m scripts.local_run "$@"
