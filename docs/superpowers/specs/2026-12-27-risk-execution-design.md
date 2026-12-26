# Risk & Execution: đường tới tự động đặt lệnh

Trạng thái: **trader duyệt hướng đi 27/12/2026, để làm sau**; còn một câu hỏi mở ở cuối. Chỉ là plan, chưa có code. `CLAUDE.md` hiện cấm cả API key sàn lẫn code đặt lệnh; các luật đó **vẫn hiệu
lực** tới khi trader tự đổi (E1: cho key chỉ đọc; E2: cho code đặt lệnh). Thuộc [Agent Team](./2026-12-27-agent-team-design.md).

## Mục đích

Theo lời trader: khó nhất không phải vào lệnh đúng mà là **quản lý vốn và tâm lý**. Trader vẫn chọn lệnh; từ lúc bấm trở đi máy giữ kỷ luật. Trader không sửa lệnh trực tiếp
trên sàn, mọi việc đi qua hệ thống. Binance trước, MT5 (vàng, forex) sau.

**Hỏng nếu:** vị thế mở mà không có SL trên sàn; một lệnh vào hai lần; lỗi ở phần AI/tín hiệu làm vượt giới hạn; hệ thống tưởng một đằng, sàn một nẻo mà vẫn vào lệnh tiếp;
trader có đường tắt để phá luật lúc nóng.

**Giới hạn:** kỷ luật giữ cho lãi không bị phá, không tạo ra lãi. Luật vào lệnh quanh 0R thì theo hoàn hảo vẫn quanh 0R, trừ phí.

## Vòng khép kín

```
Scanner ─► Reviewer ─► TRADER chọn ─► Risk Engine ─► Execution ─► Quản lý vị thế ─► Tracker
   ▲                  (Telegram)       (vốn)         (đặt lệnh)     (kỷ luật)          │
   └── trader duyệt thay đổi ◄── đề xuất, kiểm bằng replay ◄── Coach: chấm lệnh và chấm cách trader làm
```

Risk Engine, Execution, Quản lý vị thế là **code, không phải AI**: cùng đầu vào phải luôn ra cùng kết quả và test được. AI chỉ được làm giảm rủi ro (Reviewer phản đối, Canh lệnh
đề nghị thoát). Người chấm sau lệnh là Coach, không phải Reviewer: Reviewer không được biết kết quả.

## Mười nguyên tắc, và ai bảo đảm

| # | Nguyên tắc | Bảo đảm bằng |
|---|---|---|
| 1 | Không vị thế nào thiếu SL trên sàn | Đặt SL ngay sau khớp; 5 giây chưa xác nhận được thì đóng. Đối chiếu mỗi phút |
| 2 | Lỗ tối đa biết trước, kể cả khi mọi lệnh đang mở đều thua | Kiểm "tình huống xấu nhất" trước mỗi lệnh (mục 1) |
| 3 | Khối lượng do máy tính, trader chỉ giảm được | Phiếu không có ô khối lượng |
| 4 | SL chỉ siết, không nới | Executor từ chối yêu cầu nới, dù từ ai |
| 5 | Không thêm vào lệnh đang mở, 1 vị thế mỗi coin | Executor xem vị thế thật trên sàn trước khi gửi |
| 6 | Một lần bấm, tối đa một lệnh | Mã lệnh + hỏi sàn trước khi gửi lại (mục 2) |
| 7 | Không rõ thì dừng | Trạng thái `KHÔNG RÕ` chặn lệnh mới |
| 8 | Giảm rủi ro thì được ngay; tăng thì chờ 24 giờ | Áp cho giới hạn **và cho tiền nạp thêm** |
| 9 | AI và scanner không chạm được vào key | Chương trình, container và file key riêng |
| 10 | Mọi việc đi qua hệ thống | Tài khoản không đăng nhập được (dưới đây); thấy lệnh lạ thì ngừng và báo |

Mỗi nguyên tắc phải có ít nhất một test và một bài diễn tập trước khi dùng tiền thật.

