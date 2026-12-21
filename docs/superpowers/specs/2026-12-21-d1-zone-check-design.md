# Thiết kế: chặn vào lệnh ngay tại vùng cản D1 khi D1 đi ngược hướng lệnh

Ngày: 21/12/2026 · Áp cho: `trend-pullback`, `breakout-volume`

## Vì sao

Từ ID 40 đến 47 có 8 lệnh LONG thua liên tiếp: 4 trend-pullback (40, 42, 46, 47) và 4 breakout-volume
(41, 43, 44, 45). #48 VET (trend-pullback) đang mở và đã đi ngược 0.82R. Bối cảnh chung: BTC D1 đang
downtrend sâu (khoảng 46–47k, trong khi EMA50 khoảng 58k và EMA200 khoảng 69k), độ rộng thị trường chỉ
15–20% coin tăng trong 24h. Xu hướng tăng H4 của các coin thực chất là **nhịp hồi trong downtrend D1**.

Theo trader (người dùng), đánh theo xu hướng H4 là đúng, vì đây là daily trading chứ không phải swing.
Long ăn nhịp hồi của downtrend D1 cũng được. Lỗi là **long khi giá đã chạm vùng cản mạnh của D1**. Đo
lại cấu trúc D1 tại thời điểm vào (script nháp, chưa commit):

| ID | Coin | D1 | Entry so với vùng cản D1 | Kết quả |
|---|---|---|---|---|
| 40 | ADA | downtrend | entry 0.1342 nằm trong vùng: đỉnh thấp hơn 9/12 ở 0.1335 + các đáy cũ đã bị phá 0.1331–0.1354 | -1R, MFE 0.05R |
| 46 | AAVE | downtrend | entry 95.2, cách đỉnh thấp hơn 10/12 ở 95.7 khoảng 0.07 ATR D1 | -1R, MFE 0.24R |
| 48 | VET | downtrend | entry 0.004623 nằm trong vùng: các đáy cũ đã bị phá 0.00445–0.00489 + EMA50 D1 0.00475 | đang -0.8R |
| 47 | ALGO | trên EMA50/200 | không phải ngược D1 | -1R (thua theo cú rơi của BTC) |
| 42 | PEPE | vừa phá lên | không phải ngược D1 | -1R, MFE 0.99R |
| 34, 35, 37, 38 | VVV, PEPE | **D1 tăng** | sát đỉnh D1 (0.02–0.1 ATR D1) nhưng phá qua được | **thắng** |

Với 4 lệnh breakout-volume thua:

| ID | Coin | D1 | Entry so với vùng D1 | Luật này chặn? |
|---|---|---|---|---|
| 43 | ZEC | downtrend (dưới EMA50 2 ATR D1) | vừa nhích lại lên trên các đáy cũ đã bị phá 679 / 682 (0.10–0.13 ATR D1) | **có** |
| 45 | SOL | downtrend (dưới EMA50 2.6 ATR D1) | đỉnh thấp hơn 9/12 ở 63.25, cách 0.70 ATR D1 | không (chỉ chặn nếu tol ≥ 0.7) |
| 41 | ENA | sát EMA50, nhưng entry đã vượt EMA50 và mọi đỉnh D1 gần | không ở vùng | không |
| 44 | VVV | D1 tăng | — | không |

Như vậy với breakout, luật chỉ giải thích được ZEC. Ba lệnh 43, 44, 45 vào cùng một nến H1 (13:00 UTC
ngày 20/12), đúng lúc BTC quét lên 47,450 rồi sập, tức là thua theo một cú phá giả của cả thị trường.
Luật này không xử lý chuyện đó. Áp luật cho breakout chủ yếu dựa vào tính đối xứng với trend-pullback,
nên replay của breakout càng quan trọng.

Từ bảng này: luật phải **chỉ áp khi D1 đi ngược hướng lệnh**. Áp cho mọi trường hợp thì sẽ chặn luôn
4 lệnh thắng 34–38. Trader đã đồng ý: áp cho cả hai method, short làm đối xứng (vùng hỗ trợ D1 khi D1
đang tăng).

## Mục tiêu

- Long khi D1 đang giảm (short khi D1 đang tăng) mà entry đã ở trong hoặc sát một vùng cản mạnh của D1
  thì **ghi shadow** với mã riêng, không gửi tín hiệu.
- Giá chưa tới vùng cản D1 thì vẫn gửi bình thường, vẫn ăn nhịp hồi.
- Cả hai method dùng chung một luật, một module, một nhóm config.
- Sau vài tuần đọc được winrate của các setup bị chặn (Shadow Summary, `GET /stats?source=shadow`) để
  biết luật này đúng hay đang quá chặt.

