# AI Agent Team cho trading: bản thiết kế khung

Trạng thái: **trader cho đưa vào master làm bản đồ 27/12/2026, để làm sau**; các câu hỏi mở ở cuối. Đây là bản đồ để mở rộng dần, chưa có code. Mỗi giai đoạn khi làm sẽ có thiết kế chi tiết
riêng. Thay phần "Để sau: Agent Team" của bản plan 19/12. Bản 2 (cùng ngày): thêm vàng và forex, gộp phần dùng được của đề xuất "Multi-Agent Trading System"
(11 agent + Orchestrator, MT5) mà trader đưa.

## Vì sao và để làm gì

Hiện nay trader tự quyết định và tự đặt lệnh, đích đến là tự động đặt lệnh (trader, 27/12); đội agent giúp **thấy nhiều hơn, thua ít vì lý do lặp lại hơn**. Muốn thêm vai trò mới sau này mà không phải đập đi
xây lại, và biết được vai trò nào thật sự có ích. Sau này thêm **vàng và forex** (giá từ MT5) vào cùng đội, không dựng hệ thống thứ hai.

**Hỏng nếu:** nhiều agent hơn nhưng không ai biết agent nào có ích; agent bàn với nhau rồi ra kết luận không truy được lý do; hết hạn mức OpenRouter làm
scanner đứng; có đường nào từ AI thẳng tới việc đặt lệnh.

## Đội hiện có

```
             mỗi method một Scanner                      sau khi gửi
 Binance ─► screener ─► bộ lọc ─► AI đọc ─► SERVICE ─► Telegram ─► Trader ─► lệnh real
                        (code)              validate      ▲                     │
                                            Desk (code)   │                     ▼
                                               │       Reviewer (AI)     tracker, /review (AI)
                                               ▼
                                         shadow: thứ bị giữ lại vẫn được chấm
```

| Vai trò | AI hay code | Quyền hiện nay | Biết có ích chưa |
|---|---|---|---|
| Scanner (3 method) | code lọc, AI viết kết luận | đề xuất | Chưa rõ AI thêm gì so với code: xem log `SO SÁNH` |
| Validate, Desk | code | chặn / giữ lại | Desk: xem shadow sau ~4 tuần |
| Reviewer | AI | tư vấn | Chưa: chờ ~30 lệnh đã đóng |
| Người giữ lệnh (`/review`) | AI, trader bấm mới chạy | tư vấn | Chưa: có `held_reviews.r_now` để so |
| Tracker, monitor | code | ghi nhận, báo | Không cần đo |

**Còn thiếu:** không ai đọc lại các lệnh đã đóng để rút ra vì sao thua; không ai tự báo khi lệnh đang giữ xấu đi; chi phí của scanner chỉ nằm trong log, nên
không biết vai trò nào tốn bao nhiêu.

## Các cách đã xét

| Cách | Được gì | Đánh đổi |
|---|---|---|
| **A. Dây chuyền, code điều phối qua DB** (đề xuất) | Mỗi vai trò một việc, tắt riêng, đo riêng; hợp với hệ thống đang có | Agent không tự "bàn bạc" |
| B. Một AI quản lý gọi các AI khác | Linh hoạt nhất | Khó đoán, khó đo, tốn tiền; hỏng một chỗ là hỏng cả lượt |
| C. Các AI tranh luận (phe mua, phe bán, trọng tài) | Nghe nhiều góc nhìn | Mỗi tín hiệu tốn gấp nhiều lần. Reviewer hai AI (Analyst + Critic) đã bỏ ngày 24/12 vì tốn và máy móc; nghiên cứu TradingAgents 25/12 không thấy bằng chứng có ích cho crypto ngắn hạn |

## Đối chiếu với đề xuất 11 agent

Hai bản cùng gốc: code giữ luật cứng, AI chỉ phán đoán, trao đổi bằng dữ liệu có cấu trúc, rủi ro có quyền phủ quyết, không agent nào tự sửa chiến lược.

