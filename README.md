# crypto-futures-signal

Hệ thống **phát hiện tín hiệu** trading crypto futures (entry / SL / TP kèm lý do), gửi qua Telegram. Một AI agent
đọc thị trường và đề xuất; code kiểm chứng mọi đề xuất trước khi nó tới tay trader. Trader tự quyết định và tự đặt lệnh.

**KHÔNG phải trading bot — không bao giờ đặt lệnh.** Chỉ dùng public market data của Binance, không có API key sàn,
không có code đặt order.

Đang ở giai đoạn **forward paper test** trên EC2: chạy live và ghi tín hiệu để đo. Chạy lại dữ liệu cũ cho thấy hai chiến lược
đang live **chưa có lãi sau phí** (khoảng −0.05R mỗi lệnh), nên coi tín hiệu là gợi ý để xem chart, không phải lệnh nên vào.

Quy tắc, chi tiết từng phần và cách thêm chiến lược nằm ở [`CLAUDE.md`](./CLAUDE.md) — đọc trước khi sửa code.

## Kiến trúc

| | Chạy ở đâu | Việc của nó |
|---|---|---|
| **Agent** | `scripts/local_run.py`, cron trên VPS, model qua OpenRouter | Quét coin, đọc fact, đề xuất tín hiệu theo `SKILL.md` |
| **Service** | Container `app` (`localhost:8000`) | Kiểm tra, lưu SQLite, gửi Telegram, theo dõi SL/TP, thống kê, Google Sheet |
| **Bot** | Container `bot` | Nút bấm và tin trả lời trên Telegram cho lệnh real |
| **Reviewer** | `scripts/trade_review.py`, cron | Một model khác đọc nến độc lập rồi nhận xét tín hiệu; chỉ tư vấn |

Đường đi của một tín hiệu:

1. **Screener** (code) chọn coin, **bộ lọc** (code) bỏ coin thiếu điều kiện bắt buộc mà không tốn tiền gọi model.
2. **Agent** đọc snapshot do code tính sẵn rồi đề xuất. Mọi con số SL/TP/RR đều do code tính.
3. **Service** kiểm tra: `service/validate.py` (RR, phía SL, độ lệch giá, trùng lặp, trần số lệnh), `service/repeat.py` (còn lệnh mở
   cùng coin + hướng thì phải tốt hơn), `service/desk.py` (chặn lệnh ra dồn, trần 70 tín hiệu/tuần).
4. Đạt thì gửi Telegram. Setup có đủ entry/SL/TP mà bị bỏ thì phần lớn lưu thành **shadow**: vẫn chấm điểm, không gửi tin tín hiệu.
5. **Tracker** theo dõi tới khi chạm SL/TP hoặc hết giờ, báo kết quả bằng cách trả lời tin gốc.

## Chiến lược

| Chiến lược | Trạng thái | Khung giờ | Lịch quét | Giữ tối đa |
|---|---|---|---|---|
| [`trend-pullback`](./.claude/skills/trend-pullback/SKILL.md): thuận xu hướng, vào khi nhịp hồi phản ứng tại vùng | live | H4 / H1 | mỗi giờ | 48h |
| [`liquidity-sweep`](./.claude/skills/liquidity-sweep/SKILL.md): đảo chiều sau khi giá quét thanh khoản | live | H4 / H1 / M15 | mỗi 15 phút | 24h |
| [`breakout-volume`](./.claude/skills/breakout-volume/SKILL.md): nến mạnh phá mốc cấu trúc, volume lớn | shadow, chỉ gửi tin THEO DÕI | H4 / H1 | mỗi giờ | 24h |
| [`daily-breakout`](./.claude/skills/daily-breakout/SKILL.md): nến ngày phá mạnh kèm volume, chỉ BTC và ETH | shadow, chỉ gửi tin THEO DÕI | D1 | 7h08 sáng (giờ VN) mỗi ngày | 5 ngày |
| [`wave-pullback`](./.claude/skills/wave-pullback/SKILL.md): hồi về một vùng có chấm điểm trong một sóng H4 chưa phá đáy cũ | live, volume thấp thì chỉ gửi tin THEO DÕI | H4 / H1 | mỗi giờ | 10 ngày |
| [`sweep-shift`](./.claude/skills/sweep-shift/SKILL.md): quét đỉnh/đáy lớn rồi H1 đổi hướng, giữ để ăn sóng, 18 coin | live | H4 / H1 | mỗi giờ | 20 ngày |

Trạng thái, lịch và các ngưỡng nằm ở `method.methods` trong [`config/config.yaml`](./config/config.yaml); bảng trên chỉ để đọc nhanh.

## Các loại tin Telegram

| Tin | Ý nghĩa |
|---|---|
| 📡 SCANNER | Tín hiệu mới, chạm TP1, dời SL, đóng lệnh. Tín hiệu mới có nút **Vào lệnh / Sửa rồi vào / Bỏ qua** |
| 💼 LỆNH REAL | Lệnh trader tự đặt trên Binance và báo cho bot theo dõi; hệ thống không đặt hay huỷ gì trên sàn |
| REVIEW | Nhận xét của Reviewer về một tín hiệu |
| 👀 THEO DÕI | Nhắc mở chart, chưa phải tín hiệu, không có entry/SL/TP |