## Không làm

- Không đổi luật xu hướng H4 của trend-pullback, không đổi luật phá vỡ của breakout-volume.
- Không áp cho liquidity-sweep: đó là setup đảo chiều, bản chất đã vào tại vùng.
- Không đổi Trade Reviewer.
- Không chặn ở `service/validate.py` (đã cân nhắc, xem phần Các cách làm).
- Không thêm vào screener: screener chỉ loại thô. Nếu loại ở screener thì sẽ mất dữ liệu shadow của các
  setup bị chặn.

## Không được xảy ra (anti-goals)

- Chặn lệnh khi D1 đang **cùng hướng** với lệnh (ví dụ D1 tăng, long phá qua đỉnh cũ như #34–38).
- Dùng nến D1 đang chạy để ra quyết định (vi phạm quy tắc 4 của CLAUDE.md).
- Đặt `if` quyết định vào lệnh trong `toolkit/`: toolkit chỉ trả fact + `checks`, SKILL quyết định.
- Đổi thứ tự hoặc ý nghĩa của các mã shadow đang có. Dữ liệu cũ phải còn so sánh được.

## Các cách làm đã cân nhắc

| Cách | Mô tả | Được / mất |
|---|---|---|
| **A. Điều kiện bắt buộc trong `checks`** (chọn) | Module chung tính fact D1, mỗi snapshot có thêm 1 `check`, SKILL map sang mã shadow | Đúng nguyên tắc toolkit chỉ trả fact, SKILL quyết định; khớp 7 điều kiện đang có; replay được. Vẫn dựa vào agent làm theo SKILL (đến nay agent làm đúng các `checks` khác) |
| B. Chặn ở `validate.py` | Service lấy D1 rồi từ chối, thành shadow `rejected_by_service` | Chắc chắn chặn được, nhưng `validate.py` dành cho ràng buộc số học kiểm chứng được, đây là nhận định chiến lược; mã shadow bị gộp chung; mỗi lệnh tốn thêm request |
| C. Chỉ cảnh báo trên tin Telegram | Thêm dòng ⚠️, vẫn gửi | Trader đã nói phải shadow, nên bỏ |

Trader chọn **A**.

## Thiết kế

### 1. Fact D1: module mới `toolkit/htf_zones.py`

Một hàm thuần, ví dụ `d1_zone_facts(d1: DataFrame, direction: str, entry: float, cfg) -> dict`. Hàm
chỉ dùng các nến D1 **đã đóng**: snapshot lấy qua `fetch_ohlcv(..., now=now)`, replay cắt tại nến
quyết định. Hàm không gọi mạng, để replay gọi lại được y hệt.

Mô tả cho LONG; SHORT lật lại hoàn toàn (đỉnh ↔ đáy, cản ↔ hỗ trợ, trên ↔ dưới).

- **D1 ngược hướng** (`counter_trend`): close D1 < EMA50 D1, **hoặc** hai đỉnh swing D1 gần nhất đi xuống
  và hai đáy swing D1 gần nhất đi xuống (LH + LL). Kèm `counter_reasons` để biết điều nào đúng. *(Mình
  chọn "hoặc". Replay sẽ so với chỉ EMA50 và chỉ cấu trúc.)*
- **Các vùng cản** (`zones`), mỗi vùng có `type`, `level`, `distance_atr` = (level − entry) / ATR D1:
  - `lower_high`: đỉnh swing D1 gần nhất **thấp hơn** đỉnh swing trước nó.
  - `broken_support`: đáy swing D1 cũ (trong `lookback_days`) **cao hơn** đáy thấp nhất kể từ đó,
    tức là đã bị phá xuống và giờ nằm trên giá đáy.
  - `ema50`: EMA50 D1.
  - Swing D1 dùng fractal `swing` nến mỗi bên. Nến swing nào chưa đủ `swing` nến bên phải (tức chưa xác
    nhận) thì không tính.
- **Đã chạm** (`at_zone`): có vùng với `-above_tol_atr ≤ distance_atr ≤ below_tol_atr`. Nghĩa là entry
  còn dưới vùng nhưng cách không quá `below_tol_atr` ATR D1, hoặc đã nhích qua vùng nhưng chưa quá
  `above_tol_atr`. #40 ADA nằm trong trường hợp nhích qua (0.1342 so với 0.1335). Giá đã đóng D1 vượt vùng
  xa hơn `above_tol_atr` thì vùng đó coi như đã bị phá.
- `nearest`: vùng gần nhất ở phía cản. Dùng cho dòng Telegram và cho người đọc.
- Kết quả: `{counter_trend, counter_reasons, atr_d1, zones, nearest, at_zone, blocked}` với
  `blocked = counter_trend and at_zone`.

Config mới `d1_zones` trong `config/config.yaml`, dùng chung cho cả hai method. Giá trị ban đầu (sẽ chỉnh
bằng replay):

```yaml
d1_zones:
  bars: 150            # số nến D1 lấy về (EMA50 + lookback)
  swing: 3             # fractal mỗi bên
  lookback_days: 90    # tìm broken_support / lower_high trong bấy nhiêu ngày
  below_tol_atr: 0.3   # entry dưới vùng không quá chừng này ATR D1 = đã chạm
  above_tol_atr: 0.3   # entry đã qua vùng không quá chừng này = vẫn trong vùng
  zone_types: [lower_high, broken_support, ema50]
  counter_trend: any   # ema50 | structure | any: định nghĩa "D1 ngược hướng", chọn theo replay
```

Mỗi method có công tắc riêng `method.methods.<tên>.d1_zone_check: true|false` (mặc định `true`). Tắt
thì snapshot vẫn tính và trả fact `d1_zone`, nhưng check luôn đạt. Dùng khi replay chỉ ủng hộ một trong
hai method. *(Mình chọn.)*

### 2. Gắn vào hai snapshot

- **trend-pullback** (`toolkit/market.py`): `build_snapshot` lấy thêm D1 (thêm 1 request). Gọi
  `d1_zone_facts` với entry = giá đóng LTF (entry của method này). Kết quả đặt ở `review.d1_zone`.
  Thêm `checks.clear_of_d1_zone = not blocked`, đặt **cuối cùng** trong `checks`.
- **breakout-volume** (`toolkit/breakout.py`): `build_snapshot` lấy thêm D1. Gọi với entry =
  `geometry.entry_reference` (giá live). Kết quả đặt ở `breakout.d1_zone`. Thêm
  `breakout.checks.clear_of_d1_zone`, đặt cuối. `screen_symbol` **không** xét check này (screener
  không gọi D1).
- High-Q của trend-pullback đã yêu cầu mọi `checks` đạt, nên tự động bao luôn check mới.

Đặt cuối để mã shadow mới chỉ gom những setup **đã đạt mọi điều kiện khác**. Nhờ đó winrate của nhóm
`d1_zone` chính là winrate của các lệnh lẽ ra đã được gửi đi, và các mã cũ không đổi nghĩa.

### 3. SKILL và mã shadow

- `shared/schemas.py::SkipReason` thêm **`d1_zone`**, một mã cho cả hai hướng (hướng có sẵn trong
  dòng shadow).
- `.claude/skills/trend-pullback/SKILL.md`:
  - Thêm "Điều kiện bắt buộc 4 — chưa tới vùng cản D1" sau điều kiện 3: `review.checks.clear_of_d1_zone`
    là false thì shadow `d1_zone`.
  - Thêm 1 dòng vào danh sách mã shadow.
  - Giải thích ngắn bằng lời trader: D1 ngược hướng là bình thường, vì đang ăn nhịp hồi. Chỉ bỏ khi
    nhịp hồi đã chạm cản D1.
- `.claude/skills/breakout-volume/SKILL.md`: thêm 1 dòng vào bảng `checks.*` → `skip_reason`, đặt cuối.
- Cập nhật mô tả field trong SKILL (`review.d1_zone`, `breakout.d1_zone`) để agent biết đọc gì nếu cần
  nhắc trong `reasons`.

### 4. Telegram, Sheet, stats

- **Scorecard** (`toolkit/scorecard.py`): cả hai method thêm 1 dòng. Bản nháp, cần trader duyệt chữ
  trước khi code (theo nguyên tắc tin Telegram viết bằng lời thường):
  - D1 cùng hướng: `✅ D1 cùng chiều lệnh`
  - D1 ngược hướng, chưa tới cản: `✅ D1 đang hồi, cản D1 còn cách 1.4 ATR ngày`
  - Không đọc được D1 (thiếu dữ liệu): `➖ Không đủ dữ liệu D1`

  Tin tín hiệu chỉ được gửi khi check đạt, nên không có dòng ⚠️ cho trường hợp đã chạm cản.
- Sheet và `GET /stats`: không cần sửa. `by_skip_reason` và Shadow Summary tự thêm nhóm `d1_zone`.
  Kiểm lại bằng test.

### 5. Replay trước khi cho chạy live

Mẫu forward chỉ có 3 lệnh khớp kịch bản, chưa đủ để chọn ngưỡng. Replay cơ học, không gọi LLM, dùng
data 15m có sẵn (`data/research/hist/raw`, 64 coin, 2024-06 .. 2026-07), gộp lên D1:

- **trend-pullback**: `scripts/research/review_replay.py`, event `trend`.
- **breakout-volume**: `scripts/research/breakout_replay.py`.
- Chia dev < 2025-07-01 ≤ validation, giống các replay trước. Holdout đã dùng, không đọc.
- Mỗi method so: (a) luật hiện tại; (b) + `clear_of_d1_zone` với vài biến thể (định nghĩa ngược hướng:
  EMA50 / cấu trúc / hoặc; tol 0.2 / 0.3 / 0.5; từng loại vùng riêng lẻ).
- Bảng cho mỗi biến thể: số lệnh giữ lại / bị chặn; winrate, expectancy sau phí của **nhóm bị chặn** và
  **nhóm giữ lại**; tổng R.
- **Luật đáng giữ** khi nhóm bị chặn có expectancy thấp hơn rõ so với nhóm giữ lại (lý tưởng là âm), ở cả
  dev lẫn validation, và expectancy của nhóm giữ lại không tệ hơn luật hiện tại.
- Thêm kiểm forward: chạy `d1_zone_facts` trên các lệnh thật 34–48. Kỳ vọng chặn 40, 46, 48 và không
  chặn 34, 35, 36, 37, 38. Lệch thì xem lại định nghĩa trước khi replay.
- Dữ liệu 15m local bắt đầu từ 2024-06, mà EMA50 + lookback 90 ngày cần khoảng 5 tháng D1 trước nến
  đầu tiên. Replay lấy thêm **nến D1 dài hơn từ API public của Binance** (không cần key), cache vào
  `data/research/hist/d1/`, để không mất khoảng 40% giai đoạn dev. *(Mình chọn.)*
- Người xây đề xuất biến thể tốt nhất theo tiêu chí "luật đáng giữ" ở trên, nhưng **trader chọn** từ bảng
  kết quả, rồi đặt vào config (`counter_trend`, `below_tol_atr`, `above_tol_atr`, `zone_types`,
  `d1_zone_check` của từng method).
- Kỳ vọng forward cho breakout: chặn #43, không chặn #41, #44, #45. #36 LTC (thắng) không bị chặn.
  #39 HYPE (hết hạn, -0.26R) chặn hay không đều được.
- Kết quả ghi vào `docs/research/d1-zone.md`. Replay ra xấu (luật làm tệ hơn) thì **báo trader trước**,
  trader quyết định có vẫn đưa lên live như luật forward-test hay không. Hệ thống là scanner cho trader,
  replay không phải cửa chặn tự động.

### 6. Kiểm thử

- `tests/test_htf_zones.py`: chuỗi D1 dựng tay cho từng trường hợp: D1 giảm + entry trong vùng
  `lower_high` → blocked; D1 giảm + entry còn xa → không; D1 tăng + entry sát đỉnh → không (trường hợp
  #34–38); entry vừa nhích qua vùng (#40) → blocked; SHORT đối xứng; nến D1 đang chạy bị bỏ qua; thiếu dữ
  liệu (ít nến hơn EMA50) → `counter_trend` None và check đạt (không chặn khi không biết).
- Test snapshot của hai method: có `d1_zone` và check mới nằm cuối `checks`.
- `tests/test_strategies.py` / `tests/test_breakout.py` vẫn xanh. Bất biến "không method nào chặn method
  khác" không đổi.
- Test SkipReason mới đi qua `POST /shadow-setups` và xuất hiện trong `by_skip_reason`.

### 7. Triển khai

Làm trên nhánh riêng. Trader duyệt chữ Telegram và kết quả replay **trước** khi merge. Hỏi trước khi
push/deploy. Sau deploy: cập nhật CLAUDE.md (mục bản rà soát chiến lược + bảng config) và memory.

## Phần để người xây tự quyết

- Tên hàm và vị trí chính xác trong cấu trúc snapshot, miễn giữ đúng tên `checks.clear_of_d1_zone` và
  mã `d1_zone`.
- Cách tính ATR D1: dùng `toolkit/indicators.py` (ATR theo `risk.atr_period`).
- Gom các vùng sát nhau thành một hay để riêng: để riêng là đủ, vì `at_zone` chỉ cần một vùng thoả.
- Cách cache D1 trong replay.