| Trong đề xuất | Ở đây | Quyết định |
|---|---|---|
| Orchestrator, máy trạng thái | cron + DB + trạng thái của từng lệnh | Giữ cách hiện tại; code điều phối, không phải AI |
| Market Data | `toolkit/binance_client.py`; MT5 chưa có | Thêm nguồn MT5 (thiết kế vàng 26/12) |
| Regime Detection | chưa có | Lấy: nhãn Bối cảnh, bằng code |
| News & Event | chưa có | Lấy **cho vàng/forex**: lịch tin có cấu trúc, không AI. Crypto vẫn không có tin |
| Technical Analyst, Setup Scanner | screener, snapshot, Scanner | Đã có, mỗi method riêng |
| Trade Validator, Risk Manager | `validate.py`, Desk | Đã có; thêm nhóm tiền tệ cho forex |
| Position Manager | `management.py`, tracker, `/review` | Đã có nhưng chỉ nhắc; executor sẽ làm thật từ bước E3 |
| Performance Analyst | `GET /stats`, Sheet | Lấy: thành Coach |
| Strategy Research | replay làm tay | Không cho chạy tự động: thử đủ nhiều thì luôn ra một bộ tham số đẹp trên quá khứ |
| Execution, kill switch, đối chiếu với sàn | không có | Lấy, thành chương trình riêng, làm từng bước: [Risk & Execution](./2026-12-27-risk-execution-design.md) |
| Phiên bản chiến lược trên mỗi lệnh | tín hiệu chưa có (chỉ review có) | Lấy: `rule_version`, để so trước/sau khi đổi luật |
| Ngừng khi dữ liệu cũ, spread rộng | có một phần | Lấy cho MT5: không phát tin |
| Redis, PostgreSQL, Grafana, React, viết lại ở repo mới | SQLite, Sheet, Telegram | Không (chỉ `executor` có repo riêng): một máy, vài chục tín hiệu mỗi tuần. Chỉ đổi khi có vấn đề đo được |

**Điều đề xuất đó chưa biết:** chiến lược chính của nó (xu hướng + quét thanh khoản + CHoCH trên vàng) gần giống luật đã đo ngày 26/12: 2010–2018, −0.002R trước phí,
−0.063R sau phí 0.01%; bỏ bớt hay thêm từng bước đều không khác. Sáu ý tưởng M5 khác cũng trượt
([`gold-m5-scalp.md`](../../research/gold-m5-scalp.md)). Theo đúng cổng của chính đề xuất (có lãi ngoài mẫu mới đặt lệnh thật) thì nó dừng ở giai đoạn 1.
Thêm agent không tạo ra lợi thế mà luật vào lệnh không có.

## Luật của đội

1. **Chỉ dùng AI khi cần phán đoán.** Đếm, tính, so ngưỡng là việc của code.
2. **Agent không nói chuyện trực tiếp với nhau.** Mỗi agent đọc từ service và nộp một kết quả có cấu trúc; service kiểm rồi mới lưu, mới gửi.
3. **Ba mức quyền, đi lên từng mức:** `im lặng` (chỉ lưu để chấm) → `tư vấn` (có tin Telegram) → `giữ lại` (tín hiệu thành shadow). **Không có mức thứ tư:**
   không agent AI nào sửa entry/SL/TP, sửa SKILL/config, hay đặt lệnh. Đặt lệnh là việc của `executor`, thuần code: [Risk & Execution](./2026-12-27-risk-execution-design.md).
4. **Phải ghi trước cách đo** thì mới được xây. Không nghĩ ra cách đo thì không xây.
5. **Agent hỏng thì hệ thống vẫn chạy.** Khoá, log, công tắc và giờ chạy riêng; không agent nào chặn scanner.
6. **Có trần tiền riêng.** Thiếu tiền thì cắt từ dưới lên: Huấn luyện viên → Canh lệnh → Reviewer → Scanner.
7. **Độc lập thì phải giấu thông tin.** Reviewer không thấy lý do và độ tin cậy của Scanner; Scanner không thấy lệnh real.

