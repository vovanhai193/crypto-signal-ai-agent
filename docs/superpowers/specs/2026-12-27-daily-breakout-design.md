# Method shadow `daily-breakout`: phá biên độ ngày kèm volume

Trạng thái: **trader đã duyệt 27/12/2026**: có gửi tin THEO DÕI, có giữ ETH. Số liệu: [`docs/research/daily-breakout.md`](../../research/daily-breakout.md).

## Mục đích

Trader muốn học từ các chiến lược bên ngoài và đưa phần đáng tin vào dự án. Đây là luật duy nhất còn dương trên BTC ở giai đoạn tác giả không đưa ra.
Chạy shadow để có dữ liệu thật; mỗi shadow mới gửi 1 tin THEO DÕI, không gửi tín hiệu.

**Làm được:** ghi đúng các lệnh luật sinh ra từ nay, chấm bằng tracker sẵn có, xem ở `Shadow Summary` và `GET /stats?source=shadow`.

**Không làm:** không tín hiệu vào lệnh trên Telegram (tin THEO DÕI không có entry/SL/TP), không chiếm trần, không altcoin ngoài danh sách, không nới guardrail, không đổi method khác, không đặt lệnh.

**Hỏng nếu:** model tự thêm điều kiện làm lệch luật, hoặc lệnh vào trễ nhiều giờ mà vẫn được ghi.

## Luật

| | |
|---|---|
| Coin | `BTC/USDT:USDT` (chính), `ETH/USDT:USDT` (phụ, thống kê riêng) |
| Nến quyết định | Nến D1 UTC đã đóng gần nhất |
| Vào | \|đóng − đóng hôm trước\| > 0.4 × biên độ hôm trước **và** volume > 1.2 × trung bình 20 ngày, theo chiều phá |
| Entry | Giá live (giữa bid/ask) lúc snapshot, khoảng 0h08 UTC = 7h08 giờ VN |
| SL | 1.5% |
| TP | 1 TP ở 9.5R, đóng hết. Có vì schema bắt buộc TP và `risk.max_rr` = 10; thực tế hầu hết lệnh đóng ở SL hoặc hết giờ |
| Hết giờ | 5 nến D1 |
| Quản lý | Không chốt từng phần, không dời SL |

## Các cách đã cân nhắc

1. **Method mới theo khung sẵn có (chọn).** Có SKILL, qua `POST /signals`, dùng lại tracker, Sheet, thống kê. Bật live sau này chỉ là đổi `mode`. Đổi lại:
   model vẫn được gọi (~8 lần/tháng, chi phí không đáng kể) và có thể tự bỏ lệnh.
2. **Script chỉ code, ghi thẳng `POST /shadow-setups`.** Đo luật sạch nhất, nhưng thêm một đường chạy riêng và phải làm lại khi muốn bật live.
3. **Sửa `breakout-volume`.** Không hợp: khác khung giờ, SL và cách thoát; trộn vào sẽ không biết phần nào tạo ra kết quả.

Rủi ro của cách 1 (model tự bỏ lệnh) được đo sẵn: dòng `SO SÁNH` trong log đặt quyết định của code cạnh quyết định của model.

## Thành phần

- **`toolkit/daily_breakout.py`**
  - `facts(d1, cfg)`: hàm thuần trên nến đã đóng: chiều, `break_ratio`, `rel_volume`, `checks` = `range_break`, `volume`.
  - `geometry(...)`, `computed_setup(...)`, `build_snapshot(...)` (tôn trọng `now` như các method khác).
  - `run_screener(cfg, method)`: chỉ xét `daily_breakout.symbols`, không quét universe. Loại coin không đạt `checks`, hoặc nến D1 đã đóng quá
    `max_delay_minutes`: chạy tay lúc trưa sẽ không ghi một lệnh trễ.
- **`toolkit/strategies.py`**: 1 dòng `Strategy(...)`, `facts="daily_breakout"`, không `skip_reasons` (screener đã lọc, như breakout-volume), không
  `chart`, không `scan`.
- **`toolkit/scorecard.py`**: khối điểm ngắn (phá bao nhiêu lần biên độ, volume bao nhiêu lần) và thân tin THEO DÕI (`watch_note`).
- **`.claude/skills/daily-breakout/SKILL.md`**: ngắn. `checks` đạt thì gọi `emit_signal` với đúng số trong `geometry`, không thêm điều kiện. Nêu rõ khi nào
  không dùng: coin ngoài danh sách, dữ liệu thiếu. `confidence` cố định 0.5.
