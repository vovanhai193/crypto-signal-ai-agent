# liquidity-sweep: bỏ các đáy/đỉnh H4 đã bị phá khỏi hỗ trợ và TP2 (25/12/2026)

**Từ đâu:** DOGE SHORT #68. Dòng "Hỗ trợ H4 rất gần" là đáy 0.05075 ngày 21/11, giá đã đóng xuyên qua từ lâu; lệnh bị
trừ 0.10 độ tin cậy vì nó, và TP2 0.04769 cũng là đáy đã bị phá.

**Luật:** một đáy/đỉnh H4 chỉ còn được tính khi chưa có nến H4 nào sau đó **đóng** xuyên qua
(`liquidity.standing_levels_only`, `toolkit/liquidity.py::opposite_levels(standing_only=True)`).

**Tiêu chí đặt trước khi chạy:** áp dụng, trừ khi tệ hơn luật cũ quá 1 sai số chuẩn.

`uv run python -m scripts.research.sweep_broken_levels run|report` — cùng 10.071 lệnh, cùng SL và TP1, R sau phí:

| Luật | dev | val | old | rec | Tất cả | So với luật cũ | Có 2 TP |
|---|---|---|---|---|---|---|---|
| Cũ (mọi đáy/đỉnh) | −0.092 | −0.051 | −0.050 | −0.007 | −0.056 ± 0.019 | – | 62% |
| **Chưa bị đóng xuyên qua** | −0.092 | −0.048 | −0.053 | +0.002 | −0.055 ± 0.019 | +0.0006 ± 0.0022 | 87% |
| Chưa bị râu xuyên qua | −0.090 | −0.048 | −0.054 | +0.002 | −0.055 ± 0.019 | +0.0007 ± 0.0024 | 88% |

**Kết luận:** lãi/lỗ không đổi; đây là sửa cho đúng, không phải cải thiện. Bộ lệnh này chỉ áp lọc volume, cuối tuần, ATR và khoảng
SL, chưa áp mọi điều kiện của hệ thống live.

**Thay đổi kèm theo:**
- Mục tiêu đổi ở 52% số lệnh; TP cuối trung vị từ 2.6R lên 3.3R.
- Dòng "hỗ trợ/kháng cự rất gần" (và −0.10 điểm) từ 26% số lệnh còn 1%. Nhóm bị trừ điểm trước đây không kém hơn rõ rệt
  (−0.065 so với −0.053, sai số 0.028).
- Điều kiện "đủ khoảng trống" của nhãn ⭐ đạt ở 81% số lệnh thay vì 40%, nên ⭐ sẽ dễ có hơn; điều kiện này không phân biệt
  được lệnh tốt/xấu dưới luật mới (−0.062 so với −0.063).
