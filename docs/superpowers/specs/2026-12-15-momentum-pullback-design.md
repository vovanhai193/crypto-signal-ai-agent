# Thiết kế: `momentum-pullback` chạy paper song song với `trend-pullback`

> **Trạng thái (2026-12-15): ĐÃ DUYỆT. Chưa có code nào.**

## 1. Mục đích

`trend-pullback` vào lệnh khi giá "gần EMA 1h", không kiểm tra nhịp hồi đã kết thúc chưa. Ngày 15/12
có 5 lệnh SHORT thua liền (TAO, UNI, ARB, FET, SOL) vì vào khi giá còn đang hồi.

Phương pháp mới theo cách đọc chart của người dùng: **lực đẩy chọn vùng hồi cần chờ; giá chạm vùng và H1
phản ứng thì chờ; M15 bị từ chối tại đỉnh H1 mới vào.** EMA chỉ dùng để xác định xu hướng 4h.

**Mục tiêu**
- Ghi tín hiệu thật (paper) theo luật cố định, đo được, tách riêng với `trend-pullback`.
- Biết sau vài tuần: luật có lãi trên dữ liệu mới không, và nhận xét của AI có giá trị không.

**Không làm**
- Không sửa `trend-pullback`, screener hay ngưỡng `risk` hiện có.
- Không đặt lệnh, không API key sàn.
- Không vào lại trong cùng nhịp đẩy sau khi thua. Không nới SL.

**Coi là hỏng nếu**: lệnh của phương pháp này chặn hoặc làm đổi kết quả của `trend-pullback`; hoặc code
chạy thật ra lệnh khác với replay trên cùng dữ liệu.

## 2. Luật

Viết cho SHORT; LONG đối xứng. Chỉ dùng nến đã đóng. "ATR" là ATR14 của H1.

**Tóm tắt**: 4h giảm → đo lực của nhịp giảm vừa rồi → lực chọn vùng hồi cần chờ → giá chạm vùng và H1 có
phản ứng thì **pending** → M15 bị từ chối tại đỉnh H1 thì **vào lệnh**.

### 2.1 Xu hướng 4h
- `close < EMA20 < EMA50`, `|EMA20 − EMA50| ≥ 0.5 × ATR 4h`, giá H1 còn dưới EMA50 4h.
- ATR từ 0.8% giá trở lên.
- EMA chỉ dùng ở bước này.

### 2.2 Nhịp đẩy và lực đẩy
- **Đáy cũ `X`**: giá thấp nhất trong 30 nến H1 gần nhất.
- **Lực đẩy**, tính bằng ATR mỗi giờ: với mỗi `w` từ 6 đến 48 giờ, lấy
  `đoạn = (High của nến cách X đúng w giờ − X) / ATR tại X`, chỉ xét đoạn ≥ 4 ATR. Lực = `đoạn / w` lớn nhất.
- **Đỉnh nhịp đẩy `O`**: giá cao nhất trong `w` giờ được chọn.
- **Độ hồi** = `(giá cao nhất sau X − X) / (O − X)`.

### 2.3 Lực đẩy chọn vùng hồi

| Lực đẩy | Vùng hồi | Xử lý |
|---|---|---|
| Mạnh, ≥ 0.49 | **0.382–0.618** | Tín hiệu thật |
| Vừa, 0.27–0.49 | **0.5–0.786** | Tín hiệu thật |
| Yếu, < 0.27 | 0.618–0.786 | Shadow `weak_push` |

- **Chưa chạm vùng thì không xét H1**, dù H1 có nến đẹp.
- "Chạm vùng" tính theo giá cao nhất của nhịp hồi; nến H1 tín hiệu không cần nằm trong vùng.
- Lực mạnh mà hồi quá 0.618: không vào lệnh thật, theo dõi tới 0.786 trong shadow `deep_pullback`.
- Quá 0.786: hủy.

### 2.4 H1 phản ứng → PENDING
H1 chỉ quyết định **bắt đầu chờ**. Xét trên nến H1 vừa đóng, sau khi đã chạm vùng:

| Lực đẩy | H1 cần có |
|---|---|
| Vừa | **Nuốt hơn 50%** hoặc **3 nến thân ngắn** |
| Mạnh | **Đóng gần hoặc dưới đáy nến trước** |

- **Nuốt hơn 50%** (`swallow50`): nến đỏ, đóng dưới điểm giữa `(high + low) / 2` của nến trước. Nến trước màu
  nào cũng được.
- **3 nến thân ngắn** (`small3`): 3 nến H1 liên tiếp sau `X`, mỗi nến có thân ≤ 0.3 ATR **hoặc** râu trên ≥ 50%
  cả nến.
