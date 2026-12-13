# Compliance Checklists & Regional Framing Notes

Dùng để đối chiếu cảnh báo hồ sơ khi xuất ảnh thẻ quốc tế/hộ chiếu và tra thông số chi tiết ngoài bảng chính của `idphoto-crop`.

## 1. Hộ chiếu Việt Nam (`4x6_hc` — `4.0 × 6.0 cm @ 600 DPI`, `945 × 1417 px`)
- **3 mức preview**:
  1. `1. 75% (Mặc định)`: sát ngưỡng diện tích 2D đầu+mặt `75%`, mắt nằm ở `40%` từ mép trên (`24 mm` trên / `36 mm` dưới, tỉ lệ `2:3`).
  2. `2. 70%`: thoáng hơn nhẹ cho tóc cao hoặc vành tai.
  3. `3. 65%`: thoáng hơn cho tóc bồng/mặt rộng muốn giữ thêm vai cổ.
- **Compliance Check (vẫn xuất file bình thường, nhưng phải cảnh báo nếu vi phạm)**:
  - Phông nền bắt buộc trắng tinh `#ffffff` (cảnh báo ngay nếu ảnh đầu vào là nền màu như `#04a5d3`).
  - Mặt nhìn thẳng chính diện, biểu cảm nghiêm túc tự nhiên.
  - Lộ rõ **2 vành tai** (tóc không che tai, khung không cắt mép tai).
  - Đầu để trần (trừ lý do tôn giáo), **không đeo kính** (kể cả kính không màu).

## 2. Visa Mỹ (`5x5` — `2 × 2 inch` / `5.08 × 5.08 cm @ 300 DPI`, `600 × 600 px`)
- **Dải chuẩn U.S. Department of State**:
  - Chiều cao đầu (cằm → đỉnh tóc): mục tiêu `1.29 in` (`64.5%`), dải hợp lệ **`1.00 – 1.375 in`** (`50% – 69%`).
  - Chiều cao mắt từ mép dưới: mục tiêu `1.18 in` (`59.0%`), dải hợp lệ **`1.125 – 1.375 in`** (`56% – 69%`).
  - Dung lượng nộp DS-160/DV: **`≤ 240 KB`** (`crop_idphoto.py` tự giữ `quality=100` nếu `≤ 240 KB`, chỉ hạ nhẹ khi vượt).
- **Compliance Check**:
  - Phông trắng tinh `#ffffff`, không bóng đổ/hoa văn.
  - **Cấm đeo kính** (kể cả kính cận không màu, trừ trường hợp y tế có giấy bác sĩ).
  - Nhìn thẳng, hai mắt mở rõ, không mặc đồng phục/đội mũ (trừ lý do tôn giáo), không đeo tai nghe; ảnh chụp trong vòng 6 tháng gần nhất.

## 3. Visa Châu Âu / Schengen (`3.5x4.5` — `35 × 45 mm @ 600 DPI`, `827 × 1063 px`)
- **Dải chuẩn ICAO 9303 / Schengen**:
  - Chiều cao đầu (cằm → đỉnh tóc): mục tiêu `34.5 mm` (`76.7%`), dải **`32.0 – 36.0 mm`** (`70% – 80%`).
  - Lề trên (mép trên → đỉnh tóc): mục tiêu `3.0 mm`, dải **`2.0 – 4.5 mm`**.
  - Đáy cằm từ mép trên: mục tiêu `37.5 mm`, dải **`35.0 – 39.0 mm`**; độ nghiêng đầu `< ±2°`.
- **Tóc dày / tóc dựng cao**: Nếu tính cả tóc dựng khiến hộp sọ có nguy cơ thu nhỏ dưới `32 mm`, ưu tiên giữ phần đầu nằm chắc trong **`32–36 mm`** và cho phép đỉnh tóc tiến sát mức **`2.0–3.0 mm`**.
- **Dùng `--verify-grid` có điều kiện**: **KHÔNG** chạy `--verify-grid` theo mặc định để giữ tốc độ `< 0.3s`. **Chỉ** chạy `--verify-grid <scratch_dir>` và kiểm tra bằng `read_file` khi `face_detected: false`, có cảnh báo lệch khung, hoặc người dùng yêu cầu tinh chỉnh thủ công từng milimet.
- **Compliance Check**:
  - Phông trắng tinh `#ffffff` đều màu, không bóng đổ.
  - Kính: không phản chiếu/lóa tròng, không tròng màu, gọng không che mắt/lông mày *(khuyên bỏ kính)*.
  - Miệng khép kín tự nhiên (không cười hở răng), không nheo mắt, nhìn thẳng, tóc mái không che mắt/lông mày, không tai nghe/mũ, ảnh gốc đủ nét.
