# Risk & Execution: đường tới tự động đặt lệnh

Trạng thái: **bản nháp, chờ trader duyệt** (27/12/2026). Chưa có code. Quy tắc 6 của `CLAUDE.md` (không code đặt lệnh, không key có quyền trade) **vẫn hiệu lực**
tới khi trader tự đổi ở bước E2 bên dưới. Thuộc [Agent Team](./2026-12-27-agent-team-design.md).

## Mục đích

Trader muốn sau này hệ thống tự đặt và quản lý lệnh, trên Binance trước, MT5 (vàng, forex) sau. Phần này quyết định mất bao nhiêu tiền khi mọi thứ khác sai: luật sai,
AI sai, mạng đứt, bug. Vì vậy nó được thiết kế để **thất bại an toàn** trước, tiện lợi sau.

**Mục đích chính theo lời trader (27/12):** khó nhất không phải vào lệnh đúng mà là quản lý vốn và tâm lý; muốn phần sai lầm của con người được giải quyết. Trader vẫn chọn
lệnh; từ lúc bấm trở đi máy giữ kỷ luật.

**Hỏng nếu:** có lúc vị thế mở mà không có SL trên sàn; một lệnh vào hai lần; một lỗi ở phần AI/tín hiệu làm vượt giới hạn rủi ro; hệ thống tưởng một đằng, sàn một nẻo mà
vẫn vào lệnh tiếp.

## Điều quyết định trước tiên

**Risk Manager, Execution và Position Manager là code, không phải AI.** Cùng một đầu vào phải luôn ra cùng một kết quả và test được. AI chỉ được **giảm** rủi ro:

| | AI được | AI không bao giờ được |
|---|---|---|
| Reviewer | phản đối, làm lệnh không được gửi (khi đã được nâng quyền) | duyệt thay trader, tăng khối lượng |
| Canh lệnh | đề nghị thoát; sau này: tự thoát sớm nếu số liệu ủng hộ | nới SL, thêm vị thế, đổi chiều |
| Coach | giải thích sự cố và lệnh thua | sửa giới hạn |

## Vòng khép kín

```
Scanner ─► Reviewer ─► TRADER chọn ─► Risk Engine ─► Execution ─► Quản lý vị thế ─► Tracker
   ▲                  (Telegram)       (vốn)         (đặt lệnh)     (kỷ luật)          │
   │                                                                                   ▼
   └── trader duyệt thay đổi ◄── đề xuất, kiểm bằng replay ◄── Coach: chấm lệnh VÀ chấm cách trader làm
```

Người chấm sau lệnh là Coach, không phải Reviewer: Reviewer không được biết kết quả, nếu không ý kiến lần sau sẽ bị lệnh trước kéo theo. Từ Coach về Scanner **luôn qua
trader**, không tự sửa luật.

## Lỗi con người và chỗ chặn

Nguyên tắc: **luật đặt lúc bình tĩnh, có hiệu lực lúc nóng.** Việc làm giảm rủi ro thì luôn được, ngay lập tức. Việc làm tăng rủi ro thì bị chặn hoặc phải chờ.

| Lỗi | Máy làm gì |
|---|---|
| Vào quá to | Máy tự tính khối lượng. Tin sửa lệnh chỉ được **giảm** `risk` |
| Nới SL, "chờ nó quay lại" | Từ chối. Chỉ siết được |
| Gồng lỗ, bình quân giá xuống | 1 vị thế mỗi coin, không thêm vào lệnh đang mở |
| Gỡ sau khi thua | Thua 2 lệnh liền: nghỉ 4 giờ; −3R/ngày, −6R/tuần: ngừng (đều là đề xuất) |
| Đuổi giá, sợ lỡ | Phiếu hết hạn sau 2 phút; giá đi quá 0.25 ATR thì từ chối |
| Chốt non vì sợ | Vẫn cho đóng, nhưng phải bấm xác nhận sau khi thấy kế hoạch gốc; ghi lại để so |
| Nâng giới hạn lúc nóng | Nâng có hiệu lực sau 24 giờ; hạ có hiệu lực ngay |
| Bỏ qua lệnh vì vừa thua | **Không chặn được**, chỉ đo: tỉ lệ bỏ qua sau lệnh thua, kết quả của lệnh bị bỏ |
| Đánh tay ngoài hệ thống | **Không chặn được** ở tài khoản chính. Tài khoản phụ thì E1 phát hiện vị thế lạ và báo |

