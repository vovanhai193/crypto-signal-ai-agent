#!/usr/bin/env bash
# Một lượt tin "theo dõi" của trend-pullback (scripts.watch): chỉ code, không LLM,
# không phải tín hiệu. Khoá riêng (.watch.lock): lượt trước chưa xong thì bỏ qua,
# không bao giờ chặn agent (cùng cách làm với run_review.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

LOCK_FILE="${WATCH_LOCK_FILE:-$PWD/.watch.lock}"
[ -e "$LOCK_FILE" ] || : > "$LOCK_FILE"
exec 9<"$LOCK_FILE"
if ! flock -n 9; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bỏ qua: lượt theo dõi trước vẫn đang chạy (khoá $LOCK_FILE)"
  exit 0
fi

uv run python -m scripts.watch "$@"
