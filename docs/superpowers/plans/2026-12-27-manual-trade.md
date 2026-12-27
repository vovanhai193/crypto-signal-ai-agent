# Lệnh tự nhập (`/vao`) và `/dong` — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (trader chọn làm thẳng trong phiên, 27/12/2026).

**Goal:** trader gõ lệnh của mình, Reviewer nói trước, trader bấm vào, tracker theo dõi như mọi lệnh real; `/dong` đóng nhanh.

**Architecture:** lệnh nằm trong `real_trades` với `signal_id` trống, `method = "manual"`, trạng thái mới `DRAFT`. Luật thuần ở `service/real_trades.py`; route mới ở `service/manual_api.py`;
review đầu vào thêm vào `service/held_review.py` (cùng hạn mức, cùng khoá); bot chỉ đọc chữ và chuyển tiếp.

**Spec:** `docs/superpowers/specs/2026-12-27-manual-trade-design.md`

## Global Constraints
- Không code đặt lệnh, không key sàn. Không gọi model trả tiền khi test. Không push, không deploy.
- SKILL `trade-review` và prompt của tín hiệu scanner không đổi một chữ.
- Số cấu hình ở `real.manual`; khối lượng lệnh tự nhập chỉ lấy từ `real_trades.risk_usd(cfg)`.

## Review Focus
1. Telegram gửi lại cùng tin `/vao` → một lệnh, một review.
2. DB cũ có dữ liệu, nhiều tiến trình mở cùng lúc → đủ dòng, đúng id, còn chỉ mục.
3. Chữ "sl"/"tp"/số nằm trong lý do → không thành số của lệnh.
4. Giá chạy qua SL/TP1 giữa lúc nháp và lúc bấm → từ chối, nháp còn nguyên.
5. Sửa số khi AI đang đọc → kết quả ghi rõ theo số cũ, không gắn vào lệnh.

## Tasks
- [ ] **1. Dữ liệu.** `real_models.py` (cột mới, `EntryReviewRecord`), `store.py` (`_rebuild` chung cho hai bảng), `real_store.py` (`by_source`, `entry_review_for(trade)`, `entry_verdicts()`, `anchor(trade, signals)`), `RealConfig.manual`. Test: DB cũ → mới, hai tiến trình, chỉ mục.
- [ ] **2. Luật.** `real_trades.py`: `draft(...)`, `enter(trade, price, cfg, now)`, `skip_draft`, nhánh `DRAFT` của `edit_trade`, `Edit.reason`, từ chối `risk`, `drift_r`. Test từng nhánh.
- [ ] **3. Tin.** `real_messages.py`: nháp, danh sách `/dong`, ngày trong "Tự huỷ lúc", nút theo lệnh, mẫu sửa không có `risk`.
- [ ] **4. Review.** `chart_review.trade_text` (dòng lệnh chờ), `held_review` (`start_entry_review`, kết quả, lỗi có nút Review lại). Test: AI không thấy lý do/tiền/"tự nhập"; prompt tín hiệu không đổi.
- [ ] **5. Route.** `manual_api.py`: `POST /real-trades`, `/{id}/enter`, `/{id}/skip`, `POST /real-trades/close`; `real_api`, `real_tracker` bỏ giả định có tín hiệu.
- [ ] **6. Bot.** `parse_new`, `lý do` trong `parse_edit`, `/vao`, `/dong`, nút `r:<id>:enter|skip`.
- [ ] **7. Thống kê, Sheet, tài liệu.** `real_stats`, `sheets_sync`, `CLAUDE.md`, `docs/api.md`. 
- [ ] **8. Trọn đường đi** trong một test, toàn bộ test, tự rà lại.
