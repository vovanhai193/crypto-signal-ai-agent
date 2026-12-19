#!/usr/bin/env bash
# Một lượt Trade Reviewer (scripts.trade_review): review các tín hiệu live vừa
# được nhận mà chưa có review. Khoá riêng (.review.lock), không dùng chung với
# khoá của agent scanner: review chậm (2 lượt LLM) không bao giờ chặn lượt quét.
# Lượt trước chưa xong thì lượt này bỏ qua (cùng cách làm với run_agent.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

LOCK_FILE="${REVIEW_LOCK_FILE:-$PWD/.review.lock}"
[ -e "$LOCK_FILE" ] || : > "$LOCK_FILE"
exec 9<"$LOCK_FILE"
if ! flock -n 9; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) bỏ qua: lượt review trước vẫn đang chạy (khoá $LOCK_FILE)"
  exit 0
fi

uv run python -m scripts.trade_review "$@"