**Không chặn được, chỉ đo được:** bỏ qua lệnh tốt vì vừa thua; đánh tay ở tài khoản chính; trader có quyền quản trị VPS nên về lý thuyết sửa được mọi giới hạn. Mục tiêu là làm việc phá
luật chậm và lộ ra, không phải làm cho nó bất khả thi.

## Tài khoản: Agent OS hay tài khoản phụ thường?

Trader đề xuất Binance Agent OS (ra mắt 20/8/2026). **Ý tưởng tách tài khoản là đúng và được giữ.** Nhưng cách nối của Agent OS không hợp với phần này:

| | Agentic sub-account (Agent OS) | **Tài khoản phụ ảo, API key riêng** (trader chọn 27/12) |
|---|---|---|
| Tách tiền khỏi tài khoản chính | Có | Có |
| Rút ra ngoài | Không có quyền này | Tài khoản phụ không tự chuyển ra ngoài; key không bật quyền rút |
| Ai dùng được | Ứng dụng AI (Claude, ChatGPT...), đăng nhập OAuth; hết hạn phải nối lại | Chương trình bất kỳ, chạy 24/7 |
| Duyệt lệnh | AI đọc lại lệnh và chờ "yes" trong khung chat | Nút Telegram của mình |
| SL trên sàn, chỉ-giảm, mã lệnh | Tài liệu không ghi | Có trong tài liệu API |
| Khoá theo IP | Tài liệu không ghi | Có |
| Chạy thử | Tài liệu không ghi | Có testnet (chưa rõ SL chạy được trên đó không) |
| Giới hạn lỗ | Không có, chỉ là số tiền đã nạp (theo báo chí) | Risk Engine của mình + số tiền đã nạp |
| Trader tự đánh tay | Tài liệu không ghi | **Không đăng nhập được**, chỉ thao tác qua API |
| Dừng khẩn cấp trên web | Có nút | Không có, phải tự làm (mục 4) |

Lý do chính: Agent OS đặt **một AI vào đúng chỗ bấm lệnh**, trái nguyên tắc "đặt lệnh là code". Tài khoản phụ ảo còn khớp hơn với yêu cầu "tôi không sửa tay": Binance ghi rõ email ảo
không đăng nhập được, chỉ thao tác qua API. Tài khoản thường được mở tối đa 5 tài khoản phụ, cần xác minh danh tính và 2FA. Xem lại Agent OS khi Binance cho nó API key hoặc danh
sách công cụ đầy đủ.

**Tiền:** vốn ban đầu **500U** (trader, 27/12); chỉ nạp số chấp nhận mất. Tiền nạp thêm **24 giờ sau mới được tính vào vốn**, để không nạp gỡ lúc nóng. Rút bớt thì tính ngay.

**Key:** chỉ quyền Futures, khoá theo IP của VPS, nằm trong file mà service, bot, agent không đọc được.

## Kiến trúc

```
 Scanner ─► validate ─► Desk ─► Telegram ─► TRADER: [Đặt lệnh] ─► xem thẻ ─► [Xác nhận] ─► phiếu lệnh
 (service hiện có, không có key)                                                          │
══════════════════════════════════ ranh giới tiền thật ═══════════════════════════════════╪══
   executor (code, key, DB riêng)        Risk Engine ── từ chối ─► báo lý do ◄────────────┘
                                             ▼ đồng ý
                                   Vào lệnh, rồi SL + TP trên sàn
             Đối chiếu với sàn ◄──────► Quản lý vị thế ◄── yêu cầu "siết SL / thoát"
```

| Cách | Được | Mất |
|---|---|---|
| **A. Chương trình riêng** (chọn) | Lỗi scanner/AI không chạm key; giới hạn nằm ngoài chỗ AI và code hằng ngày | Thêm một chương trình phải giữ đồng bộ |
| B. Thêm vào service hiện có | Ít việc nhất | Key nằm cạnh code sửa hằng ngày và phần đọc trả lời của AI |
| C. Bot có sẵn (freqtrade...) | Đã xử lý nhiều lỗi sàn | Muốn tự quyết chiến lược; khó ghép plan TP1/TP2/trailing; không có MT5 |

