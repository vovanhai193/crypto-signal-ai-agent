# `evaluation/`: đo Trade Reviewer mỗi khi đổi prompt hoặc model

Trạng thái: trader đã duyệt (27/12/2026).

## Vì sao

Trader muốn có thư mục đánh giá phần AI. Hôm nay đổi `trade-review/SKILL.md` hoặc `reviewer.model` thì chỉ biết tốt xấu sau nhiều ngày chạy live:
bản 2 đứng ngoài 22/22 lần mà không ai thấy trước. Cũng chưa biết hỏi lại cùng một chart thì có ra cùng kết luận không.

## Mục tiêu

Trước khi đưa bản mới lên live, trả lời được bằng một lệnh chạy tay: bản mới có đúng quy trình, ổn định và phân biệt được các lệnh hơn bản cũ
không, tốn bao nhiêu.

**Không làm:** chứng minh chiến lược có lãi; đo scanner; đo câu hỏi 3 (`/review` lệnh đang giữ); dùng AI chấm AI; cron; gửi Telegram; ghi vào DB hay service.

**Hỏng nếu:** chạy khác code live, làm cạn hạn mức OpenRouter của hệ thống live, hoặc bị dùng để chỉnh prompt cho khớp thắng/thua của bộ đề.

## Các cách đã xét

| Cách | Đánh đổi |
|---|---|
| **A. Reviewer trước** (trader chọn) | Đo đúng chỗ model đang phán đoán thật; chưa đo scanner |
| B. Scanner trước | Code đã lọc gần hết; log `SO SÁNH` trả lời được mà không tốn tiền |
| C. Khung chung cho mọi agent | Nhiều code cho 2 agent |

## Ràng buộc

- `gpt-6-luna` trả 403 (vùng) khi gọi từ máy Mac của trader (26/12/2026), nên lượt chạy thật phải ở VPS. `git pull` ở thư mục live là đổi luôn prompt
  live, vì vậy bản đang thử chạy trong **một bản checkout riêng** trên VPS.
- Key OpenRouter dùng chung với live, hạn mức $10/tháng.
- `data/research/reviewer/signals.json` hiện có thiếu `ltf`, `zone_type`, `invalidation_level`, `management`: dùng nó thì Reviewer không thấy kế hoạch
  quản lý lệnh như khi chạy live. Phải xuất lại từ DB.

## Thiết kế

```
evaluation/
  README.md     cách chạy, cách đọc, điều không được kết luận
  export_signals.py  đọc signal từ DB trên VPS (chỉ đọc)
  cases.py      đọc/ghi bộ đề
  freeze.py     signal đã đóng + nến Binance -> cases/
  cases/        mỗi lệnh 1 file: signal, kết quả thật, nến đã cắt (commit vào repo)
  run.py        gọi scripts/chart_review.py::review_signal, mỗi đề N lần
  graders.py    hàm thuần: kết quả -> các số đo
  compare.py    hai lượt chạy cạnh nhau, trên các đề chung
  results/      báo cáo .md từng lượt (commit)
tests/test_evaluation.py
```

**Bộ đề.** 30 signal live đã đóng gần nhất, chia đều trend-pullback và liquidity-sweep (hai method đang live); một bên thiếu thì lấy bên kia bù, chưa đủ
30 thì lấy hết. Chọn theo thời gian, **không** nhìn thắng/thua; chỉ lấy lệnh phát trước đó ít nhất 48h (lệnh mới mà đã đóng là lệnh đóng nhanh, lấy vào sẽ lệch bộ đề). Bộ đề giữ nguyên để so các bản; thêm đề là tạo bộ mới có tên khác. Nến lưu theo đúng
các lần gọi `fetch_ohlcv`, nên chạy lại không cần mạng Binance. Config đòi nến không có trong đề thì báo lỗi, không tự tải.

**Chạy.** Dùng nguyên `review_signal`: cùng prompt, cùng kiểm tra, cùng một lần trả lại. Truyền model rõ ràng nên không tự chuyển sang model dự phòng.
Kết quả thật của lệnh không bao giờ được đưa vào prompt (có test). Mỗi lượt ghi commit, hash của SKILL, model, effort, `VERSION`. Ghi từng review ngay khi
xong, chạy lại cùng tên thì làm tiếp phần thiếu. File thô nằm ở `data/evaluation/` (không commit).

**Chặn chi phí.** Mặc định 3 lần/đề, `--max-cost 0.60`. In ước tính trước khi chạy; dừng khi tới trần; không chạy nếu hạn mức còn lại của key trừ trần này
xuống dưới $2. Chi phí đo ở từng lần gọi, tính cả review hỏng; OpenRouter không báo chi phí thì dừng. `--limit 2 --repeats 1` để thử (~$0.01).

**Số đo** (tất cả do code tính):

| Nhóm | Số đo | Cảnh báo |
|---|---|---|
| Đúng quy trình | % nộp được; % bị trả lại và vì sao | nộp được < 95% |
| Ổn định | % đề ra cùng `verdict` ở mọi lần; cùng `lean`; độ lệch `tp1_chance` | cùng `verdict` < 70% |
| Phân biệt | tỷ lệ từng `verdict`, từng `decision` | một giá trị > 80% |
| Đoán sát | Brier của `tp1_chance` so với việc giá có chạm TP1 thật, đặt cạnh Brier của mức hoà vốn | chỉ tham khảo |
| Kết quả | `net_r` trung bình theo `verdict`, kèm sai số | chỉ tham khảo |
| Chi phí | $/review, giây/review | — |

Ngưỡng cảnh báo là đề xuất, đặt trước khi có số liệu. Các lần lặp của một đề được gộp trước khi tính hai dòng "tham khảo": 30 đề vẫn là 30 lệnh, không
phải 90. `compare.py` in từng số đo cạnh nhau và danh sách đề đổi kết luận, không tự tuyên bố bản nào thắng.

**Luật dùng.** Chọn prompt theo ba nhóm đầu và chi phí. Hai dòng "tham khảo" không được dùng để chọn prompt; bản mới hơn thật hay không vẫn xem ở lệnh
live sau ngày đổi.

**Dọn.** `run.py` + `compare.py` thay `scripts/research/reviewer_replay.py`: xoá script đó, sửa các chỗ nhắc tới trong `CLAUDE.md`,
`config/config.yaml`, và ghi chú ở `docs/research/single-reviewer.md`.

## Kiểm thử

Không gọi model thật trong test: graders với dữ liệu biết trước, trần chi phí, chạy tiếp phần thiếu, prompt không chứa kết quả lệnh, đề đọc lại ra đúng nến.
Sau đó thử thật 2 đề × 1 lần, rồi mới chạy lượt mốc đầu tiên (~$0.45) với bản đang live. Hai bước này hỏi trader trước.

## Để người làm tự quyết

Định dạng file đề, số luồng song song (thấp, vì chạy chung máy với live), cách trình bày báo cáo.
