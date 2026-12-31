#!/usr/bin/env bash
# Provision 1 EC2 instance (Ubuntu hoặc Amazon Linux 2023) để chạy
# crypto-futures-signal: service (Docker Compose) + agent loop
# (scripts/local_run.py) + tracker, tất cả trên cùng 1 máy — xem
# deploy/README.md để biết vì sao và cách dùng script này.
#
# Idempotent: chạy lại nhiều lần an toàn (clone -> pull, cron ghi đè,
# docker compose up -d không tạo lại container nếu không đổi gì).
#
# KHÔNG tự điền secret vào .env — script chỉ tạo file rỗng từ
# .env.example nếu chưa có. Secret phải điền tay (xem README).

set -euo pipefail

REPO_SSH_URL="git@github.com:vovanhai193/crypto-signal-ai-agent.git"
APP_DIR="/opt/crypto-futures-signal"
DEPLOY_USER="${DEPLOY_USER:-${SUDO_USER:-$(whoami)}}"

if [ "$(id -u)" -ne 0 ]; then
  echo "Chạy script này bằng sudo (cần quyền cài package + ghi /etc/cron.d)." >&2
  exit 1
fi

log() { echo ">>> $*"; }

# ---------------------------------------------------------------------------
# 1. Cài Docker + Compose plugin — nhánh theo package manager, vì
#    get.docker.com không hỗ trợ tốt Amazon Linux 2023 (dòng dnf).
# ---------------------------------------------------------------------------
if command -v docker >/dev/null 2>&1; then
  log "Docker đã có sẵn — bỏ qua bước cài."
elif command -v apt-get >/dev/null 2>&1; then
  log "Cài Docker qua get.docker.com (Ubuntu/Debian)..."
  curl -fsSL https://get.docker.com | sh
elif command -v dnf >/dev/null 2>&1; then
  log "Cài Docker qua dnf (Amazon Linux 2023)..."
  dnf install -y docker
  # AL2023's docker package không kèm sẵn Compose plugin — cài tay theo
  # hướng dẫn chính thức của Docker cho các distro không có repo riêng.
  COMPOSE_PLUGIN_DIR="/usr/local/lib/docker/cli-plugins"
  mkdir -p "$COMPOSE_PLUGIN_DIR"
  curl -fsSL \
    "https://github.com/docker/compose/releases/download/v2.30.3/docker-compose-linux-$(uname -m)" \
    -o "$COMPOSE_PLUGIN_DIR/docker-compose"
  chmod +x "$COMPOSE_PLUGIN_DIR/docker-compose"
else
  echo "Không nhận ra package manager (không phải apt hay dnf) — dừng, cài Docker tay." >&2
  exit 1
fi
systemctl enable --now docker
usermod -aG docker "$DEPLOY_USER"

# ---------------------------------------------------------------------------
# 2. Cài git nếu thiếu (hầu hết AMI đã có sẵn).
# ---------------------------------------------------------------------------
if ! command -v git >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then apt-get update -y && apt-get install -y git; fi
  if command -v dnf >/dev/null 2>&1; then dnf install -y git; fi
fi

# ---------------------------------------------------------------------------
# 3. Deploy key cho GitHub — repo là private, agent/tracker chỉ cần ĐỌC.
# ---------------------------------------------------------------------------
DEPLOY_HOME=$(eval echo "~$DEPLOY_USER")
DEPLOY_KEY="$DEPLOY_HOME/.ssh/id_ed25519"
if [ ! -f "$DEPLOY_KEY" ]; then
  log "Chưa có SSH key cho user $DEPLOY_USER — tạo deploy key mới."
  sudo -u "$DEPLOY_USER" mkdir -p "$DEPLOY_HOME/.ssh"
  sudo -u "$DEPLOY_USER" ssh-keygen -t ed25519 -N "" -f "$DEPLOY_KEY" -C "crypto-futures-signal-ec2"
fi
sudo -u "$DEPLOY_USER" mkdir -p "$DEPLOY_HOME/.ssh"
# Chỉ hỏi khoá của GitHub lần đầu: hỏi lại mỗi lần là tin bất cứ ai trả lời.
sudo -u "$DEPLOY_USER" bash -c "ssh-keygen -F github.com -f '$DEPLOY_HOME/.ssh/known_hosts' >/dev/null 2>&1 \
  || ssh-keyscan -t ed25519 github.com >> '$DEPLOY_HOME/.ssh/known_hosts' 2>/dev/null || true"

echo
echo "=============================================================="
echo "DEPLOY KEY (public) — thêm key này vào GitHub repo nếu chưa có:"
echo "  https://github.com/vovanhai193/crypto-signal-ai-agent/settings/keys"
echo "  -> New deploy key -> KHÔNG tick 'Allow write access' (chỉ đọc)"
echo "--------------------------------------------------------------"
cat "$DEPLOY_KEY.pub"
echo "=============================================================="
echo