- **Repo riêng** cho executor: repo hiện tại được sửa và `git pull` lên VPS gần như mỗi ngày, code giữ tiền thì không nên đổi theo. Hai bên chỉ chung định dạng phiếu, có đánh số phiên bản.
- **Hai bước bấm:** thẻ xác nhận ghi giá lúc này, khối lượng, mất bao nhiêu tiền nếu thua, hôm nay đã lỗ/đang mở bao nhiêu R. Đang bị khoá thì nút ghi rõ "Đang nghỉ tới 15:20".
- **Phiếu lệnh:** mã duy nhất, tín hiệu gốc, symbol, hướng, giá xấu nhất chấp nhận, SL, các mức chốt, người duyệt, hết hạn sau 2 phút, `rule_version`. Đổi một số là phải bấm lại.
- executor tự hỏi service để lấy phiếu, không mở cổng. **Nguồn sự thật là sàn**: số dư, vị thế, giá khớp, phí đều đọc từ sàn.

## 1. Risk Engine

Chạy ngay trước khi gửi. Một điều không đạt, **hoặc không đọc được**, là từ chối. Mọi giới hạn tính bằng tiền, chốt theo mức 1R đang dùng.

| Kiểm | Khởi điểm (1R do trader chọn, còn lại là đề xuất) |
|---|---|
| Rủi ro mỗi lệnh (1R) | **5U, giữ nguyên cả tuần**; tính lại mỗi thứ Hai 0h giờ VN = 1% vốn lúc đó (trader, 27/12) |
| Tổng rủi ro đang mở, theo SL hiện tại | ≤ 3R (15U) |
| Cùng một hướng cược (crypto: LONG/SHORT; vàng/forex: theo USD) | ≤ 2R |
| **Xấu nhất trong ngày** = đã lỗ hôm nay + rủi ro đang mở + lệnh mới | ≤ 3R (15U, 3% vốn) |
| **Xấu nhất trong tuần**, tính như trên | ≤ 6R (30U, 6% vốn); chạm thì trader tự mở lại |
| Vốn giảm từ đỉnh | 20% (100U): ngừng hẳn, xem lại cùng Coach rồi mới chạy tiếp |
| Thua 2 lệnh liền (hoà không tính) | nghỉ 4 giờ |
| Vị thế mỗi coin | 1 |
| Ký quỹ | tách từng vị thế (isolated), đòn bẩy có trần; giá thanh lý xa hơn SL ít nhất 2 lần khoảng SL |
| Giá hiện tại | lệch ≤ 0.25 ATR so với giá đã duyệt, và ở giá xấu nhất TP1 vẫn đạt RR tối thiểu |
| Spread rộng, giá cũ | từ chối |
| Số lệnh mỗi ngày | trần cứng, chặn trường hợp lỗi phát phiếu hàng loạt |

- **Vì sao tính xấu nhất:** nếu chỉ dừng *sau khi* đã lỗ 3R thì lúc đang lỗ 2.5R vẫn mở được 3 lệnh, và ngày đó có thể mất 5.5R.
- Khối lượng = rủi ro / (khoảng SL + phí hai chiều + trượt giá dự phòng), làm tròn **xuống** theo bước của sàn. Dưới mức tối thiểu của sàn thì bỏ lệnh.
- **Tính lại 1R hằng tuần:** vốn = số dư đã chốt, không tính lãi/lỗ của lệnh đang mở và tiền nạp chưa đủ 24 giờ. Tăng hay giảm đều tự động, vì là luật đặt sẵn, không phải quyết định
  lúc nóng. Lệnh đang mở giữ 1R cũ của nó. Trong tuần trader vẫn hạ được ngay, không nâng được. Vì trần tuần là 6R nên trong một tuần 5U chỉ lệch khỏi 1% vốn rất ít (thua hết 30U: 5U = 1.06%).
