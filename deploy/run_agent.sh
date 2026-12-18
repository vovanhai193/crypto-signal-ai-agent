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
# Mỗi method (`--method <tên>`) một khoá riêng: lượt của method này không chặn
# lượt của method kia (mỗi method một dòng cron, xem deploy/provision.sh).
METHOD=""
prev=""
for arg in "$@"; do
  [ "$prev" = "--method" ] && METHOD="$arg"
  case "$arg" in --method=*) METHOD="${arg#--method=}" ;; esac
  prev="$arg"
done
DEFAULT_LOCK="$PWD/.agent.lock"
[ -n "$METHOD" ] && DEFAULT_LOCK="$PWD/.agent-$METHOD.lock"
LOCK_FILE="${AGENT_LOCK_FILE:-$DEFAULT_LOCK}"
[ -e "$LOCK_FILE" ] || : > "$LOCK_FILE"
exec 9<"$LOCK_FILE"
if ! flock -n 9; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bỏ qua: lượt agent trước vẫn đang chạy (khoá $LOCK_FILE)"
  exit 0
fi

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bắt đầu lượt agent"
uv run python -m scripts.local_run "$@"
