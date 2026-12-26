# AI Agent Team cho trading: bản thiết kế khung

Trạng thái: **bản nháp, chờ trader duyệt** (27/12/2026). Đây là bản đồ để mở rộng dần, chưa có code. Mỗi giai đoạn khi làm sẽ có thiết kế chi tiết
riêng. Thay phần "Để sau: Agent Team" của bản plan 19/12.

## Vì sao và để làm gì

Trader tự quyết định và tự đặt lệnh; đội agent giúp **thấy nhiều hơn, thua ít vì lý do lặp lại hơn**. Muốn thêm vai trò mới sau này mà không phải đập đi
xây lại, và biết được vai trò nào thật sự có ích.

**Hỏng nếu:** nhiều agent hơn nhưng không ai biết agent nào có ích; agent bàn với nhau rồi ra kết luận không truy được lý do; hết hạn mức OpenRouter làm
scanner đứng; có đường nào dẫn tới việc đặt lệnh.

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

## Luật của đội

1. **Chỉ dùng AI khi cần phán đoán.** Đếm, tính, so ngưỡng là việc của code.
2. **Agent không nói chuyện trực tiếp với nhau.** Mỗi agent đọc từ service và nộp một kết quả có cấu trúc; service kiểm rồi mới lưu, mới gửi.
3. **Ba mức quyền, đi lên từng mức:** `im lặng` (chỉ lưu để chấm) → `tư vấn` (có tin Telegram) → `giữ lại` (tín hiệu thành shadow). **Không có mức thứ tư:**
   không agent nào sửa entry/SL/TP, sửa SKILL/config, hay đặt lệnh.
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
  lệnh trader đã vào với lệnh bỏ qua; mỗi nhóm kèm số lệnh và sai số.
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
- **Agent rủi ro:** là việc của code, đã có Desk. Dừng khi thua liên tiếp và trần số lệnh cùng hướng đang mở đã được quyết định không làm ngày 24/12; chỉ mở lại
  khi trader muốn.
- **Agent nghiên cứu tự chạy trên VPS:** replay vẫn làm tay cùng Claude Code, vì dễ thử nhiều lần tới khi ra số đẹp.
- **Agent đặt lệnh:** ngoài phạm vi (quy tắc 6 của `CLAUDE.md`).

## Phần dùng chung

Chỉ xây khi vai trò đầu tiên cần, không dựng khung trước.

- **Sổ chi phí `agent_calls`:** mỗi lần gọi model một dòng (vai trò, tín hiệu/lệnh liên quan, model, bản prompt, chi phí, kết quả, lúc nào). Làm cùng Coach, vì
  thiếu nó thì trần tiền theo vai trò không thực hiện được. Mọi vai trò cũ cũng ghi vào.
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
| 0. Đo cái đang có | Chạy `evaluation/` làm mốc; đọc `SO SÁNH`: AI không khác code thì bỏ AI khỏi bước quét, dành tiền cho vai trò khác | Tháng 1/2027 |
| 1. Coach + sổ chi phí | Phần số của code trước, thêm AI sau | ≥ 30 lệnh đóng sau bản deploy 24/12 |
| 2. Canh lệnh, im lặng | Ghi ý kiến, chưa nhắn | ≥ 15 lệnh real đã đóng; Coach chạy ổn |
| 3. Nhãn bối cảnh | Chỉ code | Bất cứ lúc nào sau giai đoạn 1 |
| 4. Nâng quyền | Vd Reviewer PHẢN ĐỐI → giữ lại thành shadow | Điều kiện dưới đây, và trader đồng ý |

**Nâng quyền** từ `tư vấn` lên `giữ lại` khi: ≥ 50 lệnh đã đóng ở mỗi nhóm, nhóm bị phản đối kém hơn nhóm còn lại quá 2 lần sai số, và đúng ở cả hai nửa thời
gian. Nếu kết quả mỗi lệnh dao động khoảng 1.2R thì 50 lệnh mỗi nhóm chỉ nhận ra chênh lệch từ ~0.5R trở lên. Vì vậy phần lớn agent sẽ ở mức `tư vấn` rất lâu, và
như vậy là đúng. Hạ quyền thì làm ngay khi thấy cần, không cần đủ số.

## Trader cần quyết

1. Thứ tự Coach → Canh lệnh → Bối cảnh có đúng nhu cầu không.
2. Coach có được xem lệnh real (chọn lệnh, bỏ lệnh) để nhận xét cả **cách trader chọn** không. Đề xuất: có; gửi model số liệu lệnh, không gửi tiền hay danh tính.

## Tự quyết khi làm

Tên bảng và cột, câu chữ tin Telegram (duyệt bản nháp trước khi code), model của Coach, ngưỡng "nến đóng ngược mạnh" của Canh lệnh.