- **`shared/config.py`**: `DailyBreakoutConfig`, `extra="forbid"`.
- **Service**: không đổi logic. Cần build lại container vì config và registry nằm trong image; thiếu bước này thì `POST /signals` trả `unknown_method`.

```yaml
timeframes.presets:
  daily: { htf: 1d, ltf: 1d, htf_bars: 60, ltf_bars: 60 }

method.methods:
  daily-breakout:
    mode: shadow
    shadow_watch: true
    timeframes: daily
    cron: "8 0 * * *"          # 7h08 giờ VN; tránh :01 :02 :04 :06
    max_candidates_per_run: 2
    expire_after_bars: 5
    d1_zone_check: false
    management: { partials_one_tp: [], lock_at_r: null }

daily_breakout:
  symbols: ["BTC/USDT:USDT", "ETH/USDT:USDT"]
  break_ratio: 0.4
  min_rel_volume: 1.2
  volume_mean_bars: 20         # tính cả nến phá
  sl_pct: 1.5
  tp_r: 9.5
  max_delay_minutes: 60
  confidence: 0.5
```

## Chỗ dễ sai

- **Hết giờ:** tracker đếm nến sau `candle_ts`. `candle_ts` = giờ mở của nến phá, nên 5 nến D1 kết thúc đúng 5 ngày sau giờ vào. Cần test.
- **Hai chiều cùng lúc:** bảng shadow giữ 1 lệnh mở mỗi (coin, chiều, method), nên LONG và SHORT có thể cùng mở. Replay kiểu này: BTC +0.45R với TP 10R.
- **Chạy lại trong ngày:** nếu lệnh đã dính SL trong vòng 60 phút, chạy tay lần nữa có thể ghi trùng. Chấp nhận: cron chỉ chạy một lần.
- **Lỡ một lượt cron = mất tín hiệu ngày đó.** Không tự chạy bù.
- **Monitor:** `agent_stale_minutes` = 90 dành cho cron mỗi giờ. Báo cáo 01:20 UTC vẫn trong hạn (72 phút), nhưng chạy monitor vào giờ khác sẽ báo cron cũ.
  Monitor phải tính hạn theo lịch cron của từng method: lượt gần nhất phải mới hơn giờ cron gần nhất đã qua.
- **Nến ngày:** giữ biên ngày UTC, không đổi sang giờ VN.

## Kiểm thử

- `facts` trên chuỗi nến biết trước: LONG, SHORT, đúng bằng ngưỡng, thiếu volume, thiếu dữ liệu.
- `facts` cho cùng tín hiệu với `scripts/research/daily_breakout.py` trên cùng nến BTC (chạy tay, vì cần `data/research/`).
- Lệnh có TP 9.5R qua được `validate.py`; hết giờ đúng 5 ngày; screener bỏ nến đã đóng quá 60 phút; monitor không báo sai.
- Bất biến giữa các method live trong `tests/test_breakout.py` không đổi.

## Đánh giá

BTC + ETH cho khoảng 8 lệnh/tháng. Độ lệch mỗi lệnh ~3R, nên **40 lệnh (~5 tháng) vẫn có sai số ~0.5R, lớn hơn cả mức lãi kỳ vọng**.
Shadow không thể chứng minh luật có lãi trong vài tháng. Nó trả lời được:

1. Sau ~10 lệnh: code có ghi đúng lệnh như replay trên cùng nến không? Model có tự bỏ lệnh không?
2. Sau ~40 lệnh: kết quả có sụp hẳn so với replay không (dưới −0.6R trung bình thì dừng)?

Giữa chừng không chỉnh ngưỡng. BTC là kết quả chính, ETH đọc riêng. Bật live là quyết định của trader; khi đó phải xem lại trần
`max_active`, quan hệ với Desk, và thời hạn 5 ngày.

## Trader đã quyết định (27/12/2026)

1. Gửi tin THEO DÕI khi có shadow mới: **có**.
2. Giữ ETH: **có**, thống kê riêng.

Sau review code (27/12/2026): TP 9.9R → 9.5R, vì 9.9 sát trần 10 tới mức AI làm tròn giá là bị từ chối (replay BTC +0.437 → +0.431R, ETH +0.408 → +0.381R).