# ---------------------------------------------------------------------------
# 4. Clone / cập nhật repo.
# ---------------------------------------------------------------------------
if [ -d "$APP_DIR/.git" ]; then
  log "Repo đã tồn tại ở $APP_DIR — git pull."
  sudo -u "$DEPLOY_USER" git -C "$APP_DIR" pull --ff-only
else
  log "Clone repo vào $APP_DIR..."
  # Tạo + chown trước khi clone: /opt mặc định thuộc root, DEPLOY_USER
  # không có quyền tự tạo thư mục con trong đó.
  mkdir -p "$APP_DIR"
  chown "$DEPLOY_USER:$DEPLOY_USER" "$APP_DIR"
  if ! sudo -u "$DEPLOY_USER" git clone "$REPO_SSH_URL" "$APP_DIR"; then
    echo "Clone thất bại — thường là do deploy key ở trên CHƯA được thêm vào GitHub." >&2
    echo "Thêm key rồi chạy lại script này (các bước trước clone đều idempotent)." >&2
    exit 1
  fi
fi
chown -R "$DEPLOY_USER:$DEPLOY_USER" "$APP_DIR"

# Pull có thể vừa đổi chính script này, mà bash vẫn chạy tiếp bản cũ: ngày
# 31/12/2026 code mới đã lên nhưng bước đổi chủ database bị bỏ qua, service
# không ghi được. Chạy lại từ đầu bằng bản vừa pull, đúng một lần.
if [ -z "${PROVISION_FRESH:-}" ]; then
  log "Chạy tiếp bằng provision.sh vừa pull..."
  PROVISION_FRESH=1 DEPLOY_USER="$DEPLOY_USER" exec bash "$APP_DIR/deploy/provision.sh"
fi

# ---------------------------------------------------------------------------
# 5. Cài uv cho DEPLOY_USER, rồi `uv sync`.
# ---------------------------------------------------------------------------
UV_BIN="$DEPLOY_HOME/.local/bin/uv"
if [ ! -x "$UV_BIN" ]; then
  log "Cài uv cho user $DEPLOY_USER..."
  sudo -u "$DEPLOY_USER" bash -c "curl -LsSf https://astral.sh/uv/install.sh | sh"
fi
log "uv sync..."
cd "$APP_DIR"
sudo -u "$DEPLOY_USER" "$UV_BIN" sync

# ---------------------------------------------------------------------------
# 6. .env — chỉ tạo khung, KHÔNG tự điền secret.
# ---------------------------------------------------------------------------
if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  chown "$DEPLOY_USER:$DEPLOY_USER" "$APP_DIR/.env"
  echo "!!! Đã tạo $APP_DIR/.env rỗng — PHẢI điền secret thủ công trước khi service/agent chạy thật (xem deploy/README.md) !!!"
fi

chmod 600 "$APP_DIR/.env"  # chứa mọi secret: chỉ $DEPLOY_USER đọc được

# ---------------------------------------------------------------------------
# 7. Dựng service (idempotent: không làm gì nếu image/config không đổi).
# ---------------------------------------------------------------------------
COMPOSE=(docker compose -f "$APP_DIR/service/docker-compose.yml")
log "docker compose build..."
"${COMPOSE[@]}" build
# Container chạy bằng user `app`, không phải root. Database do root tạo (trước
# 31/12/2026) phải đổi chủ khi không ai đang mở nó: file -wal/-shm do root tạo
# lại giữa chừng sẽ làm service không ghi được.
if [ -n "$("${COMPOSE[@]}" run --rm --no-deps -T -u root app find /app/data ! -user app -print -quit)" ]; then
  log "Đổi chủ database sang user app (dừng service vài giây)..."
  "${COMPOSE[@]}" stop
  "${COMPOSE[@]}" run --rm --no-deps -T -u root app chown -R app:app /app/data
fi
log "docker compose up -d --wait..."
"${COMPOSE[@]}" up -d
"${COMPOSE[@]}" up -d --wait --wait-timeout 180 app  # service hỏng thì dừng ở đây; bot thiếu cấu hình không chặn deploy

# Mỗi lần build để lại thêm cache (6.4GB sau hai tuần, 27/12/2026): chỉ giữ ~1GB
# mới nhất cho lần build sau. Không đụng image, container, volume (database).
# Lỗi dọn không được chặn các bước cài cron bên dưới.
log "Dọn cache build Docker..."
docker builder prune -af --keep-storage 1GB | tail -1 || echo "Không dọn được cache build Docker — bỏ qua." >&2

