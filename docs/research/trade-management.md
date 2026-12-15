# Nghiên cứu: quản lý lệnh ở 2R / 3R (2026-12-15)

Bối cảnh: TAO #12 (SHORT, 1 TP ở 4.78R) đi được 3.49R rồi quay về chạm SL gốc, −1R.

**Cách làm**: replay cơ học, không LLM, cùng điều kiện vào lệnh và dữ liệu như
[`sl-geometry.md`](./sl-geometry.md): 40 coin, 2026-07-10 → 2026-12-14, nến 1h, cửa sổ 24 nến,
phí 0.1% notional. SL = nhịp hồi 30 nến ± 0.5 ATR, TP theo luật hiện tại (TP1 ≥ 1R, TP2 ≥ 2R).
SL xét trước TP trong cùng nến; SL mới hiệu lực từ nến sau. `±` là sai số chuẩn, gộp theo ngày.

## 1 TP xa hơn 3R (n = 505)

| Cách | Net R | Win% | Chênh so với giữ nguyên | Độ lệch chuẩn |
|---|---|---|---|---|
| Giữ nguyên tới TP | +0.069 | 30 | – | 1.99 |
| **2R dời SL về entry, 3R chốt 50% (đã chọn)** | +0.083 | 30 | +0.014 ± 0.055 | 1.67 |
| Chốt 50% ở 2R, SL về entry | +0.089 | 41 | +0.020 ± 0.068 | 1.52 |
| Chỉ dời SL về entry ở 2R | +0.083 | 26 | +0.013 ± 0.037 | 1.87 |

1 TP từ 2R tới 3R (n = 223), dời SL về entry ở 2R: −0.003 ± 0.017.
2 TP với TP cuối > 3R (n = 810), thay luật TP1 bằng luật này: −0.014 ± 0.022 → giữ luật TP1.

## 2 TP có TP1 xa hơn 2R

| Cách | TP1 2–3R (n = 268) | TP1 > 3R (n = 307) |
|---|---|---|
| Giữ nguyên (net R) | +0.043 | −0.079 |
| **2R dời SL về entry, chốt 50% ở TP1 (đã chọn)** | +0.007 ± 0.009 | −0.026 ± 0.038 |
| 2R dời SL, chốt 50% ở 3R thay TP1 | như trên | −0.064 ± 0.050 |

Hai dòng dưới là chênh so với giữ nguyên. TP1 > 3R: 26% lệnh từng đạt 2R vẫn kết thúc −1R nếu giữ nguyên.

## Đỉnh/đáy gần nhất (`trend_extreme`) làm TP1

Swing 4h cần ±8 nến mỗi bên nên đáy/đỉnh mới nhất của xu hướng không bao giờ có trong `targets`
(SOL #15: đáy 54.39 ở 1.93R bị bỏ qua, TP duy nhất 51.74 ở 6.38R). Cả hai cột đã có luật 2R/3R.

| Nhóm | n | Trước: net R / win | Sau: net R / win | Chênh |
|---|---|---|---|---|
| **Còn TP2 ≥ 2R phía sau (áp dụng)** | 942 | +0.064 / 32% | +0.065 / 43% | +0.001 ± 0.023 |
| Không còn TP2 (không áp dụng) | 115 | +0.221 / 53% | +0.168 / 55% | −0.053 ± 0.039 |
| Setup vốn không có TP hợp lệ (không áp dụng) | 828 | – | −0.116 ± 0.043 | – |

Độ lệch chuẩn nhóm áp dụng: 1.66 → 1.43R.

## Kết luận

Không cách nào hơn rõ rệt về lãi trung bình. Luật được chọn vì **giảm dao động**: 30% lệnh 1 TP
> 3R từng đạt 2R vẫn kết thúc −1R nếu giữ nguyên. Đổi lại, một số lệnh hồi về entry rồi mới chạy
tới TP sẽ bị loại sớm.

**Đã thử, không dùng**: đặt TP sớm hơn mức S/R một khoảng đệm 0.1–1.0 ATR rồi tính lại RR. Không mức
đệm nào hơn rõ rệt (ATR 1h: −0.002 tới −0.015R). **Chưa thử**: dời SL theo đáy/đỉnh khung nhỏ.