**Điểm yếu còn lại là chính nút "Đặt lệnh"**: tâm lý vẫn chen vào lúc chọn. Vì vậy phải đo người chọn như đo máy. Nếu sau ≥ 100 lệnh trader chọn không hơn nhận hết tín hiệu thì
xét E4; nếu hơn thì giữ trader ở vị trí này.

**Sổ kỷ luật (làm được ngay, không cần key):** `real_trades` đã lưu mọi lần sửa, đóng tay và lý do đóng. Coach tính mỗi tuần: lệnh real so với *đúng lệnh đó nếu để yên theo kế hoạch*,
tức là chốt non, nới SL, sửa lệnh đã lời thêm hay mất bao nhiêu R. Con số này cho biết quản lý lệnh bằng máy đáng giá bao nhiêu với trader, trước khi xây E2–E3.

**Giới hạn của ý tưởng:** kỷ luật giữ cho lãi không bị phá, không tạo ra lãi. Luật vào lệnh quanh 0R mà theo kỷ luật hoàn hảo thì vẫn quanh 0R, trừ phí.

## Các cách đã xét

| Cách | Được | Mất |
|---|---|---|
| **A. Chương trình riêng `executor`** (đề xuất): repo, container, key, DB riêng, chỉ nhận "phiếu lệnh" | Lỗi của scanner/AI không chạm được vào key; giới hạn nằm ở nơi AI không sửa được | Thêm một chương trình phải giữ đồng bộ |
| B. Thêm vào service hiện có | Ít việc nhất | Key có quyền trade nằm cạnh code sửa hằng ngày và phần đọc trả lời của AI |
| C. Dùng bot có sẵn (freqtrade...) | Đã xử lý nhiều lỗi sàn | Muốn tự quyết chiến lược; khó ghép plan TP1/TP2/trailing; không có MT5 |

## Kiến trúc

```
 Scanner ─► validate ─► Desk ─► Telegram ─► TRADER bấm [Đặt lệnh] ─► phiếu lệnh
 (AI + code)                      (service hiện có, không có key)          │
═══════════════════════════════════ ranh giới tiền thật ═══════════════════╪════
                                                                           ▼
   executor (code, key riêng)            Risk Engine ── từ chối ─► báo lý do
                                              │ đồng ý
                                              ▼
                                    Đặt lệnh + SL trên sàn
                                              │
             Đối chiếu với sàn ◄──────► Quản lý vị thế ◄── lệnh "siết SL / thoát"
                     │
                     └─► lệch, không rõ, quá lỗ ─► NGỪNG VÀO LỆNH + báo trader
```

- **executor tự hỏi service** để lấy phiếu; không mở cổng, service không gọi vào nó.
- **Phiếu lệnh** có đủ: mã duy nhất, tín hiệu gốc, sàn, symbol, hướng, giá vào tối đa/tối thiểu, SL, các mức chốt, số tiền rủi ro, ai duyệt, hết hạn (mặc định 2 phút sau
  khi bấm), `rule_version`. Duyệt đúng bộ số nào thì chỉ bộ số đó được đặt; đổi một số là phải bấm lại.
- **Nguồn sự thật là sàn**, không phải DB. Số dư, vị thế, giá khớp, phí đều đọc từ sàn.

## 1. Risk Engine

Chạy trong executor, ngay trước khi gửi. Tự đọc tài khoản, tự tính khối lượng, không tin số trong phiếu ngoài SL và mức chốt. Một điều không đạt, hoặc **không đọc được**, là
từ chối.

| Kiểm | Khởi điểm đề xuất |
|---|---|
| Rủi ro mỗi lệnh | $5–10, thấp hơn mức $20 đang dùng để tính; và ≤ 0.5% tài khoản |
| Tổng rủi ro đang mở (tính theo SL hiện tại) | 3R |
| Cùng một hướng cược (crypto: LONG/SHORT; vàng/forex: theo USD) | 2R |
| Thua liên tiếp | 2 lệnh: nghỉ 4 giờ |
| Lỗ trong ngày, kể cả lệnh đang mở | −3R: ngừng tới 0h |
| Lỗ trong tuần | −6R: ngừng, trader tự mở lại |
| Vị thế mỗi coin | 1 |
| Giá trị vị thế, đòn bẩy | trần cứng; giá thanh lý phải xa hơn SL ít nhất 2 lần khoảng SL |
| Giá hiện tại so với giá đã duyệt | ≤ 0.25 ATR, như `validate.py` |
| Spread, giá cũ | quá ngưỡng của từng thị trường thì từ chối |