- **500U có đủ không:** SL cách 1% thì một vị thế khoảng 500U, SL cách 0.5% thì khoảng 1.000U (chưa trừ phí). Ba lệnh cùng mở có thể tới 1.500–3.000U, tức đòn bẩy chung 3–6 lần, nên
  vẫn cần trần đòn bẩy và ký quỹ tách riêng. Phí taker hai chiều ~0.1% là khoảng 0.1R khi SL 1%, 0.2R khi SL 0.5%. Mức lệnh tối thiểu của từng coin, nhất là phần chốt TP1, kiểm ở E2.
- SL là lệnh thị trường khi giá chạm, nên giá nhảy mạnh có thể lỗ hơn 1R. Phần vượt được ghi lại và tính vào giới hạn ngày.
- Khoá và thời điểm hết khoá lưu trong DB; khởi động lại không làm mất.

## 2. Đặt lệnh

```
NHẬN ─► DUYỆT RỦI RO ─► ĐÃ GỬI ─► ĐÃ KHỚP ─► CÓ SL TRÊN SÀN ─► ĐANG GIỮ ─► ĐÃ ĐÓNG
             │             │          │
          TỪ CHỐI     KHÔNG RÕ    SL lỗi ─► đóng ngay
                          └─► hỏi sàn theo mã lệnh VÀ xem vị thế, KHÔNG gửi lại mù
```

- **Chỉ dùng lệnh khớp-ngay-hoặc-huỷ có giá trần.** Không treo lệnh chờ trên sàn: lệnh chờ khớp lúc executor đang chết sẽ thành vị thế không SL. Trader muốn chờ giá thì executor tự
  canh giá rồi mới gửi; executor chết thì đơn giản là không vào.
- **Mã lệnh không đủ để chống vào hai lần.** Binance chỉ đòi mã duy nhất *giữa các lệnh đang mở*: lệnh đã khớp rồi thì gửi lại cùng mã vẫn vào thêm. Vì vậy ghi DB trước khi gửi, và chỉ gửi
  lại khi đã hỏi sàn, xem vị thế, và chắc chắn lệnh trước không vào.
- **Hết thời gian chờ không phải là thất bại.** Binance ghi rõ có loại lỗi 503 "trạng thái không rõ, có thể đã thành công", khác với loại 503 chắc chắn thất bại. Hai loại xử lý khác nhau.
- **SL dạng "đóng toàn bộ vị thế"**, nên vẫn đúng sau khi khớp một phần hoặc chốt TP1. SL/TP đi qua API riêng (`algoOrder`, từ 9/12/2025). Tài liệu Binance tự mâu thuẫn về việc gửi kèm cờ
  "chỉ giảm" với loại này: phải thử thật rồi mới chốt.
- Tài khoản để chế độ một chiều. Ba chiến lược có thể cùng báo một coin; phiếu thứ hai trên coin đó bị từ chối, vì trên sàn chúng gộp thành một vị thế và SL lẫn nhau.
- MT5: EA riêng, tách khỏi EA gửi giá. Mã trả về "hoàn tất" chưa đủ, phải thấy vị thế và SL.

## 3. Quản lý vị thế

Theo plan đã lưu cùng lệnh. Nay `real_tracker` chỉ nhắc; từ E3 máy làm thật.

| Việc | Ai làm |
|---|---|
| SL, TP1, TP2 | nằm sẵn trên sàn; VPS chết vẫn còn |
| Dời SL về entry, trailing | service tính, executor kiểm: đúng phía, chỉ siết, không sát giá tới mức đóng ngay |
| Thoát sớm (nến đóng lại vượt pool), hết giờ giữ | executor đóng thật, không chỉ nhắc |
| Trader muốn đóng sớm | được, sau khi xem kế hoạch gốc và bấm xác nhận; ghi vào sổ kỷ luật |
| Trader muốn dời TP xa hơn, nới SL, thêm khối lượng | không |