Ngoài ra có báo cáo tình trạng hệ thống mỗi sáng 8h20 (giờ VN) và cảnh báo khi có lỗi.

## Cài đặt

Cần Python ≥ 3.12, [`uv`](https://docs.astral.sh/uv/) và Docker.

```bash
uv sync
cp .env.example .env
```

| Biến trong `.env` | Dùng cho |
|---|---|
| `SIGNAL_API_TOKEN` | Bắt buộc. Chuỗi tự đặt, agent và bot dùng để gọi service |
| `DATABASE_URL` | Giữ nguyên; docker compose tự trỏ vào volume |
| `OPENROUTER_API_KEY` | Agent và Reviewer |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Gửi tin. Để trống thì service vẫn chạy, chỉ không gửi được |
| `TELEGRAM_OWNER_ID` | User id của trader. Để trống thì tin không có nút và container `bot` không chạy |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Chỉ khi bật Google Sheet |

Secret chỉ nằm trong `.env`, không đưa vào YAML hay prompt.

## Chạy ở máy cá nhân

**Test** (không cần mạng, không tốn tiền):

```bash
uv run pytest
uv run pytest tests/test_validate.py -v
```

**Xem fact thị trường** (Binance public API, không cần key, không gọi AI):

```bash
uv run python -m toolkit.screener                         # candidate của trend-pullback
uv run python -m toolkit.market snapshot BTC/USDT:USDT
uv run python -m toolkit.sweep screen                     # liquidity-sweep; có cả `snapshot <symbol>`
uv run python -m toolkit.breakout screen                  # breakout-volume; có cả `snapshot <symbol>`
uv run python -m scripts.watch --dry-run                  # tin THEO DÕI của trend-pullback
```

**Service**:

```bash
docker compose -f service/docker-compose.yml up -d --build app
curl localhost:8000/health
curl localhost:8000/signals -H "Authorization: Bearer <SIGNAL_API_TOKEN>"
curl localhost:8000/stats   -H "Authorization: Bearer <SIGNAL_API_TOKEN>"
docker compose -f service/docker-compose.yml down         # thêm -v là XOÁ luôn database
```

Chỉ bật `app`, **không bật `bot` ở máy cá nhân bằng token của server**: mỗi token Telegram chỉ một tiến trình được đọc, hai bên sẽ giành nhau.
Endpoint, mã lỗi và dữ liệu mẫu: [`docs/api.md`](./docs/api.md).

**Agent** (gọi model thật, tốn credit):

```bash
uv run python -m scripts.local_run BTC/USDT:USDT --dry-run              # 1 coin, không gửi gì lên service
uv run python -m scripts.local_run --method liquidity-sweep --dry-run   # quét bằng chiến lược khác
uv run python -m scripts.local_run                                      # gửi thật, như cron trên VPS
```

**Tracker** phải chạy trong container, vì database nằm trong volume của nó:

```bash
docker compose -f service/docker-compose.yml exec -T app uv run python -m service.tracker
```

## Triển khai

Service, bot và các cron chạy chung một EC2: [`deploy/README.md`](./deploy/README.md). `deploy/provision.sh` cài Docker, `uv`, dựng container và sinh
cron từ config; chạy lại được nhiều lần, và phải chạy lại khi đổi lịch hoặc khung giờ. Google Sheet: mục "Setup Google Sheet" trong `CLAUDE.md`.

## Cấu trúc thư mục

```
config/config.yaml   # nguồn sự thật cho mọi tham số
.claude/skills/      # phương pháp của từng chiến lược và của Reviewer, viết bằng lời
toolkit/             # fact thị trường: chỉ báo, vùng, pool, snapshot, screener; không quyết định vào lệnh
scripts/             # agent, bộ lọc, Reviewer, tin THEO DÕI, monitor, sinh cron
scripts/research/    # script chạy lại dữ liệu cũ để thử ý tưởng (cần data/research/, không có trong git)
service/             # API, kiểm tra tín hiệu, database, tracker, lệnh real, Telegram, thống kê, Google Sheet
bot/                 # bot Telegram nhận nút bấm và tin trả lời, chỉ gọi service
shared/              # schema config và dữ liệu dùng chung
deploy/              # cài đặt VPS và script cho cron
tests/               # pytest
docs/api.md          # tài liệu API
docs/research/       # kết quả đo đứng sau từng luật, kể cả những ý tưởng không đạt
docs/superpowers/    # bản thiết kế và kế hoạch từng tính năng
```

## Chưa làm

- Sao lưu định kỳ `signals.db` (hiện chỉ nằm trong một Docker volume).
- Dashboard public (cần domain + TLS).

Agent chủ động **không đọc tin tức**: phương pháp chỉ dựa trên dữ liệu thị trường.