Mỗi agent mới khai báo đủ một "hồ sơ":

| Mục | Ví dụ: Reviewer |
|---|---|
| Việc | Nhận xét độc lập một tín hiệu mới |
| Khi nào chạy | mỗi 5', có tín hiệu chưa review |
| Được xem / không được xem | nến, lệnh, kế hoạch / lý do và độ tin cậy của Scanner |
| Nộp gì | `submit_review`, code kiểm |
| Quyền | tư vấn |
| Trần tiền | mỗi ngày, trong config |
| Đo bằng | R sau phí của CONFIRM so với REJECT; `evaluation/` |

## Vai trò mới, theo thứ tự nên làm

### 1. Huấn luyện viên (Coach): vì sao thua
- **Khi nào:** sáng thứ Hai, một lần mỗi tuần. Đọc lệnh đóng trong tuần và 4 tuần gần nhất: tín hiệu, lệnh real, shadow.
- **Code làm trước:** chia lệnh thua thành *sai ngay từ đầu* / *đã đi đúng rồi quay lại* (MFE, MAE), thua dồn cùng lúc, theo method, theo kết luận Reviewer; so
  lệnh trader đã vào với lệnh bỏ qua; **sổ kỷ luật**: lệnh real so với chính nó nếu để yên theo kế hoạch ([chi tiết](./2026-12-27-risk-execution-design.md)); mỗi nhóm kèm số lệnh và sai số.
- **AI làm:** đọc bảng đó và nến của vài lệnh thua, viết tối đa 3 nhận xét và 1 điều đáng kiểm bằng replay. Mỗi nhận xét phải trỏ tới nhóm hoặc số lệnh có thật,
  code đối chiếu. Nhóm dưới 10 lệnh phải ghi "quá ít để kết luận".
- **Quyền:** tư vấn, một tin Telegram. Không sửa SKILL. Bao gồm luôn `/ketqua` (kết quả tuần) đã định làm.
- **Đo:** trong các điều nó đề nghị kiểm, bao nhiêu điều replay hoặc dữ liệu sau đó xác nhận. Sau 8 tuần không điều nào đúng thì bỏ AI, giữ phần số của code.

### 2. Canh lệnh (Guardian): lệnh real đang xấu đi
- **Khi nào:** code phát hiện sự kiện ở một lệnh real đang mở: chạm mức cảnh báo mà Reviewer đã nêu (`wrong_price`), hoặc nến đóng ngược mạnh. Tối đa 1 lần/lệnh
  mỗi 4 giờ, dùng chung trần 20 lần/ngày với `/review`.
- **AI làm:** đúng câu hỏi `/review` đang có (GIỮ / CẨN THẬN / NÊN THOÁT). Không viết agent mới, chỉ thêm người bấm nút là code.
- **Quyền:** `im lặng` trước (lưu, chưa nhắn). Chỉ nhắn khi số liệu cho thấy nên.
- **Đo:** với NÊN THOÁT, R lúc đó so với R cuối cùng. Thoát theo nó mà không hơn giữ nguyên thì không bật tin.

### 3. Bối cảnh thị trường (Context): hôm nay nên đánh kiểu gì
- **Bước đầu chỉ là code:** mỗi 4 giờ ghi một nhãn chung (BTC tăng / giảm / đi ngang, bao nhiêu % coin trên EMA50 H4) và gắn vào mọi tín hiệu, shadow.
- **Đo:** kết quả của từng method theo nhãn. Nhãn có tách được lệnh tốt và xấu thì mới bàn tới việc cho AI viết bối cảnh hoặc cho Scanner xem.
- Không có tin tức: trader đã chủ động bỏ.