Đổi SL: đặt cái mới, xác nhận, rồi mới huỷ cái cũ. Sàn không cho hai SL cùng lúc thì phải tìm ra ở E2 và đổi cách làm.

## 4. Đối chiếu và khẩn cấp

Mỗi phút và mỗi lần khởi động: so vị thế, lệnh, số dư trên sàn với DB. DB mất thì dựng lại từ sàn.

| Tự ngừng vào lệnh khi | Vị thế đang mở |
|---|---|
| Sàn và DB lệch, có lệnh lạ, trạng thái `KHÔNG RÕ` | Thiếu SL thì đặt lại nếu biết chắc mức, không thì đóng và báo |
| Chạm giới hạn lỗ | Giữ, SL vẫn chạy |
| Mất kết nối, giá cũ, đồng hồ lệch, lỗi lặp lại | Giữ |
| Trader gõ `/dung` | Giữ |
| Trader gõ `/dong_het` và xác nhận | Đóng tất cả |

Không tự mở lại; trader mở sau khi xem lý do.

**Cửa thoát hiểm khi VPS hoặc Telegram chết:** tài khoản không đăng nhập được thì cũng không có app để đóng tay. Cần một chương trình nhỏ *chỉ biết đóng hết*, chạy ở máy khác, với key riêng.
Key trade nên khoá IP, mà mạng nhà hay đổi IP, nên chạy ở đâu phải chốt và **diễn tập ở E2**. Không có cửa này thì không sang E3. Executor im quá 3 phút phải có cảnh báo từ **nơi khác**
VPS: monitor hiện tại chạy cùng máy, máy chết thì nó cũng im.

## Sổ kỷ luật: làm được trước, không cần key

`real_trades` đã lưu mọi lần sửa và đóng tay qua bot. Coach so lệnh real với *chính nó, từ cùng giá khớp, nếu để yên theo plan ban đầu*, và tách theo lỗi: chốt non, nới SL, bỏ lệnh sau
khi thua. Kết quả là số R mà việc can thiệp làm thêm hay mất, tức giá trị của E3 với riêng trader. Lệnh hệ thống không được báo thì không thấy.

## Lộ trình

| Bước | Quyền trên sàn | Làm gì | Qua bước sau khi |
|---|---|---|---|
| **E0** Nay | Không | Trader tự đặt ở tài khoản đang dùng, bot ghi nhận; sổ kỷ luật | Trader muốn đi tiếp |
| **E1** Chỉ đọc | Key chỉ đọc, **tài khoản đang dùng** | Giá khớp, phí thật; báo vị thế thiếu SL, lệnh không ghi sổ | 2 tuần khớp nhau |
| **E2** Chạy khô | Testnet; mở tài khoản phụ ảo | Đủ chức năng trên testnet; ghi "sẽ đặt lệnh này" theo giá thật; diễn tập | ≥ 30 lệnh, mọi diễn tập đạt, mọi lệch đã giải thích |
| **E3** Trader bấm, máy giữ | Trade, vốn nhỏ, tài khoản phụ | Từ đây mọi lệnh đi qua hệ thống | ≥ 50 lệnh, không sự cố nặng |
| **E4** Tự vào (tuỳ chọn) | Trade | Từng method, trader bật riêng | — |

**E3 là đích chính.** Tới E3 nguyên tắc 10 mới có hiệu lực; trước đó trader vẫn đặt lệnh tay như nay. Lệnh đầu tiên của E3 dùng khối lượng nhỏ nhất sàn cho phép.

**E4** cho một method: 100 tín hiệu live đã đóng cùng `rule_version`, R sau phí trung bình dương hơn 2 lần sai số. Chỉ xét ở mốc 100, 200..., không xem mỗi ngày rồi chọn lúc đẹp. Nếu mỗi lệnh
dao động khoảng 1.2R thì cần khoảng +0.24R/lệnh; chưa method nào gần mức đó. Nếu trader chọn lệnh tốt hơn nhận hết tín hiệu thì không cần E4.