- **Đóng gần hoặc dưới đáy nến trước** (`near_low`): nến đỏ, `close < low nến trước + 0.1 ATR`.

Lực yếu dùng điều kiện của lực vừa. Lực mạnh chỉ có `swallow50` hoặc `small3`: shadow `h1_loose_strong`.

**Đỉnh H1** dùng ở bước sau là đỉnh của nến tín hiệu; nếu chỉ có `small3` thì là đỉnh cao nhất của 3 nến.

### 2.5 M15 bị từ chối tại đỉnh H1 → vào lệnh
Chờ tối đa **4 giờ** (16 nến M15) sau nến H1 tín hiệu. Vào tại giá đóng của nến M15 khi có một trong hai:
- **Rút râu**: đỉnh nến cách đỉnh H1 không quá 0.15 ATR hoặc vượt qua, đóng dưới đỉnh H1, râu trên ≥ 50% cả nến.
- **Nhấn chìm**: một nến xanh đóng trên đỉnh H1, rồi một trong 3 nến sau đóng dưới đỉnh H1 và dưới giá mở cửa của
  nến xanh đó.

**Hủy pending** khi giá tạo đáy mới dưới `X`, hồi vượt mức trên của vùng, hoặc hết 4 giờ. Hết giờ mà H1 có phản ứng
mới thì chờ lại từ đầu.

**M15 vẫn tăng** thì không vào, tiếp tục chờ. Cách xử lý kỹ hơn **để sau**.

Nhiều tín hiệu H1 cùng chờ: cái nào được M15 xác nhận trước thì dùng; cùng lúc thì lấy cái mới hơn. Mỗi nhịp đẩy
chỉ 1 lệnh thật; cùng coin cách lệnh thật trước ít nhất 12 giờ.

### 2.6 SL và TP
**SL** = đỉnh của nhịp hồi hiện tại + 0.3 ATR, cách entry 0.25–5 ATR.

| Trường hợp | TP1, chốt 50% | TP2 |
|---|---|---|
| `X + 0.2 ATR` cách entry ≥ 1R | `X + 0.2 ATR`, ngay trước đáy cũ | `X − 27.2% × (O − X)`, phá đáy cũ |
| Gần hơn 1R | 1.25R | Mức gần nhất trong {đáy swing 4h ±8 nến, `X`}, lùi về phía entry 0.2 ATR, còn ≥ 2R, mức gốc ≤ 10R. Không có thì chốt hết ở TP1 |

- TP2 từ 2R đến 9.99R, để khớp `validate.py`.
- Chạm TP1 thì SL về entry; TP1 xa hơn 2R thì chạm 2R đã dời SL về entry (luật đang chạy).
- Hết hạn sau 24 giờ kể từ lúc vào.

### 2.7 Ví dụ SUI, 15/12 (giờ VN)
- `O` = 0.5835, `X` = 0.5316, lực 0.50 → **mạnh**, vùng 0.382–0.618 = 0.5514–0.5637.
- 19:00 giá lên 0.5549 (hồi 0.45): **đã chạm vùng**.
- Nến H1 20:00 đỏ, đóng 0.5474, còn cao hơn đáy nến trước (0.5414) + 0.1 ATR ≈ 0.5420 → **chưa pending**.
- Nếu sau đó có H1 đạt và M15 bị từ chối quanh 0.5510: SL ≈ 0.5568, TP1 ≈ 0.5329 (3.1R), TP2 ≈ 0.5175 (5.8R).

### 2.7.1 Bảng đối chiếu LONG
Cùng ngưỡng, cùng vùng, chỉ đảo chiều:

| | SHORT | LONG |
|---|---|---|
| Xu hướng 4h | `close < EMA20 < EMA50`, H1 dưới EMA50 4h | `close > EMA20 > EMA50`, H1 trên EMA50 4h |
| `X` | Đáy thấp nhất 30 nến H1 | Đỉnh cao nhất 30 nến H1 |
| `O` | Đỉnh nhịp giảm | Đáy nhịp tăng |
| Độ hồi | `(giá cao nhất sau X − X) / (O − X)` | `(X − giá thấp nhất sau X) / (X − O)` |
| `swallow50` | Nến đỏ, đóng dưới điểm giữa nến trước | Nến xanh, đóng trên điểm giữa nến trước |
| `small3` | Thân ≤ 0.3 ATR hoặc râu **trên** ≥ 50% | Thân ≤ 0.3 ATR hoặc râu **dưới** ≥ 50% |
| `near_low` | Nến đỏ, `close < low trước + 0.1 ATR` | Nến xanh, `close > high trước − 0.1 ATR` |
| Mốc cho M15 | Đỉnh nến H1 | Đáy nến H1 |
| M15 rút râu | Râu trên, đóng lại dưới đỉnh H1 | Râu dưới, đóng lại trên đáy H1 |
| M15 nhấn chìm | Phá lên trên đỉnh H1 rồi bị nuốt xuống | Phá xuống dưới đáy H1 rồi bị nuốt lên |
| Hủy pending | Tạo đáy mới dưới `X` | Tạo đỉnh mới trên `X` |
| SL | Đỉnh nhịp hồi + 0.3 ATR | Đáy nhịp hồi − 0.3 ATR |
| TP1 / TP2 | `X + 0.2 ATR` / `X − 27.2% nhịp đẩy` | `X − 0.2 ATR` / `X + 27.2% nhịp đẩy` |
| TP2 khi đáy/đỉnh cũ quá gần | Đáy swing 4h | Đỉnh swing 4h |

Bộ lọc sập/tăng điên đo biên độ, không phân biệt chiều, nên áp dụng giống nhau.

### 2.8 Loại khi thị trường sập hoặc tăng điên
Áp dụng cho cả hai chiều. Vi phạm thì chấm trong shadow.

| Bộ lọc | Điều kiện loại | `skip_reason` |
|---|---|---|
| Toàn thị trường | BTC dao động > 5% trong 6 giờ, **hoặc** > 30% số coin theo dõi đổi giá > 10% trong 24 giờ | `extreme_market` |
| Coin | Lực đẩy > 1.0 ATR/giờ, **hoặc** nhịp đẩy > 25% giá, **hoặc** ATR > 4% giá | `extreme_coin` |

Bộ lọc thị trường kiểm tra cả lúc vào pending lẫn lúc M15 xác nhận.

### 2.9 Các nhóm shadow
Chỉ 5 nhóm, mỗi nhóm kiểm tra một luật đã chốt. Nhiều lý do cùng đúng thì ghi theo thứ tự này:
`extreme_market`, `extreme_coin`, `weak_push`, `deep_pullback`, `h1_loose_strong`.

## 3. Bằng chứng và giới hạn

Replay cơ học, 40 coin, 2026-07-10 → 2026-12-14, chấm trên nến M15 với luật quản lý lệnh hiện tại, phí 0.1%
notional mỗi lệnh, **chưa tính trượt giá**. `±` là sai số chuẩn, gộp theo ngày.

**Bộ luật đầy đủ: 623 lệnh (~4/ngày), thắng 44%, +0.176 ± 0.104R mỗi lệnh, tổng +110R.**

| | T7 | T8 | T9 | T10 | T11 | T12 (nửa tháng) |
|---|---|---|---|---|---|---|
| Số lệnh | 79 | 110 | 120 | 129 | 156 | 29 |
| Tổng R | −19 | −7 | +58 | +38 | +57 | −18 |

| Nhóm | Số lệnh | R sau phí |
|---|---|---|
| Lực vừa, 0.5–0.786 | 388 | +0.211 |
| Lực mạnh, hồi dưới 0.5 | 110 | +0.175 |
| Lực mạnh, hồi 0.5–0.618 | 125 | +0.069 ± 0.172 |
| LONG / SHORT | 221 / 402 | +0.203 / +0.161 |
| TP1 trước đáy cũ / TP1 1.25R | 407 / 216 | +0.230 (thắng 41%) / +0.074 (thắng 50%) |

**Vùng lực mạnh mở từ 0.5 lên 0.618 theo yêu cầu người dùng.** So với 0.382–0.5: thêm 119 lệnh, tổng +105R → +110R,
lãi mỗi lệnh +0.209 → +0.176R, sụt giảm lớn nhất 27R → 41R.

**Phải đọc kèm**
- **Chưa chứng minh được là có lãi**: +0.176 chỉ bằng 1.7 lần sai số.
- Luật được chọn sau hàng trăm phép so trên **cùng một** bộ dữ liệu, nên lãi thật nhiều khả năng thấp hơn.
- Sụt giảm lớn nhất 41R (820 USD với 1R = 20 USD); chuỗi thua dài nhất 16 lệnh.
- 40 coin chọn theo volume hiện tại nên kết quả có thể đẹp hơn thực tế.
- Bộ lọc toàn thị trường làm mất lãi trong replay (83 lệnh bị loại, +0.285 ± 0.235R). Giữ theo yêu cầu người dùng
  như giới hạn an toàn, vì replay không tính trượt giá lúc sập.