### Không xây
- **Agent tranh luận, agent quản lý:** xem cách B, C.
- **AI quản lý rủi ro:** là việc của code: Desk cho tín hiệu, Risk Engine cho tiền thật. Ở Desk, dừng khi thua liên tiếp và trần số lệnh cùng hướng đang mở đã được quyết định không làm ngày 24/12; chỉ mở lại
  khi trader muốn.
- **Agent nghiên cứu tự chạy trên VPS:** replay vẫn làm tay cùng Claude Code, vì dễ thử nhiều lần tới khi ra số đẹp.
- **AI đặt lệnh hoặc quyết khối lượng:** việc này là của code, xem [Risk & Execution](./2026-12-27-risk-execution-design.md).

## Nhiều thị trường: crypto, vàng, forex

Vai trò trong đội **không đổi theo thị trường**. Cái đổi là "hồ sơ thị trường" mà mọi vai trò đọc:

```
              ┌ crypto : Binance                 ┐
 HỒ SƠ ───────┤ vàng   : MT5 (EA gửi giá)        ├──► cùng Scanner / Validate / Desk / Reviewer / Tracker / Coach
 THỊ TRƯỜNG   └ forex  : MT5                     ┘
```

| Hồ sơ ghi gì | Crypto | Vàng | Forex |
|---|---|---|---|
| Nguồn giá | Binance | nến M1 + bid/ask từ MT5 của trader | như vàng |
| Giờ mở cửa | 24/7 | nghỉ cuối tuần và 1 giờ mỗi ngày | nghỉ cuối tuần |
| Chi phí | phí + funding | spread + commission (+ swap nếu giữ qua đêm) | như vàng |
| Khối lượng | thật | tick volume, không phải khối lượng thật | như vàng |
| 1R ra bao nhiêu lot | số coin | lot theo contract size | thêm đổi tiền (USDJPY lãi lỗ bằng JPY) |
| Bối cảnh đi kèm | BTC | cặp USD (vd EURUSD) | cặp USD |
| Lịch tin | không | CPI, NFP, FOMC | tin của cả hai đồng tiền |
| Nhóm rủi ro | cùng hướng | theo USD | theo USD |

**Chỗ code đang giả định chỉ có crypto** (rà 27/12), phải tách khi thị trường thứ hai cần tới:
- Nguồn giá: hầu hết hàm đã nhận `exchange` từ ngoài vào; chỉ 18 chỗ tạo `make_exchange()` là phải chọn nguồn theo symbol. Một lớp MT5 có cùng các hàm
  (`fetch_ohlcv`, `fetch_ticker`...) là cắm được. Funding, taker-buy volume và order book thì MT5 không có hoặc không tương đương.
- Reviewer cố định BTC là bối cảnh (`_BTC`, yếu tố `btc`, bảng `btc_4h`/`btc_1h`).
- `sizing.py`: chia thẳng số tiền cho khoảng SL, chỉ đúng khi giá tính bằng USD.
- `costs.py`: phí % + funding.
- Hết hạn đếm theo số nến và "24h": qua cuối tuần thì sai. Giá mở cửa thứ Hai có thể nhảy qua SL: phải chấm ở giá mở cửa, không phải ở SL.
- **Desk đếm LONG/SHORT:** với forex là sai. LONG EURUSD, LONG vàng và SHORT USDCAD đều là cùng một cược "USD yếu". Phải đếm theo hướng của USD.

**Cách làm: không sửa trước cả loạt.** Bắt đầu bằng máy quét THEO DÕI vàng đã duyệt
([thiết kế](./2026-12-26-gold-watch-mt5-design.md)), vốn tách hẳn khỏi `signals`, nên hệ thống crypto đang chạy không bị đụng. Khi vàng đã có số liệu và cần
dùng chung Scanner/Reviewer thì mới rút ra lớp hồ sơ thị trường, từng chỗ một. Forex là cặp thứ ba trên cùng đường MT5.

