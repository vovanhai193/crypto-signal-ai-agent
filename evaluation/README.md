# Đánh giá Trade Reviewer

Chạy đúng code Reviewer đang live (`scripts/chart_review.py`) trên một bộ đề cố định, mỗi đề hỏi nhiều lần, rồi đếm bằng code. Dùng trước khi đổi
`trade-review/SKILL.md`, `reviewer.model` hoặc `reviewer.reasoning_effort`. Không gửi Telegram, không ghi DB. Thiết kế:
[`2026-12-27-reviewer-evaluation-design.md`](../docs/superpowers/specs/2026-12-27-reviewer-evaluation-design.md).

**Tốn tiền**, từ key OpenRouter của hệ thống live: khoảng $0.45 cho 30 đề × 3 lần. Trần mặc định $0.60/lượt; không chạy nếu sau đó key có thể còn dưới $2.

## Tạo bộ đề (một lần, miễn phí)

Trên VPS, ở thư mục live (chỉ đọc DB). Script nằm ở nhánh đang thử nên đọc nó từ bản checkout riêng (xem mục dưới):

```bash
docker compose -f service/docker-compose.yml exec -T app python3 - < ../cfs-eval/evaluation/export_signals.py > /tmp/signals.json
```

Chép file về máy cá nhân rồi:

```bash
uv run python -m evaluation.freeze 2026-12 signals.json     # -> evaluation/cases/2026-12/, commit lại
```

Lấy 30 lệnh live gần nhất đã đóng, chia đều trend-pullback và liquidity-sweep, không nhìn thắng thua. Bộ đề **không bao giờ sửa**; muốn đề mới thì tạo bộ
tên khác. Đổi `reviewer.candles` thành nhiều nến hơn cũng cần bộ mới.

## Chạy

`gpt-6-luna` bị chặn theo vùng khi gọi từ máy cá nhân, nên chạy trên VPS, trong một bản checkout riêng. **Không** đổi nhánh hay `git pull` ở thư mục live chỉ để
thử: lượt cron kế sẽ dùng ngay prompt đó.

```bash
# trên VPS, đứng ở thư mục live
git fetch && git worktree add --detach ../cfs-eval origin/<nhánh đang thử>
ln -s "$PWD/.env" ../cfs-eval/.env
PY="$PWD/.venv/bin/python"; cd ../cfs-eval      # dùng sẵn môi trường live, không cài thêm

$PY -m evaluation.run thu --cases 2026-12 --limit 2 --repeats 1     # thử, ~$0.01
$PY -m evaluation.run v4 --cases 2026-12                            # bản đang live, làm mốc
# sửa prompt, commit, push; trên VPS: git fetch && git checkout --detach origin/<nhánh>
$PY -m evaluation.run v5 --cases 2026-12
$PY -m evaluation.compare v4 v5
```

Bị ngắt, hết trần hay lỗi mạng: chạy lại đúng lệnh cũ, nó làm tiếp phần thiếu. Đã đổi prompt/model thì phải đặt tên mới. Câu trả lời thô ở
`data/evaluation/<tên>/` (không commit; `compare` cần nó, nên đừng xoá checkout trước khi so xong), báo cáo ở `evaluation/results/<tên>.md` (commit).

## Đọc kết quả

| Số đo | Cảnh báo khi |
|---|---|
| Nộp được | < 95% |
| Hỏi lại vẫn cùng kết luận | < 70% số đề |
| Một kết luận, hoặc một lựa chọn lúc tự đọc | > 80% |

- **Chọn prompt/model theo các dòng trên và chi phí.** Hai dòng "(tham khảo)" không được dùng để chọn: 30 lệnh quá ít, chỉnh theo chúng là học thuộc quá khứ.
- Kết luận đổi giữa hai bản cũng có thể chỉ do model trả lời không ổn định: so số đề đổi với dòng "Hỏi lại vẫn cùng kết luận" trước.
- Dưới 10 đề thì không có cảnh báo nào, chỉ để xem có chạy được không.
- Kết quả tốt ở đây **không** có nghĩa Reviewer giúp có lãi. Việc đó xem ở lệnh live (`GET /stats`: `by_review_verdict`, `review_odds`).
- Khác live một chỗ: model lỗi thì không chuyển sang model dự phòng, để số đo là của đúng một model.
