# Deploy lên EC2

Kiến trúc: **service + agent loop chạy chung 1 instance**. Agent
(`scripts/local_run.py`) gọi service qua `http://localhost:8000`
(`config/config.yaml`'s `service.base_url`) — không cần domain/TLS riêng ở
giai đoạn này. Dashboard public (nếu làm sau) mới cần Caddy + TLS + domain.

## 1. Launch EC2

- **Instance type:** `t3.small` (2 vCPU, 2GB RAM) — `t3.micro` (1GB) dễ bị
  OOM khi Docker + pandas/numpy cùng chạy. Xem lại lý do trong lịch sử chat
  nếu cần.
- **AMI:** Ubuntu 22.04/24.04 LTS hoặc Amazon Linux 2023 — `provision.sh`
  tự nhận diện cả hai.
- **Storage:** 20GB gp3 là đủ dư (SQLite + Docker image + log).
- **Security Group:**
  - SSH (22) — chỉ mở cho IP của bạn, không mở `0.0.0.0/0`.
  - **Không mở port 8000** — service chỉ bind `127.0.0.1` (xem
    `service/docker-compose.yml`), agent/tracker gọi nội bộ qua localhost,
    không cần truy cập từ ngoài.
- **Key pair:** để SSH vào quản trị máy — khác với SSH deploy key ở bước 3
  bên dưới (đó là key để máy chủ tự `git clone` repo, không phải key để
  bạn SSH vào máy).

## 2. SSH vào máy, lấy script

Repo là **private**, nên chưa clone được gì trước khi có deploy key (bước
3) — copy script qua trước bằng `scp`, hoặc dán nội dung
`deploy/provision.sh` vào máy bằng tay:

```bash
scp deploy/provision.sh ubuntu@<EC2-IP>:/tmp/provision.sh   # user: ubuntu (Ubuntu) hoặc ec2-user (Amazon Linux)
ssh ubuntu@<EC2-IP>
chmod +x /tmp/provision.sh
```

## 3. Chạy provision.sh

```bash
sudo /tmp/provision.sh
```

Script sẽ (idempotent — chạy lại an toàn):
1. Cài Docker + Compose plugin (nhánh theo Ubuntu/Amazon Linux).
2. Tạo 1 SSH deploy key mới (nếu máy chưa có) và **in public key ra màn
   hình**.
3. Thử clone repo vào `/opt/crypto-futures-signal`.

Ở bước 3, lần đầu chạy **sẽ thất bại** vì GitHub chưa biết deploy key này —
đó là kỳ vọng, không phải lỗi. Làm tiếp bước 4 rồi chạy lại script.

## 4. Thêm deploy key vào GitHub

Copy public key script vừa in ra, vào:
`https://github.com/vovanhai193/crypto-signal-ai-agent/settings/keys`
→ **Add deploy key** → dán key → **KHÔNG tick "Allow write access"** (máy
chủ chỉ cần đọc code, không bao giờ cần push).

Sau đó chạy lại:
```bash
sudo /tmp/provision.sh
```
Lần này sẽ clone được, chạy tiếp các bước còn lại: cài `uv`, `uv sync`,
tạo khung `.env`, `docker compose up -d --build`, dọn cache build Docker cũ (giữ ~1GB), cài cron (`tracker.py`
mỗi 5 phút, Google Sheet mỗi 30 phút, backup database mỗi ngày, `deploy/run_agent.sh --method <tên>` (agent, có `flock`) — mỗi method một dòng, lịch lấy từ `method.methods.<tên>.cron` qua `scripts/deploy_cron.py` (trend-pullback `:02` mỗi giờ, liquidity-sweep `1,16,31,46`, breakout-volume `:04` mỗi giờ, daily-breakout 0h08 UTC mỗi ngày, wave-pullback `:03` mỗi giờ), `deploy/run_review.sh` (Trade Reviewer, khoá riêng, lịch `reviewer.cron`, log `review.log`), `deploy/run_watch.sh` (tin "theo dõi", khoá riêng, lịch `trend_watch.cron`, log `watch.log`), `scripts.monitor`
(báo Telegram tình trạng hệ thống + credits OpenRouter) mỗi ngày một lần lúc 8h20 sáng giờ VN (`20 1 * * *` UTC)), cài logrotate.

## 5. Điền secret thật

Script **không tự điền secret** (không đáng tin để đặt secret vào 1 script
chạy qua `sudo`/user-data, và user-data của EC2 nằm trong instance metadata
— không phải chỗ nên lưu bí mật). Sửa tay:

```bash
sudo nano /opt/crypto-futures-signal/.env
```

Điền tối thiểu:
```
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
TELEGRAM_OWNER_ID=...         # user id (số) của trader, xem mục "Lệnh real"
SIGNAL_API_TOKEN=...          # tự đặt 1 chuỗi ngẫu nhiên đủ dài
DATABASE_URL=sqlite:///signals.db   # giữ nguyên — compose tự override thành path trong volume
OPENROUTER_API_KEY=...        # scripts/local_run.py cần cái này (chạy trên host, không qua container)
GOOGLE_SERVICE_ACCOUNT_JSON=  # để trống nếu chưa bật Google Sheet (xem CLAUDE.md)
```

Rồi restart để container đọc `.env` mới:
```bash
cd /opt/crypto-futures-signal
sudo docker compose -f service/docker-compose.yml up -d   # KHÔNG dùng `restart`: nó giữ .env cũ
```

## 6. Kiểm tra

```bash
curl localhost:8000/health                          # {"status": "ok"}
curl -XPOST localhost:8000/signals \
  -H "Authorization: Bearer $SIGNAL_API_TOKEN" -H "Content-Type: application/json" \
  -d '{...}'                                        # xem docs/api.md để lấy payload mẫu

tail -f /opt/crypto-futures-signal/tracker.log       # chờ tới mốc chia hết cho 5 phút
tail -f /opt/crypto-futures-signal/agent_run.log     # trend-pullback: chờ tới mốc :02 hàng giờ
tail -f /opt/crypto-futures-signal/agent_liquidity-sweep.log   # liquidity-sweep: mỗi 15'
cat /etc/cron.d/crypto-futures-signal                # dòng agent sinh từ config
```

## Lệnh real (nút trên Telegram)

Container `bot` nhận nút bấm và tin trả lời của trader. Chỉ theo dõi, không đặt lệnh.

1. Lấy user id: nhắn cho bot một tin bất kỳ, rồi **trước khi** container `bot` chạy, mở
   `https://api.telegram.org/bot<TOKEN>/getUpdates` và đọc `message.from.id`. Điền vào `TELEGRAM_OWNER_ID` trong `.env`.
   Thiếu id này thì container `bot` không chạy và tin tín hiệu không có nút. `TELEGRAM_CHAT_ID` phải là chat riêng hoặc nhóm;
   trong kênh (channel) thì trả lời tin không hoạt động.
2. Chạy lại `provision.sh` (thêm cron `real_tracker` mỗi phút, container `bot`).
3. Tính `net_r` cho tín hiệu đã đóng từ trước, một lần:
   ```bash
   cd /opt/crypto-futures-signal
   sudo docker compose -f service/docker-compose.yml exec -T app uv run python -m service.costs --dry-run
   sudo docker compose -f service/docker-compose.yml exec -T app uv run python -m service.costs
   ```
4. Kiểm tra: `sudo docker compose -f service/docker-compose.yml logs bot` có dòng `bot started`; `tail real_tracker.log`.

- **Tắt:** `real.enabled: false` trong `config/config.yaml`, rồi `up -d --build`. Phần phát tín hiệu không đổi.
- **Không chạy bot ở máy cá nhân bằng token của server**: mỗi token chỉ một tiến trình được đọc, hai bên sẽ giành nhau (log ghi `409`).
  Muốn thử thì tạo bot khác.

## Vận hành sau khi đã chạy

- **Đổi code:** chạy lại `provision.sh` (idempotent): `cd /opt/crypto-futures-signal && sudo DEPLOY_USER=ubuntu bash deploy/provision.sh`. Nó pull, build, đổi chủ
  volume nếu cần (container không chạy bằng root), rồi chờ service trả lời `/health`; service hỏng thì script dừng ở đó.
- **Backup database:** mỗi ngày 17h40 UTC, 14 bản mới nhất, trong volume ở `/app/data/backups` (cùng ổ đĩa: mất máy là mất cả hai). Khôi phục:
  ```bash
  cd /opt/crypto-futures-signal && C="sudo docker compose -f service/docker-compose.yml"
  sudo rm /etc/cron.d/crypto-futures-signal && $C stop
  $C run --rm --no-deps -T app sh -c 'cd /app/data && mv signals.db signals.hong.db && rm -f signals.db-wal signals.db-shm && gunzip -c backups/signals-YYYYMMDD.db.gz > signals.db'
  sudo DEPLOY_USER=ubuntu bash deploy/provision.sh    # bật lại service và cron
  ```
- **Đổi lịch hoặc khung giờ của một method:** sửa `cron` / `timeframes` (và cân nhắc `expire_after_bars`, tính theo số nến LTF) trong
  `method.methods.<tên>` của `config/config.yaml`, rồi chạy lại `provision.sh`: script sinh lại `/etc/cron.d/crypto-futures-signal` từ config. Không sửa tay file cron,
  lần chạy sau sẽ ghi đè.
- **Tắt tạm agent/tracker:** `sudo rm /etc/cron.d/crypto-futures-signal`
  (service vẫn chạy bình thường, chỉ dừng các cron job).
- **Xem log đã xoay vòng:** `/etc/logrotate.d/crypto-futures-signal`, giữ
  8 tuần, nén `.gz`.
- **Dashboard public (chưa làm):** cần domain + Caddy + TLS, đổi
  `service.base_url` khỏi `http://localhost:8000`, và mở port 80/443 trên
  Security Group — ngoài phạm vi script này.
