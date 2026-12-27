# Luật hiện tại trên 24 coin lớn (27/12/2026)

**Trader hỏi:** chỉ chạy trên 24 coin lớn thì sao? `scripts/research/big_coins.py`: cùng lệnh replay 7/2022–12/2026, R sau phí 0.1% + trượt giá 0.1% + funding, tối đa 2 lệnh mỗi hướng mỗi giờ trong từng nhóm.

Coin: BTC ETH SOL BNB XRP DOGE ADA AVAX LINK LTC BCH DOT TRX TON SUI NEAR ATOM ETC XMR ZEC UNI AAVE HYPE TAO.

| Luật live | 24 coin lớn | 40 coin còn lại | Chênh |
|---|---|---|---|
| trend-pullback | −0.154 ± 0.037 (1.524) | −0.034 ± 0.036 (1.725) | **−0.120 ± 0.042** |
| breakout-volume | −0.046 ± 0.032 (3.540) | +0.006 ± 0.031 (3.738) | −0.052 ± 0.034 |
| liquidity-sweep | −0.112 ± 0.019 (5.304) | −0.104 ± 0.020 (4.685) | −0.008 ± 0.021 |

- **Không tốt hơn; trend-pullback còn tệ hơn rõ.** Theo giai đoạn (old / dev / val / rec): coin lớn −0.18 / −0.12 / −0.18 / 0.00, còn lại −0.11 / −0.14 / +0.09 / +0.02. Ở dev hai nhóm gần như nhau.
- Không chỉ do phí: trước chi phí, coin lớn −0.077R, còn lại +0.029R. Phí tính theo R cũng nặng hơn (0.070 so với 0.055) vì SL gần hơn.
- trend-pullback: 4/24 coin lớn dương (ADA, AVAX, UNI, ATOM). Riêng BTC, ETH, SOL, BNB, XRP: −0.264 ± 0.066 (293 lệnh), âm ở cả bốn giai đoạn.
- Với cách thoát đề nghị (1/3 ở 3R + trailing 3 ATR), trend-pullback: coin lớn −0.100, còn lại −0.008. breakout-volume với trailing 3 ATR: −0.016 và +0.011, không khác rõ (số trailing đã sửa 28/12/2026, xem [`exit-grid.md`](./exit-grid.md)).

**Giới hạn:** danh sách là coin lớn của hôm nay, chọn tay; 40 coin còn lại chỉ gồm coin sống tới nay nên có thể đẹp hơn thực tế. Trượt giá giả định bằng nhau, coin lớn thực tế rẻ hơn. Một phép chia, không có cổng chốt trước:
chưa đủ để loại coin nào khỏi danh sách.
