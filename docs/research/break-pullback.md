# Đang giảm → phá đỉnh cũ → hồi về → đảo chiều khung nhỏ (24/12/2026)

Từ #62 PUMP: breakout-volume vào 0.0028 lúc 3h sáng 24/12 và thua; trader muốn vào ở nhịp hồi trước đó (nến 14h ngày 23, ~0.00257), sau khi giá
đã phá đỉnh cũ 0.00263. Luật cơ học ở đầu file `scripts/research/break_pullback.py` (chốt trước khi chạy). SHORT là gương.

R/lệnh sau phí, đóng hết ở 2R, giữ tối đa 48 giờ, swing H1 ±3 (hai dòng đầu là luật chính):

| Kích hoạt | Lệnh | dev | val | old | 2026-07..12 | Tất cả | So với vào ngẫu nhiên |
|---|---|---|---|---|---|---|---|
| Nến H1 mạnh vượt 3 nến trước | 10185 | −0.051 | −0.039 | −0.057 | −0.049 | −0.049 ± 0.021 | −0.034 ± 0.025 |
| M15 phá swing thân nến | 22727 | −0.045 | −0.058 | −0.090 | −0.100 | −0.069 ± 0.014 | +0.002 ± 0.017 |
| M15 phá + volume ≥ 2× | 14822 | −0.034 | −0.013 | −0.055 | −0.097 | −0.041 ± 0.018 | +0.016 ± 0.021 |

- **Không đạt**: âm sau phí ở cả 4 giai đoạn, không hơn vào ngẫu nhiên cùng coin, cùng chiều, cùng cỡ SL. Swing ±5, 2R/24h, 3R/72h và chốt nửa ở đỉnh
  cũ đều không khá hơn.
- Không nhóm con nào cứu được: hồi sâu, volume lúc phá, volume kích hoạt, thuận H4, giống PUMP (hồi ≥ 75% + cả hai volume: −0.028 / −0.069).
- Luật bắt đúng PUMP (15:00, vào 0.002573, SL 0.002448, +2R) nhưng cùng mẫu trên PUMP một ngày trước (phá 0.002627 ngày 22/12) thua 1R.

**Liquidity-sweep với CHoCH sớm bắt được chính ca này**: 9h sáng 23/12 giá quét đáy ngày trước 0.002463 (râu 0.002461, volume 3.3×). Dựng lại
snapshot 10:46: LONG 0.002519, SL 0.002436, TP 0.00266 (1.7R) và 0.002728 (2.5R), qua mọi điều kiện, cả hai TP đều chạm. Luật CHoCH cũ không báo.

## Đặt TP xa hơn: 3R, 4R (24/12/2026)

`scripts/research/break_pullback_3r.py`, cùng entry và SL, R/lệnh sau phí, gộp mọi giai đoạn:

| | 2R 48h | 3R 48h | 3R 72h | 3R 7 ngày | 3R, SL về entry ở 1.5R | 4R 7 ngày |
|---|---|---|---|---|---|---|
| Nến H1 | −0.049 | −0.040 | −0.041 | −0.042 | −0.038 | −0.032 |
| M15 | −0.069 | −0.064 | −0.063 | −0.058 | −0.059 | −0.051 |
| M15 + volume | −0.041 | −0.036 | −0.041 | −0.029 | −0.039 | −0.018 |
| liquidity-sweep, CHoCH sớm (kế hoạch live −0.056) | −0.067 | −0.056 | −0.056 | −0.057 | −0.045 | −0.050 |

- Sai số ±0.014–0.033: không ô nào dương, không ô nào khác 2R một cách rõ ràng. 3R trong 7 ngày: 23–25% chạm TP, 73–74% dính SL; hoà vốn trước phí
  cần 25%.
- Nhóm giống PUMP (hồi ≥ 75%, volume phá ≥ 2×, volume kích hoạt ≥ 1.5×) với nến H1: 3R 7 ngày +0.081 ± 0.103, có kéo SL về entry +0.093 ± 0.097
  (331–342 lệnh từ 2022). Trong sai số; cùng nhóm đó với M15 + volume thì âm (−0.029, −0.025). Nhóm này cũng được rút ra từ chính PUMP.
- Vì vậy không đổi TP của liquidity-sweep và không thêm chiến lược.