- Khối lượng = rủi ro / (khoảng SL + phí hai chiều), **làm tròn xuống** theo bước của sàn. Nhỏ hơn mức tối thiểu của sàn thì bỏ lệnh, không làm tròn lên.
- Giới hạn nằm trong file config của executor. Hạ thì có hiệu lực ngay; **nâng phải sửa file và chờ 24 giờ mới có hiệu lực**, không nâng được từ Telegram.
- Dừng khi thua đã được trader bỏ cho *tín hiệu* (24/12, vì cần nhiều lệnh để đo). Ở đây là tiền thật nên đề xuất có. Tín hiệu vẫn phát như cũ.
- **Khác hệ thống hiện tại:** nay mỗi coin được tới 3 tín hiệu, mỗi method một lệnh. Trên sàn chúng gộp thành một vị thế, SL của lệnh này đóng nhầm phần của lệnh kia. Vì vậy
  executor chỉ nhận 1 vị thế mỗi coin; phiếu thứ hai bị từ chối.

## 2. Đặt lệnh

```
NHẬN ─► DUYỆT RỦI RO ─► ĐÃ GỬI ─► ĐÃ KHỚP ─► CÓ SL TRÊN SÀN ─► ĐANG GIỮ ─► ĐÃ ĐÓNG
             │             │          │
          TỪ CHỐI     KHÔNG RÕ    SL lỗi ─► đóng ngay vị thế
                          │
                  hỏi sàn theo mã lệnh, KHÔNG gửi lại mù
```

- **Mỗi phiếu một mã lệnh cố định**, ghi xuống DB trước khi gửi. Khởi động lại thì hỏi sàn theo mã đó, không gửi mới.
- **Hết thời gian chờ không phải là thất bại.** Tài liệu Binance ghi rõ có loại lỗi 503 và mã −1007 mà lệnh có thể đã vào. Trạng thái `KHÔNG RÕ` chặn mọi lệnh mới cho tới khi
  hỏi ra kết quả.
- **SL đặt trên sàn ngay sau khi khớp.** Quá 5 giây chưa xác nhận được SL thì đóng vị thế bằng lệnh thị trường. Khớp một phần thì SL theo đúng phần đã khớp. SL và TP chỉ được
  giảm vị thế, không được mở chiều ngược lại.
- Từ 9/12/2025 lệnh điều kiện của Binance (SL, TP, trailing) đi qua API riêng (Algo Service), khác API lệnh thường. Phải kiểm lại tài liệu lúc xây.
- MT5: EA riêng `GoldExec`, tách khỏi EA gửi giá (vốn cam kết không có hàm đặt lệnh). Mã trả về "hoàn tất" chưa đủ: phải thấy vị thế và SL.

## 3. Quản lý vị thế

Dùng lại plan đã có của mỗi lệnh (chốt ở TP1, dời SL, trailing, thoát sớm, hết giờ). Hiện `real_tracker` chỉ **nhắc**, trader phải tự làm; executor làm thật.
- Các mức cố định (SL, TP1, TP2) nằm sẵn trên sàn: executor hay VPS chết thì vị thế vẫn được bảo vệ.
- Mức di chuyển (trailing) do service tính, gửi thành yêu cầu. Executor chỉ nhận nếu nó **siết** SL; yêu cầu nới bị từ chối và báo.
- Đổi SL: đặt cái mới, xác nhận, rồi mới huỷ cái cũ.

## 4. Đối chiếu và ngừng khẩn cấp

Mỗi phút và mỗi lần khởi động: so vị thế, lệnh, số dư trên sàn với DB. Executor chỉ đụng vào lệnh có mã của nó.

| Tự ngừng vào lệnh khi | Vị thế đang mở |
|---|---|
| Lệch giữa sàn và DB, vị thế không có SL, trạng thái `KHÔNG RÕ` | Đặt lại SL nếu biết chắc mức; không chắc thì báo trader ngay |
| Chạm giới hạn lỗ ngày/tuần | Giữ nguyên, SL vẫn chạy |
| Mất kết nối, giá cũ, đồng hồ lệch, lỗi lạ lặp lại | Giữ nguyên |
| Trader gõ `/dung` | Giữ nguyên |
| Trader gõ `/dong_het` và xác nhận | Huỷ lệnh chờ, đóng tất cả |

Ngừng thì **không tự mở lại**; trader bấm mở sau khi xem lý do. Executor không báo "còn sống" quá 3 phút thì monitor nhắn trader.

## 5. Tiền và key