## 4. Cách xây đã cân nhắc

| | Mô tả | Đánh đổi |
|---|---|---|
| A | Code quyết hết, không AI | Đúng thứ đã replay, nhưng không xét bối cảnh |
| B | Code lọc, AI được loại lệnh | Linh hoạt, nhưng thua thì không biết do luật hay AI |
| **C (đề xuất)** | Code vào lệnh; AI chấm "nên/không nên" kèm lý do, không chặn | Đo được cả luật lẫn AI; thêm một bước chấm |

Sau giai đoạn đo, nếu nhóm AI khen hơn hẳn nhóm AI chê thì chuyển sang B.

## 5. Kiến trúc

```
Cron phút 1,16,31,46: docker exec app python -m service.momentum        (có flock)
  1. Plan đang PENDING: tải M15 → hủy / chờ / M15 xác nhận
       M15 xác nhận → kiểm tra lại sập/tăng điên → validate → lưu signal → Telegram
                                  └─ thuộc nhóm shadow → lưu shadow, không báo
  2. Đầu giờ (có nến H1 mới): quét universe → tạo hoặc gia hạn plan PENDING

Cron phút 4,19,34,49: scripts/momentum_review.py trên host               (có flock)
  signal momentum chưa được chấm → AI đọc SKILL + fact → POST /signals/{id}/review
```

Tracker, Google Sheet và cron agent của `trend-pullback` vẫn chạy như cũ.

### Thành phần

| File | Việc |
|---|---|
| `toolkit/momentum.py` (mới) | Hàm thuần, chỉ trả fact: nhịp đẩy, lực, độ hồi, tín hiệu H1, phản ứng M15, số đo sập/tăng điên |
| `service/momentum_rules.py` (mới) | Quyết định: xếp lực, chọn vùng, pending/hủy/vào, `skip_reason`, entry/SL/TP. Hàm thuần |
| `service/momentum.py` (mới) | Tải dữ liệu, ghi DB, gọi luồng nhận tín hiệu. Lỗi 1 coin không dừng các coin khác |
| `service/app.py` | Tách phần "validate → lưu → Telegram" của `POST /signals` thành hàm dùng chung; thêm `GET /entry-plans`, `POST /signals/{id}/review` |
| `scripts/momentum_review.py` (mới) | Gọi model qua OpenRouter, gửi nhận xét |
| `.claude/skills/momentum-pullback/SKILL.md` (mới) | Dạy AI cách chấm, không dạy cách vào lệnh |

`CLAUDE.md` phải ghi ngoại lệ: với phương pháp này, luật vào lệnh nằm trong code, không nằm trong SKILL.

### Dữ liệu
- **Bảng `entry_plans`** (mới): coin, hướng, `X`, `O`, ATR, lực, mức lực, độ hồi, kiểu tín hiệu H1, đỉnh H1,
  hạn chờ, trạng thái (`PENDING`, `TRIGGERED`, `CANCELLED`, `EXPIRED`), lý do, id signal/shadow. Duy nhất
  theo (coin, hướng, thời điểm `X`, nến H1 tín hiệu, nhóm thật/shadow). Một nhịp đẩy có thể có nhiều plan
  chờ nhưng chỉ thành một lệnh thật; lệnh thật vào thì hủy các plan thật còn lại.
- **`signals`, `shadow_signals`**: thêm cột `facts` (JSON): lực, độ hồi, tín hiệu H1, kiểu M15, số đo sập/tăng
  điên. `signals` thêm `ai_verdict`, `ai_confidence`, `ai_reason`, `ai_reviewed_at`.
- **Ràng buộc duy nhất của `signals`** đang là (symbol, direction, candle_ts). Phải thêm `method`, vì hai
  phương pháp có thể trùng mốc giờ. SQLite phải dựng lại bảng: sao lưu file DB trước, chạy trong một
  transaction, so số dòng trước và sau.

### Tách khỏi `trend-pullback`
- Chống trùng và trần lệnh tính **riêng theo `method`**; "mỗi coin một shadow" tính riêng theo `method` và
  `skip_reason`, để các nhóm shadow không chặn nhau. Trần của
  `trend-pullback` giữ nguyên.
- `momentum-pullback`: tối đa 1 lệnh mở mỗi coin, 20 lệnh tổng. Hai phương pháp được phép cùng mở một coin.
- Tracker hiện tính hạn theo preset chung; cần tính theo `method`. Lệnh cũ giữ đúng hạn cũ.

