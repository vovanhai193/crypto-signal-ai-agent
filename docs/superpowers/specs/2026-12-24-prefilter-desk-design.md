# Lọc trước khi gọi model + Desk

Trạng thái: đã duyệt và code ngày 24/12/2026.

## Vì sao
- **Tiền:** 21–23/12, trend-pullback phân tích 257 lượt coin, 3 ra tín hiệu, 253 "không có setup". Nhiều lượt bị loại vì điều kiện code đã tính sẵn.
- **Rủi ro:** các lệnh cùng hướng ra cùng lúc có chung số phận. Trong 58 tín hiệu (14–23/12) có 12 nhóm ≥ 2 lệnh cùng hướng, mỗi lệnh cách
  lệnh trước ≤ 1 giờ: 5 nhóm thua hết, 3 nhóm thắng hết, 4 nhóm lẫn lộn.
- Đang chạy test, cần nhiều lệnh: trader chọn 40 tín hiệu/tuần, không giới hạn theo ngày.

## Không làm
Trần theo ngày, trần số lệnh cùng hướng đang mở, dừng khi thua, chọn lệnh theo điểm, đặt lệnh. Không đổi luật vào lệnh của chiến lược nào.

## Phần 1: lọc trước khi gọi model
- `scripts/local_run.py` lấy snapshot trước. Có điều kiện trong `review.checks` là `false` → không gọi model; code ghi `NO_SETUP` (tóm tắt
  nêu điều kiện thiếu) và ghi shadow với `skip_reason` của điều kiện thiếu **đầu tiên**, đúng bảng trong SKILL.
- Bảng "điều kiện → `skip_reason`" nằm ở `Strategy` (`toolkit/strategies.py`), không có `if method == ...`. Có ở trend-pullback và
  liquidity-sweep; breakout-volume để trống vì screener của nó đã lọc các điều kiện này.
- Shadow chỉ ghi khi snapshot có đủ SL và TP; không đủ thì chỉ ghi `NO_SETUP`. `model` để trống để phân biệt với lượt do model kết luận.
- Snapshot lỗi, thiếu khối `review`, hoặc có điều kiện lạ → vẫn gọi model như hiện nay.
- Công tắc `agent.prefilter` (mặc định bật). Chạy tay một symbol cũng qua bộ lọc.
- **Đánh đổi:** không còn bài phân tích bằng lời cho các coin bị loại.
- **Kiểm trước khi bật:** dựng lại snapshot tại lúc phát của các tín hiệu trend-pullback và liquidity-sweep từ 20/12. Tín hiệu nào bị bộ lọc
  chặn thì phải giải thích được trước khi deploy.
  **Kết quả:** 7/7 tín hiệu qua lọc, entry và SL code tính trùng với tín hiệu đã gửi. Trong 48 lượt `NO_SETUP` ngẫu nhiên từ 22/12 17h UTC (tổng
  129), 46 bị lọc; 2 lượt còn lại code cũng tự loại được vì SL quá xa.
- **So sánh code với model:** coin qua lọc có một dòng `SO SÁNH` trong log của agent. Sau ~20 dòng, nếu model không khác code thì bàn việc
  bỏ model khỏi bước quét.

## Phần 2: Desk
Chạy trong service, sau khi tín hiệu đã qua `validate.py`, trong cùng khoá ghi. Code thuần, không gọi model.

| Luật | Mức | `skip_reason` |
|---|---|---|
| Lệnh cùng hướng ra cùng lúc | tối đa 2 trong 45 phút, gộp mọi coin và mọi chiến lược; LONG và SHORT đếm riêng | `desk_same_time` |
| Số tín hiệu mỗi tuần | 40, tính từ thứ Hai 0h giờ Việt Nam | `desk_week_full` |

- 45 phút: đủ gom các lượt quét quanh đầu giờ (:01, :02, :04, :16, :31), nhưng không dính sang lượt đầu giờ sau.
- Đến trước được trước. Chưa có điểm nào đủ tin để chọn lệnh tốt nhất trong nhóm (`confidence` ~0.8: 4 lệnh, trung bình −0.48R; ~0.6:
  24 lệnh, +0.25R).
- Bị chặn: lưu shadow để tracker chấm, không Telegram, không review, không chiếm trần. Trả về cho agent như `mode: shadow`, `agent_runs` ghi `SHADOW`.
- Setup đã bị Desk chặn vì trùng thời điểm không được gửi lại ở lượt quét sau: cùng coin + hướng + chiến lược thì chặn tiếp trong thời gian
  chống trùng hiện có.
- **Ngoại lệ có chủ đích** của luật "không method nào chặn method khác": rủi ro cùng lúc là của trader, không phải của từng chiến lược.
- Config `desk`: `enabled`, `max_same_direction`, `window_minutes`, `max_per_week`. `enabled: false` = như hiện nay.

### Nếu đã có luật này từ đầu
Tính lại trên 58 tín hiệu, cửa sổ 1 giờ:

| Tối đa cùng hướng | Gửi | Bị chặn | R sau phí của lệnh bị chặn |
|---|---|---|---|
| 1 | 38 | 20 | +4.61 |
| 2 | 50 | 8 | +2.75 |
| 3 | 54 | 4 | +2.11 |

Luật này **giảm dao động, chưa chứng minh tăng lãi**: trong 10 ngày đó, phần bị chặn lại đang lãi, chủ yếu nhờ nhóm 4 SHORT thắng hết ngày
14/12. Mẫu quá nhỏ để chọn mức theo lãi/lỗ; chọn 2 để một nhịp BTC chỉ làm mất khoảng 2R thay vì 4–7R.

## Đo
`GET /stats?source=shadow` (`by_skip_reason`) và tab `Shadow Summary` có sẵn dòng `desk_same_time`, `desk_week_full`: so với tín hiệu đã gửi
sau ~4 tuần. Chi phí: so tiền/ngày trước và sau khi bật bộ lọc.

## Deploy
Build service trước hoặc cùng lúc với scripts (`SkipReason` mới). Không đổi cấu trúc DB.