- **Tài khoản phụ (sub-account) riêng**, chỉ nạp số tiền chấp nhận mất. Đây là giới hạn cuối cùng, không phụ thuộc code. Lệnh tay của trader ở tài khoản chính, không lẫn.
- Key: chỉ quyền Futures, **không** quyền rút, khoá theo IP của VPS. Nằm trong file `.env` riêng mà service, bot và agent không đọc được.
- Cần kiểm lúc xây: tài khoản của trader có mở được sub-account Futures không.
- Chỉ nhận duyệt từ `TELEGRAM_OWNER_ID`. Ai chiếm được Telegram của trader cũng chỉ đặt được lệnh trong giới hạn của Risk Engine.

## Lộ trình: mỗi bước mở thêm một quyền

| Bước | Quyền trên sàn | Làm gì | Qua bước sau khi |
|---|---|---|---|
| **E0** Nay | Không | Trader tự đặt, bot ghi nhận | — |
| **E1** Chỉ đọc | Key chỉ đọc | Giá khớp, phí, vị thế thật thay cho "giá chạm = khớp". Báo vị thế **không có SL** | 2 tuần, sổ và sàn khớp nhau |
| **E2** Chạy khô | Testnet; trader đổi quy tắc 6 | executor đủ chức năng trên testnet, và ghi "tôi sẽ đặt lệnh này" theo giá thật | ≥ 30 lệnh; mọi bài diễn tập sự cố đều đạt; không lệch nào chưa giải thích được |
| **E3** Tự quản lý, trader bấm | Trade, vốn nhỏ | Mỗi lệnh phải được bấm duyệt; SL/TP/dời SL tự động | ≥ 50 lệnh, không sự cố nặng, trượt giá đã đo |
| **E4** Tự vào lệnh | Trade | Từng method một, trader bật riêng | — |

**E3 đã giải quyết phần lớn việc tay** (đặt SL, chốt TP1, dời SL) mà trader vẫn chọn lệnh.

**Điều kiện E4 cho mỗi method:** ≥ 100 tín hiệu live đã đóng cùng một `rule_version`, R sau phí trung bình dương hơn 2 lần sai số. Nếu mỗi lệnh dao động khoảng 1.2R thì cần trung
bình khoảng **+0.24R/lệnh** với 100 lệnh. **Hiện chưa method nào gần mức đó**: replay các method quanh 0, breakout live −8.8R/20 lệnh. Tự động hoá một luật chưa có lãi chỉ
làm lỗ đều hơn. E1–E3 không cần chờ điều này, vì trader vẫn là người chọn.

**Diễn tập sự cố ở E2** (bắt buộc): tắt executor ngay sau khi gửi; sàn trả lỗi thời gian chờ nhưng lệnh đã vào; SL bị từ chối; khớp một phần; bấm nút hai lần; mất mạng 10 phút khi
đang giữ; trader tự đóng vị thế trên app; phiếu hết hạn; giá nhảy qua SL.

## Nên chuẩn bị gì từ bây giờ

Không viết code đặt lệnh trước E2. Hai việc sau có ích ngay cả khi không bao giờ tự động:
1. `rule_version` trên mỗi tín hiệu (đã có trong Agent Team): không có nó thì không xét được điều kiện E4.
2. Ghi lệnh real đều tay, cả khi đóng sớm hay dời SL: đó là dữ liệu duy nhất cho biết trader chọn có tốt hơn máy không.

## Trader cần quyết

1. Bắt đầu E1 khi nào. Đề xuất: sau Coach, vì E1 rủi ro thấp và cho số liệu thật.
2. Các giới hạn ở mục 1, nhất là số tiền mỗi lệnh và mức ngừng theo ngày. Cần biết vốn định dùng cho tài khoản phụ.
3. Binance trước hay MT5 trước. Đề xuất: Binance, vì dữ liệu, plan và lệnh real đều đã ở đó.

## Nguồn (đọc 27/12/2026, qua kết quả tìm kiếm; phải đọc lại bản đầy đủ lúc xây)

[Binance: thông tin chung](https://developers.binance.com/docs/derivatives/futures-data/general-info) ·
[mã lỗi](https://developers.binance.com/docs/derivatives/usds-margined-futures/error-code) ·
[Algo Order](https://developers.binance.com/docs/derivatives/usds-margined-futures/trade/rest-api/New-Algo-Order) ·
[ngày chuyển Algo Service, theo Nautilus](https://github.com/nautechsystems/nautilus_trader/issues/3287) ·
[quyền của key](https://developers.binance.com/docs/wallet/account/api-key-permission) ·
[MQL5: mã trả về](https://mql5.com/en/docs/constants/errorswarnings/enum_trade_return_codes)