**Diễn tập bắt buộc ở E2:** tắt executor ngay sau khi gửi; hết thời gian chờ nhưng lệnh đã vào; SL bị từ chối; khớp một phần; bấm hai lần; mất mạng 10 phút khi đang giữ; có lệnh lạ; giá nhảy
qua SL; nạp thêm tiền khi đang khoá; VPS chết hẳn và dùng cửa thoát hiểm; service gửi hàng loạt phiếu sai; mất DB.

## Đã sửa gì so với bản nháp 1

1. Giới hạn ngày tính trường hợp xấu nhất (bản 1 có thể lỗ 5.5R dù ghi trần 3R).
2. Mã lệnh cố định không đủ chống trùng; thêm bước hỏi sàn và xem vị thế.
3. Bỏ lệnh chờ trên sàn, vì có thể khớp khi chưa ai đặt SL.
4. Tiền nạp thêm phải chờ 24 giờ; bản 1 bỏ sót đường gỡ lỗ này.
5. Thêm cửa thoát hiểm và cảnh báo từ ngoài VPS.
6. E1 cũng cần đổi `CLAUDE.md`, vì hiện cấm mọi API key sàn. E1 đọc tài khoản đang dùng, không phải tài khoản phụ còn trống.
7. Thoát sớm và hết giờ giữ: ghi rõ từ E3 máy đóng thật.

## Còn chưa biết, phải trả lời ở E2

- SL/TP (`algoOrder`) có chạy trên testnet không. Nếu không, phải thử bằng tiền thật ở mức nhỏ nhất.
- Tài khoản và khu vực của trader có bật được Futures cho tài khoản phụ ảo không.
- Hai SL cùng lúc; cờ "chỉ giảm"; giá kích hoạt SL theo giá khớp hay giá đánh dấu (tracker đang chấm theo giá khớp).

## Trader cần quyết

- ~~Tài khoản~~ Tài khoản phụ ảo + API key (27/12).
- ~~Vốn, rủi ro mỗi lệnh~~ 500U, 1R = 5U, tính lại mỗi tuần theo 1% vốn (27/12). Các số còn lại ở mục 1 xem lại trước E2.
- **Còn mở:** có chấp nhận máy tự đóng khi thoát sớm / hết giờ, kể cả lúc trader muốn giữ không. Đề xuất: có, đó là mục đích.

## Nguồn (đọc 27/12/2026)

[Agent OS: tài khoản và quyền](https://developers.binance.com/en/docs/agent-native/mcp-server/agentic) ·
[thông báo ra mắt](https://www.binance.com/en/support/announcement/detail/07d45cdd3831498f8a4ff339031a8480) ·
[không có trần lỗ (báo chí)](https://startupfortune.com/binance-lets-ai-agents-trade-your-crypto-with-no-cap-on-losses/) ·
[tài khoản phụ](https://binance.com/support/faq/360020632811) ·
[key của tài khoản phụ, khoá IP](https://developers.binance.com/en/docs/catalog/vip-and-institutional-sub-account/api/rest-api/api-management) ·
[đặt lệnh](https://developers.binance.com/docs/derivatives/usds-margined-futures/trade/rest-api/New-Order) ·
[lệnh SL/TP](https://developers.binance.com/docs/derivatives/usds-margined-futures/trade/rest-api/New-Algo-Order) ·
[hỏi lệnh theo mã](https://developers.binance.com/docs/derivatives/usds-margined-futures/trade/rest-api/Query-Order) ·
[lỗi 503, testnet](https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info) ·
[mã lỗi](https://developers.binance.com/docs/derivatives/usds-margined-futures/error-code) ·
[ngày chuyển API SL/TP](https://developers.binance.com/docs/derivatives/usds-margined-futures/change-log) ·
[MQL5: mã trả về](https://mql5.com/en/docs/constants/errorswarnings/enum_trade_return_codes)