**Lịch tin** (code, không AI): MT5 có sẵn lịch kinh tế trong MQL5, nên EA có thể gửi kèm, không cần nguồn thứ ba (*chưa kiểm trên sàn của trader*). Ban đầu
chỉ là một dòng ⚠️ "CPI Mỹ sau 20 phút" và một nhãn lưu cùng tin; đo xong mới bàn có chặn quanh giờ tin không. Lịch cũ quá thì ghi "không rõ lịch tin".

**AI với scalping M1/M5:** model trả lời mất 10–30 giây và nhìn cùng dữ liệu code đã đọc, nên không đứng giữa đường gửi tin. AI ở vàng/forex chỉ làm việc sau đó:
Reviewer (nếu khung H1 trở lên) và Coach.

### Có tái cấu trúc trước không: không làm lớn, chỉ dọn chỗ sắp dùng tới

Đo 27/12/2026: 15.300 dòng (không tính test, research), không có import vòng, chiến lược đã tách qua registry, hơn 1.400 test.

| Dọn gì | Vì sao | Khi nào |
|---|---|---|
| Đưa phần hỏi model (`_Chat`) và `chart_review.py` ra khỏi `scripts/` | service đang import ngược từ `scripts`; Coach cần dùng lại | ngay trước Coach |
| Gom hàm viết tin dùng chung thành một module công khai | `real_messages.py` mượn 11 hàm riêng tư của `telegram.py`, `open_signals.py` mượn 7 | ngay trước Coach (thêm loại tin mới) |
| `_timeframe_to_ms` thành hàm công khai, ngoài `binance_client` | 7 file dùng, không liên quan Binance | cùng lúc |
| Chia `create_signal` (147 dòng) thành các bước | chỗ sẽ thêm lịch tin, nhóm USD | ngay trước khi thêm bước mới |
| Nguồn giá theo symbol, giờ mở cửa, lot, chi phí | chưa có thị trường thứ hai thì chưa biết hình dạng đúng | V2 |

Không làm: đổi cấu trúc thư mục, tách repo, đổi DB, chia nhỏ `config.py`. Mỗi lần dọn là commit riêng, không đổi hành vi, test giữ nguyên.

### Tự động đặt lệnh

Thiết kế riêng: [Risk & Execution](./2026-12-27-risk-execution-design.md). Tóm tắt: chương trình và key riêng, Risk Engine bằng code chặn cuối cùng, SL luôn nằm trên sàn, mở quyền từng bước E1 (chỉ đọc) →
E2 (testnet) → **E3 (trader bấm duyệt, máy giữ vốn và quản lý lệnh): đích chính** → E4 (tự vào, tuỳ chọn).

## Phần dùng chung

Chỉ xây khi vai trò đầu tiên cần, không dựng khung trước.

- **Sổ chi phí `agent_calls`:** mỗi lần gọi model một dòng (vai trò, tín hiệu/lệnh liên quan, model, bản prompt, chi phí, kết quả, lúc nào). Làm cùng Coach, vì
  thiếu nó thì trần tiền theo vai trò không thực hiện được. Mọi vai trò cũ cũng ghi vào.
- **`rule_version` trên mỗi tín hiệu, shadow:** đổi luật hoặc SKILL thì tăng số; thống kê so được trước/sau mà không phải nhớ ngày deploy.
- **Danh sách agent:** một dòng `Agent(...)` theo mẫu `toolkit/strategies.py`; `deploy_cron.py` và `monitor.py` đọc từ đó thay vì liệt kê từng cái. Làm khi thêm
  vai trò có cron thứ hai.
- **Trò chuyện với model:** tách `_Chat` (hỏi, kiểm, trả lại một lần, tính tiền) ra khỏi `scripts/chart_review.py` để Coach dùng lại.
- **Đo trước khi đổi prompt:** mỗi agent AI có bộ đề riêng trong `evaluation/`.

### Tiền

Key có hạn mức $10/tháng. Ước tính mức cao nhất, chưa đo:

| Vai trò | Cách tính | $/tháng |
|---|---|---|
| Reviewer | 40 tín hiệu/tuần × $0.005 | ~0.9 |
| `/review` + Canh lệnh | trần 20 lần/ngày × $0.006 | ≤ 3.6 |
| Coach | 1 lần/tuần × ~$0.05 | ~0.2 |
| Scanner | chưa biết, cần sổ chi phí | ? |

## Lộ trình

| Giai đoạn | Làm gì | Điều kiện để bắt đầu |
|---|---|---|
| 0. Đo cái đang có | Gắn `rule_version` **càng sớm càng tốt**: lệnh nào thiếu nó thì sau này không gộp vào số đo được. Chạy `evaluation/` làm mốc; đọc `SO SÁNH`: AI không khác code thì bỏ AI khỏi bước quét, dành tiền cho vai trò khác | Tháng 1/2027 |
| 1. Coach + sổ chi phí | Phần số của code trước, bắt đầu bằng sổ kỷ luật; thêm AI sau | ≥ 30 lệnh đóng sau bản deploy 24/12 |
| 2. Canh lệnh, im lặng | Ghi ý kiến, chưa nhắn | ≥ 15 lệnh real đã đóng; Coach chạy ổn |
| 3. Nhãn bối cảnh | Chỉ code | Bất cứ lúc nào sau giai đoạn 1 |
| E1–E4. Risk & Execution | Từ key chỉ đọc tới tự vào lệnh | Điều kiện từng bước ở bản thiết kế riêng; E1 sau Coach |
| V1. Vàng THEO DÕI | Thiết kế 26/12, thêm dòng lịch tin nếu trader đồng ý | Trader bảo làm; có máy chạy MT5 và tên miền. Song song được với 1–3 |
| V2. Hồ sơ thị trường | Tách nguồn giá, giờ mở cửa, chi phí, lot, nhóm USD | Sau ~50 tin vàng, khi quyết định dùng chung Scanner/Reviewer |
| V3. Forex | 1–2 cặp chính trước (vd EURUSD) | V2 xong; luật đã đo trên giá forex |
| 4. Nâng quyền | Vd Reviewer PHẢN ĐỐI → giữ lại thành shadow | Điều kiện dưới đây, và trader đồng ý |

**Nâng quyền** từ `tư vấn` lên `giữ lại` khi: ≥ 50 lệnh đã đóng ở mỗi nhóm, nhóm bị phản đối kém hơn nhóm còn lại quá 2 lần sai số, và đúng ở cả hai nửa thời
gian. Nếu kết quả mỗi lệnh dao động khoảng 1.2R thì 50 lệnh mỗi nhóm chỉ nhận ra chênh lệch từ ~0.5R trở lên. Vì vậy phần lớn agent sẽ ở mức `tư vấn` rất lâu, và
như vậy là đúng. Hạ quyền thì làm ngay khi thấy cần, không cần đủ số.

## Trader cần quyết

1. Thứ tự Coach → Canh lệnh → Bối cảnh có đúng nhu cầu không.
2. Coach có được xem lệnh real (chọn lệnh, bỏ lệnh) để nhận xét cả **cách trader chọn** không. Đề xuất: có; gửi model số liệu lệnh, không gửi tiền hay danh tính.
3. Vàng/forex có dòng cảnh báo lịch tin không (thiết kế vàng 26/12 ghi "không tin tức"). Đề xuất: có, chỉ cảnh báo.
4. ~~Đặt lệnh tự động có phải đích đến không~~ Có (trader, 27/12). Các câu hỏi tiếp theo ở [Risk & Execution](./2026-12-27-risk-execution-design.md).

## Tự quyết khi làm

Tên bảng và cột, câu chữ tin Telegram (duyệt bản nháp trước khi code), model của Coach, ngưỡng "nến đóng ngược mạnh" của Canh lệnh.