# ---------------------------------------------------------------------------
# 8. Cron:
#    - tracker mỗi 5': tin 2R/TP1/đóng lệnh tới sớm. `flock` chạy TRONG
#      container (khoá gắn với đúng tiến trình tracker): lượt trước chưa xong
#      thì lượt này bỏ qua, không ghi log (-E 0, im lặng) — để monitor vẫn
#      thấy tracker.log cũ dần và báo nếu một lượt bị treo.
#    - real_tracker mỗi phút: lệnh trader thật sự vào (khớp/huỷ/đóng), cùng kiểu
#      khoá; không có lệnh nào thì thoát ngay.
#    - Google Sheet mỗi 30' (:08, :38 — sau lượt agent :02): chỉ đọc DB.
#    - agent: 1 dòng mỗi method có `cron` trong config (method.methods.<tên>),
#      sinh bởi scripts/deploy_cron.py — thêm/đổi method chỉ cần sửa config
#      rồi chạy lại script này. Mỗi method khoá + log riêng.
#    - backup database 17h40 UTC (0h40 giờ VN), giữ 14 bản (service/backup.py).
#    - monitor mỗi ngày.
# ---------------------------------------------------------------------------
log "Ghi /etc/cron.d/crypto-futures-signal..."
cd "$APP_DIR"
AGENT_CRON="$(sudo -u "$DEPLOY_USER" "$UV_BIN" run python -m scripts.deploy_cron lines --user "$DEPLOY_USER" --app-dir "$APP_DIR")"
AGENT_LOGS="$(sudo -u "$DEPLOY_USER" "$UV_BIN" run python -m scripts.deploy_cron logs --app-dir "$APP_DIR")"
[ -n "$AGENT_CRON" ] || { echo "Không sinh được dòng cron agent nào (thiếu method.methods.<tên>.cron?)" >&2; exit 1; }
cat > /etc/cron.d/crypto-futures-signal <<EOF
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$DEPLOY_HOME/.local/bin
*/5 * * * * $DEPLOY_USER cd $APP_DIR && docker compose -f $APP_DIR/service/docker-compose.yml exec -T app flock -n -E 0 /tmp/tracker.lock uv run python -m service.tracker >> $APP_DIR/tracker.log 2>&1
* * * * * $DEPLOY_USER cd $APP_DIR && docker compose -f $APP_DIR/service/docker-compose.yml exec -T app flock -n -E 0 /tmp/real_tracker.lock uv run python -m service.real_tracker >> $APP_DIR/real_tracker.log 2>&1
8,38 * * * * $DEPLOY_USER cd $APP_DIR && docker compose -f $APP_DIR/service/docker-compose.yml exec -T app flock -n -E 0 /tmp/sheets_sync.lock uv run python -m service.sheets_sync >> $APP_DIR/sheets_sync.log 2>&1
40 17 * * * $DEPLOY_USER cd $APP_DIR && docker compose -f $APP_DIR/service/docker-compose.yml exec -T app uv run python -m service.backup >> $APP_DIR/backup.log 2>&1
$AGENT_CRON
20 1 * * * $DEPLOY_USER cd $APP_DIR && uv run python -m scripts.monitor >> $APP_DIR/monitor.log 2>&1
EOF
chmod 644 /etc/cron.d/crypto-futures-signal

# ---------------------------------------------------------------------------
# 9. Logrotate — các file log cron ghi append mãi mãi, không tự dọn.
# ---------------------------------------------------------------------------
cat > /etc/logrotate.d/crypto-futures-signal <<EOF
$APP_DIR/tracker.log $APP_DIR/real_tracker.log $AGENT_LOGS $APP_DIR/monitor.log $APP_DIR/sheets_sync.log $APP_DIR/backup.log {
  weekly
  rotate 8
  compress
  missingok
  notifempty
  copytruncate
}
EOF

echo
echo "=============================================================="
echo "XONG PHẦN TỰ ĐỘNG. Checklist còn lại (thủ công):"
echo "  1. Nếu clone vừa thất bại ở bước 4: thêm deploy key ở trên vào"
echo "     GitHub rồi chạy lại: sudo deploy/provision.sh"
echo "  2. Điền secret thật vào $APP_DIR/.env (TELEGRAM_*, SIGNAL_API_TOKEN,"
echo "     OPENROUTER_API_KEY, DATABASE_URL=sqlite:///signals.db)."
echo "  3. docker compose -f $APP_DIR/service/docker-compose.yml restart"
echo "     (để container đọc .env mới điền)."
echo "  4. Kiểm tra: curl localhost:8000/health"
echo "  5. Test thật: curl -XPOST localhost:8000/signals ... (xem docs/api.md)"
echo "  6. Theo dõi: tail -f $APP_DIR/tracker.log $APP_DIR/agent_run.log"
echo "=============================================================="