### Validate
Mọi tín hiệu đi qua `validate.py`: phía SL/TP, RR, độ lệch giá ≤ 0.25 ATR, chống trùng, trần. Bị từ chối
thì lưu shadow như hiện nay. Không có đường nào khác tới Telegram.

### Config mới (`momentum` trong `config.yaml`)
Mọi con số ở mục 2 và các trần ở trên đều nằm trong config, kèm `enabled` (mặc định `false`) để tắt
nhanh mà không cần sửa cron. `load_config()` kiểm tra các mốc lực và độ hồi phải tăng dần.

### Hiển thị
- Telegram: nhãn `🧪 MOMENTUM`, ghi lực đẩy, độ hồi, tín hiệu H1, kiểu phản ứng M15, đáy cũ và R tới từng TP.
  Không nhắn khi mới PENDING. Nhận xét AI gửi dạng trả lời vào tin gốc.
- Sheet và `GET /stats`: tách theo `method`; shadow tách theo `skip_reason`.
- Monitor: cảnh báo nếu log của 2 cron mới im quá 40 phút hoặc có lỗi.

### AI chấm kèm
- Đầu ra: `nên` / `không nên`, độ tin 0–1, tối đa 3 ý. Không được đổi entry/SL/TP.
- AI chỉ nhận dữ liệu tới lúc vào lệnh, không được biết giá sau đó.
- Phải chấm trong 15 phút; trễ hơn thì bỏ và không tính vào so sánh. AI lỗi không ảnh hưởng tín hiệu.

## 6. Kiểm thử
1. **Khớp replay**: chạy `momentum_rules` thật trên dữ liệu lịch sử, phải ra đúng danh sách lệnh của
   replay (coin, giờ, entry, SL, TP). Đây là điều kiện bắt buộc trước khi deploy.
2. **Không nhìn trước**: kết quả tại một thời điểm không đổi khi thêm nến phía sau.
3. Từng hàm fact với chuỗi giá biết trước, cả LONG và SHORT; trường hợp SUI ngày 15/12 phải xếp lực mạnh, đã chạm vùng, và nến H1
   20:00 chưa tạo pending.
4. Cô lập: lệnh momentum đang mở không làm `trend-pullback` bị từ chối, và ngược lại.
5. Nâng cấp DB trên bản sao của DB thật; tracker chấm lệnh cũ ra kết quả y như trước.
6. Chạy lại cron cùng một nến không tạo trùng plan hay tín hiệu.

## 7. Thứ tự làm
1. Đưa replay vào `scripts/research/momentum_pullback.py` và kết quả vào
   `docs/research/momentum-pullback.md`. Phải ra lại đúng 623 lệnh ở mục 3. Đo thêm từng nhóm shadow.
2. `toolkit/momentum.py` + `momentum_rules.py` + test khớp replay.
3. DB, chống trùng và trần theo `method`, hạn lệnh theo `method`.
4. `service/momentum.py`, Telegram, Sheet, monitor, cron. Deploy với `enabled: false`, chạy thử không ghi,
   rồi mới bật.
5. AI chấm kèm.

## 8. Đánh giá, chốt trước khi chạy
Xem lại khi có **ít nhất 100 lệnh đóng**, tính sau phí:

| Kết quả | Hành động |
|---|---|
| R trung bình > +0.10 và hơn `trend-pullback` cùng kỳ | Đề xuất làm phương pháp chính, tiếp tục paper |
| Từ −0.10 đến +0.10 | Chạy thêm 50 lệnh, không đổi luật |
| Dưới −0.10 | Tắt, xem lại bằng shadow |

Với 100 lệnh, sai số vẫn khoảng ±0.15R hoặc hơn, nên đây là mốc quyết định thực tế, không phải bằng chứng chắc chắn.
Không đổi luật giữa chừng; sửa lỗi code thì ghi lại ngày và tách số liệu.

Với ~4 lệnh/ngày, 100 lệnh cần khoảng 4 tuần trên 40 coin.

Khi xem lại, tách riêng lực mạnh hồi 0.5–0.618 để quyết định có giữ phần mở rộng này không. Nhóm shadow nào sau ít
nhất 60 lệnh có lãi hơn tín hiệu thật thì đề xuất đưa lên.

## 9. Điểm người viết đề xuất, người dùng đã duyệt
- AI chấm kèm, không chặn lệnh (cách C).
- Không nhắn Telegram khi mới pending.
- Ngưỡng sập/tăng điên ở mục 2.8.
- Lực mạnh đã vượt 0.618 thì theo dõi trong shadow, không hủy hẳn.
- Mốc đánh giá ở mục 8.
